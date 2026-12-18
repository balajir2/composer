"""The deploy's migration gate: the database must sit at exactly the code's one head."""

import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from src.db.migration_status import ROOT, code_heads, compare, state

VERSIONS = ROOT / "src" / "db" / "migrations" / "versions"


def test_compare_is_none_when_the_database_matches_the_head() -> None:
    assert compare(("0008",), ("0008",)) is None


def test_compare_reports_a_database_behind_the_code() -> None:
    message = compare(("0007",), ("0008",))

    assert message == "the database is at 0007, expected 0008"


def test_compare_reports_a_database_ahead_of_the_code() -> None:
    message = compare(("0009",), ("0008",))

    assert message == "the database is at 0009, expected 0008"


def test_compare_refuses_a_code_with_several_heads() -> None:
    message = compare(("0008",), ("0008", "0008b"))

    assert message is not None
    assert "2 Alembic heads" in message
    assert "merge them first" in message


def test_compare_refuses_a_code_with_no_head() -> None:
    message = compare(("0008",), ())

    assert message is not None
    assert "0 Alembic heads" in message


def test_compare_reports_a_database_with_no_revision() -> None:
    message = compare((), ("0008",))

    assert message == "the database is at no revision, expected 0008"


def test_compare_reports_a_database_with_several_heads() -> None:
    message = compare(("0007", "0008"), ("0008",))

    assert message is not None
    assert "['0007', '0008']" in message
    assert "expected 0008" in message


def _latest_revision_file() -> Path:
    files = sorted(p for p in VERSIONS.glob("*.py") if re.match(r"^\d{4}_", p.name))
    return files[-1]


def test_code_heads_is_the_single_latest_revision() -> None:
    heads = code_heads()

    assert heads == (_latest_revision_file().stem,)
    assert compare(heads, heads) is None


# ── state(): forward releases vs manual rollbacks (ADR-0045) ──────────


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))


def test_state_at_head() -> None:
    assert state(code_heads(), _script()) == "at-head"


def test_state_behind_when_the_database_is_an_older_revision_of_this_code() -> None:
    files = sorted(p.stem for p in VERSIONS.glob("*.py") if re.match(r"^\d{4}_", p.name))
    assert state((files[-2],), _script()) == "behind"


def test_state_newer_when_the_database_revision_is_unknown_to_this_code() -> None:
    # A rollback deploys older code onto a schema newer code already expanded.
    assert state(("0099_from_a_later_release",), _script()) == "newer"


def test_state_invalid_without_exactly_one_database_revision() -> None:
    assert state((), _script()).startswith("invalid:")
    assert state(("a", "b"), _script()).startswith("invalid:")
