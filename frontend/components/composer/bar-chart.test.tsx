import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { BarChart } from "./bar-chart";

const series = [
  { key: "completed", label: "Completed", className: "fill-emerald-500" },
  { key: "failed", label: "Failed", className: "fill-red-500" },
];

describe("BarChart", () => {
  it("renders one labelled bar per day with its totals", () => {
    render(
      <BarChart
        series={series}
        bars={[
          { label: "Nov 27", values: { completed: 3, failed: 1 } },
          { label: "Nov 28", values: { completed: 0, failed: 2 } },
        ]}
      />
    );
    expect(screen.getByRole("img", { name: /Nov 27: Completed 3, Failed 1/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Nov 28: Completed 0, Failed 2/ })).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });

  it("says so when every value is zero", () => {
    render(<BarChart series={series} bars={[{ label: "Nov 27", values: {} }]} />);
    expect(screen.getByText("No data in this period")).toBeInTheDocument();
  });
});
