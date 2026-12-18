"""Resolve a pushed image index to the one image Cloud Run runs (ADR-0045).

Buildx pushes an OCI image index whenever it attaches an SBOM or provenance:
the index lists the ``linux/amd64`` image plus attestation manifests. The
index digest anchors that supply-chain evidence, but Cloud Run resolves the
index and records the platform image's digest on the revision. So the release
scans, deploys and verifies the platform digest, and keeps the index digest
as evidence. The invariant is::

    scanned runtime digest == deployed runtime digest == Cloud Run's recorded digest

The index bytes come straight from the registry. Their sha256 must equal the
digest Buildx reported, which proves the selected manifest is a child of the
index that was built, not of some other image in the repository.

Standard library only: the workflow runs this with the runner's python3.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
INDEX_TYPES = frozenset(
    {
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
    }
)
IMAGE_TYPES = frozenset(
    {
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    }
)
_ATTESTATION = "attestation-manifest"
RUNTIME_OS = "linux"
RUNTIME_ARCH = "amd64"


class DigestError(ValueError):
    """The index cannot be trusted or does not name exactly one runtime image."""


def resolve_runtime_digest(raw: bytes, index_digest: str) -> str:
    """Return the digest of the single linux/amd64 image in the index ``raw``.

    Fails closed on anything unexpected: a malformed digest, bytes that are not
    the built index, a document that is not an index, no or several
    linux/amd64 images, or a malformed child digest. Attestation manifests
    (platform ``unknown/unknown``) are ignored.
    """
    if not DIGEST_RE.fullmatch(index_digest):
        raise DigestError(f"index digest {index_digest!r} is not sha256:<64 hex>")
    actual = "sha256:" + hashlib.sha256(raw).hexdigest()
    if actual != index_digest:
        raise DigestError(f"the manifest read has digest {actual}, not the built index")
    try:
        doc: object = json.loads(raw)
    except ValueError as exc:
        raise DigestError(f"the index is not JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise DigestError("the index is not a JSON object")
    index = cast("dict[str, Any]", doc)
    media_type = index.get("mediaType")
    if media_type not in INDEX_TYPES:
        raise DigestError(f"expected an image index, got media type {media_type!r}")
    manifests: object = index.get("manifests")
    if not isinstance(manifests, list) or not manifests:
        raise DigestError("the index lists no manifests")

    runtime: list[dict[str, Any]] = []
    for entry in cast("list[object]", manifests):
        if not isinstance(entry, dict):
            raise DigestError("the index has a malformed manifest entry")
        child = cast("dict[str, Any]", entry)
        annotations: object = child.get("annotations") or {}
        platform: object = child.get("platform") or {}
        if not isinstance(annotations, dict) or not isinstance(platform, dict):
            raise DigestError("the index has a malformed manifest entry")
        notes = cast("dict[str, Any]", annotations)
        where = cast("dict[str, Any]", platform)
        if notes.get("vnd.docker.reference.type") == _ATTESTATION:
            continue  # SBOM/provenance; never runs
        if where.get("os") == RUNTIME_OS and where.get("architecture") == RUNTIME_ARCH:
            runtime.append(child)

    if len(runtime) != 1:
        raise DigestError(
            f"expected exactly one {RUNTIME_OS}/{RUNTIME_ARCH} image in the index, "
            f"found {len(runtime)}"
        )
    chosen = runtime[0]
    digest: object = chosen.get("digest")
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise DigestError(f"the {RUNTIME_OS}/{RUNTIME_ARCH} entry has a malformed digest")
    if digest == index_digest:
        raise DigestError("the runtime image cannot be the index itself")
    if chosen.get("mediaType") not in IMAGE_TYPES:
        raise DigestError(
            f"the {RUNTIME_OS}/{RUNTIME_ARCH} entry is not an image manifest "
            f"({chosen.get('mediaType')!r})"
        )
    return digest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m src.release.digest")
    parser.add_argument("--index-digest", required=True, help="digest Buildx reported")
    parser.add_argument(
        "--manifest", type=Path, required=True, help="raw index bytes read from the registry"
    )
    args = parser.parse_args(argv)
    try:
        print(resolve_runtime_digest(args.manifest.read_bytes(), args.index_digest))
    except (DigestError, OSError) as exc:
        print(f"::error::cannot resolve the runtime image: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
