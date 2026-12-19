import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import type { ComparisonConfig, Dataset } from "../types";
import { ComparisonSetup } from "../features/ComparisonSetup";

const dataset = (id: string, name: string): Dataset => ({
  id,
  filename: `${id}.csv`,
  format: "csv",
  sha256: "a".repeat(64),
  size_bytes: 20,
  row_count: 1,
  column_count: 2,
  schema: { columns: [
    { name: "id", inferred_type: "text", null_count: 0, empty_count: 0, examples: ["1"] },
    { name, inferred_type: "text", null_count: 0, empty_count: 0, examples: ["A"] },
  ] },
  created_at: "2026-10-29T00:00:00Z",
});

const config: ComparisonConfig = {
  config_version: 1,
  matching: { mode: "unique_key", key_columns: [], column_mapping: {} },
  normalization: { trim_whitespace: true, case_insensitive_columns: [], null_equals_empty: false, unicode_normalization: "NFC", column_types: {}, date_formats: {}, timezone_policy: "preserve", decimal_places: {} },
  comparison: { included_columns: [], ignore_columns: [], numeric_tolerances: {}, detect_exact_duplicates: true, detect_duplicate_keys: true, fuzzy_matching: false },
  fuzzy: { blocking_columns: [], candidate_columns: [], score_threshold: 90, ambiguity_margin: 5, candidate_limit: 5, max_block_size: 100, max_total_comparisons: 250000 },
};

function Harness({ initialConfig = config, onPreflight = vi.fn(), onConfig = vi.fn() }: { initialConfig?: ComparisonConfig; onPreflight?: () => void; onConfig?: (next: ComparisonConfig) => void }) {
  const [currentConfig, setCurrentConfig] = useState(initialConfig);
  return <ComparisonSetup datasetA={dataset("a", "name")} datasetB={dataset("b", "display_name")} config={currentConfig} profiles={[]} preflight={null} busy={false} onConfig={(next) => { setCurrentConfig(next); onConfig(next); }} onPreflight={onPreflight} onCompare={vi.fn()} onSaveProfile={vi.fn()} onLoadProfile={vi.fn()} />;
}

describe("ComparisonSetup", () => {
  it("lets the user choose a key and check the preflight", () => {
    const onConfig = vi.fn();
    const onPreflight = vi.fn();
    render(<Harness onConfig={onConfig} onPreflight={onPreflight} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Use id as a matching key" }));
    expect(onConfig).toHaveBeenCalledWith(expect.objectContaining({ matching: expect.objectContaining({ key_columns: ["id"] }) }));
    fireEvent.click(screen.getByRole("button", { name: "Check matching keys" }));
    expect(onPreflight).toHaveBeenCalledOnce();
  });

  it("requires a configured date format before a date comparison can run", () => {
    const dateConfig = { ...config, matching: { ...config.matching, key_columns: ["id"] } };
    render(<Harness initialConfig={dateConfig} />);
    fireEvent.click(screen.getByText("Advanced field rules"));
    fireEvent.change(screen.getByLabelText("Comparison type for name"), { target: { value: "date" } });
    expect(screen.getByLabelText("Strict date format for name")).toBeInTheDocument();
    expect(screen.getByLabelText("Strict date format for name")).toHaveAttribute("placeholder", "%Y-%m-%d");
  });

  it("requires explicit blocking and candidate fields for fuzzy suggestions", () => {
    const fuzzyConfig = {
      ...config,
      matching: { ...config.matching, key_columns: ["id"] },
    };
    render(<Harness initialConfig={fuzzyConfig} />);
    fireEvent.click(screen.getByText("Advanced field rules"));
    fireEvent.click(screen.getByRole("checkbox", { name: /Suggest possible matches/ }));
    const preflight = screen.getByRole("button", { name: "Check matching keys" });
    expect(preflight).toBeDisabled();

    within(screen.getByRole("group", { name: "Exact blocking fields" })).getByLabelText("id").click();
    within(screen.getByRole("group", { name: "Candidate fields" })).getByLabelText("id").click();
    expect(preflight).toBeEnabled();
  });
});
