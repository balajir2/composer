"""The rollback guard: refuse to deploy older code across a contract migration (ADR-0045).

Every test builds real Alembic script directories on disk, so the guard runs
the same revision loading the release does.
"""

import shutil
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory

from src.db import migration_status
from src.db.rollback_guard import (
    GRANDFATHERED_REVISIONS,
    MalformedContractStep,
    RollbackRefused,
    check_rollback,
    classify,
    contract_step,
    sanitize,
)

REPO_VERSIONS = migration_status.ROOT / "src" / "db" / "migrations" / "versions"
CONTRACT = 'CONTRACT_STEP = "drops users.legacy; unused since PR #90"\n'
EXPAND = "EXPAND_ONLY = True\n"

# (revision, down_revision, extra module source)
Rev = tuple[str, str | tuple[str, ...] | None, str]


def _write(directory: Path, revisions: list[Rev]) -> ScriptDirectory:
    versions = directory / "versions"
    versions.mkdir(parents=True)
    for revision, down, extra in revisions:
        (versions / f"{revision}.py").write_text(
            f"revision = {revision!r}\n"
            f"down_revision = {down!r}\n"
            "branch_labels = None\n"
            "depends_on = None\n"
            f"{extra}\n"
            "def upgrade():\n    pass\n\n"
            "def downgrade():\n    pass\n",
            encoding="utf-8",
        )
    return ScriptDirectory(str(directory))


def _linear(names: list[str], extras: dict[str, str] | None = None) -> list[Rev]:
    extras = extras or {}
    # Unless a test says otherwise, every synthetic revision classifies itself (Q12).
    return [(n, names[i - 1] if i else None, extras.get(n, EXPAND)) for i, n in enumerate(names)]


def _pair(
    tmp_path: Path, main: list[Rev], target: list[Rev]
) -> tuple[ScriptDirectory, ScriptDirectory]:
    return _write(tmp_path / "main", main), _write(tmp_path / "target", target)


# --- what is allowed ---------------------------------------------------------


def test_expand_only_revisions_after_the_target_allow_the_rollback(tmp_path: Path) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2", "r3", "r4"]), _linear(["r1", "r2"]))

    assert check_rollback(main, target, ("r4",)) == "r4"


def test_a_contract_step_at_or_below_the_target_does_not_block(tmp_path: Path) -> None:
    # The target code already ran on the contracted schema.
    names = ["r1", "r2", "r3", "r4"]
    main, target = _pair(
        tmp_path, _linear(names, {"r2": CONTRACT}), _linear(["r1", "r2"], {"r2": CONTRACT})
    )

    assert check_rollback(main, target, ("r4",)) == "r4"


# --- contract steps ------------------------------------------------------------


def test_one_intervening_contract_revision_refuses(tmp_path: Path) -> None:
    main, target = _pair(
        tmp_path, _linear(["r1", "r2", "r3"], {"r3": CONTRACT}), _linear(["r1", "r2"])
    )

    with pytest.raises(RollbackRefused) as refused:
        check_rollback(main, target, ("r3",))

    message = str(refused.value)
    assert "r3 (CONTRACT_STEP: drops users.legacy; unused since PR #90)" in message
    assert "rolling back to r2" in message


def test_a_contract_revision_among_several_intervening_revisions_refuses(tmp_path: Path) -> None:
    names = ["r1", "r2", "r3", "r4", "r5", "r6"]
    main, target = _pair(tmp_path, _linear(names, {"r4": CONTRACT}), _linear(["r1", "r2"]))

    with pytest.raises(RollbackRefused) as refused:
        check_rollback(main, target, ("r6",))

    message = str(refused.value)
    assert "r4 (CONTRACT_STEP:" in message
    for expand_only in ("r3 (", "r5 (", "r6 ("):
        assert expand_only not in message


def test_the_contract_revision_being_the_database_revision_refuses(tmp_path: Path) -> None:
    main, target = _pair(
        tmp_path, _linear(["r1", "r2", "r3", "r4"], {"r4": CONTRACT}), _linear(["r1"])
    )

    with pytest.raises(RollbackRefused, match=r"r4 \(CONTRACT_STEP"):
        check_rollback(main, target, ("r4",))


def test_the_reported_description_is_sanitized(tmp_path: Path) -> None:
    hostile = 'CONTRACT_STEP = "drops t.c; unused\\n::error::fake %0A" + "x" * 0\n'
    # Not a string literal: malformed, refused without echoing it.
    main, target = _pair(tmp_path, _linear(["r1", "r2"], {"r2": hostile}), _linear(["r1"]))
    with pytest.raises(RollbackRefused, match="cannot be checked") as refused:
        check_rollback(main, target, ("r2",))
    assert "::error::fake" not in str(refused.value)

    literal = 'CONTRACT_STEP = "drops t.c; unused since PR #1\\n::error::fake %0A"\n'
    main, target = _pair(tmp_path / "b", _linear(["r1", "r2"], {"r2": literal}), _linear(["r1"]))
    with pytest.raises(RollbackRefused) as refused:
        check_rollback(main, target, ("r2",))
    message = str(refused.value)
    assert "\n" not in message
    assert "::error::" not in message
    assert "%0A" not in message


def test_sanitize_bounds_length_and_strips_control_characters() -> None:
    assert sanitize("a\x1b[31m\tb\r\nc") == "a [31m b c"
    assert len(sanitize("x" * 1000)) == 200


# --- malformed or ambiguous history fails closed ----------------------------------


@pytest.mark.parametrize(
    "marker",
    [
        'CONTRACT_STEP = "too short"\n',
        "CONTRACT_STEP = 42\n",
        'CONTRACT_STEP = "drops users.legacy; unused since PR #90"\nCONTRACT_STEP = "again, a second binding here"\n',
        'def f():\n    CONTRACT_STEP = "drops users.legacy; unused since PR #90"\n',
        "from os import sep as CONTRACT_STEP\n",
        "CONTRACT_STEP: str\n",
    ],
    ids=["short", "not-a-string", "bound-twice", "not-module-level", "imported", "annotation-only"],
)
def test_a_malformed_contract_marker_refuses(tmp_path: Path, marker: str) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2"], {"r2": marker}), _linear(["r1"]))

    with pytest.raises(RollbackRefused, match="r2 cannot be checked"):
        check_rollback(main, target, ("r2",))


def test_contract_step_parser() -> None:
    assert contract_step("x = 1\n") is None
    assert contract_step(CONTRACT) == "drops users.legacy; unused since PR #90"
    with pytest.raises(MalformedContractStep):
        contract_step("def (:\n")


def test_a_missing_parent_revision_refuses(tmp_path: Path) -> None:
    main_revs: list[Rev] = [("r1", None, ""), ("r3", "r2", "")]  # r2 never written
    main, target = _pair(tmp_path, main_revs, _linear(["r1"]))

    with pytest.raises(RollbackRefused, match="main's revision history is malformed"):
        check_rollback(main, target, ("r3",))


def test_a_duplicated_revision_refuses(tmp_path: Path) -> None:
    main = _write(tmp_path / "main", _linear(["r1", "r2"]))
    (tmp_path / "main" / "versions" / "r2_copy.py").write_text(
        (tmp_path / "main" / "versions" / "r2.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    target = _write(tmp_path / "target", _linear(["r1"]))

    with pytest.raises(RollbackRefused, match="malformed"):
        check_rollback(main, target, ("r2",))


def test_a_branched_history_with_two_heads_refuses(tmp_path: Path) -> None:
    main_revs: list[Rev] = [("r1", None, ""), ("r2", "r1", ""), ("r2b", "r1", "")]
    main, target = _pair(tmp_path, main_revs, _linear(["r1"]))

    with pytest.raises(RollbackRefused, match="2 heads"):
        check_rollback(main, target, ("r2",))


def test_a_merge_between_target_and_database_refuses(tmp_path: Path) -> None:
    main_revs: list[Rev] = [
        ("r1", None, ""),
        ("r2", "r1", ""),
        ("r2b", "r1", ""),
        ("m3", ("r2", "r2b"), ""),
    ]
    main, target = _pair(tmp_path, main_revs, _linear(["r1"]))

    with pytest.raises(RollbackRefused, match=r"r1 is a branch point|m3 is a merge"):
        check_rollback(main, target, ("m3",))


def test_a_target_with_several_heads_refuses(tmp_path: Path) -> None:
    target_revs: list[Rev] = [("r1", None, ""), ("r2", "r1", ""), ("r2b", "r1", "")]
    main, target = _pair(tmp_path, _linear(["r1", "r2", "r3"]), target_revs)

    with pytest.raises(RollbackRefused, match="the target commit's revision history has 2 heads"):
        check_rollback(main, target, ("r3",))


@pytest.mark.parametrize("db_heads", [(), ("r2", "r3")])
def test_a_database_not_at_exactly_one_revision_refuses(
    tmp_path: Path, db_heads: tuple[str, ...]
) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2", "r3"]), _linear(["r1"]))

    with pytest.raises(RollbackRefused, match="expected one revision"):
        check_rollback(main, target, db_heads)


# --- target must be an ancestor of the database revision --------------------------


def test_a_database_revision_unknown_to_main_refuses(tmp_path: Path) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2"]), _linear(["r1"]))

    with pytest.raises(RollbackRefused, match="r9 is not in main's history"):
        check_rollback(main, target, ("r9",))


def test_a_target_head_unknown_to_main_refuses(tmp_path: Path) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2", "r3"]), _linear(["r1", "x2"]))

    with pytest.raises(RollbackRefused, match="x2 is not in main's history"):
        check_rollback(main, target, ("r3",))


def test_a_target_newer_than_the_database_is_not_an_ancestor(tmp_path: Path) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2", "r3"]), _linear(["r1", "r2", "r3"]))

    with pytest.raises(RollbackRefused, match="r3 is not an ancestor of the database revision r2"):
        check_rollback(main, target, ("r2",))


def test_a_target_whose_history_differs_from_main_refuses(tmp_path: Path) -> None:
    # Same head id, but the target reached it from a different parent.
    target_revs: list[Rev] = [("r1", None, ""), ("x1", "r1", ""), ("r2", "x1", "")]
    main, target = _pair(tmp_path, _linear(["r1", "r2", "r3"]), target_revs)

    with pytest.raises(RollbackRefused, match="differs from main's"):
        check_rollback(main, target, ("r3",))


# --- the repository's own revisions ------------------------------------------------


def _target_up_to(tmp_path: Path, last: str) -> ScriptDirectory:
    versions = tmp_path / "versions"
    versions.mkdir(parents=True)
    for path in sorted(REPO_VERSIONS.glob("0*.py")):
        shutil.copy(path, versions / path.name)
        if path.name.startswith(last):
            break
    return ScriptDirectory(str(tmp_path))


def _repo() -> ScriptDirectory:
    return ScriptDirectory(str(REPO_VERSIONS.parent))


def test_real_history_allows_rolling_back_across_expand_only_0007_and_0008(tmp_path: Path) -> None:
    target = _target_up_to(tmp_path, "0006")
    head = _repo().get_current_head()
    assert head is not None

    assert check_rollback(_repo(), target, (head,)) == head


def test_real_history_refuses_rolling_back_across_0006(tmp_path: Path) -> None:
    target = _target_up_to(tmp_path, "0005")
    head = _repo().get_current_head()
    assert head is not None

    with pytest.raises(RollbackRefused, match=r"0006_drop_legacy_tables \(CONTRACT_STEP: drops"):
        check_rollback(_repo(), target, (head,))


# --- the CLI the workflow runs: guard always on, no way around it -----------------------


def _ini(directory: Path, script: ScriptDirectory) -> Path:
    ini = directory / "alembic.ini"
    ini.write_text(
        f"[alembic]\nscript_location = {Path(script.dir).as_posix()}\n", encoding="utf-8"
    )
    return ini


def _run_cli(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    main_revs: list[Rev],
    target_revs: list[Rev],
    db: tuple[str, ...],
) -> int:
    main, target = _pair(tmp_path, main_revs, target_revs)
    monkeypatch.setattr(migration_status, "HISTORY_INI", _ini(tmp_path / "main", main))

    async def database_heads() -> tuple[str, ...]:
        return db

    monkeypatch.setattr(migration_status, "database_heads", database_heads)
    return migration_status.main(["--ini", str(_ini(tmp_path / "target", target)), "--allow-newer"])


def test_cli_allow_newer_refuses_a_contract_rollback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run_cli(
        monkeypatch,
        tmp_path,
        _linear(["r1", "r2", "r3"], {"r3": CONTRACT}),
        _linear(["r1"]),
        ("r3",),
    )

    out = capsys.readouterr()
    assert code == 1
    assert out.out == ""  # no revision for the workflow to carry forward
    assert out.err.startswith("::error::Rollback refused: ")
    assert "r3 (CONTRACT_STEP: drops users.legacy" in out.err


def test_cli_allow_newer_accepts_an_expand_only_rollback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run_cli(monkeypatch, tmp_path, _linear(["r1", "r2", "r3"]), _linear(["r1"]), ("r3",))

    assert code == 0
    assert capsys.readouterr().out.strip() == "r3"


def test_cli_allow_newer_fails_closed_on_a_malformed_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main_revs: list[Rev] = [("r1", None, ""), ("r2", "r1", ""), ("r2b", "r1", "")]
    code = _run_cli(monkeypatch, tmp_path, main_revs, _linear(["r1"]), ("r2",))

    assert code == 1
    assert "::error::Rollback refused" in capsys.readouterr().err


def test_cli_has_no_option_to_skip_the_guard() -> None:
    options = {
        opt for action in migration_status.build_parser()._actions for opt in action.option_strings
    }

    assert options == {"-h", "--help", "--ini", "--state", "--allow-newer"}
    with pytest.raises(SystemExit):
        migration_status.build_parser().parse_args(["--allow-newer", "--skip-contract-check"])


# --- review findings (d943a9b) ---------------------------------------------------------


def test_a_hostile_database_revision_id_is_refused_without_echoing_it(tmp_path: Path) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r2"]), _linear(["r1"]))

    with pytest.raises(RollbackRefused) as refused:
        check_rollback(main, target, ("x\n::warning::pwn %0A",))

    message = str(refused.value)
    assert "pwn" not in message
    assert "\n" not in message


def test_a_hostile_revision_id_in_the_history_is_refused(tmp_path: Path) -> None:
    main, target = _pair(tmp_path, _linear(["r1", "r-2"]), _linear(["r1"]))

    with pytest.raises(RollbackRefused, match=r"malformed|not \[A-Za-z0-9_\]"):
        check_rollback(main, target, ("r1",))


def test_sanitize_leaves_no_workflow_command_separator() -> None:
    assert "::" not in sanitize("a:::error::b::::c")


@pytest.mark.parametrize(
    "marker",
    [
        "from os.path import *\n",
        "match 1:\n    case CONTRACT_STEP:\n        pass\n",
    ],
    ids=["star-import", "match-capture"],
)
def test_obscure_bindings_are_malformed(marker: str) -> None:
    with pytest.raises(MalformedContractStep):
        contract_step(marker)


def test_cli_refuses_cleanly_when_the_target_history_is_broken(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # state() builds the target's revision map first; the guard must still see the
    # missing parent as a refusal, not escape with a traceback.
    target_revs: list[Rev] = [("r1", None, ""), ("r3", "r2", "")]
    code = _run_cli(monkeypatch, tmp_path, _linear(["r1", "r2", "r3", "r4"]), target_revs, ("r4",))

    assert code == 1
    err = capsys.readouterr().err
    assert err == "::error::the code's Alembic revision history cannot be loaded\n"


def test_the_cli_reads_main_history_from_this_checkout() -> None:
    assert migration_status.HISTORY_INI == migration_status.ROOT / "alembic.ini"
    # %(here)s keeps the history independent of the working directory.
    ini = migration_status.HISTORY_INI.read_text(encoding="utf-8")
    assert "script_location = %(here)s/src/db/migrations" in ini


def test_library_deprecation_warnings_do_not_block_a_rollback(tmp_path: Path) -> None:
    noisy = EXPAND + "import warnings\nwarnings.warn('old api', DeprecationWarning)\n"
    main, target = _pair(tmp_path, _linear(["r1", "r2"], {"r2": noisy}), _linear(["r1"]))

    assert check_rollback(main, target, ("r2",)) == "r2"


def test_cli_state_output_is_one_safe_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The workflow echoes --state into "::error::Database state: $state".
    target = _write(tmp_path / "target", _linear(["r1"]))

    async def database_heads() -> tuple[str, ...]:
        return ("a\n::warning::pwn", "b")

    monkeypatch.setattr(migration_status, "database_heads", database_heads)
    code = migration_status.main(["--ini", str(_ini(tmp_path / "target", target)), "--state"])

    out = capsys.readouterr().out
    assert code == 1
    assert out.count("\n") == 1
    assert "::" not in out


# --- Q12: every revision after 0008 classifies itself ------------------------------------


def test_classify_valid_markers() -> None:
    assert classify(EXPAND).kind == "expand"
    contract = classify(CONTRACT)
    assert contract.kind == "contract"
    assert contract.description == "drops users.legacy; unused since PR #90"


def test_classify_reports_a_missing_marker_as_unclassified() -> None:
    assert classify("x = 1\n").kind == "unclassified"


def test_declaring_both_markers_is_malformed() -> None:
    with pytest.raises(MalformedContractStep, match="not both"):
        classify(EXPAND + CONTRACT)


@pytest.mark.parametrize(
    "marker",
    [
        "EXPAND_ONLY = False\n",
        "EXPAND_ONLY = 1\n",
        'EXPAND_ONLY = "True"\n',
        "EXPAND_ONLY = not False\n",
        "EXPAND_ONLY = bool(1)\n",
        "EXPAND_ONLY: bool = True\n",
        "EXPAND_ONLY = True\nEXPAND_ONLY = True\n",
        "EXPAND_ONLY = True\nEXPAND_ONLY |= False\n",
        "def f():\n    EXPAND_ONLY = True\n",
        "from os import sep as EXPAND_ONLY\n",
        "EXPAND_ONLY = True\ndel EXPAND_ONLY\n",
        "globals()['EXPAND_ONLY'] = True\n",
        "import sys\nsys.modules[__name__].EXPAND_ONLY = True\n",
        'CONTRACT_STEP = "drops users.legacy; " + "unused since PR #90"\n',
        'CONTRACT_STEP = f"drops users.legacy; unused since PR {90}"\n',
        "globals()['CONTRACT_STEP'] = 'drops users.legacy; unused since PR #90'\n",
    ],
    ids=[
        "expand-false",
        "expand-int",
        "expand-string",
        "expand-expression",
        "expand-call",
        "expand-annotated",
        "expand-twice",
        "expand-augmented",
        "expand-not-module-level",
        "expand-imported",
        "expand-deleted",
        "expand-globals",
        "expand-setattr",
        "contract-concatenated",
        "contract-fstring",
        "contract-globals",
    ],
)
def test_malformed_markers_are_refused(marker: str) -> None:
    with pytest.raises(MalformedContractStep):
        classify(marker)


def test_rollback_across_an_unclassified_revision_refuses(tmp_path: Path) -> None:
    main, target = _pair(
        tmp_path, _linear(["r1", "r2", "r3", "r4"], {"r3": ""}), _linear(["r1", "r2"])
    )

    with pytest.raises(
        RollbackRefused, match="r3 declares neither EXPAND_ONLY = True nor CONTRACT_STEP"
    ):
        check_rollback(main, target, ("r4",))


def test_rollback_across_a_revision_with_both_markers_refuses(tmp_path: Path) -> None:
    main, target = _pair(
        tmp_path, _linear(["r1", "r2"], {"r2": EXPAND + CONTRACT}), _linear(["r1"])
    )

    with pytest.raises(RollbackRefused, match="r2 cannot be checked: a revision declares"):
        check_rollback(main, target, ("r2",))


def _real_plus(tmp_path: Path, extra: str) -> ScriptDirectory:
    """The repository's revisions plus a synthetic 0009 after the current head."""
    versions = tmp_path / "main" / "versions"
    versions.mkdir(parents=True)
    for path in sorted(REPO_VERSIONS.glob("0*.py")):
        shutil.copy(path, versions / path.name)
    head = _repo().get_current_head()
    (versions / "0009_next.py").write_text(
        f"revision = '0009_next'\ndown_revision = {head!r}\nbranch_labels = None\n"
        f"depends_on = None\n{extra}\ndef upgrade():\n    pass\n\ndef downgrade():\n    pass\n",
        encoding="utf-8",
    )
    return ScriptDirectory(str(tmp_path / "main"))


def test_real_history_refuses_an_unclassified_revision_after_0008(tmp_path: Path) -> None:
    main = _real_plus(tmp_path, "")
    target = _target_up_to(tmp_path / "target", "0008")

    with pytest.raises(RollbackRefused, match="0009_next declares neither"):
        check_rollback(main, target, ("0009_next",))


def test_real_history_allows_a_classified_expand_revision_after_0008(tmp_path: Path) -> None:
    main = _real_plus(tmp_path, EXPAND)
    target = _target_up_to(tmp_path / "target", "0007")

    # Crosses grandfathered 0008 (unclassified, allowed) and classified 0009.
    assert check_rollback(main, target, ("0009_next",)) == "0009_next"


def test_grandfathered_revisions_are_exactly_0001_to_0008() -> None:
    ids = {
        rev.revision
        for rev in _repo().walk_revisions()
        if rev.revision[:4].isdigit() and int(rev.revision[:4]) <= 8
    }
    assert ids == GRANDFATHERED_REVISIONS
