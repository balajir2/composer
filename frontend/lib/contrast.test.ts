import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";

describe("contrastRatio", () => {
  it("is 21 for black on white", () =>
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 1));
  it("is 1 for equal colours", () => expect(contrastRatio("#777777", "#777777")).toBe(1));
  it("matches a known pair", () =>
    expect(contrastRatio("#767676", "#ffffff")).toBeCloseTo(4.54, 1));
});
