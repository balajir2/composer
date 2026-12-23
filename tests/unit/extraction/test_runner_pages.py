import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from src.conversion.pdf_pages import PAGE_MARKER
from src.extraction import runner
from src.extraction.calls import Reply, SchemaRejectedError
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
from tests.unit.extraction.conftest import ScriptedModel, no_progress


def _doc(n: int) -> str:
    return "\n\n".join(f"{PAGE_MARKER.format(page=i, count=n)}\nline {i}." for i in range(1, n + 1))


def _config(**overrides: Any) -> ExtractionConfig:
    base: dict[str, Any] = {
        "instructions": "",
        "schema": None,
        "example": None,
        "model": "read",
        "assembly_model": "assemble",
        "mode": "pages",
        "pages_per_batch": 2,
        "max_pages": 500,
        "concurrency": 2,
    }
    return ExtractionConfig(**{**base, **overrides})


class _ByName:
    """One scripted assembler; reading replies answer by page content."""

    def __init__(self, assemble: list[str], fail_pages: set[int] | None = None) -> None:
        self.assembler = ScriptedModel(assemble)
        self.read_prompts: list[str] = []
        self.fail_pages = fail_pages or set()
        self.in_flight = 0
        self.peak = 0

    def __call__(self, name: str) -> Any:
        return self.assembler if name == "assemble" else self

    async def ainvoke(self, messages: Any, *_a: Any, **_kw: Any) -> AIMessage:
        prompt: str = messages[0].content
        self.read_prompts.append(prompt)
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(0)
        self.in_flight -= 1
        extract_part = prompt.split("## Pages to extract", 1)[1]
        if any(f"line {p}." in extract_part for p in self.fail_pages):
            raise RuntimeError("provider error")
        return AIMessage(content=[{"type": "text", "text": '{"seen": true}'}], response_metadata={})


async def test_reads_in_batches_with_context_page_and_assembles_in_order() -> None:
    models = _ByName(['{"merged": true}'])
    result = await run_extraction(_doc(5), _config(), build_model=models, progress=no_progress)
    assert result.data == {"merged": True} and result.mode == "pages"
    assert (result.pages_total, result.pages_read) == (5, 5)
    assert len(models.read_prompts) == 3  # 2 + 2 + 1
    second = next(p for p in models.read_prompts if "pages 3\u20134" in p)
    assert "line 2." in second.split("## Pages to extract")[0]  # context page
    assembled = models.assembler.prompts[0]
    assert (
        assembled.index("pages 1\u20132")
        < assembled.index("pages 3\u20134")
        < assembled.index("page 5")
    )


async def test_concurrency_is_bounded() -> None:
    models = _ByName(['{"ok": 1}'])
    await run_extraction(_doc(12), _config(concurrency=2), build_model=models, progress=no_progress)
    assert models.peak <= 2


async def test_a_batch_failing_twice_is_skipped_with_a_warning() -> None:
    models = _ByName(['{"ok": 1}'], fail_pages={3})
    result = await run_extraction(_doc(4), _config(), build_model=models, progress=no_progress)
    assert result.pages_read == 2
    assert "pages 3\u20134 could not be read" in result.warnings


async def test_every_batch_failing_fails_the_step() -> None:
    models = _ByName([], fail_pages={1, 2})
    with pytest.raises(ExtractionFailed, match="could be read"):
        await run_extraction(_doc(2), _config(), build_model=models, progress=no_progress)


async def test_over_the_page_cap_fails_before_any_call() -> None:
    models = _ByName([])
    with pytest.raises(ExtractionFailed, match="limit is 3"):
        await run_extraction(
            _doc(4), _config(max_pages=3), build_model=models, progress=no_progress
        )
    assert models.read_prompts == []


async def test_progress_messages() -> None:
    seen: list[str] = []

    async def progress(message: str) -> None:
        seen.append(message)

    await run_extraction(_doc(3), _config(), build_model=_ByName(['{"a": 1}']), progress=progress)
    assert "Reading pages 1\u20132 of 3" in seen and seen[-1] == "Assembling"


async def test_assembly_is_checked_and_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _refuse(*_a: Any, **_kw: Any) -> Reply:
        raise SchemaRejectedError("grammar")

    monkeypatch.setattr(runner, "ask_strict", _refuse)
    schema = {"type": "object", "required": ["total"]}
    models = _ByName(['{"nope": 1}', '{"total": 5}'])
    result = await run_extraction(
        _doc(2), _config(schema=schema), build_model=models, progress=no_progress
    )
    assert result.valid is True and result.data == {"total": 5}


async def test_auto_picks_pages_above_the_cut_off() -> None:
    big = _doc(2) + "\n" + "x" * 210_000
    models = _ByName(['{"a": 1}'])
    result = await run_extraction(
        big, _config(mode="auto"), build_model=models, progress=no_progress
    )
    assert result.mode == "pages"


async def test_a_failing_batch_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    models = _ByName(['{"ok": 1}'], fail_pages={3})
    with caplog.at_level("WARNING", logger="src.extraction.runner"):
        await run_extraction(_doc(4), _config(), build_model=models, progress=no_progress)
    messages = [r.getMessage() for r in caplog.records]
    assert any("pages 3\u20134" in m and "failed" in m for m in messages)


class _StatusError(Exception):
    def __init__(self, status_code: int, message: str = "boom") -> None:
        super().__init__(message)
        self.status_code = status_code


class _Scripted:
    """A reader that plays one scripted outcome per call (an exception or a reply text)."""

    def __init__(self, outcomes: list[Any], *, stop: str = "end_turn") -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.stop = stop
        self.assembler = ScriptedModel(['{"merged": true}'])

    def __call__(self, name: str) -> Any:
        return self.assembler if name == "assemble" else self

    async def ainvoke(self, messages: Any, *_a: Any, **_kw: Any) -> AIMessage:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        stop = "max_tokens" if outcome == "CUT" else self.stop
        return AIMessage(
            content=[{"type": "text", "text": "{}" if outcome == "CUT" else outcome}],
            response_metadata={"stop_reason": stop},
        )


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "RETRY_WAIT_SECONDS", 0)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_a_non_transient_error_fails_at_once_with_the_reason(status: int) -> None:
    models = _Scripted([_StatusError(status, "key revoked")] * 4)
    with pytest.raises(ExtractionFailed, match=r"the model call failed: _StatusError: key revoked"):
        await run_extraction(
            _doc(2), _config(pages_per_batch=1), build_model=models, progress=no_progress
        )
    assert models.calls <= 2  # no second attempt per batch


async def test_a_cut_off_batch_is_not_retried_and_is_skipped() -> None:
    models = _Scripted(["CUT", '{"ok": 1}'])
    result = await run_extraction(
        _doc(2), _config(pages_per_batch=1, concurrency=1), build_model=models, progress=no_progress
    )
    assert models.calls == 2  # one per batch, no retry of the cut-off one
    assert any("too long; try fewer pages per batch" in w for w in result.warnings)


@pytest.mark.parametrize("status", [429, 529])
async def test_busy_provider_is_waited_for_and_retried_once(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(runner.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(runner, "RETRY_WAIT_SECONDS", 2)
    models = _Scripted([_StatusError(status), '{"ok": 1}'])
    result = await run_extraction(
        _doc(1), _config(pages_per_batch=1), build_model=models, progress=no_progress
    )
    assert waits == [2] and models.calls == 2 and result.pages_read == 1


async def test_connection_errors_are_waited_for_and_retried() -> None:
    models = _Scripted([ConnectionError("reset"), '{"ok": 1}'])
    result = await run_extraction(
        _doc(1), _config(pages_per_batch=1), build_model=models, progress=no_progress
    )
    assert models.calls == 2 and result.pages_read == 1


async def test_when_every_batch_fails_the_last_error_is_named() -> None:
    models = _Scripted([RuntimeError("provider error")] * 2)
    with pytest.raises(ExtractionFailed, match=r"last error: RuntimeError: provider error"):
        await run_extraction(
            _doc(1), _config(pages_per_batch=1), build_model=models, progress=no_progress
        )


async def test_a_skipped_batch_makes_the_result_invalid() -> None:
    models = _ByName(['{"ok": 1}'], fail_pages={3})
    result = await run_extraction(_doc(4), _config(), build_model=models, progress=no_progress)
    assert result.valid is False and result.pages_read < result.pages_total
    assert any("pages 3\u20134 could not be read" in e["message"] for e in result.errors)
    assert result.as_output()["valid"] is False
