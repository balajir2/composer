import type { components } from "@/lib/api/generated/schema";

/** A non-blocking problem the server reports on a saved canvas (it saves, but cannot run yet). */
export type WorkflowWarning = components["schemas"]["WorkflowWarning"];

/**
 * Fallback for a warning that does not say whether it blocks: codes the server also
 * enforces at run, publish and resume (a canvas with one saves but cannot run yet). The
 * server marks each warning `blocking` or not; `extract_config` can be either. Other codes
 * only advise: `unknown_variable`, `join_lane_escapes` (a parallel path can finish without
 * reaching a step that waits for it, which then does not run) and `loop_repeats` (a step
 * or End that a loop reaches once per iteration).
 */
const BLOCKING_CODES: ReadonlySet<WorkflowWarning["code"]> = new Set([
  "missing_branch",
  "join_mixed_inputs",
]);

export function blocksRun(warning: WorkflowWarning): boolean {
  return warning.blocking ?? BLOCKING_CODES.has(warning.code);
}

/** Messages per node id, for badging the offending node on the canvas. */
export function warningsByNode(
  warnings: readonly WorkflowWarning[] | undefined
): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const w of warnings ?? []) {
    (out[w.nodeId] ??= []).push(w.message);
  }
  return out;
}
