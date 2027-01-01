"""File Write: the JSON format and the Google Drive destination."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from src.db.runtime import register_sessionmaker, unregister_sessionmaker
from tests.unit.db_fakes import RecordingSessionmaker, assert_no_network_inside_session


@pytest.fixture
def registered_sessionmaker() -> Iterator[RecordingSessionmaker]:
    """The app-lifespan sessionmaker the executor reads Drive connections with."""
    sm = RecordingSessionmaker([])
    register_sessionmaker(sm)  # pyright: ignore[reportArgumentType]
    yield sm
    unregister_sessionmaker(sm)  # pyright: ignore[reportArgumentType]


def _node(tmp_path: Path, **data_overrides: Any):
    from src.engine.workflow import FileWriteNode

    data: dict[str, Any] = {
        "label": "File Write",
        "destinationPath": str(tmp_path),
        "filename": "{{file_name}}",
        "format": "json",
        "content": "{{extract.data}}",
    }
    data.update(data_overrides)
    return FileWriteNode.model_validate(
        {"id": "fw1", "type": "file-write", "position": {"x": 0, "y": 0}, "data": data}
    )


def _state(data: Any = None) -> Any:
    from src.engine.state import initial_state

    state = initial_state()
    state["user_id"] = "u1"
    state["variables"]["file_name"] = "syllabus.pdf"
    state["variables"]["extract"] = {
        "data": {"programme": "B.Tech", "courses": [{"code": "CS101", "title": "Café"}]}
        if data is None
        else data,
        "valid": True,
    }
    return state


async def test_writes_an_extract_result_as_indented_json(tmp_path: Path) -> None:
    """The real shape: Extract's output dict reaches File Write through substitution
    (compact JSON text); the file is the same data, indented, non-ASCII kept."""
    from src.executors.file_write import FileWriteExecutor

    delta = await FileWriteExecutor(_node(tmp_path)).arun(_state())

    written = tmp_path / "syllabus.pdf.json"
    text = written.read_text(encoding="utf-8")
    assert json.loads(text) == {
        "programme": "B.Tech",
        "courses": [{"code": "CS101", "title": "Café"}],
    }
    assert text.startswith('{\n  "programme"')
    assert "Café" in text
    assert text.endswith("}\n")
    assert delta["variables"]["lastOutput"] == str(written)


async def test_invalid_json_fails_the_step_and_writes_nothing(tmp_path: Path) -> None:
    from src.executors.file_write import FileWriteExecutor, InvalidJsonContentError

    node = _node(tmp_path, content='{"programme": "B.Tech",')
    with pytest.raises(InvalidJsonContentError, match="not valid JSON"):
        await FileWriteExecutor(node).arun(_state())
    assert list(tmp_path.iterdir()) == []


async def test_writes_json_to_google_drive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registered_sessionmaker: RecordingSessionmaker
) -> None:
    import src.executors.file_write as file_write_mod
    from src.executors.file_write import FileWriteExecutor

    events = registered_sessionmaker.events

    async def _fake_token(connection_id: str, sessionmaker: Any, *, owner_user_id: str) -> str:
        assert connection_id == "conn-1"
        assert sessionmaker is registered_sessionmaker
        assert owner_user_id == "u1"  # only the run's user's connections
        async with sessionmaker():
            events.append("db:get")
        return "fake-access-token"

    writes: list[tuple[str, str, bytes]] = []

    class _FakeDriveProvider:
        def __init__(self, access_token: str) -> None:
            assert access_token == "fake-access-token"

        async def write_file(self, dest: str, filename: str, content: bytes) -> None:
            events.append("net:drive-write")
            writes.append((dest, filename, content))

    monkeypatch.setattr(file_write_mod, "get_valid_drive_access_token", _fake_token)
    monkeypatch.setattr(file_write_mod, "GoogleDriveProvider", _FakeDriveProvider)

    node = _node(
        tmp_path,
        provider="google-drive",
        destinationPath=None,
        connectionId="conn-1",
        driveFolderId="out-folder",
    )
    delta = await FileWriteExecutor(node).arun(_state())

    assert [(d, f) for d, f, _ in writes] == [("out-folder", "syllabus.pdf.json")]
    assert json.loads(writes[0][2])["programme"] == "B.Tech"
    assert delta["variables"]["lastOutput"] == "drive://out-folder/syllabus.pdf.json"
    assert list(tmp_path.iterdir()) == []
    # Short-session rule: the Drive upload happens with no session open.
    assert events == ["session:enter", "db:get", "session:exit", "net:drive-write"]
    assert_no_network_inside_session(events)


async def test_invalid_json_to_drive_fails_before_touching_the_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import src.executors.file_write as file_write_mod
    from src.executors.file_write import FileWriteExecutor, InvalidJsonContentError

    async def _no_token(connection_id: str, sessionmaker: Any, **_kw: Any) -> str:
        raise AssertionError("the Drive token must not be fetched for a bad document")

    monkeypatch.setattr(file_write_mod, "get_valid_drive_access_token", _no_token)
    node = _node(
        tmp_path, provider="google-drive", connectionId="conn-1", driveFolderId="f", content="{"
    )
    with pytest.raises(InvalidJsonContentError):
        await FileWriteExecutor(node).arun(_state())


@pytest.mark.parametrize(
    "drive_fields", [{"driveFolderId": "folder-1"}, {"connectionId": "conn-1"}, {}]
)
async def test_google_drive_without_connection_and_folder_raises(
    tmp_path: Path, drive_fields: dict[str, str]
) -> None:
    from src.executors.file_write import FileWriteExecutor, MissingDriveConfigError

    node = _node(tmp_path, provider="google-drive", **drive_fields)
    with pytest.raises(MissingDriveConfigError):
        await FileWriteExecutor(node).arun(_state())


async def test_google_drive_without_a_registered_sessionmaker_raises(tmp_path: Path) -> None:
    from src.executors.file_write import FileWriteExecutor

    node = _node(tmp_path, provider="google-drive", connectionId="conn-1", driveFolderId="f")
    with pytest.raises(RuntimeError, match="registered database sessionmaker"):
        await FileWriteExecutor(node).arun(_state())


async def test_google_drive_refuses_another_users_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registered_sessionmaker: RecordingSessionmaker
) -> None:
    """Confused deputy, through the real token helper: a run by u2 naming u1's
    connection must not write into u1's Drive."""
    from datetime import UTC, datetime, timedelta

    import src.executors.file_write as file_write_mod
    from src.db.repos import cloud_storage as cloud_storage_repo
    from src.db.repos.cloud_storage import CloudStorageConnectionRecord
    from src.executors.file_write import FileWriteExecutor
    from src.integrations.google_drive.oauth import DriveConnectionMissingError

    now = datetime.now(UTC)

    async def _get(_s: Any, _id: str) -> CloudStorageConnectionRecord:
        return CloudStorageConnectionRecord(
            id="conn-1",
            user_id="u1",
            provider="google-drive",
            account_email="a@example.com",
            encrypted_access_token="unused",
            encrypted_refresh_token=None,
            expires_at=now + timedelta(hours=1),
            scope=None,
            created_at=now,
            updated_at=now,
        )

    class _NoDrive:
        def __init__(self, access_token: str) -> None:
            raise AssertionError("another user's Drive must not be reached")

    monkeypatch.setattr(cloud_storage_repo, "get", _get)
    monkeypatch.setattr(file_write_mod, "GoogleDriveProvider", _NoDrive)
    node = _node(tmp_path, provider="google-drive", connectionId="conn-1", driveFolderId="f")
    state = _state()
    state["user_id"] = "u2"
    with pytest.raises(DriveConnectionMissingError):
        await FileWriteExecutor(node).arun(state)


async def test_google_drive_refuses_a_run_without_a_user(
    tmp_path: Path, registered_sessionmaker: RecordingSessionmaker
) -> None:
    from src.executors.file_write import FileWriteExecutor, MissingDriveConfigError

    node = _node(tmp_path, provider="google-drive", connectionId="conn-1", driveFolderId="f")
    state = _state()
    del state["user_id"]
    with pytest.raises(MissingDriveConfigError, match="run's user"):
        await FileWriteExecutor(node).arun(state)


async def test_a_drive_file_name_with_double_dots_is_a_valid_output_name(tmp_path: Path) -> None:
    """Names come from the Drive trigger now; "Q1..final.pdf" has no separator, so it
    cannot leave the folder and must not fail the step."""
    from src.executors.file_write import FileWriteExecutor

    state = _state()
    state["variables"]["file_name"] = "Q1..final.pdf"
    await FileWriteExecutor(_node(tmp_path)).arun(state)
    assert (tmp_path / "Q1..final.pdf.json").exists()


@pytest.mark.parametrize("name", ["..", ".", "../x", "a/b", "a\\b"])
async def test_path_like_names_are_still_refused(tmp_path: Path, name: str) -> None:
    from src.executors.file_write import FileWriteExecutor, InvalidFilenameError

    state = _state()
    state["variables"]["file_name"] = name
    with pytest.raises(InvalidFilenameError):
        await FileWriteExecutor(_node(tmp_path)).arun(state)
    assert list(tmp_path.iterdir()) == []
