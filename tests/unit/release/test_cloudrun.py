"""The progressive Cloud Run release: gates, traffic steps, and rollback (ADR-0045).

gcloud and HTTP are replaced by fakes that keep a small model of Cloud Run
state, so the tests assert what traffic each revision actually received.
"""

import dataclasses
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from src.release import cloudrun
from src.release.cloudrun import Evidence, ReleaseError, Releaser, SmokeCredentials
from src.release.config import ServiceConfig, load

CONFIG_DIR = Path(__file__).resolve().parents[3] / "deploy" / "cloudrun"
BACKEND_TOML = CONFIG_DIR / "backend.toml"
FRONTEND_TOML = CONFIG_DIR / "frontend.toml"

BACKEND_DIGEST = "sha256:" + "a" * 64
FRONTEND_DIGEST = "sha256:" + "c" * 64
BACKEND_IMAGE = "us-docker.pkg.dev/p/r/backend@" + BACKEND_DIGEST
FRONTEND_IMAGE = "us-docker.pkg.dev/p/r/frontend@" + FRONTEND_DIGEST
COMMIT = "ABCDEF0123456789abcdef"
TAG = "c-abcdef012345"
EMAIL = "smoke@example.com"
PASSWORD = "s3cr3t-P@ss-9f2"
CREDS = SmokeCredentials(email=EMAIL, password=PASSWORD)

Response = tuple[int, dict[str, str], bytes]
Override = Callable[[str, str], Response | None]


def _prev(name: str) -> str:
    return f"{name}-00001-prev"


def _cand(name: str) -> str:
    return f"{name}-00002-cand"


def _public(name: str) -> str:
    return f"https://{name}-pub.a.run.app"


def _flag(argv: Sequence[str], prefix: str) -> str | None:
    return next((a[len(prefix) :] for a in argv if a.startswith(prefix)), None)


@dataclass
class ServiceState:
    split: dict[str, int]
    latest: str
    tags: dict[str, str] = field(default_factory=lambda: {})  # tag -> candidate revision
    image: str = ""
    live_env: list[str] = field(default_factory=lambda: [])  # env names on the live service
    noop_deploy: bool = False  # a deploy that creates no new revision


class FakeGcloud:
    """Models each service's traffic split, tags and revisions, and records every call."""

    def __init__(
        self, configs: Sequence[ServiceConfig], initial: dict[str, dict[str, int]] | None = None
    ) -> None:
        self.states: dict[str, ServiceState] = {
            c.name: ServiceState(
                split=dict((initial or {}).get(c.name, {_prev(c.name): 100})),
                latest=_prev(c.name),
            )
            for c in configs
        }
        self.calls: list[list[str]] = []
        self.deploy_args: dict[str, list[str]] = {}
        self.env_files: dict[str, dict[str, str]] = {}
        self.traffic_calls: list[tuple[str, dict[str, int]]] = []
        self.remove_tag_calls: list[tuple[str, str]] = []
        self.digest_mismatch: set[str] = set()
        # Image indexes in the fake registry: index digest -> linux/amd64 child.
        # Real Cloud Run resolves an index reference to that child and records
        # the child's digest on the revision; it never echoes the index back.
        self.indexes: dict[str, str] = {}
        self.fail_if: Callable[[list[str]], bool] | None = None
        self.fail_deploy_after_tagging: set[str] = set()

    def __call__(self, args: Sequence[str]) -> str:
        argv = list(args)
        self.calls.append(argv)
        if self.fail_if is not None and self.fail_if(argv):
            raise ReleaseError("gcloud run failed: injected failure")
        if argv[:3] == ["run", "services", "describe"]:
            return json.dumps(self._describe(argv[3]))
        if argv[:2] == ["run", "deploy"]:
            self._deploy(argv)
            return ""
        if argv[:3] == ["run", "revisions", "describe"]:
            return json.dumps(self._revision(argv[3]))
        if argv[:3] == ["run", "services", "update-traffic"]:
            self._update_traffic(argv)
            return ""
        raise AssertionError(f"unexpected gcloud call {argv}")

    def _describe(self, name: str) -> dict[str, object]:
        state = self.states[name]
        traffic: list[dict[str, object]] = [
            {"revisionName": rev, "percent": pct} for rev, pct in state.split.items()
        ]
        for tag, rev in state.tags.items():
            traffic.append(
                {
                    "revisionName": rev,
                    "tag": tag,
                    "url": f"https://{tag}---{name}-pub.a.run.app",
                    "percent": 0,
                }
            )
        return {
            "spec": {
                "template": {
                    "spec": {"containers": [{"env": [{"name": n} for n in state.live_env]}]}
                }
            },
            "status": {
                "url": _public(name),
                "latestCreatedRevisionName": state.latest,
                "traffic": traffic,
            },
        }

    def _deploy(self, argv: list[str]) -> None:
        name = argv[2]
        state = self.states[name]
        env_path = _flag(argv, "--env-vars-file=")
        assert env_path is not None
        # The env file is a temp file deleted after the call; read it now.
        self.env_files[name] = json.loads(Path(env_path).read_text(encoding="utf-8"))
        self.deploy_args[name] = argv
        image = _flag(argv, "--image=")
        tag = _flag(argv, "--tag=")
        assert image is not None and tag is not None
        state.image = image
        if not state.noop_deploy:
            state.latest = _cand(name)
        state.tags[tag] = state.latest
        if name in self.fail_deploy_after_tagging:
            # Cloud Run applied the tag, then the revision failed to become ready.
            raise ReleaseError("gcloud run deploy failed: revision not ready")

    def _revision(self, revision: str) -> dict[str, object]:
        name = next(n for n in self.states if revision.startswith(n))
        repository, digest = self.states[name].image.split("@", 1)
        digest = self.indexes.get(digest, digest)  # index -> its linux/amd64 image
        if name in self.digest_mismatch:
            digest = "sha256:" + "b" * 64
        recorded = f"{repository}@{digest}"
        return {
            "spec": {"containers": [{"image": recorded}]},
            "status": {
                "imageDigest": recorded,
                "conditions": [
                    {"type": "Ready", "status": "True", "reason": "ok", "message": "m", "x": 1}
                ],
            },
        }

    def _update_traffic(self, argv: list[str]) -> None:
        name = argv[3]
        state = self.states[name]
        to_revisions = _flag(argv, "--to-revisions=")
        remove_tag = _flag(argv, "--remove-tags=")
        if to_revisions is not None:
            split = {k: int(v) for k, v in (p.split("=") for p in to_revisions.split(","))}
            self.traffic_calls.append((name, split))
            state.split = split
        if remove_tag is not None:
            self.remove_tag_calls.append((name, remove_tag))
            state.tags.pop(remove_tag, None)


class FakeHttp:
    """Healthy responses by default; `override` can answer a (method, url) first."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, bytes | None]] = []
        self.override: Override | None = None

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> Response:
        self.requests.append((method, url, body))
        if self.override is not None:
            answer = self.override(method, url)
            if answer is not None:
                return answer
        path = url.split(".run.app", 1)[1]
        if "composer-backend" in url:
            if (method, path) in {("GET", "/ready"), ("GET", "/health")}:
                return 200, {}, b"{}"
            if (method, path) == ("POST", "/auth/login"):
                return 200, {}, json.dumps({"accessToken": "tok"}).encode()
            if (method, path) == ("GET", "/auth/me"):
                return 200, {}, json.dumps({"email": EMAIL}).encode()
            if (method, path) == ("GET", "/workflows"):
                return 200, {}, b"[]"
        elif (method, path) == ("GET", "/login"):
            return 200, {"content-security-policy": "default-src 'self'"}, b"<html>"
        return 404, {}, b""


def _no_sleep(_: float) -> None:
    return None


@dataclass
class Rig:
    backend: ServiceConfig
    frontend: ServiceConfig
    gcloud: FakeGcloud
    http: FakeHttp
    releaser: Releaser

    @property
    def targets(self) -> list[tuple[ServiceConfig, str]]:
        return [(self.backend, BACKEND_IMAGE), (self.frontend, FRONTEND_IMAGE)]

    def release(
        self,
        *,
        steps: Sequence[int] = (5, 25, 100),
        targets: list[tuple[ServiceConfig, str]] | None = None,
    ) -> Evidence:
        return self.releaser.release(
            targets if targets is not None else self.targets,
            commit_sha=COMMIT,
            creds=CREDS,
            steps=steps,
        )

    def evidence(self) -> Evidence:
        assert self.releaser.last_evidence is not None
        return self.releaser.last_evidence

    def candidate_traffic(self) -> list[tuple[str, dict[str, int]]]:
        """Every traffic call that gave a candidate revision a percentage."""
        return [(n, s) for n, s in self.gcloud.traffic_calls if _cand(n) in s]

    def assert_failed_candidates_untagged(self) -> None:
        """After a rollback, no failed candidate stays reachable through its tag URL."""
        evidence = self.evidence()
        expected = [(s.service, TAG) for s in evidence.services if s.candidate_tag]
        assert self.gcloud.remove_tag_calls == expected
        for name, _ in expected:
            assert self.gcloud.states[name].tags == {}
        assert all(s.tag_removed is True for s in evidence.services if s.candidate_tag)
        assert evidence.cleanup_complete is True

    def assert_restored(self) -> None:
        for cfg in (self.backend, self.frontend):
            assert self.gcloud.states[cfg.name].split == {_prev(cfg.name): 100}


def _make_rig(initial: dict[str, dict[str, int]] | None = None) -> Rig:
    backend = load(BACKEND_TOML)
    frontend = load(FRONTEND_TOML)
    gcloud = FakeGcloud([backend, frontend], initial)
    http = FakeHttp()
    releaser = Releaser(
        gcloud,
        http,
        sleep=_no_sleep,
        observe_seconds=30,
        probe_interval=10,
        ready_attempts=2,
    )
    return Rig(backend, frontend, gcloud, http, releaser)


@pytest.fixture
def rig() -> Rig:
    return _make_rig()


def _candidate_failure(method: str, url: str, status: int, path: str) -> Response | None:
    if method in {"GET", "POST"} and "---" in url and url.endswith(path):
        return status, {}, b""
    return None


# ── 1. happy path ──────────────────────────────────────────────────────


def test_happy_path_shifts_5_25_100_per_service_in_order(rig: Rig) -> None:
    evidence = rig.release()

    assert evidence.outcome == "promoted"
    assert evidence.failure is None
    for cfg in (rig.backend, rig.frontend):
        cand, prev = _cand(cfg.name), _prev(cfg.name)
        calls = [s for n, s in rig.gcloud.traffic_calls if n == cfg.name]
        assert calls == [
            {cand: 5, prev: 95},
            {cand: 25, prev: 75},
            {cand: 100},
        ]
        assert rig.gcloud.states[cfg.name].split == {cand: 100}
    services = [n for n, _ in rig.gcloud.traffic_calls]
    assert services == [rig.backend.name] * 3 + [rig.frontend.name] * 3


def test_happy_path_deploys_a_pinned_no_traffic_tagged_revision(rig: Rig) -> None:
    rig.release()

    for cfg, image in rig.targets:
        argv = rig.gcloud.deploy_args[cfg.name]
        assert f"--image={image}" in argv
        assert "--no-traffic" in argv
        assert f"--tag={TAG}" in argv
        assert f"--service-account={cfg.service_account}" in argv
        assert any(a.startswith("--env-vars-file=") for a in argv)
        expected = ",".join(f"{k}={v}" for k, v in sorted(cfg.secrets.items()))
        assert f"--set-secrets={expected}" in argv
        assert all(v.rsplit(":", 1)[1].isdigit() for v in cfg.secrets.values())
        assert rig.gcloud.env_files[cfg.name] == cfg.env


def test_happy_path_removes_tags_after_the_last_traffic_shift(rig: Rig) -> None:
    rig.release()

    assert rig.gcloud.remove_tag_calls == [
        (rig.backend.name, TAG),
        (rig.frontend.name, TAG),
    ]
    last_shift = max(
        i for i, a in enumerate(rig.gcloud.calls) if _flag(a, "--to-revisions=") is not None
    )
    first_untag = min(
        i for i, a in enumerate(rig.gcloud.calls) if _flag(a, "--remove-tags=") is not None
    )
    assert first_untag > last_shift
    assert all(rig.gcloud.states[n].tags == {} for n in rig.gcloud.states)


def test_happy_path_records_evidence_and_observes_the_public_url(rig: Rig) -> None:
    evidence = rig.release()

    assert [s.service for s in evidence.services] == [rig.backend.name, rig.frontend.name]
    for svc in evidence.services:
        assert svc.previous_revision == _prev(svc.service)
        assert svc.candidate_revision == _cand(svc.service)
        assert svc.candidate_url == f"https://{TAG}---{svc.service}-pub.a.run.app"
        assert svc.traffic_steps_completed == [5, 25, 100]
        assert svc.restored is False
        assert svc.restore_error is None
    # observe_seconds / probe_interval = 3 liveness probes at each of 3 steps. The
    # public URL is never asked for /ready: the previous revision shares it and
    # its /ready is 503 once the schema has moved past it.
    public = _public(rig.backend.name)
    live = [r for r in rig.http.requests if r[:2] == ("GET", public + "/health")]
    assert len(live) == 9
    assert not [r for r in rig.http.requests if r[:2] == ("GET", public + "/ready")]


# ── 2 / 11 / 12. smoke failures give the candidate no traffic ──────────


def _ready_503(method: str, url: str) -> Response | None:
    return _candidate_failure(method, url, 503, "/ready")


def _login_401(method: str, url: str) -> Response | None:
    return _candidate_failure(method, url, 401, "/auth/login")


def _login_without_token(method: str, url: str) -> Response | None:
    if method == "POST" and "---" in url and url.endswith("/auth/login"):
        return 200, {}, json.dumps({"mustChangePassword": True}).encode()
    return None


def _me_other_user(method: str, url: str) -> Response | None:
    if method == "GET" and "---" in url and url.endswith("/auth/me"):
        return 200, {}, json.dumps({"email": "someone-else@example.com"}).encode()
    return None


def _workflows_500(method: str, url: str) -> Response | None:
    return _candidate_failure(method, url, 500, "/workflows")


def _frontend_without_csp(method: str, url: str) -> Response | None:
    if method == "GET" and "---composer-frontend" in url and url.endswith("/login"):
        return 200, {}, b"<html>"
    return None


@pytest.mark.parametrize(
    ("override", "message"),
    [
        pytest.param(_ready_503, "returned 503", id="backend-ready-503"),
        pytest.param(_login_401, "smoke login returned 401", id="login-401"),
        pytest.param(_login_without_token, "no access token", id="login-without-token"),
        pytest.param(_me_other_user, "different or missing user", id="me-other-user"),
        pytest.param(_workflows_500, "/workflows returned 500", id="workflows-500"),
        pytest.param(_frontend_without_csp, "Content-Security-Policy", id="frontend-no-csp"),
    ],
)
def test_a_candidate_failing_its_smoke_test_never_receives_traffic(
    rig: Rig, override: Override, message: str
) -> None:
    rig.http.override = override

    with pytest.raises(ReleaseError, match=message):
        rig.release()

    assert rig.candidate_traffic() == []
    # Traffic never moved, so restoring needs no traffic call at all.
    assert rig.gcloud.traffic_calls == []
    rig.assert_failed_candidates_untagged()
    rig.assert_restored()
    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back"
    assert message in (evidence.failure or "")
    assert all(s.restored for s in evidence.services)
    assert all(s.traffic_steps_completed == [] for s in evidence.services)


def test_failed_candidate_conditions_are_captured_in_the_evidence(rig: Rig) -> None:
    rig.http.override = _ready_503

    with pytest.raises(ReleaseError):
        rig.release()

    backend = rig.evidence().services[0]
    assert backend.candidate_conditions == [
        {"type": "Ready", "status": "True", "reason": "ok", "message": "m"}
    ]


# ── 3 / 4. failure while shifting traffic ──────────────────────────────


def test_failure_during_observation_after_a_partial_shift_restores_both_services(
    rig: Rig,
) -> None:
    backend = rig.backend.name

    def override(method: str, url: str) -> Response | None:
        public_workflows = ("GET", _public(backend) + "/workflows")
        if (method, url) == public_workflows and rig.gcloud.states[backend].split.get(
            _cand(backend), 0
        ) >= 25:
            return 500, {}, b""
        return None

    rig.http.override = override

    with pytest.raises(ReleaseError, match="/workflows returned 500"):
        rig.release()

    rig.assert_restored()
    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back"
    by_name = {s.service: s for s in evidence.services}
    assert by_name[backend].traffic_steps_completed == [5]
    assert by_name[rig.frontend.name].traffic_steps_completed == []
    assert all(s.restored for s in evidence.services)
    # The frontend never got traffic.
    assert not [n for n, _ in rig.candidate_traffic() if n == rig.frontend.name]
    # Only the backend's traffic had moved, so only it is restored.
    assert rig.gcloud.traffic_calls[-1] == (backend, {_prev(backend): 100})
    assert not [n for n, _ in rig.gcloud.traffic_calls if n == rig.frontend.name]


def test_frontend_failure_after_the_backend_was_promoted_restores_the_backend(
    rig: Rig,
) -> None:
    frontend = rig.frontend.name

    def override(method: str, url: str) -> Response | None:
        if (method, url) == ("GET", _public(frontend) + "/login") and rig.gcloud.states[
            frontend
        ].split.get(_cand(frontend), 0) >= 5:
            return 500, {}, b""
        return None

    rig.http.override = override

    with pytest.raises(ReleaseError, match="/login returned 500"):
        rig.release()

    backend = rig.backend.name
    # The backend really was fully promoted before the frontend failed.
    assert (backend, {_cand(backend): 100}) in rig.gcloud.traffic_calls
    rig.assert_restored()
    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back"
    by_name = {s.service: s for s in evidence.services}
    assert by_name[backend].traffic_steps_completed == [5, 25, 100]
    assert by_name[frontend].traffic_steps_completed == []
    assert by_name[backend].restored and by_name[frontend].restored
    rig.assert_failed_candidates_untagged()


# ── 5 / 6 / 7. gates before and after deploy ───────────────────────────


def test_split_traffic_at_start_refuses_to_release_without_deploying() -> None:
    backend = load(BACKEND_TOML).name
    rig = _make_rig({backend: {_prev(backend): 60, "composer-backend-00000-old": 40}})

    with pytest.raises(ReleaseError, match="traffic is split"):
        rig.release()

    assert not [a for a in rig.gcloud.calls if a[:2] == ["run", "deploy"]]
    assert rig.gcloud.traffic_calls == []
    assert rig.evidence().outcome == "not_started"
    assert rig.gcloud.states[backend].split == {
        _prev(backend): 60,
        "composer-backend-00000-old": 40,
    }


def test_image_without_a_digest_is_refused_before_any_deploy(rig: Rig) -> None:
    targets = [
        (rig.backend, "us-docker.pkg.dev/p/r/backend:latest"),
        (rig.frontend, FRONTEND_IMAGE),
    ]

    with pytest.raises(ReleaseError, match="deploy by digest only"):
        rig.release(targets=targets)

    assert not [a for a in rig.gcloud.calls if a[:2] == ["run", "deploy"]]
    assert rig.candidate_traffic() == []
    rig.assert_restored()
    # The tag was registered, so nothing deployed still counts as "attempted".
    assert rig.evidence().outcome == "rolled_back"


def test_a_revision_running_a_different_digest_is_rejected_and_rolled_back(rig: Rig) -> None:
    rig.gcloud.digest_mismatch.add(rig.backend.name)

    with pytest.raises(ReleaseError, match="not the scanned runtime image"):
        rig.release()

    assert rig.candidate_traffic() == []
    assert rig.gcloud.traffic_calls == []
    rig.assert_restored()
    rig.assert_failed_candidates_untagged()
    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back"
    # The frontend was never deployed, since the backend failed first.
    assert rig.frontend.name not in rig.gcloud.deploy_args


# ── 8. restore failure ─────────────────────────────────────────────────


def _fail_backend_observation_at_25(rig: Rig) -> None:
    backend = rig.backend.name

    def override(method: str, url: str) -> Response | None:
        public_workflows = ("GET", _public(backend) + "/workflows")
        if (method, url) == public_workflows and rig.gcloud.states[backend].split.get(
            _cand(backend), 0
        ) >= 25:
            return 500, {}, b""
        return None

    rig.http.override = override


def test_a_failing_restore_is_reported_as_rollback_failed(rig: Rig) -> None:
    backend = rig.backend.name
    _fail_backend_observation_at_25(rig)  # the backend's traffic really moved

    def fail_backend_restore(argv: list[str]) -> bool:
        return argv[:3] == ["run", "services", "update-traffic"] and (
            argv[3] == backend and _flag(argv, "--to-revisions=") == f"{_prev(backend)}=100"
        )

    rig.gcloud.fail_if = fail_backend_restore

    with pytest.raises(ReleaseError):
        rig.release()

    evidence = rig.evidence()
    assert evidence.outcome == "rollback_failed"
    by_name = {s.service: s for s in evidence.services}
    assert by_name[backend].restored is False
    assert "injected failure" in (by_name[backend].restore_error or "")
    # A failed restore of one service does not stop the other from being restored.
    assert by_name[rig.frontend.name].restored is True
    assert by_name[rig.frontend.name].restore_error is None


# ── 9. the smoke password never leaks ──────────────────────────────────


def test_smoke_credentials_repr_and_str_redact_the_password() -> None:
    assert PASSWORD not in repr(CREDS)
    assert PASSWORD not in str(CREDS)
    assert EMAIL in repr(CREDS)
    assert "<redacted>" in repr(CREDS)


def test_the_password_stays_out_of_gcloud_args_and_evidence_on_success(rig: Rig) -> None:
    evidence = rig.release()

    assert not [a for call in rig.gcloud.calls for a in call if PASSWORD in a]
    assert PASSWORD not in json.dumps(dataclasses.asdict(evidence))
    # Sanity: the login request itself did carry it, so the check above is meaningful.
    assert any(b is not None and PASSWORD.encode() in b for _, _, b in rig.http.requests)


def test_the_password_stays_out_of_the_error_message_and_evidence_on_failure(rig: Rig) -> None:
    rig.http.override = _login_401

    with pytest.raises(ReleaseError) as excinfo:
        rig.release()

    assert PASSWORD not in str(excinfo.value)
    assert PASSWORD not in repr(excinfo.value)
    assert PASSWORD not in json.dumps(dataclasses.asdict(rig.evidence()))
    assert not [a for call in rig.gcloud.calls for a in call if PASSWORD in a]


# ── 10. traffic step validation ────────────────────────────────────────


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param((5, 25), id="does-not-end-at-100"),
        pytest.param((25, 5, 100), id="not-increasing"),
        pytest.param((5, 5, 100), id="duplicate"),
        pytest.param((100, 5, 100), id="100-first"),
        pytest.param((), id="empty"),
    ],
)
def test_invalid_traffic_steps_are_refused_before_any_gcloud_call(
    rig: Rig, steps: tuple[int, ...]
) -> None:
    with pytest.raises(ReleaseError, match="must increase and end at 100"):
        rig.release(steps=steps)

    assert rig.gcloud.calls == []
    assert rig.http.requests == []


# ── 13. CLI ────────────────────────────────────────────────────────────


def test_cli_check_validates_the_real_configs(capsys: pytest.CaptureFixture[str]) -> None:
    code = cloudrun.main(["check", str(BACKEND_TOML), str(FRONTEND_TOML)])

    out = capsys.readouterr().out
    assert code == 0
    assert f"{BACKEND_TOML}: ok" in out
    assert f"{FRONTEND_TOML}: ok" in out


def test_cli_check_fails_on_an_unsafe_config(tmp_path: Path) -> None:
    from src.release.config import ConfigError

    bad = tmp_path / "bad.toml"
    bad.write_text(
        BACKEND_TOML.read_text(encoding="utf-8").replace(
            "composer-jwt-secret:1", "composer-jwt-secret:latest"
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        cloudrun.main(["check", str(bad)])


def test_cli_migrator_secret_prints_name_and_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cloudrun.main(["migrator-secret", str(BACKEND_TOML)]) == 0

    assert capsys.readouterr().out == "composer-database-migrator-url 2\n"


def test_cli_migrator_secret_fails_when_the_config_has_none(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cloudrun.main(["migrator-secret", str(FRONTEND_TOML)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "no [migrator] secret" in captured.err


def test_cli_release_without_smoke_credentials_fails_before_touching_gcloud(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SMOKE_EMAIL", raising=False)
    monkeypatch.delenv("SMOKE_PASSWORD", raising=False)

    def forbidden(args: Sequence[str]) -> str:
        raise AssertionError(f"gcloud must not run: {list(args)}")

    monkeypatch.setattr(cloudrun, "real_gcloud", forbidden)

    code = cloudrun.main(
        [
            "release",
            "--commit",
            COMMIT,
            "--backend-config",
            str(BACKEND_TOML),
            "--backend-image",
            BACKEND_IMAGE,
            "--frontend-config",
            str(FRONTEND_TOML),
            "--frontend-image",
            FRONTEND_IMAGE,
            "--backend-index-digest",
            "sha256:" + "d" * 64,
            "--frontend-index-digest",
            "sha256:" + "e" * 64,
        ]
    )

    assert code == 1
    assert "SMOKE_EMAIL and SMOKE_PASSWORD are required" in capsys.readouterr().err


# ── public /ready vs candidate /ready (expand-only schema) ─────────────

_MISMATCH = json.dumps(
    {
        "status": "not_ready",
        "components": {"database": "ready", "schema": "mismatch", "runtime": "ready"},
    }
).encode()


def _public_ready_is_503(method: str, url: str) -> Response | None:
    # The previous revision behind the public URL after a migration.
    if method == "GET" and "---" not in url and url.endswith("/ready"):
        return 503, {}, _MISMATCH
    return None


def test_old_revision_ready_503_on_the_public_url_does_not_fail_a_release(rig: Rig) -> None:
    rig.http.override = _public_ready_is_503

    assert rig.release().outcome == "promoted"


def _candidate_schema_mismatch(method: str, url: str) -> Response | None:
    if method == "GET" and "---" in url and url.endswith("/ready"):
        return 503, {}, _MISMATCH
    return None


def test_candidate_schema_mismatch_fails_a_normal_release(rig: Rig) -> None:
    rig.http.override = _candidate_schema_mismatch

    with pytest.raises(ReleaseError, match="/ready returned 503"):
        rig.release()
    assert rig.candidate_traffic() == []
    rig.assert_restored()


def test_candidate_schema_mismatch_is_accepted_only_for_a_proven_newer_schema(rig: Rig) -> None:
    rig.http.override = _candidate_schema_mismatch

    evidence = rig.releaser.release(rig.targets, commit_sha=COMMIT, creds=CREDS, schema_ahead=True)

    assert evidence.outcome == "promoted"


@pytest.mark.parametrize(
    "components",
    [
        {"database": "unavailable", "schema": "unknown", "runtime": "ready"},
        {"database": "ready", "schema": "mismatch", "runtime": "initializing"},
        {"database": "ready", "schema": "mismatch", "runtime": "draining"},
    ],
)
def test_schema_ahead_never_excuses_an_unhealthy_candidate(
    rig: Rig, components: dict[str, str]
) -> None:
    body = json.dumps({"status": "not_ready", "components": components}).encode()

    def unhealthy(method: str, url: str) -> Response | None:
        if method == "GET" and "---" in url and url.endswith("/ready"):
            return 503, {}, body
        return None

    rig.http.override = unhealthy
    with pytest.raises(ReleaseError, match="/ready returned 503"):
        rig.releaser.release(rig.targets, commit_sha=COMMIT, creds=CREDS, schema_ahead=True)
    assert rig.candidate_traffic() == []


# ── review follow-ups: drift, interruption, no new revision ───────────


def test_live_settings_missing_from_the_config_stop_the_release(rig: Rig) -> None:
    backend = rig.gcloud.states[rig.backend.name]
    backend.live_env = [*rig.backend.env, *rig.backend.secrets, "RESEND_API_KEY"]

    with pytest.raises(ReleaseError, match=r"RESEND_API_KEY"):
        rig.release()
    assert rig.gcloud.deploy_args == {}
    assert rig.candidate_traffic() == []


def test_retired_live_settings_may_be_dropped(rig: Rig) -> None:
    backend = rig.gcloud.states[rig.backend.name]
    backend.live_env = [*rig.backend.env, *rig.backend.secrets, *rig.backend.retire_env]
    assert rig.backend.retire_env  # backend.toml retires the hand-set markers

    assert rig.release().outcome == "promoted"


def test_an_interrupted_release_restores_traffic(rig: Rig) -> None:
    calls = 0

    def interrupt_mid_canary(method: str, url: str) -> Response | None:
        nonlocal calls
        if url == _public(rig.backend.name) + "/health":
            calls += 1
            if calls == 2:  # during the 5% step
                raise KeyboardInterrupt
        return None

    rig.http.override = interrupt_mid_canary
    with pytest.raises(ReleaseError, match="KeyboardInterrupt"):
        rig.release()
    rig.assert_restored()
    assert rig.evidence().outcome == "rolled_back"


def test_a_deploy_that_made_no_new_revision_is_refused(rig: Rig) -> None:
    rig.gcloud.states[rig.backend.name].noop_deploy = True

    with pytest.raises(ReleaseError, match="no new revision"):
        rig.release()
    assert rig.candidate_traffic() == []


# ── runtime digest from an OCI index, and candidate cleanup (2026-12-18) ──
#
# The first keyless canary deployed an index digest; Cloud Run ran (and
# recorded) the index's linux/amd64 image, the strict check refused it, and
# the rollback left the candidate's tag behind because the candidate was not
# registered for cleanup until after that check. The fake above resolves an
# index the way Cloud Run does, instead of echoing the input digest.

BACKEND_INDEX = "sha256:" + "d" * 64
FRONTEND_INDEX = "sha256:" + "e" * 64
REPO = "us-docker.pkg.dev/p/r/"


def _with_indexes(rig: Rig) -> dict[str, str]:
    """Register both images as children of built indexes; return name -> index."""
    rig.gcloud.indexes = {
        BACKEND_INDEX: BACKEND_DIGEST,
        FRONTEND_INDEX: FRONTEND_DIGEST,
    }
    return {rig.backend.name: BACKEND_INDEX, rig.frontend.name: FRONTEND_INDEX}


def test_deploying_the_index_digest_is_refused_because_cloud_run_runs_its_child(
    rig: Rig,
) -> None:
    """The exact 2026-12-18 failure, reproduced: Cloud Run records the child digest."""
    _with_indexes(rig)
    targets = [(rig.backend, REPO + "backend@" + BACKEND_INDEX), (rig.frontend, FRONTEND_IMAGE)]

    with pytest.raises(ReleaseError, match="not the scanned runtime image"):
        rig.release(targets=targets)

    recorded = rig.gcloud._revision(_cand(rig.backend.name))  # pyright: ignore[reportPrivateUsage]
    assert recorded["spec"] == {"containers": [{"image": BACKEND_IMAGE}]}
    assert rig.gcloud.traffic_calls == []
    rig.assert_restored()
    rig.assert_failed_candidates_untagged()  # the 2026-12-18 leftover tag cannot recur
    assert rig.frontend.name not in rig.gcloud.deploy_args


def test_the_runtime_digest_is_deployed_verified_and_recorded_with_its_index(rig: Rig) -> None:
    indexes = _with_indexes(rig)

    evidence = rig.releaser.release(
        rig.targets, commit_sha=COMMIT, creds=CREDS, index_digests=indexes
    )

    assert evidence.outcome == "promoted"
    assert evidence.cleanup_complete is True
    for cfg, runtime, index_digest in (
        (rig.backend, BACKEND_IMAGE, BACKEND_INDEX),
        (rig.frontend, FRONTEND_IMAGE, FRONTEND_INDEX),
    ):
        # Deploy input == the scanned runtime image == what Cloud Run records.
        assert _flag(rig.gcloud.deploy_args[cfg.name], "--image=") == runtime
        recorded = rig.gcloud._revision(_cand(cfg.name))  # pyright: ignore[reportPrivateUsage]
        assert recorded["status"]["imageDigest"] == runtime  # type: ignore[index]
        rec = next(s for s in evidence.services if s.service == cfg.name)
        assert rec.image == runtime
        assert rec.index_digest == index_digest
        assert rec.tag_removed is True
    dumped = json.dumps(dataclasses.asdict(evidence))
    assert BACKEND_INDEX in dumped and FRONTEND_INDEX in dumped


def test_passing_the_index_itself_as_the_image_is_refused_before_any_change(rig: Rig) -> None:
    indexes = _with_indexes(rig)
    targets = [(rig.backend, REPO + "backend@" + BACKEND_INDEX), (rig.frontend, FRONTEND_IMAGE)]

    with pytest.raises(ReleaseError, match="is the image index, not its runtime image"):
        rig.releaser.release(targets, commit_sha=COMMIT, creds=CREDS, index_digests=indexes)

    assert rig.gcloud.calls == []


def test_a_revision_recording_an_unrelated_digest_is_refused(rig: Rig) -> None:
    # Same repository, different digest: never accepted by repository or tag.
    rig.gcloud.digest_mismatch.add(rig.backend.name)

    with pytest.raises(ReleaseError, match="not the scanned runtime image"):
        rig.release()
    assert rig.candidate_traffic() == []


def test_a_mismatched_recorded_image_digest_is_refused_even_if_spec_matches(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = rig.gcloud._revision  # pyright: ignore[reportPrivateUsage]

    def status_disagrees(revision: str) -> dict[str, object]:
        rev = real(revision)
        rev["status"] = {"imageDigest": REPO + "backend@sha256:" + "f" * 64}
        return rev

    monkeypatch.setattr(rig.gcloud, "_revision", status_disagrees)

    with pytest.raises(ReleaseError, match="not the scanned runtime image"):
        rig.release()
    assert rig.candidate_traffic() == []


def test_a_digest_mismatch_before_smoke_leaves_every_production_split_untouched(
    rig: Rig,
) -> None:
    before = {n: dict(s.split) for n, s in rig.gcloud.states.items()}
    rig.gcloud.digest_mismatch.add(rig.backend.name)

    with pytest.raises(ReleaseError):
        rig.release()

    evidence = rig.evidence()
    assert rig.gcloud.traffic_calls == []  # no update-traffic --to-revisions at all
    assert {n: s.split for n, s in rig.gcloud.states.items()} == before
    assert not [r for r in rig.http.requests if "---" in r[1]]  # never smoke-tested
    assert evidence.traffic_restored is True
    backend = next(s for s in evidence.services if s.service == rig.backend.name)
    frontend = next(s for s in evidence.services if s.service == rig.frontend.name)
    assert backend.candidate_revision == _cand(rig.backend.name)
    assert backend.candidate_conditions  # diagnostics preserved for the failed candidate
    assert frontend.candidate_tag is None and frontend.tag_removed is None
    assert rig.frontend.name not in rig.gcloud.deploy_args


def test_a_digest_mismatch_removes_the_candidate_tag(rig: Rig) -> None:
    rig.gcloud.digest_mismatch.add(rig.backend.name)

    with pytest.raises(ReleaseError):
        rig.release()

    assert rig.gcloud.remove_tag_calls == [(rig.backend.name, TAG)]
    assert rig.gcloud.states[rig.backend.name].tags == {}
    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back"
    assert evidence.cleanup_complete is True


def test_a_failed_tag_removal_is_reported_and_not_called_a_complete_rollback(rig: Rig) -> None:
    backend = rig.backend.name
    rig.gcloud.digest_mismatch.add(backend)
    rig.gcloud.fail_if = lambda argv: (
        argv[:3] == ["run", "services", "update-traffic"]
        and _flag(argv, "--remove-tags=") is not None
    )

    with pytest.raises(ReleaseError):
        rig.release()

    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back_cleanup_incomplete"
    # Production traffic and cleanup are reported separately.
    assert evidence.traffic_restored is True
    assert evidence.cleanup_complete is False
    rec = next(s for s in evidence.services if s.service == backend)
    assert rec.restored is True
    assert rec.tag_removed is False
    assert f"could not remove tag {TAG}" in (rec.cleanup_error or "")
    rig.assert_restored()
    assert rig.gcloud.states[backend].tags == {TAG: _cand(backend)}  # honestly still there


def test_a_tag_that_survives_removal_is_reported(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.gcloud.digest_mismatch.add(rig.backend.name)

    def remove_nothing(cfg: ServiceConfig, tag: str) -> None:
        return None  # gcloud "succeeds" but the tag stays

    monkeypatch.setattr(rig.releaser, "remove_tag", remove_nothing)

    with pytest.raises(ReleaseError):
        rig.release()

    rec = next(s for s in rig.evidence().services if s.service == rig.backend.name)
    assert rec.tag_removed is False
    assert "still present after removal" in (rec.cleanup_error or "")
    assert rig.evidence().outcome == "rolled_back_cleanup_incomplete"


def test_a_deploy_that_fails_after_tagging_still_has_its_tag_removed(rig: Rig) -> None:
    backend = rig.backend.name
    rig.gcloud.fail_deploy_after_tagging.add(backend)

    with pytest.raises(ReleaseError, match="revision not ready"):
        rig.release()

    assert rig.gcloud.states[backend].tags == {}
    assert rig.gcloud.remove_tag_calls == [(backend, TAG)]
    assert rig.gcloud.traffic_calls == []
    assert rig.evidence().outcome == "rolled_back"
    assert rig.frontend.name not in rig.gcloud.deploy_args


def test_a_failed_tag_removal_after_promotion_is_reported_but_stays_promoted(rig: Rig) -> None:
    rig.gcloud.fail_if = lambda argv: _flag(argv, "--remove-tags=") is not None

    evidence = rig.release()

    assert evidence.outcome == "promoted"
    assert evidence.cleanup_complete is False
    assert all(s.tag_removed is False and s.cleanup_error for s in evidence.services)


def test_a_restore_is_verified_by_re_reading_traffic(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_backend_observation_at_25(rig)
    backend = rig.backend.name
    real_set = rig.releaser.set_traffic

    def restore_silently_ignored(cfg: ServiceConfig, split: dict[str, int]) -> None:
        if split == {_prev(cfg.name): 100}:
            return  # Cloud Run "accepted" it but nothing changed
        real_set(cfg, split)

    monkeypatch.setattr(rig.releaser, "set_traffic", restore_silently_ignored)

    with pytest.raises(ReleaseError):
        rig.release()

    evidence = rig.evidence()
    assert evidence.outcome == "rollback_failed"
    assert evidence.traffic_restored is False
    rec = next(s for s in evidence.services if s.service == backend)
    assert rec.restored is False
    assert "after restoring" in (rec.restore_error or "")


def test_cli_release_records_both_digests_in_the_evidence_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backend, frontend = load(BACKEND_TOML), load(FRONTEND_TOML)
    gcloud = FakeGcloud([backend, frontend])
    gcloud.indexes = {BACKEND_INDEX: BACKEND_DIGEST, FRONTEND_INDEX: FRONTEND_DIGEST}
    monkeypatch.setattr(cloudrun, "real_gcloud", gcloud)
    monkeypatch.setattr(cloudrun, "real_http", FakeHttp())
    monkeypatch.setenv("SMOKE_EMAIL", EMAIL)
    monkeypatch.setenv("SMOKE_PASSWORD", PASSWORD)

    def no_signal_handler(*_: object) -> None:
        return None

    monkeypatch.setattr(cloudrun.signal, "signal", no_signal_handler)
    out = tmp_path / "release-evidence.json"

    code = cloudrun.main(
        [
            "release",
            "--commit",
            COMMIT,
            "--backend-config",
            str(BACKEND_TOML),
            "--backend-image",
            BACKEND_IMAGE,
            "--backend-index-digest",
            BACKEND_INDEX,
            "--frontend-config",
            str(FRONTEND_TOML),
            "--frontend-image",
            FRONTEND_IMAGE,
            "--frontend-index-digest",
            FRONTEND_INDEX,
            "--evidence",
            str(out),
            "--observe-seconds",
            "0",
        ]
    )

    assert code == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["outcome"] == "promoted"
    by_name = {s["service"]: s for s in written["services"]}
    assert by_name[backend.name]["image"] == BACKEND_IMAGE
    assert by_name[backend.name]["index_digest"] == BACKEND_INDEX
    assert by_name[frontend.name]["image"] == FRONTEND_IMAGE
    assert by_name[frontend.name]["index_digest"] == FRONTEND_INDEX
    assert PASSWORD not in out.read_text(encoding="utf-8")


# ── independent review follow-ups (2026-12-18) ─────────────────────────


def test_a_revision_without_a_recorded_image_digest_fails_closed(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    # spec only echoes --image; status.imageDigest is what Cloud Run resolved.
    real = rig.gcloud._revision  # pyright: ignore[reportPrivateUsage]

    def no_status_digest(revision: str) -> dict[str, object]:
        rev = real(revision)
        rev["status"] = {"conditions": []}
        return rev

    monkeypatch.setattr(rig.gcloud, "_revision", no_status_digest)

    with pytest.raises(ReleaseError, match="not the scanned runtime image"):
        rig.release()
    assert rig.candidate_traffic() == []
    rig.assert_failed_candidates_untagged()


def test_the_same_digest_under_another_repository_is_refused(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Strict full-reference equality, not an "ends with @digest" match.
    real = rig.gcloud._revision  # pyright: ignore[reportPrivateUsage]

    def other_repository(revision: str) -> dict[str, object]:
        rev = real(revision)
        moved = "us-docker.pkg.dev/other/r/backend@" + BACKEND_DIGEST
        rev["spec"] = {"containers": [{"image": moved}]}
        rev["status"] = {"imageDigest": moved}
        return rev

    monkeypatch.setattr(rig.gcloud, "_revision", other_repository)

    with pytest.raises(ReleaseError, match="not the scanned runtime image"):
        rig.release()


def test_unreadable_diagnostics_never_stop_the_restore_or_tag_cleanup(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_backend_observation_at_25(rig)
    real = rig.gcloud._revision  # pyright: ignore[reportPrivateUsage]
    calls = 0

    def garbled_after_verification(revision: str) -> dict[str, object]:
        nonlocal calls
        calls += 1
        if calls > 1:  # the first read is the image check; later ones are diagnostics
            raise json.JSONDecodeError("garbled gcloud output", "", 0)
        return real(revision)

    monkeypatch.setattr(rig.gcloud, "_revision", garbled_after_verification)

    with pytest.raises(ReleaseError):
        rig.release()

    evidence = rig.evidence()
    assert evidence.outcome == "rolled_back"
    rig.assert_restored()
    assert rig.gcloud.states[rig.backend.name].tags == {}


def test_the_rollback_hook_runs_before_any_restore(rig: Rig) -> None:
    order: list[str] = []
    rig.http.override = _ready_503
    real_set = rig.gcloud.__call__

    def hook() -> None:
        order.append("hook")

    def recording(args: Sequence[str]) -> str:
        if list(args[:3]) == ["run", "services", "update-traffic"]:
            order.append("update-traffic")
        return real_set(args)

    releaser = Releaser(
        recording,
        rig.http,
        sleep=_no_sleep,
        observe_seconds=30,
        probe_interval=10,
        ready_attempts=2,
        on_rollback=hook,
    )
    with pytest.raises(ReleaseError):
        releaser.release(rig.targets, commit_sha=COMMIT, creds=CREDS)

    assert order[0] == "hook"
    assert order.count("hook") == 1
    assert "update-traffic" in order  # the tag removal ran after the hook


def test_a_second_interruption_during_rollback_is_reported_not_left_pending(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.gcloud.digest_mismatch.add(rig.backend.name)

    def interrupted(records: object) -> None:
        raise cloudrun.ReleaseInterrupted("signal 15")

    monkeypatch.setattr(rig.releaser, "_cleanup_tags", interrupted)

    with pytest.raises(ReleaseError, match="rollback interrupted"):
        rig.release()

    evidence = rig.evidence()
    assert evidence.outcome == "rollback_interrupted"
    assert evidence.traffic_restored is False
    assert evidence.cleanup_complete is False


def test_cli_ignores_cancel_signals_once_a_rollback_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[int, object] = {}

    def record(signum: int, handler: object) -> None:
        seen[signum] = handler

    monkeypatch.setattr(cloudrun.signal, "signal", record)
    cloudrun._ignore_cancel_signals()  # pyright: ignore[reportPrivateUsage]

    assert seen == {
        cloudrun.signal.SIGINT: cloudrun.signal.SIG_IGN,
        cloudrun.signal.SIGTERM: cloudrun.signal.SIG_IGN,
    }


@pytest.mark.parametrize(
    "bad",
    ["", "sha256:short", "sha256:" + "A" * 64, "latest"],
    ids=["empty", "short", "upper", "tag"],
)
def test_cli_release_refuses_a_missing_or_malformed_index_digest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], bad: str
) -> None:
    monkeypatch.setenv("SMOKE_EMAIL", EMAIL)
    monkeypatch.setenv("SMOKE_PASSWORD", PASSWORD)

    def forbidden(args: Sequence[str]) -> str:
        raise AssertionError(f"gcloud must not run: {list(args)}")

    monkeypatch.setattr(cloudrun, "real_gcloud", forbidden)

    code = cloudrun.main(
        [
            "release",
            "--commit",
            COMMIT,
            "--backend-config",
            str(BACKEND_TOML),
            "--backend-image",
            BACKEND_IMAGE,
            "--backend-index-digest",
            bad,
            "--frontend-config",
            str(FRONTEND_TOML),
            "--frontend-image",
            FRONTEND_IMAGE,
            "--frontend-index-digest",
            "sha256:" + "e" * 64,
        ]
    )

    assert code == 1
    assert "--backend-index-digest must be sha256" in capsys.readouterr().err
