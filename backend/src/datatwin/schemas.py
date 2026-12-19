from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class KeyPair(ApiModel):
    a: str = Field(min_length=1, max_length=256)
    b: str = Field(min_length=1, max_length=256)


class MatchingConfig(ApiModel):
    mode: Literal["unique_key"] = "unique_key"
    key_columns: list[str] = Field(default_factory=list, max_length=32)
    key_pairs: list[KeyPair] = Field(default_factory=list, max_length=32)
    column_mapping: dict[str, str] = Field(default_factory=dict, max_length=500)

    @model_validator(mode="after")
    def key_fields_are_consistent(self) -> MatchingConfig:
        if bool(self.key_columns) == bool(self.key_pairs):
            raise ValueError("Provide either key_columns or key_pairs, but not both.")
        left = [pair.a for pair in self.key_pairs] if self.key_pairs else self.key_columns
        right = (
            [pair.b for pair in self.key_pairs]
            if self.key_pairs
            else [self.column_mapping.get(column, column) for column in self.key_columns]
        )
        if len(set(left)) != len(left) or len(set(right)) != len(right):
            raise ValueError("Matching key columns must be unique on both datasets.")
        return self

    def resolved_pairs(self) -> list[tuple[str, str]]:
        if self.key_pairs:
            return [(pair.a, pair.b) for pair in self.key_pairs]
        return [(column, self.column_mapping.get(column, column)) for column in self.key_columns]


class NormalizationConfig(ApiModel):
    trim_whitespace: bool = True
    case_insensitive_columns: list[str] = Field(default_factory=list, max_length=500)
    null_equals_empty: bool = False
    unicode_normalization: Literal["NFC", "NFD", "NFKC", "NFKD", "none"] = "NFC"
    column_types: dict[str, Literal["native", "text", "decimal", "date"]] = Field(
        default_factory=dict, max_length=500
    )
    date_formats: dict[str, str] = Field(default_factory=dict, max_length=500)
    timezone_policy: Literal["preserve", "utc"] = "preserve"
    decimal_places: dict[str, int] = Field(default_factory=dict, max_length=500)

    @field_validator("date_formats")
    @classmethod
    def date_formats_not_blank(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not fmt or len(fmt) > 80 for fmt in value.values()):
            raise ValueError("Date format strings must contain 1 to 80 characters.")
        return value

    @field_validator("decimal_places")
    @classmethod
    def precision_is_bounded(cls, value: dict[str, int]) -> dict[str, int]:
        if any(places < 0 or places > 18 for places in value.values()):
            raise ValueError("Decimal precision must be between 0 and 18 places.")
        return value

    @model_validator(mode="after")
    def date_columns_have_formats(self) -> NormalizationConfig:
        missing = [
            column
            for column, kind in self.column_types.items()
            if kind == "date" and column not in self.date_formats
        ]
        if missing:
            raise ValueError("Every date column needs an explicit date format.")
        return self


class NumericTolerance(ApiModel):
    absolute: Decimal = Decimal("0")
    relative: Decimal = Decimal("0")

    @field_validator("absolute", "relative")
    @classmethod
    def tolerance_is_finite_and_nonnegative(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0:
            raise ValueError("Numeric tolerances must be finite and non-negative.")
        return value


class FuzzyMatchingConfig(ApiModel):
    blocking_columns: list[str] = Field(default_factory=list, max_length=8)
    candidate_columns: list[str] = Field(default_factory=list, max_length=32)
    score_threshold: float = Field(default=90.0, ge=0, le=100)
    ambiguity_margin: float = Field(default=5.0, ge=0, le=100)
    candidate_limit: int = Field(default=5, ge=1, le=20)
    max_block_size: int = Field(default=100, ge=2, le=250)
    max_total_comparisons: int = Field(default=250_000, ge=1, le=2_000_000)

    @field_validator("blocking_columns", "candidate_columns")
    @classmethod
    def fuzzy_columns_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Fuzzy matching column selections must be unique.")
        return value


class ComparisonOptions(ApiModel):
    included_columns: list[str] = Field(default_factory=list, max_length=500)
    ignore_columns: list[str] = Field(default_factory=list, max_length=500)
    numeric_tolerances: dict[str, NumericTolerance] = Field(default_factory=dict, max_length=500)
    detect_exact_duplicates: bool = True
    detect_duplicate_keys: Literal[True] = True
    fuzzy_matching: bool = False

    @model_validator(mode="after")
    def include_and_ignore_do_not_overlap(self) -> ComparisonOptions:
        if set(self.included_columns) & set(self.ignore_columns):
            raise ValueError("A column cannot be both included and ignored.")
        return self


class ComparisonConfig(ApiModel):
    matching: MatchingConfig
    normalization: NormalizationConfig = Field(default_factory=NormalizationConfig)
    comparison: ComparisonOptions = Field(default_factory=ComparisonOptions)
    fuzzy: FuzzyMatchingConfig = Field(default_factory=FuzzyMatchingConfig)
    config_version: Literal[1] = 1

    @model_validator(mode="after")
    def fuzzy_settings_are_complete(self) -> ComparisonConfig:
        if self.comparison.fuzzy_matching and (
            not self.fuzzy.blocking_columns or not self.fuzzy.candidate_columns
        ):
            raise ValueError(
                "Opt-in fuzzy matching requires at least one blocking field and one candidate field."
            )
        return self


class CompareRequest(ApiModel):
    dataset_a_id: str = Field(min_length=16, max_length=64)
    dataset_b_id: str = Field(min_length=16, max_length=64)
    config: ComparisonConfig


class PreflightRequest(CompareRequest):
    pass


class DatasetSummary(ApiModel):
    id: str
    filename: str
    format: Literal["csv", "xlsx"]
    sha256: str
    size_bytes: int
    row_count: int
    column_count: int
    schema_: dict[str, Any] = Field(alias="schema")
    created_at: str


class DatasetList(ApiModel):
    items: list[DatasetSummary]


class UploadResponse(ApiModel):
    dataset: DatasetSummary


class PreviewResponse(ApiModel):
    dataset_id: str
    offset: int
    limit: int
    total_rows: int
    next_cursor: str | None
    rows: list[dict[str, Any]]


class PreflightResponse(ApiModel):
    can_compare: bool
    warnings: list[dict[str, Any]]
    row_count_a: int
    row_count_b: int
    duplicate_key_count_a: int
    duplicate_key_count_b: int
    duplicate_key_rows_a: int
    duplicate_key_rows_b: int
    null_key_rows_a: int
    null_key_rows_b: int
    unique_key_rows_a: int
    unique_key_rows_b: int
    ambiguous_duplicate_key_rows_a: int
    ambiguous_duplicate_key_rows_b: int
    shared_unique_keys: int
    schema_: dict[str, Any] = Field(alias="schema")


class DecisionCreate(ApiModel):
    record_id: str = Field(min_length=8, max_length=80)
    decision: Literal["accept_old", "accept_new", "merge", "mark_resolved", "defer"]
    selected_values: dict[str, Any] = Field(default_factory=dict, max_length=500)
    comment: str | None = Field(default=None, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def merge_values_are_explicit(self) -> DecisionCreate:
        if self.decision == "merge" and not self.selected_values:
            raise ValueError("A merge decision must provide selected values by field.")
        if self.decision != "merge" and self.selected_values:
            raise ValueError("Selected field values are only allowed for a merge decision.")
        return self


ExportCategory = Literal[
    "added", "removed", "modified", "unchanged", "ambiguous", "duplicates", "decisions"
]


def _default_export_categories() -> list[ExportCategory]:
    return ["added", "removed", "modified", "ambiguous", "duplicates"]


class ExportCreate(ApiModel):
    format: Literal["csv", "json", "html"]
    categories: list[ExportCategory] = Field(default_factory=_default_export_categories)

    @field_validator("categories")
    @classmethod
    def no_duplicate_categories(cls, value: list[ExportCategory]) -> list[ExportCategory]:
        if len(value) != len(set(value)):
            raise ValueError("Export categories must be unique.")
        return value


class ProfileCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    config: ComparisonConfig


class LoginRequest(ApiModel):
    username: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=1, max_length=1024)


class ErrorBody(ApiModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: str


class ErrorEnvelope(ApiModel):
    error: ErrorBody
