import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { LoadFromFile } from "./load-from-file";

describe("LoadFromFile", () => {
  it("passes the file text to onLoad", async () => {
    const onLoad = vi.fn();
    render(<LoadFromFile accept=".md" onLoad={onLoad} label="Load notes" />);
    fireEvent.change(screen.getByLabelText("Load notes"), {
      target: { files: [new File(["hello"], "a.md")] },
    });
    await waitFor(() => expect(onLoad).toHaveBeenCalledWith("hello"));
  });

  it("refuses a file over 1 MB", async () => {
    const onLoad = vi.fn();
    render(<LoadFromFile accept=".md" onLoad={onLoad} label="Load notes" />);
    const big = new File([new Uint8Array(1024 * 1024 + 1)], "big.md");
    fireEvent.change(screen.getByLabelText("Load notes"), { target: { files: [big] } });
    expect(await screen.findByText(/over 1 MB/)).toBeInTheDocument();
    expect(onLoad).not.toHaveBeenCalled();
  });
});
