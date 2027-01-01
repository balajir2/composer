import pytest
from pydantic import ValidationError

from src.config import Settings
from src.engine.workflow import ExtractNodeData


def test_new_fields_parse_from_designer_aliases() -> None:
    data = ExtractNodeData.model_validate(
        {
            "label": "E",
            "instructions": "Skip header rows.",
            "exampleOutput": '{"number": "INV-1"}',
            "documentMode": "pages",
            "assemblyModel": "anthropic/claude-sonnet-5-5",
            "pagesPerBatch": 4,
            "outputShape": "v2",
        }
    )
    assert data.document_mode == "pages"
    assert data.pages_per_batch == 4
    assert data.output_shape == "v2"


def test_defaults_keep_old_steps_old() -> None:
    data = ExtractNodeData.model_validate({"label": "E"})
    assert data.output_shape is None
    assert data.document_mode == "auto"
    assert data.pages_per_batch == 3


@pytest.mark.parametrize("value", [0, 11])
def test_pages_per_batch_is_bounded(value: int) -> None:
    with pytest.raises(ValidationError):
        ExtractNodeData.model_validate({"label": "E", "pagesPerBatch": value})


def test_settings_defaults() -> None:
    settings = Settings(database_url="postgresql://u:p@h:5432/db")
    assert settings.extract_max_pages == 500
    assert settings.extract_read_concurrency == 4
