"""Revision 0008 without a database: the single head, on top of 0007, and the model no longer
declares the dropped index while keeping the composite one that replaces it."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Table

from src.db.models import Base

ROOT = Path(__file__).resolve().parents[3]
THIS = "0008_drop_workflow_id_idx"


def test_0008_is_the_single_head_on_top_of_0007() -> None:
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_heads() == [THIS]
    revision = script.get_revision(THIS)
    assert revision is not None
    assert revision.down_revision == "0007_llm_usage"


def test_model_drops_the_redundant_index_and_keeps_the_composite() -> None:
    table = Base.metadata.tables["workflow_executions"]
    assert isinstance(table, Table)
    names = {i.name for i in table.indexes}
    assert "workflow_executions_workflow_id_idx" not in names
    assert "workflow_executions_workflow_id_started_at_idx" in names
