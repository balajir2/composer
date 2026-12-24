"""FileWriteExecutor — the `file-write` node type.

Writes substituted content to a file via a FileStorageProvider, converting
Markdown -> DOCX/PDF as needed, or checking and indenting JSON.

Destinations: the server's own disk ("local") or a Google Drive folder
("google-drive"). The Drive token is fetched server-side at execution time,
the same way download-pdf does it, so no token passes through the client.
"""

import json
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.runtime import get_registered_sessionmaker
from src.engine.state import WorkflowStateDict
from src.engine.workflow import FileWriteNode
from src.executors.base import register_executor
from src.integrations.google_drive.oauth import get_valid_drive_access_token
from src.storage_providers.base import FileStorageProvider
from src.storage_providers.google_drive import GoogleDriveProvider
from src.storage_providers.local import LocalFilesystemProvider
from src.variable_substitution import substitute

_PROVIDERS: dict[str, type[FileStorageProvider]] = {
    "local": LocalFilesystemProvider,
}

_EXTENSIONS = {"md": "md", "docx": "docx", "pdf": "pdf", "html": "html", "json": "json"}


class UnknownStorageProviderError(ValueError):
    """Raised when a file-write/file-trigger node names an unregistered provider."""


class InvalidDestinationError(ValueError):
    """Raised when a file-write node's substituted destinationPath is empty
    or blank. Path("") resolves to the process's current working directory,
    so silently accepting it would let the node write into whatever
    directory the server happened to be launched from — fail loudly instead.
    """


class InvalidFilenameError(ValueError):
    """Raised when a file-write node's substituted filename is not a bare
    filename — e.g. it contains a path separator, is a `..` traversal
    segment, or is empty.

    `filename` and `destinationPath` are both substituted from workflow
    state (see src/variable_substitution.py's `substitute()`), which can
    carry prior node outputs (http/agent/extract/mcp results) originating
    from untrusted external data — mirroring why src/executors/http.py
    validates substituted URLs via validate_outbound_url() before use.
    A bare filename can never legitimately need path segments; a workflow
    that wants a nested output directory should express that via
    destinationPath instead.
    """


class MissingDriveConfigError(ValueError):
    """Raised when a file-write node selects the google-drive provider
    without both connectionId and driveFolderId set."""


class InvalidJsonContentError(ValueError):
    """Raised when a file-write node with format "json" resolves to content
    that does not parse as JSON. Writing it anyway would leave a .json file
    that every reader of the folder fails on."""


def _require_db() -> async_sessionmaker[AsyncSession]:
    """The registered SQLAlchemy sessionmaker the Drive token lookup reads with."""
    sessionmaker = get_registered_sessionmaker()
    if sessionmaker is None:
        raise RuntimeError(
            "FileWriteExecutor needs a registered database sessionmaker to write to "
            "Google Drive. LangGraphExecutor.run registers it."
        )
    return sessionmaker


def _run_user(node_id: str, state: WorkflowStateDict) -> str:
    """The run's user, whose Drive connections are the only ones this step may use."""
    user_id = state.get("user_id")
    if not user_id:
        raise MissingDriveConfigError(
            f"file-write node {node_id!r}: Google Drive needs the run's user, and this run has none"
        )
    return user_id


def _validate_filename(node_id: str, filename: str) -> None:
    if not filename or not filename.strip():
        raise InvalidFilenameError(f"file-write node {node_id!r} resolved to an empty filename")
    # Separators are what make a path; with none, ".." matters only as the whole
    # name ("Q1..final.pdf", a real Drive file name, is fine).
    if "/" in filename or "\\" in filename or filename.strip() in (".", ".."):
        raise InvalidFilenameError(
            f"file-write node {node_id!r} filename {filename!r} must be a bare filename "
            "with no path separators or '..' segments — use destinationPath to control "
            "the output directory"
        )


@register_executor("file-write")
class FileWriteExecutor:
    def __init__(self, node: FileWriteNode) -> None:
        self.node = node

    async def arun(self, state: WorkflowStateDict) -> dict[str, Any]:
        provider_name = self.node.data.provider
        provider: FileStorageProvider | None = None
        if provider_name == "google-drive":
            connection_id = substitute(self.node.data.connection_id or "", state).strip()
            destination = substitute(self.node.data.drive_folder_id or "", state).strip()
            if not connection_id or not destination:
                raise MissingDriveConfigError(
                    f"file-write node {self.node.id!r}: google-drive provider requires "
                    "connectionId and driveFolderId to be set"
                )
        else:
            provider_cls = _PROVIDERS.get(provider_name)
            if provider_cls is None:
                raise UnknownStorageProviderError(
                    f"file-write node {self.node.id!r} has unknown provider "
                    f"{provider_name!r}; registered: {sorted([*_PROVIDERS, 'google-drive'])}"
                )
            connection_id = ""
            destination = substitute(self.node.data.destination_path or "", state)
            if not destination or not destination.strip():
                raise InvalidDestinationError(
                    f"file-write node {self.node.id!r} resolved to an empty destinationPath; "
                    "refusing to write into the process's current working directory"
                )
            provider = provider_cls()

        filename = substitute(self.node.data.filename or "output", state)
        _validate_filename(self.node.id, filename)

        content = substitute(self.node.data.content or "", state)
        fmt = self.node.data.format

        # Convert (and, for JSON, check) before fetching a Drive token, so a
        # bad document fails without touching the connection.
        converted = _convert(self.node.id, content, fmt)
        ext = _EXTENSIONS[fmt]
        full_filename = f"{filename}.{ext}"

        if provider is None:
            access_token = await get_valid_drive_access_token(
                connection_id, _require_db(), owner_user_id=_run_user(self.node.id, state)
            )
            provider = GoogleDriveProvider(access_token)
        await provider.write_file(destination, full_filename, converted)

        # str(Path(...)) rather than naive f-string join: normalizes to the
        # platform's native separator so this matches str(tmp_path / name)
        # in tests (and the paths LocalFilesystemProvider itself writes to)
        # on both POSIX and Windows. Drive has no paths: same drive:// form
        # as download-pdf.
        written_path = (
            f"drive://{destination}/{full_filename}"
            if provider_name == "google-drive"
            else str(Path(destination) / full_filename)
        )
        return {
            "variables": {"lastOutput": written_path},
            "current_node_id": self.node.id,
            "node_results": {
                self.node.id: {
                    "node_id": self.node.id,
                    "status": "completed",
                    "input": {"filename": full_filename, "format": fmt},
                    "output": written_path,
                }
            },
        }


def _convert(node_id: str, content: str, fmt: str) -> bytes:
    if fmt == "json":
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise InvalidJsonContentError(
                f"file-write node {node_id!r}: format is JSON but the content is not valid "
                f"JSON ({exc.msg} at line {exc.lineno}, column {exc.colno})"
            ) from exc
        return (json.dumps(parsed, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if fmt == "md":
        return content.encode("utf-8")
    if fmt == "html":
        return content.encode("utf-8")
    if fmt == "docx":
        from src.conversion.markdown_to_docx import markdown_to_docx

        return markdown_to_docx(content)
    if fmt == "pdf":
        from src.conversion.markdown_to_pdf import markdown_to_pdf

        return markdown_to_pdf(content)
    raise UnknownStorageProviderError(f"unknown format {fmt!r}")  # unreachable given Literal typing


__all__ = [
    "FileWriteExecutor",
    "InvalidDestinationError",
    "InvalidFilenameError",
    "InvalidJsonContentError",
    "MissingDriveConfigError",
    "UnknownStorageProviderError",
]
