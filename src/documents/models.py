"""Response models for /documents (camelCase on the wire, like the insights models)."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Camel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class NavPage(_Camel):
    slug: str
    title: str
    updated: str | None = None


class NavSection(_Camel):
    id: str
    title: str
    pages: list[NavPage]


class DocumentsNav(_Camel):
    sections: list[NavSection]


class HeadingOut(_Camel):
    level: int
    text: str
    id: str


class PageLink(_Camel):
    slug: str
    title: str


class DocumentPageResponse(_Camel):
    slug: str
    title: str
    section_id: str
    section_title: str
    markdown: str
    headings: list[HeadingOut]
    prev: PageLink | None = None
    next: PageLink | None = None
    updated: str | None = None


class SearchEntry(_Camel):
    slug: str
    title: str
    section: str
    headings: list[str]
    text: str


class WorkflowDocItem(_Camel):
    id: str
    name: str
    description: str | None = None
    status: str
    updated_at: str | None = None


class WorkflowDocList(_Camel):
    total: int
    items: list[WorkflowDocItem]
