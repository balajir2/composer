"""Revision 0007 without a database: it is the single head, on top of 0006."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))


def test_0007_is_the_single_head_on_top_of_0006() -> None:
    script = _script()
    assert script.get_heads() == ["0007_llm_usage"]
    revision = script.get_revision("0007_llm_usage")
    assert revision is not None
    assert revision.down_revision == "0006_drop_legacy_tables"
