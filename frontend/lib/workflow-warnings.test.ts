import { describe, it, expect } from "vitest";
import { blocksRun, warningsByNode, type WorkflowWarning } from "./workflow-warnings";

const warning = (
  code: WorkflowWarning["code"],
  nodeId: string,
  blocking = code === "missing_branch" || code === "join_mixed_inputs"
): WorkflowWarning => ({
  code,
  nodeId,
  branch: null,
  message: `${code} on ${nodeId}`,
  blocking,
});

describe("blocksRun", () => {
  it.each(["missing_branch", "join_mixed_inputs"] as const)(
    "treats %s as stopping the run",
    (code) => expect(blocksRun(warning(code, "n"))).toBe(true)
  );

  it.each(["unknown_variable", "join_lane_escapes", "loop_repeats"] as const)(
    "treats %s as advice only",
    (code) => expect(blocksRun(warning(code, "n"))).toBe(false)
  );

  it("follows the server's blocking flag, which extract_config sets either way", () => {
    expect(blocksRun(warning("extract_config", "n", true))).toBe(true);
    expect(blocksRun(warning("extract_config", "n", false))).toBe(false);
  });
});

describe("warningsByNode", () => {
  it("groups messages under the node a barrier warning names", () => {
    const grouped = warningsByNode([
      warning("join_lane_escapes", "m"),
      warning("join_lane_escapes", "j"),
      warning("join_mixed_inputs", "j"),
    ]);
    expect(grouped).toEqual({
      m: ["join_lane_escapes on m"],
      j: ["join_lane_escapes on j", "join_mixed_inputs on j"],
    });
  });
});
