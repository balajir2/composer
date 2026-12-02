"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import GithubSlugger from "github-slugger";
import MiniSearch from "minisearch";
import { getSearchIndex, type SearchEntry } from "@/lib/api/documents";

/** One run of snippet text; `match` runs are rendered inside `<mark>`. */
export type SnippetPart = { text: string; match: boolean };

export type SearchHit = {
  slug: string;
  title: string;
  section: string;
  /** The first heading (below the page title) that contains a matched term. */
  heading?: string;
  /** The rendered id of `heading`, as github-slugger numbers it on the page. */
  anchor?: string;
  snippet: SnippetPart[];
};

const MAX_RESULTS = 20;
const SNIPPET_RADIUS = 40;

/** What the index holds: `headings` is searchable text, `headingList` the stored ordered array. */
type IndexDoc = Omit<SearchEntry, "headings"> & { headings: string; headingList: string[] };
export type DocsIndex = MiniSearch<IndexDoc>;

export function buildSearchIndex(entries: SearchEntry[]): DocsIndex {
  const index = new MiniSearch<IndexDoc>({
    idField: "slug",
    // No word segmentation, so CJK text is one long token and only matches as a prefix.
    // The default tokenizer keeps symbols such as < > $ + inside words; split on anything else.
    tokenize: (text) => text.split(/[^\p{L}\p{N}_]+/u).filter(Boolean),
    fields: ["title", "headings", "text"],
    storeFields: ["slug", "title", "section", "headingList", "text"],
    searchOptions: { boost: { title: 3, headings: 2 }, prefix: true, fuzzy: 0.2 },
  });
  index.addAll(
    entries.map((e) => ({ ...e, headings: e.headings.join(" "), headingList: e.headings }))
  );
  return index;
}

function buildSnippet(text: string, terms: string[]): SnippetPart[] {
  const lower = text.toLowerCase();
  let at = -1;
  let len = 0;
  for (const term of terms) {
    const i = lower.indexOf(term);
    if (i !== -1 && (at === -1 || i < at)) {
      at = i;
      len = term.length;
    }
  }
  if (at === -1) {
    const head = text.slice(0, SNIPPET_RADIUS * 2);
    return head ? [{ text: head + (text.length > head.length ? "…" : ""), match: false }] : [];
  }
  const from = Math.max(0, at - SNIPPET_RADIUS);
  const to = Math.min(text.length, at + len + SNIPPET_RADIUS);
  const parts: SnippetPart[] = [
    { text: (from > 0 ? "…" : "") + text.slice(from, at), match: false },
    { text: text.slice(at, at + len), match: true },
    { text: text.slice(at + len, to) + (to < text.length ? "…" : ""), match: false },
  ];
  return parts.filter((p) => p.text !== "");
}

function findHeading(
  title: string,
  headings: string[],
  terms: string[]
): { heading: string; anchor: string } | undefined {
  // Ids are numbered by running one slugger over every heading in order, H1 included.
  const slugger = new GithubSlugger();
  const ids = headings.map((h) => slugger.slug(h));
  for (let i = 0; i < headings.length; i++) {
    const heading = headings[i] ?? "";
    if (i === 0 && heading === title) continue; // the page's own H1
    const lower = heading.toLowerCase();
    if (terms.some((t) => lower.includes(t))) return { heading, anchor: ids[i] ?? "" };
  }
  return undefined;
}

export function searchDocs(index: DocsIndex, query: string): SearchHit[] {
  if (!query.trim()) return [];
  return index
    .search(query)
    .slice(0, MAX_RESULTS)
    .map((r) => {
      const title = r.title as string;
      const headings = (r.headingList as string[] | undefined) ?? [];
      const terms = (r.terms as string[]).map((t) => t.toLowerCase());
      return {
        slug: r.slug as string,
        title,
        section: r.section as string,
        ...findHeading(title, headings, terms),
        snippet: buildSnippet((r.text as string | undefined) ?? "", terms),
      };
    });
}

/** Shared by the hook and by the search button's prefetch so both use the same cache entry. */
export const docsSearchIndexQuery = {
  queryKey: ["docs-search-index"],
  queryFn: () => getSearchIndex(),
  staleTime: Infinity,
  gcTime: Infinity,
} as const;

/** Loads the index once per session and builds the MiniSearch instance once per data version. */
export function useDocsSearchIndex(enabled: boolean) {
  const query = useQuery({ ...docsSearchIndexQuery, enabled });
  const index = useMemo(() => (query.data ? buildSearchIndex(query.data) : null), [query.data]);
  return {
    index,
    isError: query.isError,
    isLoading: !index && !query.isError,
    retry: () => void query.refetch(),
  };
}
