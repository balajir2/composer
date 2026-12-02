import { apiFetch } from "./client";
import type { components } from "./generated/schema";

type Schemas = components["schemas"];

export type DocumentsNav = Schemas["DocumentsNav"];
export type NavSection = Schemas["NavSection"];
export type NavPage = Schemas["NavPage"];
export type DocumentPage = Schemas["DocumentPageResponse"];
export type DocHeading = Schemas["HeadingOut"];
export type SearchEntry = Schemas["SearchEntry"];
export type StepSummary = Schemas["StepSummary"];
export type StepReference = Schemas["StepReference"];
export type WorkflowDoc = Schemas["WorkflowDoc"];
export type WorkflowDocItem = Schemas["WorkflowDocItem"];
export type WorkflowDocList = Schemas["WorkflowDocList"];

export const getDocumentsNav = () => apiFetch<DocumentsNav>("/documents");

/** `slug` is a manifest slug such as `manuals/getting-started`; its slash is a path separator. */
export const getDocumentPage = (slug: string) =>
  apiFetch<DocumentPage>(`/documents/page/${slug.split("/").map(encodeURIComponent).join("/")}`);

export const getSearchIndex = () => apiFetch<SearchEntry[]>("/documents/search-index");

export const getSteps = () => apiFetch<StepSummary[]>("/documents/steps");

export const getStep = (type: string) =>
  apiFetch<StepReference>(`/documents/steps/${encodeURIComponent(type)}`);

export function listWorkflowDocs(params: { limit?: number; offset?: number } = {}) {
  const q = new URLSearchParams();
  if (params.limit !== undefined) q.set("limit", String(params.limit));
  if (params.offset !== undefined) q.set("offset", String(params.offset));
  const qs = q.toString();
  return apiFetch<WorkflowDocList>(`/documents/workflows${qs ? `?${qs}` : ""}`);
}

export const getWorkflowDoc = (id: string) =>
  apiFetch<WorkflowDoc>(`/documents/workflows/${encodeURIComponent(id)}`);
