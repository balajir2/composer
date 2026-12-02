"""No call site may pass sampling parameters to a model at call time (ADR-0042).

With langchain-anthropic 1.7, `model.ainvoke(msgs, temperature=0)` puts
`temperature` into `extra_body`, and API 2026-10-21 rejects it with a 400.
`build_chat_model` strips them at construction, but call-time kwargs bypass it.
"""

import ast
from pathlib import Path

_SRC = Path(__file__).resolve().parents[3] / "src"
_CALLS = {"invoke", "ainvoke", "bind", "with_config", "stream", "astream"}
_SAMPLING = {"temperature", "top_p", "top_k"}


def _offenders(source: str, filename: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source, filename)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _CALLS
        ):
            for kw in node.keywords:
                if kw.arg in _SAMPLING:
                    found.append(f"{filename}:{node.lineno} .{node.func.attr}({kw.arg}=...)")
    return found


def test_scanner_detects_offending_call() -> None:
    assert _offenders("await m.ainvoke(msgs, temperature=0)", "x.py")
    assert _offenders("m.bind(top_k=3)", "x.py")
    assert not _offenders("await m.ainvoke(msgs)", "x.py")


def test_no_call_time_sampling_parameters_in_src() -> None:
    offenders: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        offenders += _offenders(
            path.read_text(encoding="utf-8"), str(path.relative_to(_SRC.parent))
        )
    assert not offenders, (
        "Sampling parameters at call time are rejected by the Anthropic API (400); "
        "see ADR-0042 in docs/decisions.md. Offenders:\n" + "\n".join(offenders)
    )
