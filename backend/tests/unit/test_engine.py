from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from datatwin.engine import canonical_scalar, compare_frames, preflight
from datatwin.errors import DataTwinError
from datatwin.schemas import ComparisonConfig


class Sink:
    def __init__(self) -> None:
        self.records: dict[str, list[dict[str, object]]] = {}

    def add(self, category: str, record: dict[str, object]) -> None:
        self.records.setdefault(category, []).append(record)


def config(
    *,
    keys: list[str] | None = None,
    mapping: dict[str, str] | None = None,
    normalization: dict[str, object] | None = None,
    options: dict[str, object] | None = None,
    fuzzy: dict[str, object] | None = None,
) -> ComparisonConfig:
    return ComparisonConfig.model_validate(
        {
            "matching": {
                "mode": "unique_key",
                "key_columns": keys or ["id"],
                "column_mapping": mapping or {},
            },
            "normalization": normalization or {},
            "comparison": options or {},
            "fuzzy": fuzzy or {},
        }
    )


def run(
    a: list[dict[str, object]], b: list[dict[str, object]], cfg: ComparisonConfig | None = None
):
    frame_a = pd.DataFrame(a, columns=list(a[0]) if a else ["id"], dtype=object)
    frame_b = pd.DataFrame(b, columns=list(b[0]) if b else ["id"], dtype=object)
    sink = Sink()
    summary = compare_frames(
        frame_a, frame_b, cfg or config(), sink, dataset_a_id="a", dataset_b_id="b"
    )
    return summary, sink.records


def test_added_removed_modified_unchanged_and_schema_accounting() -> None:
    summary, records = run(
        [{"id": "1", "name": "Ada"}, {"id": "2", "name": "Bo"}],
        [{"id": "1", "name": "Ada Lovelace"}, {"id": "3", "name": "Cy"}],
    )
    assert summary["counts"] == {
        "dataset_a_rows": 2,
        "dataset_b_rows": 2,
        "added": 1,
        "removed": 1,
        "matched": 1,
        "modified": 1,
        "unchanged": 0,
        "ambiguous_a": 0,
        "ambiguous_b": 0,
        "ambiguous": 0,
        "duplicate_groups": 0,
    }
    assert records["modified"][0]["changes"][0]["old_value"] == "Ada"
    assert records["modified"][0]["changes"][0]["new_value"] == "Ada Lovelace"
    assert len(records["added"]) == len(records["removed"]) == 1


def test_composite_keys_are_unambiguous_and_type_aware() -> None:
    cfg = config(keys=["department", "id"])
    summary, records = run(
        [{"department": "A|B", "id": "001", "name": "old"}],
        [{"department": "A", "id": "B|001", "name": "new"}],
        cfg,
    )
    assert summary["counts"]["matched"] == 0
    assert summary["counts"]["added"] == summary["counts"]["removed"] == 1
    assert canonical_scalar("001", "id", config()) != canonical_scalar(1, "id", config())
    assert len(records["added"]) == 1


def test_column_mapping_matches_renamed_fields() -> None:
    cfg = config(mapping={"id": "record_id", "name": "display_name"})
    summary, records = run(
        [{"id": "42", "name": "Ravi"}],
        [{"record_id": "42", "display_name": "Ravi"}],
        cfg,
    )
    assert summary["counts"]["unchanged"] == 1
    assert summary["schema_differences"]["mapped"] == [
        {"a": "id", "b": "record_id"},
        {"a": "name", "b": "display_name"},
    ]
    assert records["unchanged"][0]["row_numbers"] == {"a": 1, "b": 1}


def test_trim_casefold_unicode_and_null_empty_are_explicit() -> None:
    trim_case = config(
        normalization={"trim_whitespace": True, "case_insensitive_columns": ["name"]}
    )
    summary, _ = run([{"id": "1", "name": " Café "}], [{"id": "1", "name": "café"}], trim_case)
    assert summary["counts"]["unchanged"] == 1

    ordinary = config()
    summary, _ = run([{"id": "1", "name": ""}], [{"id": "1", "name": None}], ordinary)
    assert summary["counts"]["modified"] == 1
    equal_empty = config(normalization={"null_equals_empty": True})
    summary, _ = run([{"id": "1", "name": ""}], [{"id": "1", "name": None}], equal_empty)
    assert summary["counts"]["unchanged"] == 1


def test_null_and_duplicate_keys_are_ambiguous_never_added_or_removed() -> None:
    summary, records = run(
        [{"id": None, "value": "a"}, {"id": "dup", "value": "x"}, {"id": "dup", "value": "x"}],
        [{"id": None, "value": "a"}, {"id": "dup", "value": "x"}],
    )
    counts = summary["counts"]
    assert counts["added"] == counts["removed"] == counts["matched"] == 0
    assert counts["ambiguous_a"] == 3
    assert counts["ambiguous_b"] == 2
    assert counts["duplicate_groups"] == 2
    assert len(records["ambiguous"]) == 5
    groups = records["duplicates"]
    assert {group["group_type"] for group in groups} == {"duplicate_key", "exact_row"}


def test_preflight_reports_null_duplicate_and_schema_warnings() -> None:
    result = preflight(
        pd.DataFrame(
            [{"id": "x", "left": 1}, {"id": "x", "left": 2}, {"id": None, "left": 3}], dtype=object
        ),
        pd.DataFrame(
            [{"record_id": "x", "right": 1}, {"record_id": None, "right": 2}], dtype=object
        ),
        config(mapping={"id": "record_id"}),
    )
    codes = {warning["code"] for warning in result["warnings"]}
    assert codes == {"DUPLICATE_KEYS_A", "NULL_KEYS", "SCHEMA_DIFFERENCE"}
    assert result["null_key_rows_a"] == 1


def test_fuzzy_candidates_are_bounded_suggestions_and_never_automatic_matches() -> None:
    cfg = config(
        options={"fuzzy_matching": True},
        fuzzy={
            "blocking_columns": ["region"],
            "candidate_columns": ["name"],
            "score_threshold": 75,
        },
    )
    frame_a = pd.DataFrame([{"id": "old-1", "name": "Ravi K", "region": "west"}], dtype=object)
    frame_b = pd.DataFrame([{"id": "new-1", "name": "Ravi", "region": "west"}], dtype=object)
    result = preflight(frame_a, frame_b, cfg)
    assert "FUZZY_REVIEW_ONLY" in {warning["code"] for warning in result["warnings"]}

    sink = Sink()
    summary = compare_frames(frame_a, frame_b, cfg, sink, dataset_a_id="a", dataset_b_id="b")
    assert summary["counts"]["added"] == summary["counts"]["removed"] == 0
    assert summary["counts"]["matched"] == 0
    assert summary["counts"]["ambiguous_a"] == summary["counts"]["ambiguous_b"] == 1
    assert summary["fuzzy_matching"]["candidate_groups"] == 1
    suggestion = sink.records["ambiguous"][0]
    assert suggestion["reason"] == "fuzzy_candidate"
    assert suggestion["candidate_matches"][0]["score"] == 80
    assert suggestion["candidate_matches"][0]["reason"] == "unique_blocked_candidate"


def test_fuzzy_competition_and_block_limits_are_reported() -> None:
    competing = config(
        options={"fuzzy_matching": True},
        fuzzy={
            "blocking_columns": ["region"],
            "candidate_columns": ["name"],
            "score_threshold": 55,
            "ambiguity_margin": 5,
        },
    )
    summary, records = run(
        [
            {"id": "old-1", "name": "Ravi K", "region": "west"},
            {"id": "old-2", "name": "Ravi Kumar", "region": "west"},
        ],
        [{"id": "new-1", "name": "Ravi", "region": "west"}],
        competing,
    )
    assert summary["fuzzy_matching"]["candidate_groups"] == 1
    assert summary["fuzzy_matching"]["ambiguous_rows_a"] == 2
    assert summary["fuzzy_matching"]["ambiguous_rows_b"] == 1
    assert records["ambiguous"][0]["reason"] == "fuzzy_competing_candidates"
    assert len(records["ambiguous"][0]["candidate_matches"]) == 2

    truncated = config(
        options={"fuzzy_matching": True},
        fuzzy={
            "blocking_columns": ["region"],
            "candidate_columns": ["name"],
            "score_threshold": 55,
            "candidate_limit": 1,
        },
    )
    summary, records = run(
        [{"id": "old-1", "name": "Ravi", "region": "west"}],
        [
            {"id": "new-1", "name": "Ravi K", "region": "west"},
            {"id": "new-2", "name": "Ravi J", "region": "west"},
        ],
        truncated,
    )
    suggestion = records["ambiguous"][0]
    assert summary["counts"]["ambiguous_a"] == 1
    assert summary["counts"]["ambiguous_b"] == 2
    assert suggestion["candidate_match_count"] == 2
    assert suggestion["candidates_truncated"] is True
    assert len(suggestion["candidate_matches"]) == 1

    bounded = config(
        options={"fuzzy_matching": True},
        fuzzy={
            "blocking_columns": ["region"],
            "candidate_columns": ["name"],
            "max_total_comparisons": 1,
        },
    )
    summary, records = run(
        [
            {"id": "old-1", "name": "Ravi K", "region": "west"},
            {"id": "old-2", "name": "Ravi J", "region": "west"},
        ],
        [
            {"id": "new-1", "name": "Ravi", "region": "west"},
            {"id": "new-2", "name": "Ravindra", "region": "west"},
        ],
        bounded,
    )
    assert summary["counts"]["removed"] == summary["counts"]["added"] == 2
    assert summary["fuzzy_matching"]["skipped_blocks"] == 1
    assert "ambiguous" not in records


def test_fuzzy_matching_requires_blocking_and_candidate_fields() -> None:
    with pytest.raises(ValueError, match="blocking field"):
        ComparisonConfig.model_validate(
            {
                "matching": {"mode": "unique_key", "key_columns": ["id"]},
                "comparison": {"fuzzy_matching": True},
            }
        )


def test_decimal_tolerance_and_explicit_precision() -> None:
    cfg = config(
        normalization={"column_types": {"amount": "decimal"}, "decimal_places": {"amount": 2}},
        options={"numeric_tolerances": {"amount": {"absolute": "0.01", "relative": "0"}}},
    )
    summary, records = run(
        [{"id": "1", "amount": "12.345"}], [{"id": "1", "amount": "12.350"}], cfg
    )
    assert summary["counts"]["unchanged"] == 1
    assert records["unchanged"][0]["changed_columns"] == []

    cfg = config(normalization={"column_types": {"amount": "decimal"}})
    with pytest.raises(DataTwinError, match="cannot be parsed as a decimal"):
        run([{"id": "1", "amount": "twelve"}], [{"id": "1", "amount": "12"}], cfg)


def test_date_parsing_is_strict_and_timezone_policy_is_explicit() -> None:
    cfg = config(
        normalization={"column_types": {"when": "date"}, "date_formats": {"when": "%d/%m/%Y"}}
    )
    summary, _ = run([{"id": "1", "when": "03/04/2026"}], [{"id": "1", "when": "03/04/2026"}], cfg)
    assert summary["counts"]["unchanged"] == 1
    with pytest.raises(DataTwinError, match="exact match"):
        run([{"id": "1", "when": "3/4/2026"}], [{"id": "1", "when": "03/04/2026"}], cfg)
    assert canonical_scalar(datetime.fromisoformat("2026-01-01T00:00:00+00:00"), "when", config())


def test_ignored_and_included_columns_are_visible_and_applied() -> None:
    cfg = config(options={"included_columns": ["id", "name"], "ignore_columns": []})
    summary, _ = run(
        [{"id": "1", "name": "A", "private": "old"}],
        [{"id": "1", "name": "A", "private": "new"}],
        cfg,
    )
    assert summary["counts"]["unchanged"] == 1
    assert summary["included_columns"] == ["id", "name"]


@settings(max_examples=35, deadline=None)
@given(st.lists(st.integers(min_value=0, max_value=10**6), unique=True, max_size=30))
def test_self_comparison_and_input_reordering_are_stable(ids: list[int]) -> None:
    rows = [{"id": str(value), "value": f"v-{value}"} for value in ids]
    summary, _ = run(rows, rows)
    assert summary["counts"]["modified"] == 0
    assert summary["counts"]["added"] == summary["counts"]["removed"] == 0
    forward, left = run(rows, list(reversed(rows)))
    reverse, right = run(list(reversed(rows)), rows)
    assert forward["counts"] == reverse["counts"]
    assert {item["record_id"] for item in left.get("unchanged", [])} == {
        item["record_id"] for item in right.get("unchanged", [])
    }


@settings(max_examples=25, deadline=None)
@given(st.integers(min_value=0, max_value=10**8))
def test_one_new_unique_key_is_exactly_one_addition(new_id: int) -> None:
    original = [{"id": "base", "value": "x"}]
    summary, records = run(original, [*original, {"id": str(new_id), "value": "new"}])
    assert summary["counts"]["added"] == 1
    assert records["added"][0]["key"]["id"] == str(new_id)


@settings(max_examples=25, deadline=None)
@given(st.text(min_size=1, max_size=30))
def test_one_changed_value_produces_a_single_field_change(value: str) -> None:
    summary, records = run([{"id": "stable", "value": "old"}], [{"id": "stable", "value": value}])
    if value == "old":
        assert summary["counts"]["unchanged"] == 1
    else:
        assert summary["counts"]["modified"] == 1
        assert records["modified"][0]["changed_columns"] == ["value"]
