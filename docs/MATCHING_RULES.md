# Matching and comparison rules

## Keys and row accounting

Choose one or more key fields in Dataset A and map them to Dataset B fields. Keys use typed, unambiguous JSON serialization of canonical values rather than concatenated text. Exact unique-key matching is deterministic and is always applied first.

- A unique key in both datasets can be paired once.
- If a key occurs more than once on either side, every row carrying that key on either side is ambiguous. DataTwin does not select a first row or form a many-to-many join.
- A null key is ambiguous and never joins to another null key.
- Added and removed counts include only non-ambiguous unique keys that have no counterpart.
- Duplicate-key groups and exact duplicate-row groups are reported separately from row classifications. A row can appear as an ambiguity and as an exact-duplicate annotation.
- `matched = modified + unchanged`. For each side, `input rows = added or removed + matched + ambiguous rows` as applicable. The engine verifies these equations before publishing.

## Equality

Native comparison preserves types: a text identifier such as `001` stays different from integer `1`. CSV values are read as text so leading zeroes are retained. A CSV field containing the reserved token `\\N` is interpreted as null; a blank field is an empty string. Excel cell types are retained. For fields where a different interpretation is intended, select an explicit text, decimal, or date rule.

- Trimming is enabled by default. Unicode normalization is NFC by default. Case folding is opt-in per field.
- Null and empty strings are different by default. The opt-in null/empty setting equates them.
- Decimal fields use Python `Decimal`; optional precision rounds using `ROUND_HALF_UP`. Absolute and relative tolerances are inclusive and use `difference <= absolute OR difference <= relative * max(abs(old), abs(new))`.
- String dates require a configured `strptime` format and must round-trip exactly. Ambiguous dates are never inferred. Datetime cell values keep their timezone unless UTC comparison is selected.
- Ignore and include rules apply to value differences; selected key fields remain available for identity matching.
- Schema differences report unmapped, renamed, and inferred-type differences. Inferred types are advisory; key equality remains governed by the configured canonicalization.

Every modified field includes raw old/new values and the comparison policy. The source files are never changed.

## Optional fuzzy review

Fuzzy review is opt-in and runs only after exact matching. It considers rows that have a non-null, unique key on their own side but no exact counterpart. Duplicate-key and null-key rows are never fuzzy candidates.

- Select one or more blocking fields. Their normalized values must match exactly on both sides, using the configured column mapping. A null blocking value cannot enter a candidate block.
- Select candidate fields to score. Each field uses RapidFuzz's normalized string ratio after the configured type and normalization rules. Non-null field scores are averaged; a missing value on one side contributes zero, while two missing values are omitted.
- A score must meet the configured threshold. The top candidate also needs the configured margin over its next-scoring row; low-margin possibilities are still ambiguous review items.
- A candidate limit controls how many qualifying pairs are shown for each source row. Every qualifying pair still participates in ambiguity grouping and row accounting, even when the display list is truncated.
- Candidate blocks larger than the configured row limit or total comparison budget are skipped and reported. Those rows remain ordinary additions or removals, and preflight warns before the job starts.
- Fuzzy suggestions are stored as `ambiguous` records. DataTwin never changes their source values, auto-pairs them, or treats them as exact matches. The review drawer shows the score, threshold, margin, source rows, and candidate values.

Blocking fields, candidate fields, thresholds, display count, block size, and total comparison budget are saved with the comparison configuration. See the UI limits and API schema for enforced bounds. A fuzzy score is a review hint, not a probability or identity guarantee.
