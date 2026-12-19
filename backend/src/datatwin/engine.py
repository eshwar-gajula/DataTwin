from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from time import perf_counter
from typing import Any, Protocol

import numpy as np
import pandas as pd
from rapidfuzz import fuzz

from .errors import DataTwinError
from .schemas import ComparisonConfig

Progress = Callable[[str, float | None], None]
CancelCheck = Callable[[], None]


class ResultSink(Protocol):
    def add(self, category: str, record: dict[str, Any]) -> None: ...


def _python_value(value: Any) -> Any:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def json_value(value: Any) -> Any:
    value = _python_value(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _is_empty(value: Any) -> bool:
    return isinstance(value, str) and value == ""


def _normalization_kind(column: str, config: ComparisonConfig) -> str:
    return config.normalization.column_types.get(column, "native")


def _normalize_text(value: str, column: str, config: ComparisonConfig) -> str:
    result = value.strip() if config.normalization.trim_whitespace else value
    if config.normalization.unicode_normalization != "none":
        result = unicodedata.normalize(config.normalization.unicode_normalization, result)
    if column in config.normalization.case_insensitive_columns:
        result = result.casefold()
    return result


def _decimal(value: Any, column: str) -> Decimal:
    raw = _python_value(value)
    if isinstance(raw, bool) or raw is None:
        raise DataTwinError(
            "INVALID_NUMERIC_VALUE",
            f"Column {column!r} contains a value that cannot be parsed as a decimal.",
        )
    try:
        result = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DataTwinError(
            "INVALID_NUMERIC_VALUE",
            f"Column {column!r} contains a value that cannot be parsed as a decimal. Change the column rule or correct the source data.",
        ) from exc
    if not result.is_finite():
        raise DataTwinError(
            "INVALID_NUMERIC_VALUE", f"Column {column!r} contains a non-finite decimal value."
        )
    return result


def _date_value(value: Any, column: str, config: ComparisonConfig) -> str:
    raw = _python_value(value)
    if isinstance(raw, datetime):
        parsed = raw
    elif isinstance(raw, date):
        parsed = datetime(raw.year, raw.month, raw.day)
    elif isinstance(raw, str):
        date_format = config.normalization.date_formats.get(column)
        if date_format is None:
            raise DataTwinError(
                "DATE_FORMAT_REQUIRED", f"Column {column!r} requires an explicit date format."
            )
        try:
            parsed = datetime.strptime(raw, date_format)
        except ValueError as exc:
            raise DataTwinError(
                "INVALID_DATE_VALUE",
                f"Column {column!r} contains a value that does not match its configured date format.",
            ) from exc
        if parsed.strftime(date_format) != raw:
            raise DataTwinError(
                "INVALID_DATE_VALUE",
                f"Column {column!r} contains a value that is not an exact match for its configured date format.",
            )
    else:
        raise DataTwinError(
            "INVALID_DATE_VALUE", f"Column {column!r} contains a value that is not a date."
        )
    if config.normalization.timezone_policy == "utc" and parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC)
    return parsed.isoformat()


def canonical_scalar(value: Any, column: str, config: ComparisonConfig) -> str | None:
    raw = _python_value(value)
    if raw is None or (config.normalization.null_equals_empty and _is_empty(raw)):
        return None
    kind = _normalization_kind(column, config)
    if kind == "text":
        return json.dumps(
            ["text", _normalize_text(str(raw), column, config)],
            ensure_ascii=False,
            separators=(",", ":"),
        )
    if kind == "decimal":
        number = _decimal(raw, column)
        places = config.normalization.decimal_places.get(column)
        if places is not None:
            quantum = Decimal(1).scaleb(-places)
            number = number.quantize(quantum, rounding=ROUND_HALF_UP)
        return json.dumps(["decimal", format(number.normalize(), "f")], separators=(",", ":"))
    if kind == "date":
        return json.dumps(["date", _date_value(raw, column, config)], separators=(",", ":"))
    if isinstance(raw, str):
        return json.dumps(
            ["string", _normalize_text(raw, column, config)],
            ensure_ascii=False,
            separators=(",", ":"),
        )
    if isinstance(raw, bool):
        return json.dumps(["boolean", raw], separators=(",", ":"))
    if isinstance(raw, int):
        return json.dumps(["integer", raw], separators=(",", ":"))
    if isinstance(raw, float):
        if not math.isfinite(raw):
            return json.dumps(["float", str(raw)], separators=(",", ":"))
        return json.dumps(["float", repr(raw)], separators=(",", ":"))
    if isinstance(raw, Decimal):
        return json.dumps(["decimal_native", str(raw)], separators=(",", ":"))
    if isinstance(raw, datetime):
        return json.dumps(["datetime", raw.isoformat()], separators=(",", ":"))
    if isinstance(raw, date):
        return json.dumps(["date", raw.isoformat()], separators=(",", ":"))
    return json.dumps([type(raw).__name__, str(raw)], ensure_ascii=False, separators=(",", ":"))


def _key_for_values(
    values: tuple[Any, ...], left_columns: list[str], config: ComparisonConfig
) -> str | None:
    parts: list[str] = []
    for value, column in zip(values, left_columns, strict=True):
        normalized = canonical_scalar(value, column, config)
        if normalized is None:
            return None
        parts.append(normalized)
    return json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def _row_keys(
    frame: pd.DataFrame,
    source_columns: list[str],
    rule_columns: list[str],
    config: ComparisonConfig,
    progress: Progress,
    cancel_check: CancelCheck,
    stage: str,
) -> list[str | None]:
    columns = [frame[name].tolist() for name in source_columns]
    output: list[str | None] = []
    total = len(frame)
    for index, values in enumerate(zip(*columns, strict=True)):
        if index % 8192 == 0:
            cancel_check()
            progress(stage, index / total if total else 1.0)
        output.append(_key_for_values(tuple(values), rule_columns, config))
    progress(stage, 1.0)
    return output


def _normalized_key_display(
    frame: pd.DataFrame, index: int, pairs: list[tuple[str, str]], side: str
) -> dict[str, Any]:
    return {
        a_column: json_value(frame.iloc[index][b_column if side == "b" else a_column])
        for a_column, b_column in pairs
    }


def _safe_record_id(category: str, identity: str) -> str:
    digest = hashlib.sha256(f"{category}\0{identity}".encode()).hexdigest()[:32]
    return f"rec_{digest}"


def _record_fingerprint(values: tuple[Any, ...]) -> str:
    canonical: list[list[Any]] = []
    for value in values:
        raw = _python_value(value)
        if raw is None:
            canonical.append(["null", None])
        elif isinstance(raw, str):
            canonical.append(["string", raw])
        elif isinstance(raw, bool):
            canonical.append(["boolean", raw])
        elif isinstance(raw, int):
            canonical.append(["integer", raw])
        elif isinstance(raw, float):
            canonical.append(["float", repr(raw) if math.isfinite(raw) else str(raw)])
        elif isinstance(raw, Decimal):
            canonical.append(["decimal", str(raw)])
        elif isinstance(raw, datetime):
            canonical.append(["datetime", raw.isoformat()])
        elif isinstance(raw, date):
            canonical.append(["date", raw.isoformat()])
        else:
            canonical.append([type(raw).__name__, str(raw)])
    payload = json.dumps(canonical, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _row_fingerprints(frame: pd.DataFrame, cancel_check: CancelCheck) -> list[str]:
    columns = list(frame.columns)
    values = [frame[name].tolist() for name in columns]
    fingerprints: list[str] = []
    for index, row in enumerate(zip(*values, strict=True)):
        if index % 8192 == 0:
            cancel_check()
        fingerprints.append(_record_fingerprint(tuple(row)))
    return fingerprints


def _map_columns(config: ComparisonConfig) -> dict[str, str]:
    mapping = dict(config.matching.column_mapping)
    for a_column, b_column in config.matching.resolved_pairs():
        configured = mapping.get(a_column)
        if configured is not None and configured != b_column:
            raise DataTwinError(
                "INVALID_COLUMN_MAPPING", f"Column {a_column!r} has conflicting mappings."
            )
        mapping[a_column] = b_column
    if len(set(mapping.values())) != len(mapping.values()):
        raise DataTwinError(
            "INVALID_COLUMN_MAPPING",
            "Each Dataset B column can be mapped from only one Dataset A column.",
        )
    return mapping


def _validate_config(
    frame_a: pd.DataFrame, frame_b: pd.DataFrame, config: ComparisonConfig
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], dict[str, str]]:
    columns_a = set(map(str, frame_a.columns))
    columns_b = set(map(str, frame_b.columns))
    pairs = config.matching.resolved_pairs()
    for a_column, b_column in pairs:
        if a_column not in columns_a or b_column not in columns_b:
            raise DataTwinError(
                "INVALID_MATCHING_KEY",
                "One or more matching key columns are not present in both selected datasets.",
                details={"available_a": sorted(columns_a), "available_b": sorted(columns_b)},
            )
    mapping = _map_columns(config)
    unknown_a = (
        set(mapping)
        | set(config.comparison.included_columns)
        | set(config.comparison.ignore_columns)
        | set(config.fuzzy.blocking_columns)
        | set(config.fuzzy.candidate_columns)
    ) - columns_a
    unknown_b = set(mapping.values()) - columns_b
    if unknown_a or unknown_b:
        raise DataTwinError(
            "INVALID_COLUMN_MAPPING",
            "A mapped, included, or ignored column does not exist in the selected datasets.",
            details={"unknown_a": sorted(unknown_a), "unknown_b": sorted(unknown_b)},
        )
    policy_columns = (
        set(config.normalization.case_insensitive_columns)
        | set(config.normalization.column_types)
        | set(config.normalization.date_formats)
        | set(config.normalization.decimal_places)
        | set(config.comparison.numeric_tolerances)
    )
    if policy_columns - columns_a:
        raise DataTwinError(
            "INVALID_COMPARISON_RULE",
            "A normalization or tolerance rule references a column that is not in Dataset A.",
            details={"unknown_columns": sorted(policy_columns - columns_a)},
        )
    compare_pairs: list[tuple[str, str]] = []
    for a_column in sorted(columns_a):
        b_column = mapping.get(a_column, a_column)
        if b_column not in columns_b:
            continue
        if (
            config.comparison.included_columns
            and a_column not in config.comparison.included_columns
        ):
            continue
        if a_column in config.comparison.ignore_columns:
            continue
        compare_pairs.append((a_column, b_column))
    return pairs, compare_pairs, mapping


def schema_differences(
    frame_a: pd.DataFrame,
    frame_b: pd.DataFrame,
    mapping: dict[str, str],
    schema_a: dict[str, Any] | None = None,
    schema_b: dict[str, Any] | None = None,
) -> dict[str, Any]:
    columns_a = set(map(str, frame_a.columns))
    columns_b = set(map(str, frame_b.columns))
    matched_mapping = {
        a: mapping.get(a, a) for a in sorted(columns_a) if mapping.get(a, a) in columns_b
    }
    only_a = sorted(a for a in columns_a if mapping.get(a, a) not in columns_b)
    used_b = set(matched_mapping.values())
    only_b = sorted(columns_b - used_b)
    renamed = [{"a": a, "b": b} for a, b in matched_mapping.items() if a != b]
    types_a = {
        item["name"]: item.get("inferred_type") for item in (schema_a or {}).get("columns", [])
    }
    types_b = {
        item["name"]: item.get("inferred_type") for item in (schema_b or {}).get("columns", [])
    }
    incompatible = [
        {"a": a, "b": b, "type_a": types_a[a], "type_b": types_b[b]}
        for a, b in matched_mapping.items()
        if types_a.get(a) not in {None, "mixed", "empty"}
        and types_b.get(b) not in {None, "mixed", "empty"}
        and types_a.get(a) != types_b.get(b)
    ]
    return {
        "only_a": only_a,
        "only_b": only_b,
        "mapped": renamed,
        "incompatible_types": incompatible,
    }


def preflight(
    frame_a: pd.DataFrame,
    frame_b: pd.DataFrame,
    config: ComparisonConfig,
    schema_a: dict[str, Any] | None = None,
    schema_b: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pairs, _, mapping = _validate_config(frame_a, frame_b, config)

    def progress_noop(_stage: str, _value: float | None) -> None:
        return None

    def cancel_noop() -> None:
        return None

    keys_a = _row_keys(
        frame_a,
        [a for a, _ in pairs],
        [a for a, _ in pairs],
        config,
        progress_noop,
        cancel_noop,
        "preflight",
    )
    keys_b = _row_keys(
        frame_b,
        [b for _, b in pairs],
        [a for a, _ in pairs],
        config,
        progress_noop,
        cancel_noop,
        "preflight",
    )
    counts_a = Counter(key for key in keys_a if key is not None)
    counts_b = Counter(key for key in keys_b if key is not None)
    duplicate_a = sum(count > 1 for count in counts_a.values())
    duplicate_b = sum(count > 1 for count in counts_b.values())
    duplicate_rows_a = sum(count for count in counts_a.values() if count > 1)
    duplicate_rows_b = sum(count for count in counts_b.values() if count > 1)
    duplicate_keys = {key for key, count in counts_a.items() if count > 1} | {
        key for key, count in counts_b.items() if count > 1
    }
    ambiguous_duplicate_rows_a = sum(counts_a.get(key, 0) for key in duplicate_keys)
    ambiguous_duplicate_rows_b = sum(counts_b.get(key, 0) for key in duplicate_keys)
    null_a = sum(key is None for key in keys_a)
    null_b = sum(key is None for key in keys_b)
    shared_unique_keys = sum(
        count_a == 1 and counts_b.get(key) == 1 for key, count_a in counts_a.items()
    )
    differences = schema_differences(frame_a, frame_b, mapping, schema_a, schema_b)
    warnings: list[dict[str, Any]] = []
    if duplicate_a:
        warnings.append(
            {
                "code": "DUPLICATE_KEYS_A",
                "count": duplicate_a,
                "message": "Dataset A has repeated matching keys; those groups will be marked ambiguous.",
            }
        )
    if duplicate_b:
        warnings.append(
            {
                "code": "DUPLICATE_KEYS_B",
                "count": duplicate_b,
                "message": "Dataset B has repeated matching keys; those groups will be marked ambiguous.",
            }
        )
    if null_a or null_b:
        warnings.append(
            {
                "code": "NULL_KEYS",
                "count_a": null_a,
                "count_b": null_b,
                "message": "Rows with null matching keys cannot be paired and will be marked ambiguous.",
            }
        )
    fuzzy_stats: dict[str, int] = {
        "candidate_comparisons": 0,
        "skipped_blocks": 0,
        "skipped_comparisons": 0,
    }
    if config.comparison.fuzzy_matching:
        duplicate_keys = {key for key, count in counts_a.items() if count > 1} | {
            key for key, count in counts_b.items() if count > 1
        }
        unique_a = {
            key: index
            for index, key in enumerate(keys_a)
            if key is not None and key not in duplicate_keys
        }
        unique_b = {
            key: index
            for index, key in enumerate(keys_b)
            if key is not None and key not in duplicate_keys
        }
        removed_keys = sorted(unique_a.keys() - unique_b.keys())
        added_keys = sorted(unique_b.keys() - unique_a.keys())
        blocks_a = _fuzzy_block_index(
            frame_a,
            removed_keys,
            unique_a,
            config.fuzzy.blocking_columns,
            config.fuzzy.blocking_columns,
            config,
        )
        blocks_b = _fuzzy_block_index(
            frame_b,
            added_keys,
            unique_b,
            config.fuzzy.blocking_columns,
            [mapping.get(column, column) for column in config.fuzzy.blocking_columns],
            config,
        )
        fuzzy_stats = _fuzzy_block_estimate(blocks_a, blocks_b, config)
        warnings.append(
            {
                "code": "FUZZY_REVIEW_ONLY",
                "message": "Fuzzy matching is enabled. Candidate links are suggestions for human review and are never applied automatically.",
            }
        )
        if fuzzy_stats["skipped_blocks"]:
            warnings.append(
                {
                    "code": "FUZZY_BLOCKS_SKIPPED",
                    "count": fuzzy_stats["skipped_blocks"],
                    "message": "Some candidate blocks exceed the configured limits and will remain ordinary additions or removals.",
                }
            )
    if differences["only_a"] or differences["only_b"] or differences["incompatible_types"]:
        warnings.append(
            {
                "code": "SCHEMA_DIFFERENCE",
                "message": "Some fields are missing, mapped, or have different inferred types.",
                "details": differences,
            }
        )
    return {
        "can_compare": True,
        "warnings": warnings,
        "row_count_a": len(frame_a),
        "row_count_b": len(frame_b),
        "duplicate_key_count_a": duplicate_a,
        "duplicate_key_count_b": duplicate_b,
        "duplicate_key_rows_a": duplicate_rows_a,
        "duplicate_key_rows_b": duplicate_rows_b,
        "null_key_rows_a": null_a,
        "null_key_rows_b": null_b,
        "unique_key_rows_a": len(frame_a) - ambiguous_duplicate_rows_a - null_a,
        "unique_key_rows_b": len(frame_b) - ambiguous_duplicate_rows_b - null_b,
        "ambiguous_duplicate_key_rows_a": ambiguous_duplicate_rows_a,
        "ambiguous_duplicate_key_rows_b": ambiguous_duplicate_rows_b,
        "shared_unique_keys": shared_unique_keys,
        "schema": differences,
        "fuzzy_matching": fuzzy_stats,
    }


def _equal_values(old: Any, new: Any, column: str, config: ComparisonConfig) -> bool:
    old_py, new_py = _python_value(old), _python_value(new)
    if (
        old_py is None
        or new_py is None
        or (config.normalization.null_equals_empty and (_is_empty(old_py) or _is_empty(new_py)))
    ):
        return canonical_scalar(old_py, column, config) == canonical_scalar(new_py, column, config)
    tolerance = config.comparison.numeric_tolerances.get(column)
    if tolerance is not None:
        old_decimal, new_decimal = _decimal(old_py, column), _decimal(new_py, column)
        difference = abs(old_decimal - new_decimal)
        scale = max(abs(old_decimal), abs(new_decimal))
        return difference <= tolerance.absolute or difference <= tolerance.relative * scale
    return canonical_scalar(old_py, column, config) == canonical_scalar(new_py, column, config)


def _key_dict(values: tuple[Any, ...], pairs: list[tuple[str, str]], side: str) -> dict[str, Any]:
    return {a: json_value(value) for (a, _b), value in zip(pairs, values, strict=True)}


def _fuzzy_text(value: Any, column: str, config: ComparisonConfig) -> str | None:
    raw = _python_value(value)
    if raw is None:
        return None
    kind = _normalization_kind(column, config)
    if kind == "date":
        return _date_value(raw, column, config)
    if kind == "decimal":
        number = _decimal(raw, column)
        places = config.normalization.decimal_places.get(column)
        if places is not None:
            number = number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return format(number.normalize(), "f")
    return _normalize_text(str(raw), column, config)


def _fuzzy_block_index(
    frame: pd.DataFrame,
    unmatched_keys: list[str],
    key_indexes: dict[str, int],
    blocking_columns: list[str],
    source_columns: list[str],
    config: ComparisonConfig,
) -> dict[str, list[int]]:
    column_indexes = {str(column): index for index, column in enumerate(frame.columns)}
    blocks: dict[str, list[int]] = defaultdict(list)
    for key in unmatched_keys:
        row_index = key_indexes[key]
        values = [
            canonical_scalar(frame.iat[row_index, column_indexes[source]], column, config)
            for column, source in zip(blocking_columns, source_columns, strict=True)
        ]
        if any(value is None for value in values):
            continue
        block = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
        blocks[block].append(row_index)
    return blocks


def _fuzzy_block_estimate(
    blocks_a: dict[str, list[int]],
    blocks_b: dict[str, list[int]],
    config: ComparisonConfig,
) -> dict[str, int]:
    compared = 0
    skipped_blocks = 0
    skipped_pairs = 0
    for block in sorted(blocks_a.keys() & blocks_b.keys()):
        count = len(blocks_a[block]) * len(blocks_b[block])
        if (
            len(blocks_a[block]) > config.fuzzy.max_block_size
            or len(blocks_b[block]) > config.fuzzy.max_block_size
            or compared + count > config.fuzzy.max_total_comparisons
        ):
            skipped_blocks += 1
            skipped_pairs += count
            continue
        compared += count
    return {
        "candidate_comparisons": compared,
        "skipped_blocks": skipped_blocks,
        "skipped_comparisons": skipped_pairs,
    }


def _fuzzy_suggestions(
    frame_a: pd.DataFrame,
    frame_b: pd.DataFrame,
    removed_keys: list[str],
    added_keys: list[str],
    unique_a: dict[str, int],
    unique_b: dict[str, int],
    keys_a: list[str | None],
    keys_b: list[str | None],
    pairs: list[tuple[str, str]],
    mapping: dict[str, str],
    config: ComparisonConfig,
    check_cancel: CancelCheck,
    notify: Progress,
) -> tuple[list[dict[str, Any]], set[int], set[int], dict[str, int]]:
    fuzzy = config.fuzzy
    blocking_a = fuzzy.blocking_columns
    blocking_b = [mapping.get(column, column) for column in blocking_a]
    blocks_a = _fuzzy_block_index(frame_a, removed_keys, unique_a, blocking_a, blocking_a, config)
    blocks_b = _fuzzy_block_index(frame_b, added_keys, unique_b, blocking_a, blocking_b, config)
    stats = _fuzzy_block_estimate(blocks_a, blocks_b, config)
    candidate_pairs = [(column, mapping.get(column, column)) for column in fuzzy.candidate_columns]
    positions_a = {str(column): index for index, column in enumerate(frame_a.columns)}
    positions_b = {str(column): index for index, column in enumerate(frame_b.columns)}
    candidate_edges: dict[int, dict[int, dict[str, Any]]] = {}
    candidate_relationships: dict[int, set[int]] = {}
    a_margin: dict[int, float] = {}
    comparisons = 0
    skipped_blocks = 0
    skipped_pairs = 0

    for block_index, block in enumerate(sorted(blocks_a.keys() & blocks_b.keys())):
        check_cancel()
        left_rows = blocks_a[block]
        right_rows = blocks_b[block]
        block_comparisons = len(left_rows) * len(right_rows)
        if (
            len(left_rows) > fuzzy.max_block_size
            or len(right_rows) > fuzzy.max_block_size
            or comparisons + block_comparisons > fuzzy.max_total_comparisons
        ):
            skipped_blocks += 1
            skipped_pairs += block_comparisons
            continue
        comparisons += block_comparisons
        for row_position, row_a in enumerate(left_rows):
            if row_position % 64 == 0:
                check_cancel()
            scores: list[tuple[float, int, dict[str, float], list[str]]] = []
            for row_b in right_rows:
                field_scores: dict[str, float] = {}
                matched_fields: list[str] = []
                weighted_scores: list[float] = []
                for column_a, column_b in candidate_pairs:
                    old = frame_a.iat[row_a, positions_a[column_a]]
                    new = frame_b.iat[row_b, positions_b[column_b]]
                    old_text = _fuzzy_text(old, column_a, config)
                    new_text = _fuzzy_text(new, column_a, config)
                    if old_text is None and new_text is None:
                        continue
                    score = (
                        0.0
                        if old_text is None or new_text is None
                        else float(fuzz.ratio(old_text, new_text))
                    )
                    field_scores[column_a] = round(score, 2)
                    weighted_scores.append(score)
                    if old_text is not None and old_text == new_text:
                        matched_fields.append(column_a)
                score = sum(weighted_scores) / len(weighted_scores) if weighted_scores else 0.0
                scores.append((score, row_b, field_scores, matched_fields))
            scores.sort(key=lambda item: (-item[0], keys_b[item[1]] or ""))
            top_score = scores[0][0] if scores else 0.0
            second_score = scores[1][0] if len(scores) > 1 else 0.0
            a_margin[row_a] = top_score - second_score
            qualifying_candidates = [item for item in scores if item[0] >= fuzzy.score_threshold]
            if qualifying_candidates:
                candidate_relationships[row_a] = {item[1] for item in qualifying_candidates}
                candidates = qualifying_candidates[: fuzzy.candidate_limit]
                candidate_edges[row_a] = {
                    row_b: {
                        "score": round(score, 2),
                        "field_scores": field_scores,
                        "matched_fields": matched_fields,
                        "margin": round(a_margin[row_a], 2),
                    }
                    for score, row_b, field_scores, matched_fields in candidates
                }
        notify(
            "fuzzy_candidates", (block_index + 1) / max(1, len(blocks_a.keys() & blocks_b.keys()))
        )

    b_to_a: dict[int, set[int]] = defaultdict(set)
    for row_a, related_rows in candidate_relationships.items():
        for row_b in related_rows:
            b_to_a[row_b].add(row_a)

    remaining_a = set(candidate_relationships)
    suggestions: list[dict[str, Any]] = []
    fuzzy_a: set[int] = set()
    fuzzy_b: set[int] = set()
    candidate_count = 0
    while remaining_a:
        check_cancel()
        start = min(remaining_a)
        group_a: set[int] = set()
        group_b: set[int] = set()
        pending_a = [start]
        while pending_a:
            row_a = pending_a.pop()
            if row_a in group_a:
                continue
            group_a.add(row_a)
            remaining_a.discard(row_a)
            for row_b in candidate_relationships[row_a]:
                if row_b in group_b:
                    continue
                group_b.add(row_b)
                pending_a.extend(b_to_a[row_b] - group_a)

        fuzzy_a.update(group_a)
        fuzzy_b.update(group_b)
        component_edges: list[dict[str, Any]] = []
        for row_a in sorted(group_a):
            for row_b, detail in sorted(
                candidate_edges[row_a].items(),
                key=lambda item: (-item[1]["score"], keys_b[item[0]] or ""),
            ):
                if row_b not in group_b:
                    continue
                if len(candidate_relationships[row_a]) > 1:
                    reason = "multiple_candidates"
                elif len(b_to_a[row_b]) > 1:
                    reason = "candidate_competition"
                elif a_margin[row_a] < fuzzy.ambiguity_margin:
                    reason = "low_score_margin"
                else:
                    reason = "unique_blocked_candidate"
                values_a: dict[str, Any] = {}
                values_b: dict[str, Any] = {}
                for column_a, column_b in candidate_pairs:
                    value_a = json_value(frame_a.iat[row_a, positions_a[column_a]])
                    value_b = json_value(frame_b.iat[row_b, positions_b[column_b]])
                    values_a[column_a] = _bounded_candidate_value(value_a)
                    values_b[column_b] = _bounded_candidate_value(value_b)
                component_edges.append(
                    {
                        "row_number_a": row_a + 1,
                        "row_number_b": row_b + 1,
                        "key_a": _key_dict(
                            tuple(frame_a.iloc[row_a][a] for a, _ in pairs), pairs, "a"
                        ),
                        "key_b": _key_dict(
                            tuple(frame_b.iloc[row_b][b] for _, b in pairs), pairs, "b"
                        ),
                        "score": detail["score"],
                        "threshold": fuzzy.score_threshold,
                        "score_margin": detail["margin"],
                        "ambiguity_margin": fuzzy.ambiguity_margin,
                        "matched_fields": detail["matched_fields"],
                        "field_scores": detail["field_scores"],
                        "reason": reason,
                        "values_a": values_a,
                        "values_b": values_b,
                    }
                )
        component_candidate_count = sum(len(candidate_relationships[row_a]) for row_a in group_a)
        candidate_count += component_candidate_count
        identity = json.dumps(
            {
                "a": sorted(keys_a[index] or "" for index in group_a),
                "b": sorted(keys_b[index] or "" for index in group_b),
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        first_edge = component_edges[0]
        first_a = first_edge["row_number_a"] - 1
        first_b = first_edge["row_number_b"] - 1
        identity_fields = fuzzy.candidate_columns[:5]
        suggestions.append(
            {
                "record_id": _safe_record_id("fuzzy-candidate", identity),
                "status": "ambiguous",
                "reason": (
                    "fuzzy_competing_candidates"
                    if any(
                        edge["reason"]
                        in {"multiple_candidates", "candidate_competition", "low_score_margin"}
                        for edge in component_edges
                    )
                    else "fuzzy_candidate"
                ),
                "key": first_edge["key_a"],
                "row_numbers": {
                    "a": sorted(index + 1 for index in group_a),
                    "b": sorted(index + 1 for index in group_b),
                },
                "changed_columns": [column for column in identity_fields],
                "candidate_matches": component_edges,
                "candidate_match_count": component_candidate_count,
                "candidates_truncated": component_candidate_count > len(component_edges),
                "values_a": {
                    column: _bounded_candidate_value(
                        json_value(frame_a.iat[first_a, positions_a[column]])
                    )
                    for column in identity_fields
                },
                "values_b": {
                    mapping.get(column, column): _bounded_candidate_value(
                        json_value(frame_b.iat[first_b, positions_b[mapping.get(column, column)]])
                    )
                    for column in identity_fields
                },
                "preview_values": {
                    str(name): _bounded_candidate_value(json_value(frame_a.iloc[first_a][name]))
                    for name in list(frame_a.columns)[:5]
                },
            }
        )

    stats = {
        "enabled": 1,
        "candidate_comparisons": comparisons,
        "candidate_matches": candidate_count,
        "candidate_matches_shown": sum(
            len(suggestion["candidate_matches"]) for suggestion in suggestions
        ),
        "candidate_groups": len(suggestions),
        "ambiguous_rows_a": len(fuzzy_a),
        "ambiguous_rows_b": len(fuzzy_b),
        "skipped_blocks": skipped_blocks,
        "skipped_comparisons": skipped_pairs,
    }
    notify("fuzzy_candidates", 1.0)
    return suggestions, fuzzy_a, fuzzy_b, stats


def _bounded_candidate_value(value: Any, maximum: int = 1000) -> Any:
    if isinstance(value, str) and len(value) > maximum:
        return value[:maximum] + "…"
    return value


def compare_frames(
    frame_a: pd.DataFrame,
    frame_b: pd.DataFrame,
    config: ComparisonConfig,
    sink: ResultSink,
    *,
    dataset_a_id: str,
    dataset_b_id: str,
    schema_a: dict[str, Any] | None = None,
    schema_b: dict[str, Any] | None = None,
    progress: Progress | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    notify = progress or (lambda _stage, _value: None)
    check_cancel = cancel_check or (lambda: None)
    pairs, compare_pairs, mapping = _validate_config(frame_a, frame_b, config)
    differences = schema_differences(frame_a, frame_b, mapping, schema_a, schema_b)
    started = perf_counter()
    keys_a = _row_keys(
        frame_a,
        [a for a, _ in pairs],
        [a for a, _ in pairs],
        config,
        notify,
        check_cancel,
        "key_scan_a",
    )
    keys_b = _row_keys(
        frame_b,
        [b for _, b in pairs],
        [a for a, _ in pairs],
        config,
        notify,
        check_cancel,
        "key_scan_b",
    )
    key_scan_seconds = perf_counter() - started

    match_started = perf_counter()
    counts_a = Counter(key for key in keys_a if key is not None)
    counts_b = Counter(key for key in keys_b if key is not None)
    duplicate_keys_a = {key for key, count in counts_a.items() if count > 1}
    duplicate_keys_b = {key for key, count in counts_b.items() if count > 1}
    duplicate_keys = duplicate_keys_a | duplicate_keys_b
    unique_a = {
        key: index
        for index, key in enumerate(keys_a)
        if key is not None and key not in duplicate_keys
    }
    unique_b = {
        key: index
        for index, key in enumerate(keys_b)
        if key is not None and key not in duplicate_keys
    }
    matched_keys = sorted(unique_a.keys() & unique_b.keys())
    added_keys = sorted(unique_b.keys() - unique_a.keys())
    removed_keys = sorted(unique_a.keys() - unique_b.keys())
    duplicate_rows_a: dict[str, list[int]] = defaultdict(list)
    duplicate_rows_b: dict[str, list[int]] = defaultdict(list)
    for index, key in enumerate(keys_a):
        if key in duplicate_keys:
            duplicate_rows_a[key].append(index)
    for index, key in enumerate(keys_b):
        if key in duplicate_keys:
            duplicate_rows_b[key].append(index)
    match_seconds = perf_counter() - match_started

    fuzzy_started = perf_counter()
    if config.comparison.fuzzy_matching:
        fuzzy_suggestions, fuzzy_a_indices, fuzzy_b_indices, fuzzy_stats = _fuzzy_suggestions(
            frame_a,
            frame_b,
            removed_keys,
            added_keys,
            unique_a,
            unique_b,
            keys_a,
            keys_b,
            pairs,
            mapping,
            config,
            check_cancel,
            notify,
        )
        removed_keys = [key for key in removed_keys if unique_a[key] not in fuzzy_a_indices]
        added_keys = [key for key in added_keys if unique_b[key] not in fuzzy_b_indices]
    else:
        fuzzy_suggestions = []
        fuzzy_a_indices = set()
        fuzzy_b_indices = set()
        fuzzy_stats = {
            "enabled": 0,
            "candidate_comparisons": 0,
            "candidate_matches": 0,
            "candidate_matches_shown": 0,
            "candidate_groups": 0,
            "ambiguous_rows_a": 0,
            "ambiguous_rows_b": 0,
            "skipped_blocks": 0,
            "skipped_comparisons": 0,
        }
    fuzzy_seconds = perf_counter() - fuzzy_started

    duplicate_started = perf_counter()
    duplicates_count = 0
    if config.comparison.detect_duplicate_keys:
        for key in sorted(duplicate_keys):
            for side, frame, indices in (
                ("a", frame_a, duplicate_rows_a.get(key, [])),
                ("b", frame_b, duplicate_rows_b.get(key, [])),
            ):
                if len(indices) < 2:
                    continue
                row = frame.iloc[indices[0]]
                record = {
                    "record_id": _safe_record_id("duplicate-key", f"{side}:{key}"),
                    "group_type": "duplicate_key",
                    "side": side,
                    "key": _key_dict(
                        tuple(row[b if side == "b" else a] for a, b in pairs), pairs, side
                    ),
                    "count": len(indices),
                    "row_numbers": [index + 1 for index in indices[:20]],
                    "locations_truncated": len(indices) > 20,
                    "dataset_id": dataset_a_id if side == "a" else dataset_b_id,
                    "preview_values": {
                        str(name): json_value(row[name]) for name in list(frame.columns)[:5]
                    },
                }
                sink.add("duplicates", record)
                duplicates_count += 1

    if config.comparison.detect_exact_duplicates:
        fingerprints_a = _row_fingerprints(frame_a, check_cancel)
        fingerprints_b = _row_fingerprints(frame_b, check_cancel)
        for side, frame, fingerprints in (
            ("a", frame_a, fingerprints_a),
            ("b", frame_b, fingerprints_b),
        ):
            counts = Counter(fingerprints)
            repeated = {fingerprint for fingerprint, count in counts.items() if count > 1}
            if not repeated:
                continue
            locations: dict[str, list[int]] = defaultdict(list)
            for index, fingerprint in enumerate(fingerprints):
                if fingerprint in repeated and len(locations[fingerprint]) < 20:
                    locations[fingerprint].append(index + 1)
            for fingerprint in sorted(repeated):
                sink.add(
                    "duplicates",
                    {
                        "record_id": _safe_record_id("duplicate-row", f"{side}:{fingerprint}"),
                        "group_type": "exact_row",
                        "side": side,
                        "fingerprint": fingerprint,
                        "count": counts[fingerprint],
                        "row_numbers": locations[fingerprint],
                        "locations_truncated": counts[fingerprint] > 20,
                        "dataset_id": dataset_a_id if side == "a" else dataset_b_id,
                        "preview_values": {
                            str(name): json_value(frame.iloc[locations[fingerprint][0] - 1][name])
                            for name in list(frame.columns)[:5]
                        },
                    },
                )
                duplicates_count += 1

    ambiguous_a = 0
    ambiguous_b = 0
    ambiguous_key_indices_a = set(
        index for indices in duplicate_rows_a.values() for index in indices
    )
    ambiguous_key_indices_b = set(
        index for indices in duplicate_rows_b.values() for index in indices
    )
    for side, frame, keys, ambiguous_indexes, dataset_id in (
        ("a", frame_a, keys_a, ambiguous_key_indices_a, dataset_a_id),
        ("b", frame_b, keys_b, ambiguous_key_indices_b, dataset_b_id),
    ):
        for index, key in enumerate(keys):
            if key is not None and index not in ambiguous_indexes:
                continue
            check_cancel()
            reason = "null_key" if key is None else "duplicate_key"
            row = frame.iloc[index]
            key_values = tuple(row[b if side == "b" else a] for a, b in pairs)
            record = {
                "record_id": _safe_record_id(
                    "ambiguous", f"{side}:{key or 'null'}:{index}:{dataset_id}"
                ),
                "status": "ambiguous",
                "reason": reason,
                "side": side,
                "key": _key_dict(key_values, pairs, side),
                "row_numbers": {side: index + 1},
                "changed_columns": [],
                "preview_values": {
                    str(name): json_value(row[name]) for name in list(frame.columns)[:5]
                },
            }
            sink.add("ambiguous", record)
            if side == "a":
                ambiguous_a += 1
            else:
                ambiguous_b += 1

    for suggestion in fuzzy_suggestions:
        sink.add("ambiguous", suggestion)
    ambiguous_a += len(fuzzy_a_indices)
    ambiguous_b += len(fuzzy_b_indices)

    if duplicate_keys:
        # Unique rows on one side that collide with a duplicated key on the other side
        # were excluded from the unique index above and must also be surfaced as ambiguous.
        for index, key in enumerate(keys_a):
            if (
                key in duplicate_keys_b
                and key not in duplicate_keys_a
                and index not in ambiguous_key_indices_a
            ):
                row = frame_a.iloc[index]
                sink.add(
                    "ambiguous",
                    {
                        "record_id": _safe_record_id(
                            "ambiguous", f"a:counterpart-duplicate:{key}:{index}:{dataset_a_id}"
                        ),
                        "status": "ambiguous",
                        "reason": "duplicate_key_in_other_dataset",
                        "side": "a",
                        "key": _key_dict(tuple(row[a] for a, _ in pairs), pairs, "a"),
                        "row_numbers": {"a": index + 1},
                        "changed_columns": [],
                        "preview_values": {
                            str(name): json_value(row[name]) for name in list(frame_a.columns)[:5]
                        },
                    },
                )
                ambiguous_a += 1
        for index, key in enumerate(keys_b):
            if (
                key in duplicate_keys_a
                and key not in duplicate_keys_b
                and index not in ambiguous_key_indices_b
            ):
                row = frame_b.iloc[index]
                sink.add(
                    "ambiguous",
                    {
                        "record_id": _safe_record_id(
                            "ambiguous", f"b:counterpart-duplicate:{key}:{index}:{dataset_b_id}"
                        ),
                        "status": "ambiguous",
                        "reason": "duplicate_key_in_other_dataset",
                        "side": "b",
                        "key": _key_dict(tuple(row[b] for _, b in pairs), pairs, "b"),
                        "row_numbers": {"b": index + 1},
                        "changed_columns": [],
                        "preview_values": {
                            str(name): json_value(row[name]) for name in list(frame_b.columns)[:5]
                        },
                    },
                )
                ambiguous_b += 1

    duplicate_seconds = perf_counter() - duplicate_started
    field_started = perf_counter()
    changed_by_position: dict[int, list[dict[str, Any]]] = defaultdict(list)
    indexed_a = [unique_a[key] for key in matched_keys]
    indexed_b = [unique_b[key] for key in matched_keys]
    for column_index, (a_column, b_column) in enumerate(compare_pairs):
        if not matched_keys:
            break
        check_cancel()
        values_a = frame_a[a_column].tolist()
        values_b = frame_b[b_column].tolist()
        changed_positions: list[int] = []
        for position, (row_a, row_b) in enumerate(zip(indexed_a, indexed_b, strict=True)):
            if not _equal_values(values_a[row_a], values_b[row_b], a_column, config):
                changed_positions.append(position)
        for position in changed_positions:
            changed_by_position[position].append(
                {
                    "column": a_column,
                    "column_b": b_column,
                    "change_type": "value_changed",
                    "old_value": json_value(values_a[indexed_a[position]]),
                    "new_value": json_value(values_b[indexed_b[position]]),
                    "comparison_policy": {
                        "type": config.normalization.column_types.get(a_column, "native"),
                        "trim_whitespace": config.normalization.trim_whitespace,
                        "case_fold": a_column in config.normalization.case_insensitive_columns,
                        "null_equals_empty": config.normalization.null_equals_empty,
                        "numeric_tolerance": (
                            config.comparison.numeric_tolerances[a_column].model_dump(mode="json")
                            if a_column in config.comparison.numeric_tolerances
                            else None
                        ),
                    },
                }
            )
        notify("field_compare", (column_index + 1) / max(1, len(compare_pairs)))

    modified = 0
    unchanged = 0
    for position, key in enumerate(matched_keys):
        if position % 4096 == 0:
            check_cancel()
            notify("write_results", position / max(1, len(matched_keys)))
        index_a, index_b = unique_a[key], unique_b[key]
        record_row_a = frame_a.iloc[index_a]
        record_values_a = tuple(record_row_a[a] for a, _ in pairs)
        changes = changed_by_position.get(position, [])
        category = "modified" if changes else "unchanged"
        if changes:
            modified += 1
        else:
            unchanged += 1
        sink.add(
            category,
            {
                "record_id": _safe_record_id(category, key),
                "status": category,
                "key": _key_dict(record_values_a, pairs, "a"),
                "row_numbers": {"a": index_a + 1, "b": index_b + 1},
                "changed_columns": [change["column"] for change in changes],
                "changes": changes,
            },
        )

    result_groups: list[tuple[str, list[str], pd.DataFrame, dict[str, int], str]] = [
        ("added", added_keys, frame_b, unique_b, "b"),
        ("removed", removed_keys, frame_a, unique_a, "a"),
    ]
    for category, result_keys, frame, unique, side in result_groups:
        for position, result_key in enumerate(result_keys):
            if position % 8192 == 0:
                check_cancel()
            index = unique[result_key]
            row = frame.iloc[index]
            key_values = tuple(row[b if side == "b" else a] for a, b in pairs)
            sink.add(
                category,
                {
                    "record_id": _safe_record_id(category, result_key),
                    "status": category,
                    "key": _key_dict(key_values, pairs, side),
                    "row_numbers": {side: index + 1},
                    "changed_columns": [],
                    "preview_values": {
                        str(name): json_value(row[name]) for name in list(frame.columns)[:5]
                    },
                },
            )
    field_seconds = perf_counter() - field_started

    matched = modified + unchanged
    if matched != len(matched_keys) or modified > matched or unchanged + modified != matched:
        raise DataTwinError(
            "COMPARISON_INVARIANT_FAILED",
            "The comparison result failed an internal consistency check.",
            status_code=500,
        )
    if len(frame_a) != len(removed_keys) + matched + ambiguous_a:
        raise DataTwinError(
            "COMPARISON_INVARIANT_FAILED",
            "Dataset A rows could not be fully accounted for. No report was published.",
            status_code=500,
        )
    if len(frame_b) != len(added_keys) + matched + ambiguous_b:
        raise DataTwinError(
            "COMPARISON_INVARIANT_FAILED",
            "Dataset B rows could not be fully accounted for. No report was published.",
            status_code=500,
        )
    notify("finalizing", 1.0)
    return {
        "counts": {
            "dataset_a_rows": len(frame_a),
            "dataset_b_rows": len(frame_b),
            "added": len(added_keys),
            "removed": len(removed_keys),
            "matched": matched,
            "modified": modified,
            "unchanged": unchanged,
            "ambiguous_a": ambiguous_a,
            "ambiguous_b": ambiguous_b,
            "ambiguous": ambiguous_a + ambiguous_b,
            "duplicate_groups": duplicates_count,
        },
        "schema_differences": differences,
        "ignored_columns": config.comparison.ignore_columns,
        "included_columns": config.comparison.included_columns,
        "configuration_version": config.config_version,
        "engine_version": "1",
        "timings_seconds": {
            "key_scan": round(key_scan_seconds, 6),
            "key_matching": round(match_seconds, 6),
            "duplicates_and_ambiguity": round(duplicate_seconds, 6),
            "field_comparison_and_artifact_write": round(field_seconds, 6),
            "fuzzy_candidates": round(fuzzy_seconds, 6),
        },
        "fuzzy_matching": {
            "enabled": bool(fuzzy_stats["enabled"]),
            "candidate_comparisons": fuzzy_stats["candidate_comparisons"],
            "candidate_matches": fuzzy_stats["candidate_matches"],
            "candidate_matches_shown": fuzzy_stats["candidate_matches_shown"],
            "candidate_groups": fuzzy_stats["candidate_groups"],
            "ambiguous_rows_a": fuzzy_stats["ambiguous_rows_a"],
            "ambiguous_rows_b": fuzzy_stats["ambiguous_rows_b"],
            "skipped_blocks": fuzzy_stats["skipped_blocks"],
            "skipped_comparisons": fuzzy_stats["skipped_comparisons"],
        },
    }
