import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

vi.mock("./google-drive-connect", () => ({ default: () => <div>drive-connect</div> }));

import FileTriggerPanel from "./file-trigger";

describe("FileTriggerPanel — page markers", () => {
  it("is unchecked by default and shows the helper text", () => {
    render(<FileTriggerPanel data={{}} onChange={vi.fn()} />);
    expect(screen.getByLabelText("Keep PDF page markers")).not.toBeChecked();
    expect(screen.getByText(/=== PAGE n OF N ===/)).toBeInTheDocument();
  });

  it("writes pageMarkers on toggle", () => {
    const onChange = vi.fn();
    render(<FileTriggerPanel data={{}} onChange={onChange} />);
    fireEvent.click(screen.getByLabelText("Keep PDF page markers"));
    expect(onChange).toHaveBeenCalledWith({ pageMarkers: true });
  });

  it("reflects a saved true value and is shown for Google Drive too", () => {
    render(
      <FileTriggerPanel data={{ provider: "google-drive", pageMarkers: true }} onChange={vi.fn()} />
    );
    expect(screen.getByLabelText("Keep PDF page markers")).toBeChecked();
  });
});

describe("FileTriggerPanel file details input", () => {
  it("is offered for Google Drive only", () => {
    const { rerender } = render(<FileTriggerPanel data={{}} onChange={vi.fn()} />);
    expect(screen.queryByLabelText("File details Start input (optional)")).toBeNull();
    rerender(<FileTriggerPanel data={{ provider: "google-drive" }} onChange={vi.fn()} />);
    expect(screen.getByLabelText("File details Start input (optional)")).toBeTruthy();
  });

  it("writes fileInfoVariable, and clears it when emptied", () => {
    const onChange = vi.fn();
    render(
      <FileTriggerPanel
        data={{ provider: "google-drive", fileInfoVariable: "file" }}
        onChange={onChange}
      />
    );
    const input = screen.getByLabelText("File details Start input (optional)");
    fireEvent.change(input, { target: { value: "source" } });
    expect(onChange).toHaveBeenCalledWith({ fileInfoVariable: "source" });
    fireEvent.change(input, { target: { value: "" } });
    expect(onChange).toHaveBeenCalledWith({ fileInfoVariable: undefined });
  });
});
