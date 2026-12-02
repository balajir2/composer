"""Rewrite relative links between documents to in-app routes."""

import posixpath
import re
from collections.abc import Mapping

_LINK = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]+)(\s+\"[^\"]*\")?\)")
_FENCE = re.compile(r"^\s*(```|~~~)")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".svg", ".webp")
_EXTERNAL = ("http:", "https:", "mailto:", "#")


def _resolve(source_file: str, path: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_file), path))


def _rewrite_one(match: re.Match[str], source_file: str, file_to_slug: Mapping[str, str]) -> str:
    bang, text, target = match.group(1), match.group(2), match.group(3)
    if target.lower().startswith(_EXTERNAL):
        return match.group(0)
    path, _, anchor = target.partition("#")
    resolved = _resolve(source_file, path)
    inside_docs = not (resolved == ".." or resolved.startswith("../") or resolved.startswith("/"))
    if bang:
        if inside_docs and resolved.lower().endswith(_IMAGE_EXTS):
            return f"![{text}](/documents/assets/{resolved})"
        return text
    slug = file_to_slug.get(resolved) if inside_docs else None
    if slug is not None:
        suffix = f"#{anchor}" if anchor else ""
        return f"[{text}](/docs/{slug}{suffix})"
    return text


def _rewrite_line(line: str, source_file: str, file_to_slug: Mapping[str, str]) -> str:
    # Split on backtick spans so inline code is never touched; odd parts are code.
    parts = line.split("`")
    for i in range(0, len(parts), 2):
        parts[i] = _LINK.sub(lambda m: _rewrite_one(m, source_file, file_to_slug), parts[i])
    return "`".join(parts)


def rewrite_links(markdown: str, source_file: str, file_to_slug: Mapping[str, str]) -> str:
    out: list[str] = []
    in_fence = False
    for line in markdown.split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
        elif in_fence:
            out.append(line)
        else:
            out.append(_rewrite_line(line, source_file, file_to_slug))
    return "\n".join(out)
