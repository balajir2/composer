import re

from src.documents.content import get_store

_PATTERNS = {
    "anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "openai key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "google api key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "aws key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "db url with password": re.compile(
        r"postgres(?:ql)?://[^:\s/]+:(?!\*|<|\$\{|password@)[^@\s]{6,}@[^\s]*neon\.tech"
    ),
}


def test_no_listed_document_contains_a_secret() -> None:
    hits = [
        f"{p.file}: {name}"
        for p in get_store().pages.values()
        for name, rx in _PATTERNS.items()
        if rx.search(p.markdown)
    ]
    assert hits == []
