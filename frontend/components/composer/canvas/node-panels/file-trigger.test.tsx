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
