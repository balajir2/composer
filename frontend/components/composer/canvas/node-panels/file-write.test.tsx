import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
vi.mock("./google-drive-connect", () => ({ default: () => <div>drive-connect</div> }));

import FileWritePanel from "./file-write";

describe("FileWritePanel", () => {
  it("offers html as a format option and calls onChange when selected", () => {
    const onChange = vi.fn();
    render(<FileWritePanel data={{}} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("Format"), {
      target: { value: "html" },
    });
    expect(onChange).toHaveBeenCalledWith({ format: "html" });
  });

  it("defaults to md and shows the existing format options too", () => {
    render(<FileWritePanel data={{}} onChange={vi.fn()} />);
    const select = screen.getByLabelText("Format") as HTMLSelectElement;
    expect(select.value).toBe("md");
    const optionValues = Array.from(select.options).map((o) => o.value);
    expect(optionValues).toEqual(["md", "docx", "pdf", "html", "json"]);
  });

  it("explains the JSON format only when it is chosen", () => {
    const { rerender } = render(<FileWritePanel data={{}} onChange={vi.fn()} />);
    expect(screen.queryByText(/must be valid JSON/)).toBeNull();
    rerender(<FileWritePanel data={{ format: "json" }} onChange={vi.fn()} />);
    expect(screen.getByText(/must be valid JSON/)).toBeTruthy();
  });

  it("offers Google Drive and swaps the path box for the folder picker", () => {
    const onChange = vi.fn();
    const { rerender } = render(<FileWritePanel data={{}} onChange={onChange} />);
    expect(screen.getByLabelText("Destination path")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "google-drive" } });
    expect(onChange).toHaveBeenCalledWith({ provider: "google-drive" });
    rerender(<FileWritePanel data={{ provider: "google-drive" }} onChange={onChange} />);
    expect(screen.queryByLabelText("Destination path")).toBeNull();
  });
});
