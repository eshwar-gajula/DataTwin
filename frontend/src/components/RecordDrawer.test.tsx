import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ComparisonRecord } from "../types";
import { RecordDrawer } from "./RecordDrawer";

const record: ComparisonRecord = {
  record_id: "rec_test0001",
  status: "modified",
  key: { id: "00123" },
  row_numbers: { a: 1, b: 1 },
  changed_columns: ["name"],
  changes: [{ column: "name", column_b: "name", change_type: "value_changed", old_value: "Ravi", new_value: "Ravi K", comparison_policy: { trim_whitespace: true } }],
  values_a: { id: "00123", name: "Ravi", note: "" },
  values_b: { id: "00123", name: "Ravi K", note: null },
};

describe("RecordDrawer", () => {
  it("confirms decisions with an idempotency key", async () => {
    const user = userEvent.setup();
    const onDecide = vi.fn().mockResolvedValue(undefined);
    render(<RecordDrawer record={record} onClose={vi.fn()} onDecide={onDecide} saving={false} />);
    await user.click(screen.getByRole("button", { name: /Accept new/ }));
    await user.click(screen.getByRole("button", { name: "Confirm decision" }));
    await waitFor(() => expect(onDecide).toHaveBeenCalledWith(expect.objectContaining({ record_id: record.record_id, decision: "accept_new", idempotency_key: expect.any(String) })));
  });

  it("distinguishes null and empty source values", () => {
    const unpaired: ComparisonRecord = {
      ...record,
      status: "added",
      key: { id: "00123" },
      row_numbers: { a: 0, b: 2 },
      changed_columns: [],
      changes: [],
      values_a: { note: "" },
      values_b: { note: null },
    };
    render(<RecordDrawer record={unpaired} onClose={vi.fn()} onDecide={vi.fn()} saving={false} />);
    expect(screen.getByText("Empty string")).toBeInTheDocument();
    expect(screen.getByText("Null")).toBeInTheDocument();
  });

  it("allows field-by-field merge only after every changed field is selected", async () => {
    const onDecide = vi.fn().mockResolvedValue(undefined);
    render(<RecordDrawer record={record} onClose={vi.fn()} onDecide={onDecide} saving={false} />);
    const merge = screen.getByRole("button", { name: /Save merged values/ });
    expect(merge).toBeDisabled();
    fireEvent.click(screen.getByLabelText("New"));
    expect(merge).toBeEnabled();
  });
});
