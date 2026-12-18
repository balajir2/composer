"""Progressive, reversible Cloud Run release (ADR-0045).

Order of a release, for the backend then the frontend:

1. Record the revision currently serving 100% of each service (the rollback
   target). A service whose traffic is already split refuses to release: that
   state means an earlier release or an operator is mid-change.
2. Deploy each candidate by image digest with ``--no-traffic`` and a private
   revision tag, from the complete declarative config (one revision, no
   follow-up ``services update``).
3. Register the candidate and its tag for cleanup, then check Cloud Run
   records exactly the runtime image that was scanned (the linux/amd64
   manifest resolved from the built index; src/release/digest.py), then
   smoke-test the candidate through its tag URL (readiness, plus an
   authenticated read for the backend).
4. Shift traffic in steps (5% -> 25% -> 100% by default), probing the public
   URL throughout an observation window at each step.

Any failure at any point restores every service to its recorded revision at
100% (only where traffic actually moved, then re-read to prove it), removes
every candidate tag this release created, and re-raises, so the workflow fails
with evidence of what happened. Production traffic and tag cleanup are
reported separately: a rollback whose tag removal failed is not "complete".
The database is never downgraded: migrations are expand-only, so the
previous revision keeps working on the new schema.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from src.release.config import ServiceConfig, load

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

DEFAULT_STEPS: tuple[int, ...] = (5, 25, 100)


class ReleaseError(RuntimeError):
    """A release check failed; traffic has been (or is being) restored."""


class ReleaseInterrupted(BaseException):
    """The job was cancelled or timed out (SIGTERM); restore, then stop."""


def _raise_on_sigterm(signum: int, _frame: object) -> None:
    raise ReleaseInterrupted(f"signal {signum}")


def _ignore_cancel_signals() -> None:
    """Once a rollback starts, a second SIGINT/SIGTERM must not cut it short.

    The runner sends SIGINT, then SIGTERM about 7.5 s later; one gcloud
    update-traffic call can take longer than that.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


_INDEX_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


class Gcloud(Protocol):
    def __call__(self, args: Sequence[str]) -> str: ...


class Http(Protocol):
    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, dict[str, str], bytes]: ...


def real_gcloud(args: Sequence[str]) -> str:
    """Run gcloud; stderr passes through to the job log, stdout is returned."""
    proc = subprocess.run(["gcloud", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        # gcloud errors name resources, never secret values (we pass none).
        raise ReleaseError(f"gcloud {' '.join(args[:3])} failed: {proc.stderr.strip()[-2000:]}")
    return proc.stdout


def real_http(
    method: str, url: str, headers: dict[str, str], body: bytes | None
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        return 0, {}, str(err).encode()


@dataclass(frozen=True)
class SmokeCredentials:
    """A dedicated, non-admin production account used only for read-only smoke checks."""

    email: str
    password: str

    def __repr__(self) -> str:  # never let the password reach a log or traceback
        return f"SmokeCredentials(email={self.email!r}, password=<redacted>)"


@dataclass
class ServiceEvidence:
    service: str
    image: str  # repository@<runtime digest>: what was scanned, deployed and verified
    index_digest: str | None = None  # the built OCI index (SBOM/provenance anchor)
    previous_revision: str | None = None
    candidate_revision: str | None = None
    candidate_url: str | None = None
    candidate_tag: str | None = None  # set before the deploy call, so cleanup always knows it
    traffic_steps_completed: list[int] = field(default_factory=lambda: [])
    restored: bool = False  # production traffic proven back on previous_revision at 100%
    restore_error: str | None = None
    tag_removed: bool | None = None  # None: no candidate tag was ever requested
    cleanup_error: str | None = None
    candidate_conditions: list[dict[str, Any]] = field(default_factory=lambda: [])


@dataclass
class Evidence:
    commit_sha: str
    services: list[ServiceEvidence] = field(default_factory=lambda: [])
    # pending | promoted | rolled_back | rolled_back_cleanup_incomplete | rollback_failed
    outcome: str = "pending"
    failure: str | None = None
    traffic_restored: bool | None = None  # set on failure: every service back where it was
    cleanup_complete: bool | None = None  # every candidate tag this release made is gone


class Releaser:
    def __init__(
        self,
        gcloud: Gcloud,
        http: Http,
        *,
        sleep: Callable[[float], None] = time.sleep,
        observe_seconds: float = 120.0,
        probe_interval: float = 15.0,
        ready_attempts: int = 10,
        on_rollback: Callable[[], None] | None = None,
    ) -> None:
        self._gcloud = gcloud
        self._http = http
        self._sleep = sleep
        self._observe_seconds = observe_seconds
        self._probe_interval = probe_interval
        self._ready_attempts = ready_attempts
        # Called once a rollback starts; the CLI uses it to ignore further
        # cancel signals so the restore and tag cleanup run to the end.
        self._on_rollback = on_rollback
        self.last_evidence: Evidence | None = None

    # ── Cloud Run state ────────────────────────────────────────────────

    def _describe(self, cfg: ServiceConfig) -> dict[str, Any]:
        out = self._gcloud(
            [
                "run",
                "services",
                "describe",
                cfg.name,
                f"--region={cfg.region}",
                f"--project={cfg.project}",
                "--format=json",
            ]
        )
        return json.loads(out)

    def serving_revision(self, cfg: ServiceConfig) -> str:
        """The single revision taking 100% of traffic, or raise."""
        status = self._describe(cfg).get("status", {})
        serving = [t for t in status.get("traffic", []) if int(t.get("percent", 0) or 0) > 0]
        if len(serving) != 1 or int(serving[0].get("percent", 0)) != 100:
            split = [(t.get("revisionName"), t.get("percent")) for t in serving]
            raise ReleaseError(
                f"{cfg.name}: traffic is split {split}; finish or undo that change before releasing"
            )
        name = serving[0].get("revisionName")
        if not name:
            raise ReleaseError(f"{cfg.name}: cannot resolve the serving revision name")
        return str(name)

    def unmanaged_settings(self, cfg: ServiceConfig) -> list[str]:
        """Env/secret names on the live service that the config would silently drop.

        The release replaces every env var and secret. Anything set by hand
        would vanish without the smoke checks noticing, so it must be added to
        the config or listed under [retire] first.
        """
        spec = self._describe(cfg).get("spec", {}).get("template", {}).get("spec", {})
        containers: list[dict[str, Any]] = spec.get("containers") or [{}]
        env: list[dict[str, Any]] = containers[0].get("env", [])
        live = {str(e["name"]) for e in env if e.get("name")}
        return sorted(live - set(cfg.env) - set(cfg.secrets) - set(cfg.retire_env))

    def deploy_candidate(self, cfg: ServiceConfig, image: str, tag: str) -> tuple[str, str]:
        """Create a no-traffic revision; return (revision name, tag URL)."""
        if "@sha256:" not in image:
            raise ReleaseError(f"{cfg.name}: refusing to deploy {image!r}; deploy by digest only")
        unmanaged = self.unmanaged_settings(cfg)
        if unmanaged:
            raise ReleaseError(
                f"{cfg.name}: live settings {unmanaged} are not in the config; add them to "
                "[env]/[secrets] or list them under [retire] env before releasing"
            )
        with tempfile.TemporaryDirectory() as tmp:
            # gcloud reads --env-vars-file as YAML, of which JSON is a subset.
            env_file = Path(tmp) / "env.json"
            env_file.write_text(json.dumps(cfg.env, sort_keys=True), encoding="utf-8")
            self._gcloud(
                [
                    "run",
                    "deploy",
                    cfg.name,
                    f"--image={image}",
                    "--no-traffic",
                    f"--tag={tag}",
                    f"--env-vars-file={env_file}",
                    *cfg.deploy_flags(),
                    "--quiet",
                ]
            )
        desc = self._describe(cfg)
        status = desc.get("status", {})
        revision = status.get("latestCreatedRevisionName")
        url = next((t.get("url") for t in status.get("traffic", []) if t.get("tag") == tag), None)
        if not revision or not url:
            raise ReleaseError(f"{cfg.name}: candidate revision or tag URL missing after deploy")
        if any(
            t.get("revisionName") == revision and int(t.get("percent", 0) or 0) > 0
            for t in status.get("traffic", [])
        ):
            raise ReleaseError(
                f"{cfg.name}: {revision} is already serving; no new revision was made"
            )
        return str(revision), str(url)

    def _revision(self, cfg: ServiceConfig, revision: str) -> dict[str, Any]:
        return json.loads(
            self._gcloud(
                [
                    "run",
                    "revisions",
                    "describe",
                    revision,
                    f"--region={cfg.region}",
                    f"--project={cfg.project}",
                    "--format=json",
                ]
            )
        )

    def verify_candidate_image(self, cfg: ServiceConfig, revision: str, image: str) -> None:
        """Cloud Run must record exactly the scanned runtime image, by full reference.

        Strict equality, never a suffix or repository match: ``image`` is the
        linux/amd64 manifest resolved from the built index, so if Cloud Run
        resolved it to anything else, what runs is not what was scanned.
        """
        rev = self._revision(cfg, revision)
        containers = rev.get("spec", {}).get("containers", [])
        deployed = containers[0].get("image") if containers else None
        # spec echoes the --image we passed; status.imageDigest is what Cloud
        # Run resolved and runs. A Ready revision always has it: absent means
        # unverified, which fails closed.
        recorded = rev.get("status", {}).get("imageDigest")
        if deployed != image or recorded != image:
            raise ReleaseError(
                f"{cfg.name}: candidate {revision} runs {deployed!r} "
                f"(recorded {recorded!r}), not the scanned runtime image {image!r}"
            )

    def candidate_conditions(self, cfg: ServiceConfig, revision: str) -> list[dict[str, Any]]:
        try:
            conds = self._revision(cfg, revision).get("status", {}).get("conditions", [])
        except Exception:  # diagnostics only: never let them stop a restore
            return []
        keep = ("type", "status", "reason", "message")
        return [{k: c.get(k) for k in keep if k in c} for c in conds]

    def set_traffic(self, cfg: ServiceConfig, split: dict[str, int]) -> None:
        pairs = ",".join(f"{rev}={pct}" for rev, pct in split.items() if pct > 0)
        self._gcloud(
            [
                "run",
                "services",
                "update-traffic",
                cfg.name,
                f"--to-revisions={pairs}",
                f"--region={cfg.region}",
                f"--project={cfg.project}",
                "--quiet",
            ]
        )

    def remove_tag(self, cfg: ServiceConfig, tag: str) -> None:
        self._gcloud(
            [
                "run",
                "services",
                "update-traffic",
                cfg.name,
                f"--remove-tags={tag}",
                f"--region={cfg.region}",
                f"--project={cfg.project}",
                "--quiet",
            ]
        )

    def live_split(self, cfg: ServiceConfig) -> dict[str, int]:
        """Revisions taking traffic now, by percentage (tag-only entries excluded)."""
        traffic = self._describe(cfg).get("status", {}).get("traffic", [])
        split: dict[str, int] = {}
        for t in traffic:
            pct = int(t.get("percent", 0) or 0)
            if pct > 0:
                split[str(t.get("revisionName"))] = split.get(str(t.get("revisionName")), 0) + pct
        return split

    def live_tags(self, cfg: ServiceConfig) -> set[str]:
        traffic = self._describe(cfg).get("status", {}).get("traffic", [])
        return {str(t["tag"]) for t in traffic if t.get("tag")}

    def public_url(self, cfg: ServiceConfig) -> str:
        url = self._describe(cfg).get("status", {}).get("url")
        if not url:
            raise ReleaseError(f"{cfg.name}: service has no URL")
        return str(url)

    # ── Smoke checks ───────────────────────────────────────────────────

    @staticmethod
    def _ready_on_newer_schema(code: int, raw: bytes) -> bool:
        """/ready's 503 for older code on a newer, expand-only schema (a rollback)."""
        if code != 503:
            return False
        try:
            components = json.loads(raw).get("components", {})
        except (ValueError, AttributeError):
            return False
        return components == {"database": "ready", "schema": "mismatch", "runtime": "ready"}

    def _wait_ok(self, cfg: ServiceConfig, base: str, path: str, *, schema_ahead: bool) -> None:
        url = base.rstrip("/") + path
        last = 0
        for attempt in range(self._ready_attempts):
            last, _, raw = self._http("GET", url, {}, None)
            if last == 200 or (schema_ahead and self._ready_on_newer_schema(last, raw)):
                return
            if attempt + 1 < self._ready_attempts:
                self._sleep(5)
        raise ReleaseError(f"{cfg.name}: {path} returned {last}, expected 200")

    def _backend_login(self, base: str, creds: SmokeCredentials) -> str:
        body = json.dumps({"email": creds.email, "password": creds.password}).encode()
        code, _, raw = self._http(
            "POST", base.rstrip("/") + "/auth/login", {"Content-Type": "application/json"}, body
        )
        if code != 200:
            raise ReleaseError(f"smoke login returned {code}")
        try:
            token = json.loads(raw).get("accessToken")
        except (ValueError, AttributeError):
            token = None
        if not isinstance(token, str) or not token:
            # A MustChangePassword response lands here: the smoke account must be ready to use.
            raise ReleaseError("smoke login returned no access token")
        return token

    def _backend_reads(self, base: str, token: str, creds: SmokeCredentials) -> None:
        auth = {"Authorization": f"Bearer {token}"}
        code, _, raw = self._http("GET", base.rstrip("/") + "/auth/me", auth, None)
        if code != 200:
            raise ReleaseError(f"smoke GET /auth/me returned {code}")
        try:
            email = json.loads(raw).get("email")
        except (ValueError, AttributeError):
            email = None
        if not isinstance(email, str) or email.lower() != creds.email.lower():
            raise ReleaseError("smoke GET /auth/me returned a different or missing user")
        code, _, _ = self._http("GET", base.rstrip("/") + "/workflows", auth, None)
        if code != 200:
            raise ReleaseError(f"smoke GET /workflows returned {code}")

    def _frontend_page(self, base: str) -> None:
        code, headers, _ = self._http("GET", base.rstrip("/") + "/login", {}, None)
        if code != 200:
            raise ReleaseError(f"frontend /login returned {code}")
        if "content-security-policy" not in headers:
            raise ReleaseError("frontend /login is missing its Content-Security-Policy header")

    def smoke(
        self,
        cfg: ServiceConfig,
        base: str,
        creds: SmokeCredentials | None,
        *,
        schema_ahead: bool = False,
    ) -> str | None:
        """Full check of a candidate (its tag URL reaches only that revision).

        Returns a backend token to reuse while observing. ``schema_ahead`` is
        set only when the migrate job proved the database is newer than this
        code (a manual rollback); readiness then accepts its schema mismatch.
        """
        self._wait_ok(cfg, base, cfg.smoke.ready_path, schema_ahead=schema_ahead)
        if cfg.smoke.kind == "backend":
            if creds is None:
                raise ReleaseError("backend smoke needs the production smoke account")
            token = self._backend_login(base, creds)
            self._backend_reads(base, token, creds)
            return token
        self._frontend_page(base)
        return None

    def observe(
        self, cfg: ServiceConfig, base: str, creds: SmokeCredentials | None, token: str | None
    ) -> None:
        """Probe the public URL for the observation window; any failure aborts.

        The public URL splits requests between the candidate and the previous
        revision, and the previous revision's /ready is truthfully 503 once the
        schema has moved past it. So this probes liveness plus real reads,
        which BOTH revisions must pass on the expand-only schema.
        """
        probes = max(1, int(self._observe_seconds // self._probe_interval))
        for i in range(probes):
            self._wait_ok(cfg, base, cfg.smoke.live_path, schema_ahead=False)
            if cfg.smoke.kind == "backend":
                assert creds is not None and token is not None
                self._backend_reads(base, token, creds)
            else:
                self._frontend_page(base)
            if i + 1 < probes:
                self._sleep(self._probe_interval)

    # ── Orchestration ──────────────────────────────────────────────────

    def release(
        self,
        targets: Sequence[tuple[ServiceConfig, str]],
        *,
        commit_sha: str,
        creds: SmokeCredentials | None,
        steps: Sequence[int] = DEFAULT_STEPS,
        schema_ahead: bool = False,
        index_digests: Mapping[str, str] | None = None,
    ) -> Evidence:
        """Release each (config, runtime image) in order; ``index_digests`` maps a
        service name to the OCI index its runtime image was resolved from."""
        if not steps or steps[-1] != 100 or list(steps) != sorted(set(steps)):
            raise ReleaseError(f"traffic steps {list(steps)} must increase and end at 100")
        tag = "c-" + commit_sha[:12].lower()
        evidence = Evidence(commit_sha=commit_sha)
        self.last_evidence = evidence
        indexes = dict(index_digests or {})
        records = [
            (cfg, ServiceEvidence(service=cfg.name, image=img, index_digest=indexes.get(cfg.name)))
            for cfg, img in targets
        ]
        evidence.services = [rec for _, rec in records]
        try:
            for _, rec in records:
                # The index is evidence only; deploying it would make Cloud Run
                # pick a platform image the release never named.
                if rec.index_digest and rec.image.endswith("@" + rec.index_digest):
                    raise ReleaseError(
                        f"{rec.service}: {rec.image!r} is the image index, not its runtime image"
                    )
            # Rollback targets first, before anything changes.
            for cfg, rec in records:
                rec.previous_revision = self.serving_revision(cfg)
            tokens: dict[str, str | None] = {}
            for cfg, rec in records:
                # Registered before the deploy call: if gcloud fails part-way,
                # or any later check fails, cleanup still removes the tag.
                rec.candidate_tag = tag
                rec.candidate_revision, rec.candidate_url = self.deploy_candidate(
                    cfg, rec.image, tag
                )
                self.verify_candidate_image(cfg, rec.candidate_revision, rec.image)
                tokens[cfg.name] = self.smoke(
                    cfg, rec.candidate_url, creds, schema_ahead=schema_ahead
                )
            for cfg, rec in records:
                assert rec.previous_revision and rec.candidate_revision
                public = self.public_url(cfg)
                for pct in steps:
                    split = {rec.candidate_revision: pct, rec.previous_revision: 100 - pct}
                    self.set_traffic(cfg, split)
                    self.observe(cfg, public, creds, tokens[cfg.name])
                    rec.traffic_steps_completed.append(pct)
        except BaseException as exc:
            # BaseException too: a cancelled or timed-out job (SIGINT, or SIGTERM
            # turned into ReleaseInterrupted) must not leave a candidate on 5%/25%.
            evidence.failure = f"{type(exc).__name__}: {exc}"
            if self._on_rollback is not None:
                try:
                    self._on_rollback()
                except Exception as hook_exc:  # restoring matters more than the hook
                    print(f"::warning::rollback hook failed: {hook_exc}", file=sys.stderr)
            try:
                self._restore(records)
                self._cleanup_tags(records)
            except BaseException as again:
                # Only a second interruption gets here (each service's work is
                # guarded). Say so; never leave the outcome "pending".
                evidence.outcome = "rollback_interrupted"
                evidence.traffic_restored = False
                evidence.cleanup_complete = False
                evidence.failure += f"; rollback interrupted: {type(again).__name__}: {again}"
                raise ReleaseError(evidence.failure) from again
            evidence.traffic_restored = all(r.restored for _, r in records if r.previous_revision)
            evidence.cleanup_complete = all(r.tag_removed is not False for _, r in records)
            if not evidence.traffic_restored:
                evidence.outcome = "rollback_failed"
            elif not any(r.candidate_tag for _, r in records):
                evidence.outcome = "not_started"  # refused before anything was deployed
            elif not evidence.cleanup_complete:
                evidence.outcome = "rolled_back_cleanup_incomplete"
            else:
                evidence.outcome = "rolled_back"
            raise ReleaseError(evidence.failure) from exc
        # Promoted: the tags only served the smoke checks. A leftover tag URL is
        # reported, but the release itself has already succeeded.
        self._cleanup_tags(records)
        evidence.cleanup_complete = all(r.tag_removed is not False for _, r in records)
        for _, rec in records:
            if rec.cleanup_error:
                print(f"::warning::{rec.service}: {rec.cleanup_error}", file=sys.stderr)
        evidence.outcome = "promoted"
        return evidence

    def _restore(self, records: Sequence[tuple[ServiceConfig, ServiceEvidence]]) -> None:
        """Put every recorded service back on its previous revision at 100%.

        Only a service whose live split differs is changed, and every result is
        re-read from Cloud Run: ``restored`` means proven, not merely requested.
        """
        for cfg, rec in records:
            if rec.candidate_revision:
                rec.candidate_conditions = self.candidate_conditions(cfg, rec.candidate_revision)
            if not rec.previous_revision:
                continue  # nothing was changed on this service before the failure
            want = {rec.previous_revision: 100}
            try:
                if self.live_split(cfg) != want:
                    self.set_traffic(cfg, want)
                    live = self.live_split(cfg)
                    if live != want:
                        raise ReleaseError(f"traffic is {live} after restoring, not {want}")
                rec.restored = True
            except Exception as exc:
                rec.restore_error = f"{type(exc).__name__}: {exc}"

    def _cleanup_tags(self, records: Sequence[tuple[ServiceConfig, ServiceEvidence]]) -> None:
        """Remove the candidate tag from every service where one was requested.

        Reads the live tags rather than trusting bookkeeping, so a tag left by a
        deploy that failed part-way is found too, and re-reads to prove removal.
        Removing a tag never changes any revision's traffic percentage.
        """
        for cfg, rec in records:
            tag = rec.candidate_tag
            if tag is None:
                continue  # this service was never deployed to
            try:
                if tag in self.live_tags(cfg):
                    self.remove_tag(cfg, tag)
                    if tag in self.live_tags(cfg):
                        raise ReleaseError(f"tag {tag} is still present after removal")
                rec.tag_removed = True
            except Exception as exc:
                rec.tag_removed = False
                rec.cleanup_error = f"could not remove tag {tag}: {type(exc).__name__}: {exc}"


# ── CLI (used by deploy-gcp.yml) ───────────────────────────────────────


def _write_evidence(path: Path | None, evidence: Evidence) -> None:
    if path is not None:
        path.write_text(json.dumps(asdict(evidence), indent=2), encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.release.cloudrun")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="validate service config files")
    check.add_argument("configs", nargs="+", type=Path)

    mig = sub.add_parser("migrator-secret", help="print '<name> <version>' of the migrator secret")
    mig.add_argument("config", type=Path)

    rel = sub.add_parser("release", help="deploy candidates and shift traffic")
    rel.add_argument("--commit", required=True)
    rel.add_argument("--backend-config", type=Path, required=True)
    rel.add_argument("--backend-image", required=True)
    rel.add_argument("--frontend-config", type=Path, required=True)
    rel.add_argument("--frontend-image", required=True)
    rel.add_argument(
        "--backend-index-digest", required=True, help="OCI index the backend image came from"
    )
    rel.add_argument(
        "--frontend-index-digest", required=True, help="OCI index the frontend image came from"
    )
    rel.add_argument("--evidence", type=Path)
    rel.add_argument("--observe-seconds", type=float, default=120.0)
    rel.add_argument("--steps", default=",".join(str(s) for s in DEFAULT_STEPS))
    rel.add_argument(
        "--schema-ahead",
        action="store_true",
        help="the migrate job proved the database is newer than this code (manual rollback)",
    )

    args = parser.parse_args(argv)
    if args.command == "check":
        for path in args.configs:
            load(path)
            print(f"{path}: ok")
        return 0
    if args.command == "migrator-secret":
        cfg = load(args.config)
        if cfg.migrator_secret is None:
            print(f"{args.config}: no [migrator] secret", file=sys.stderr)
            return 1
        name, version = cfg.migrator_secret.split(":")
        print(name, version)
        return 0

    email = os.environ.get("SMOKE_EMAIL", "")
    password = os.environ.get("SMOKE_PASSWORD", "")
    if not email or not password:
        print("::error::SMOKE_EMAIL and SMOKE_PASSWORD are required", file=sys.stderr)
        return 1
    for flag, value in (
        ("--backend-index-digest", args.backend_index_digest),
        ("--frontend-index-digest", args.frontend_index_digest),
    ):
        if not _INDEX_DIGEST.fullmatch(str(value)):
            print(f"::error::{flag} must be sha256:<64 hex>, got {value!r}", file=sys.stderr)
            return 1
    creds = SmokeCredentials(email=email, password=password)
    backend = load(args.backend_config)
    frontend = load(args.frontend_config)
    releaser = Releaser(
        real_gcloud,
        real_http,
        observe_seconds=args.observe_seconds,
        on_rollback=_ignore_cancel_signals,
    )
    # The runner sends SIGINT then SIGTERM on cancel/timeout; both must unwind
    # through release()'s restore instead of killing the process mid-shift.
    signal.signal(signal.SIGTERM, _raise_on_sigterm)
    steps = [int(s) for s in str(args.steps).split(",")]
    try:
        evidence = releaser.release(
            [(backend, args.backend_image), (frontend, args.frontend_image)],
            commit_sha=args.commit,
            creds=creds,
            steps=steps,
            schema_ahead=bool(args.schema_ahead),
            index_digests={
                backend.name: args.backend_index_digest,
                frontend.name: args.frontend_index_digest,
            },
        )
    except (ReleaseError, ReleaseInterrupted, KeyboardInterrupt) as exc:
        failed = releaser.last_evidence or Evidence(commit_sha=args.commit, outcome="not_started")
        print(f"::error::release failed ({failed.outcome}): {exc}", file=sys.stderr)
        _write_evidence(args.evidence, failed)
        return 1
    _write_evidence(args.evidence, evidence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
