export type DatasetColumn = {
  name: string;
  inferred_type: string;
  null_count: number;
  empty_count: number;
  examples: unknown[];
};

export type Dataset = {
  id: string;
  filename: string;
  format: "csv" | "xlsx";
  sha256: string;
  size_bytes: number;
  row_count: number;
  column_count: number;
  schema: {
    columns: DatasetColumn[];
    sheet_name?: string | null;
    sheet_names?: string[];
    formula_policy?: string;
  };
  created_at: string;
};

export type ComparisonConfig = {
  config_version: 1;
  matching: {
    mode: "unique_key";
    key_columns: string[];
    column_mapping: Record<string, string>;
  };
  normalization: {
    trim_whitespace: boolean;
    case_insensitive_columns: string[];
    null_equals_empty: boolean;
    unicode_normalization: "NFC" | "NFD" | "NFKC" | "NFKD" | "none";
    column_types: Record<string, "native" | "text" | "decimal" | "date">;
    date_formats: Record<string, string>;
    timezone_policy: "preserve" | "utc";
    decimal_places: Record<string, number>;
  };
  comparison: {
    included_columns: string[];
    ignore_columns: string[];
    numeric_tolerances: Record<string, { absolute: number; relative: number }>;
    detect_exact_duplicates: boolean;
    detect_duplicate_keys: true;
    fuzzy_matching: boolean;
  };
  fuzzy: {
    blocking_columns: string[];
    candidate_columns: string[];
    score_threshold: number;
    ambiguity_margin: number;
    candidate_limit: number;
    max_block_size: number;
    max_total_comparisons: number;
  };
};

export type Change = {
  column: string;
  column_b: string;
  change_type: string;
  old_value: unknown;
  new_value: unknown;
  comparison_policy: Record<string, unknown>;
};

export type ComparisonRecord = {
  record_id: string;
  status: "added" | "removed" | "modified" | "unchanged" | "ambiguous";
  reason?: string;
  side?: "a" | "b";
  key: Record<string, unknown>;
  row_numbers: Record<string, number | number[]>;
  changed_columns: string[];
  changes?: Change[];
  preview_values?: Record<string, unknown>;
  candidate_matches?: {
    row_number_a: number;
    row_number_b: number;
    key_a: Record<string, unknown>;
    key_b: Record<string, unknown>;
    score: number;
    threshold: number;
    score_margin: number;
    ambiguity_margin: number;
    matched_fields: string[];
    field_scores: Record<string, number>;
    reason: string;
    values_a: Record<string, unknown>;
    values_b: Record<string, unknown>;
  }[];
  candidate_match_count?: number;
  candidates_truncated?: boolean;
  values_a?: Record<string, unknown> | null;
  values_b?: Record<string, unknown> | null;
  decision_state?: string | null;
  decision?: {
    id: string;
    decision: string;
    comment?: string | null;
    selected_values: Record<string, unknown>;
    actor: string;
    created_at: string;
    version: number;
  } | null;
};

export type Job = {
  id: string;
  status: "queued" | "running" | "completed" | "failed" | "cancel_requested" | "cancelled" | "interrupted";
  stage: string;
  progress: number | null;
  summary?: {
    counts: Record<string, number>;
    schema_differences: Record<string, unknown>;
    ignored_columns: string[];
    included_columns: string[];
    timings_seconds: Record<string, number>;
  } | null;
  config: ComparisonConfig;
  error?: { code: string; message: string } | null;
  created_at: string;
  finished_at?: string | null;
};

export type Preflight = {
  can_compare: boolean;
  warnings: { code: string; message: string; count?: number; count_a?: number; count_b?: number; details?: Record<string, unknown> }[];
  row_count_a: number;
  row_count_b: number;
  duplicate_key_count_a: number;
  duplicate_key_count_b: number;
  duplicate_key_rows_a: number;
  duplicate_key_rows_b: number;
  null_key_rows_a: number;
  null_key_rows_b: number;
  unique_key_rows_a: number;
  unique_key_rows_b: number;
  ambiguous_duplicate_key_rows_a: number;
  ambiguous_duplicate_key_rows_b: number;
  shared_unique_keys: number;
  schema: Record<string, unknown>;
};

export type Page<T> = {
  items: T[];
  total: number;
  next_cursor: string | null;
};

export type Profile = {
  id: string;
  name: string;
  config: ComparisonConfig;
};

export type DuplicateGroup = {
  record_id: string;
  group_type: "exact_row" | "duplicate_key";
  side: "a" | "b";
  key?: Record<string, unknown>;
  fingerprint?: string;
  count: number;
  row_numbers: number[];
  locations_truncated: boolean;
  preview_values?: Record<string, unknown>;
};

