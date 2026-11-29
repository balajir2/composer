import { apiFetch } from "./client";
import type { components } from "./generated/schema";

export type InsightsResponse = components["schemas"]["InsightsResponse"];
export type InsightsRange = "24h" | "7d" | "30d" | "90d";
export const INSIGHTS_RANGES: InsightsRange[] = ["24h", "7d", "30d", "90d"];

export async function getInsights(params: {
  range: InsightsRange;
  mine?: boolean;
}): Promise<InsightsResponse> {
  const q = new URLSearchParams({ range: params.range });
  if (params.mine) q.set("mine", "true");
  return apiFetch<InsightsResponse>(`/insights?${q.toString()}`);
}
