"""Small Markdown helpers: headings, anchors and plain text, with no Markdown library.

Anchor ids must equal what the frontend's rehype-slug (github-slugger) produces, so a
table-of-contents link built here lands on the rendered heading. rehype-slug slugs the
heading's *rendered* text, so :func:`rendered_text` reproduces that: code spans verbatim,
emphasis delimiters removed (an intraword ``_`` is literal), backslash escapes and HTML
entities decoded, HTML tags dropped, links and images reduced to their text.
"""

import html
import re
import unicodedata
from dataclasses import dataclass

_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_ENTITY = re.compile(r"&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")
_HTML = re.compile(r"</?[A-Za-z][^>]*>|<!--.*?-->")
_IMAGE_OR_LINK = re.compile(r"!?\[([^\[\]]*)\]\([^)]*\)")
_REF_LINK = re.compile(r"\[([^\[\]]+)\]\[[^\]]*\]")
_LITERAL_BASE = 0xE000  # private-use code points stand in for protected literal text
_LITERAL_MAX = 6400


class FenceTracker:
    """Tracks fenced code blocks line by line.

    A fence opens with 3+ backticks or tildes (up to 3 spaces of indent) and closes only
    with the same character and at least the same length.
    """

    def __init__(self) -> None:
        self._open: tuple[str, int] | None = None

    def feed(self, line: str) -> str:
        """Return ``"fence"`` for an opening or closing delimiter, ``"code"`` for a line
        inside a fence, and ``"text"`` for everything else."""
        if self._open is None:
            m = _FENCE_OPEN.match(line)
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                self._open = (m.group(1)[0], len(m.group(1)))
                return "fence"
            return "text"
        char, length = self._open
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if indent <= 3 and len(stripped) >= length and set(stripped) == {char}:
            self._open = None
            return "fence"
        return "code"


def rendered_text(inline: str) -> str:
    """The text a reader sees for one line of inline Markdown (see module docstring)."""
    literals: list[str] = []

    def protect(value: str) -> str:
        literals.append(value)
        return chr(_LITERAL_BASE + len(literals) - 1)

    s = _CODE_SPAN.sub(lambda m: protect(m.group(2)), inline)
    s = _ESCAPE.sub(lambda m: protect(m.group(1)), s)
    s = _ENTITY.sub(lambda m: protect(html.unescape(m.group(0))), s)
    s = _HTML.sub("", s)
    previous = None
    while previous != s:
        previous = s
        s = _IMAGE_OR_LINK.sub(r"\1", s)
    s = _REF_LINK.sub(r"\1", s)
    # Emphasis: only matched delimiter pairs; underscores are never delimiters intraword.
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"\1", s)
    s = re.sub(r"\*(?=\S)(.+?)(?<=\S)\*", r"\1", s)
    s = re.sub(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", r"\1", s)
    s = re.sub(r"(?<!\w)_(?=\S)(.+?)(?<=\S)_(?!\w)", r"\1", s)
    s = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"\1", s)
    out = "".join(
        literals[ord(ch) - _LITERAL_BASE]
        if _LITERAL_BASE <= ord(ch) < _LITERAL_BASE + _LITERAL_MAX
        and ord(ch) - _LITERAL_BASE < len(literals)
        else ch
        for ch in s
    )
    return out.strip()


def slugify_heading(text: str) -> str:
    """github-slugger: lowercase; keep letters, marks, numbers, connector punctuation,
    hyphens and spaces; every space becomes a hyphen."""
    out: list[str] = []
    for ch in text.lower():
        cat = unicodedata.category(ch)
        if ch == " ":
            out.append("-")
        elif ch == "-" or cat[0] in ("L", "M", "N") or cat == "Pc":
            out.append(ch)
    return "".join(out)


class Slugger:
    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def slug(self, text: str) -> str:
        base = slugify_heading(text)
        if base not in self._seen:
            self._seen[base] = 0
            return base
        self._seen[base] += 1
        candidate = f"{base}-{self._seen[base]}"
        while candidate in self._seen:
            self._seen[base] += 1
            candidate = f"{base}-{self._seen[base]}"
        self._seen[candidate] = 0
        return candidate


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    id: str


def extract_headings(markdown: str) -> list[Heading]:
    slugger = Slugger()
    tracker = FenceTracker()
    headings: list[Heading] = []
    for line in markdown.splitlines():
        if tracker.feed(line) != "text":
            continue
        m = _ATX.match(line)
        if m:
            text = rendered_text(m.group(2) or "")
            if not text:
                continue
            headings.append(Heading(len(m.group(1)), text, slugger.slug(text)))
    return headings


def plain_text(markdown: str) -> str:
    words: list[str] = []
    tracker = FenceTracker()
    for line in markdown.splitlines():
        if tracker.feed(line) == "fence":
            continue
        stripped = line.strip()
        if re.fullmatch(r"\|?[\s:|-]+\|?", stripped or "x"):
            continue
        stripped = re.sub(r"^#{1,6}\s+|^[>*+-]\s+(?:\[[ xX]\]\s+)?|^\d+[.)]\s+", "", stripped)
        stripped = rendered_text(stripped).replace("|", " ")
        if stripped:
            words.append(stripped)
    return re.sub(r"\s+", " ", " ".join(words)).strip()
