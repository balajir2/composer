import type { components } from "@/lib/api/generated/schema";

export type PageLinkType = components["schemas"]["PageLink"];

export type Crumb = { label: string; href?: string };
