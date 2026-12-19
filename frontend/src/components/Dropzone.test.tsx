import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Dataset } from "../types";
import { Dropzone } from "./Dropzone";

vi.mock("../api/client", () => ({
  api: {
    preview: vi.fn().mockResolvedValue({
      rows: [{ row_number: 1, values: { id: "00123", name: "Ravi" } }],
      total_rows: 1,
    }),
  },
}));

const dataset: Dataset = {
  id: "00000000-0000-4000-8000-000000000001",
  filename: "baseline.csv",
  format: "csv",
  sha256: "a".repeat(64),
  size_bytes: 42,
  row_count: 1,
  column_count: 2,
  schema: {
    columns: [
      { name: "id", inferred_type: "text", null_count: 0, empty_count: 0, examples: ["00123"] },
      { name: "name", inferred_type: "text", null_count: 0, empty_count: 0, examples: ["Ravi"] },
    ],
  },
  created_at: "2026-10-29T00:00:00Z",
};

describe("Dropzone", () => {
  it("shows the bounded schema and source-row preview", async () => {
    render(<Dropzone side="a" dataset={dataset} datasets={[dataset]} busy={false} error={null} onUpload={vi.fn()} onRemove={vi.fn()} onSelect={vi.fn()} />);
    expect(await screen.findByText("00123")).toBeInTheDocument();
    expect(screen.getByText("First five source rows")).toBeInTheDocument();
  });

  it("accepts a CSV upload and can select a saved dataset", async () => {
    const user = userEvent.setup();
    const onUpload = vi.fn();
    const onSelect = vi.fn();
    const { rerender } = render(<Dropzone side="a" dataset={null} datasets={[]} busy={false} error={null} onUpload={onUpload} onRemove={vi.fn()} onSelect={onSelect} />);
    const file = new File(["id,name\n00123,Ravi\n"], "baseline.csv", { type: "text/csv" });
    await user.upload(screen.getByLabelText("Choose Previous version CSV or Excel workbook"), file);
    expect(onUpload).toHaveBeenCalledWith(file, "a");

    rerender(<Dropzone side="a" dataset={null} datasets={[dataset]} busy={false} error={null} onUpload={onUpload} onRemove={vi.fn()} onSelect={onSelect} />);
    await user.selectOptions(screen.getByLabelText("Use an uploaded dataset"), dataset.id);
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(dataset, "a"));
  });
});
