"""Resolving a Buildx image index to the one image Cloud Run runs (ADR-0045).

The 2026-12-18 first keyless canary deployed an OCI index digest. Cloud Run ran
the index's linux/amd64 image and recorded that image's digest, so the
release's scanned-digest check refused the candidate. These tests pin the
resolver that now picks that runtime image, and every way it must fail closed.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.release import digest as digest_mod
from src.release.digest import DigestError, resolve_runtime_digest

OCI_INDEX = "application/vnd.oci.image.index.v1+json"
OCI_IMAGE = "application/vnd.oci.image.manifest.v1+json"
AMD64 = "sha256:" + "1" * 64
ARM64 = "sha256:" + "2" * 64
ATTESTATION = "sha256:" + "3" * 64


def image(digest: str, os_: str = "linux", arch: str = "amd64") -> dict[str, Any]:
    return {
        "mediaType": OCI_IMAGE,
        "digest": digest,
        "size": 1234,
        "platform": {"architecture": arch, "os": os_},
    }


def attestation(subject: str, digest: str = ATTESTATION) -> dict[str, Any]:
    """What Buildx writes for SBOM + provenance: platform unknown/unknown."""
    return {
        "mediaType": OCI_IMAGE,
        "digest": digest,
        "size": 840,
        "annotations": {
            "vnd.docker.reference.digest": subject,
            "vnd.docker.reference.type": "attestation-manifest",
        },
        "platform": {"architecture": "unknown", "os": "unknown"},
    }


def index(*manifests: dict[str, Any], media_type: str | None = OCI_INDEX) -> bytes:
    doc: dict[str, Any] = {"schemaVersion": 2, "manifests": list(manifests)}
    if media_type is not None:
        doc["mediaType"] = media_type
    return json.dumps(doc, indent=2).encode()


def digest_of(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def buildx_index() -> bytes:
    """The shape Buildx pushed for the backend on 2026-12-18."""
    return index(image(AMD64), attestation(AMD64))


# ── resolves ───────────────────────────────────────────────────────────


def test_an_index_with_one_linux_amd64_image_resolves_to_that_image() -> None:
    raw = buildx_index()
    assert resolve_runtime_digest(raw, digest_of(raw)) == AMD64


def test_attestation_manifests_are_ignored_whatever_their_order() -> None:
    raw = index(attestation(AMD64), image(AMD64), attestation(AMD64, "sha256:" + "4" * 64))
    assert resolve_runtime_digest(raw, digest_of(raw)) == AMD64


def test_an_attestation_claiming_linux_amd64_is_still_ignored() -> None:
    fake = attestation(AMD64)
    fake["platform"] = {"architecture": "amd64", "os": "linux"}
    raw = index(image(AMD64), fake)
    assert resolve_runtime_digest(raw, digest_of(raw)) == AMD64


def test_other_platforms_are_not_runtime_images() -> None:
    raw = index(image(ARM64, arch="arm64"), image(AMD64), image(ARM64, os_="windows"))
    assert resolve_runtime_digest(raw, digest_of(raw)) == AMD64


def test_a_docker_manifest_list_is_accepted_too() -> None:
    child = image(AMD64)
    child["mediaType"] = "application/vnd.docker.distribution.manifest.v2+json"
    raw = index(child, media_type="application/vnd.docker.distribution.manifest.list.v2+json")
    assert resolve_runtime_digest(raw, digest_of(raw)) == AMD64


# ── fails closed ───────────────────────────────────────────────────────


def _refused(raw: bytes, index_digest: str | None = None, match: str = "") -> None:
    with pytest.raises(DigestError, match=match):
        resolve_runtime_digest(raw, index_digest if index_digest is not None else digest_of(raw))


def test_no_linux_amd64_image_fails() -> None:
    _refused(index(image(ARM64, arch="arm64"), attestation(ARM64)), match="found 0")


def test_only_attestations_fail() -> None:
    _refused(index(attestation(AMD64)), match="found 0")


def test_two_linux_amd64_images_fail() -> None:
    _refused(index(image(AMD64), image("sha256:" + "5" * 64)), match="found 2")


@pytest.mark.parametrize(
    "bad",
    [
        "sha256:" + "1" * 63,
        "sha256:" + "G" * 64,
        "sha512:" + "1" * 64,
        "1" * 64,
        "",
    ],
)
def test_a_malformed_runtime_digest_fails(bad: str) -> None:
    _refused(index(image(bad)), match="malformed digest")


def test_a_missing_runtime_digest_fails() -> None:
    child = image(AMD64)
    del child["digest"]
    _refused(index(child), match="malformed digest")


def test_bytes_that_are_not_the_built_index_fail() -> None:
    # A different index (another build, another image in the repository) must
    # not be accepted: the runtime image has to be a child of THIS index.
    built = buildx_index()
    other = index(image("sha256:" + "6" * 64), attestation("sha256:" + "6" * 64))
    _refused(other, digest_of(built), match="not the built index")


def test_a_single_byte_change_to_the_index_fails() -> None:
    raw = buildx_index()
    _refused(raw + b" ", digest_of(raw), match="not the built index")


@pytest.mark.parametrize("bad", ["sha256:short", "sha256:" + "A" * 64, "", "latest"])
def test_a_malformed_index_digest_fails(bad: str) -> None:
    _refused(buildx_index(), bad, match="not sha256")


def test_a_plain_image_manifest_is_not_an_index() -> None:
    raw = json.dumps({"schemaVersion": 2, "mediaType": OCI_IMAGE, "layers": []}).encode()
    _refused(raw, match="expected an image index")


def test_an_index_without_a_media_type_fails() -> None:
    _refused(index(image(AMD64), media_type=None), match="expected an image index")


def test_an_empty_index_fails() -> None:
    _refused(index(), match="lists no manifests")


@pytest.mark.parametrize(
    "raw",
    [b"not json", b"[]", b'"index"', json.dumps({"mediaType": OCI_INDEX}).encode()],
)
def test_unparseable_or_wrong_shaped_documents_fail(raw: bytes) -> None:
    _refused(raw)


def test_a_malformed_manifest_entry_fails() -> None:
    raw = json.dumps({"mediaType": OCI_INDEX, "manifests": ["sha256:" + "1" * 64]}).encode()
    _refused(raw, match="malformed manifest entry")


def test_a_nested_index_is_not_a_runtime_image() -> None:
    child = image(AMD64)
    child["mediaType"] = OCI_INDEX
    _refused(index(child), match="not an image manifest")


# ── CLI used by deploy-gcp.yml ─────────────────────────────────────────


def test_cli_prints_only_the_runtime_digest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = buildx_index()
    path = tmp_path / "index.json"
    path.write_bytes(raw)

    assert digest_mod.main(["--index-digest", digest_of(raw), "--manifest", str(path)]) == 0
    assert capsys.readouterr().out == AMD64 + "\n"


def test_cli_fails_closed_and_prints_no_digest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = index(image(AMD64), image(ARM64))  # two linux/amd64 images
    path = tmp_path / "index.json"
    path.write_bytes(raw)

    assert digest_mod.main(["--index-digest", digest_of(raw), "--manifest", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "::error::cannot resolve the runtime image" in captured.err


def test_cli_fails_closed_on_a_missing_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nope.json"
    assert (
        digest_mod.main(["--index-digest", "sha256:" + "1" * 64, "--manifest", str(missing)]) == 1
    )
    assert capsys.readouterr().out == ""
