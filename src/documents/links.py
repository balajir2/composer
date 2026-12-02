"""Rewrite relative links between documents to in-app routes.

- Inline links ``[text](target)``: a listed document becomes ``/docs/<slug>#anchor``; an
  unlisted target becomes its text; external, ``mailto:`` and ``#anchor`` targets are kept.
  Link text may contain code spans and images; those are preserved (and rewritten).
- Images under ``docs/`` point at ``/documents/assets/<path>``; others become alt text.
- Reference definitions ``[ref]: target`` are rewritten the same way; a definition whose
  target is unlisted is dropped, so ``[x][ref]`` then renders as plain text.
- Fenced code blocks and standalone code spans are never touched.
"""

import posixpath
import re
from collections.abc import Mapping

from src.documents.markdown import FenceTracker

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".svg", ".webp")
_EXTERNAL = ("http:", "https:", "mailto:", "#")
# Link text may hold nested images and code spans; anything else but brackets.
_TEXT = r"(?:!\[[^\]]*\]\([^)]*\)|`[^`]*`|[^\[\]`])*"
_TOKEN = re.compile(
    r"(?P<code>(?<!`)(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`))"
    r"|(?P<link>(?P<bang>!?)\[(?P<text>" + _TEXT + r")\]\((?P<target>[^)\s]+)(?:\s+\"[^\"]*\")?\))"
)
# A reference definition: label (not a footnote), one destination token, optional title.
_DEFINITION = re.compile(
    r"^( {0,3}\[(?!\^)[^\]]+\]:[ \t]*)(<[^>\s]*>|\S+)"
    r"((?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?[ \t]*)$"
)


def _resolve(source_file: str, path: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_file), path))


def _inside_docs(resolved: str) -> bool:
    return not (resolved == ".." or resolved.startswith("../") or resolved.startswith("/"))


def _map_target(
    target: str,
    source_file: str,
    file_to_slug: Mapping[str, str],
    is_image: bool,
    images: set[str],
) -> str | None:
    """New target, or ``None`` when the target is not served (caller drops the link)."""
    if target.lower().startswith(_EXTERNAL):
        return target
    path, _, anchor = target.partition("#")
    resolved = _resolve(source_file, path)
    if not _inside_docs(resolved):
        return None
    if is_image:
        if resolved.lower().endswith(_IMAGE_EXTS):
            images.add(resolved)
            return f"/documents/assets/{resolved}"
        return None
    slug = file_to_slug.get(resolved)
    if slug is None:
        return None
    return f"/docs/{slug}#{anchor}" if anchor else f"/docs/{slug}"


def _rewrite_line(
    line: str, source_file: str, file_to_slug: Mapping[str, str], images: set[str]
) -> str:
    def replace(m: re.Match[str]) -> str:
        if m.group("code"):
            return m.group(0)
        bang, text, target = m.group("bang"), m.group("text"), m.group("target")
        if bang:
            new = _map_target(target, source_file, file_to_slug, True, images)
            return f"![{text}]({new})" if new is not None else text
        inner = _rewrite_line(text, source_file, file_to_slug, images)
        new = _map_target(target, source_file, file_to_slug, False, images)
        return f"[{inner}]({new})" if new is not None else inner

    return _TOKEN.sub(replace, line)


def rewrite_links_collect(
    markdown: str, source_file: str, file_to_slug: Mapping[str, str]
) -> tuple[str, set[str]]:
    """Rewrite links; also return the docs-relative image paths the page references."""
    images: set[str] = set()
    out: list[str] = []
    tracker = FenceTracker()
    for line in markdown.split("\n"):
        if tracker.feed(line) != "text":
            out.append(line)
            continue
        d = _DEFINITION.match(line)
        dest = d.group(2).strip("<>") if d else ""
        if d and ("/" in dest or "." in dest or dest.startswith("#")):
            is_image = dest.lower().split("#")[0].endswith(_IMAGE_EXTS)
            new = _map_target(dest, source_file, file_to_slug, is_image, images)
            if new is not None:
                out.append(f"{d.group(1)}{new}{d.group(3)}")
            continue
        out.append(_rewrite_line(line, source_file, file_to_slug, images))
    return "\n".join(out), images


def rewrite_links(markdown: str, source_file: str, file_to_slug: Mapping[str, str]) -> str:
    return rewrite_links_collect(markdown, source_file, file_to_slug)[0]
