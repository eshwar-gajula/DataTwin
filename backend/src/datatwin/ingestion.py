from __future__ import annotations

import csv
import math
import zipfile
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from openpyxl import load_workbook

from .config import Settings
from .errors import DataTwinError

_ALLOWED_DELIMITERS = {",", "\t", ";", "|"}
_MAX_SAMPLE_VALUES = 3


def _display_value(value: Any, limit: int = 160) -> str | int | float | bool | None:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (datetime, date)):
        value = value.isoformat()
    elif isinstance(value, float) and math.isnan(value):
        return None
    elif isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, str) and len(value) > limit:
        return f"{value[:limit]}…"
    return value if isinstance(value, (str, int, float, bool)) else str(value)


def _infer_type(values: Iterable[Any]) -> str:
    kinds: set[str] = set()
    for value in values:
        if value is None or value is pd.NA or (isinstance(value, float) and math.isnan(value)):
            continue
        if isinstance(value, np.generic):
            value = value.item()
        if isinstance(value, bool):
            kinds.add("boolean")
        elif isinstance(value, int):
            kinds.add("integer")
        elif isinstance(value, float):
            kinds.add("number")
        elif isinstance(value, datetime):
            kinds.add("datetime")
        elif isinstance(value, date):
            kinds.add("date")
        else:
            kinds.add("text")
        if len(kinds) > 1:
            return "mixed"
    return next(iter(kinds), "empty")


def _validate_headers(headers: list[Any], settings: Settings) -> list[str]:
    if not headers:
        raise DataTwinError("EMPTY_DATASET", "The file does not contain a header row.")
    if len(headers) > settings.max_columns:
        raise DataTwinError(
            "COLUMN_LIMIT_EXCEEDED",
            f"The file has {len(headers)} columns; the configured limit is {settings.max_columns}.",
            status_code=413,
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(headers, start=1):
        text = "" if value is None else str(value)
        if len(text) > 256:
            raise DataTwinError(
                "INVALID_HEADER", f"Column {index} has a header longer than 256 characters."
            )
        if not text.strip():
            raise DataTwinError("INVALID_HEADER", f"Column {index} has a blank header.")
        duplicate_key = text.strip().casefold()
        if duplicate_key in seen:
            raise DataTwinError(
                "DUPLICATE_HEADER",
                "A column header occurs more than once (case-insensitive). Rename duplicate headers before upload.",
            )
        seen.add(duplicate_key)
        normalized.append(text)
    return normalized


def _detect_csv_delimiter(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8-sig", errors="strict", newline="") as file:
            sample = file.read(64 * 1024)
        if not sample:
            raise DataTwinError("EMPTY_DATASET", "The CSV file is empty.")
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters="\t,;|")
            return dialect.delimiter if dialect.delimiter in _ALLOWED_DELIMITERS else ","
        except csv.Error:
            return ","
    except UnicodeDecodeError as exc:
        raise DataTwinError(
            "INVALID_ENCODING", "CSV files must use UTF-8 or UTF-8 with BOM encoding."
        ) from exc


def _csv_headers(path: Path, settings: Settings, delimiter: str) -> list[str]:
    csv.field_size_limit(settings.max_field_length)
    try:
        with path.open("r", encoding="utf-8-sig", errors="strict", newline="") as file:
            reader = csv.reader(file, delimiter=delimiter, strict=True)
            headers = next(reader, [])
    except (UnicodeDecodeError, csv.Error) as exc:
        raise DataTwinError(
            "INVALID_CSV", "The CSV header could not be read. Check the encoding and quoting."
        ) from exc
    return _validate_headers(headers, settings)


def _validate_xlsx_archive(path: Path, settings: Settings) -> None:
    try:
        with path.open("rb") as file:
            signature = file.read(4)
        if signature[:2] != b"PK":
            raise DataTwinError(
                "INVALID_XLSX", "The file does not have a valid XLSX workbook signature."
            )
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > 20_000:
                raise DataTwinError(
                    "WORKBOOK_LIMIT_EXCEEDED",
                    "The workbook contains too many embedded files.",
                    status_code=413,
                )
            total = 0
            for info in infos:
                normalized_name = info.filename.replace("\\", "/")
                if normalized_name.startswith("/") or any(
                    part == ".." for part in normalized_name.split("/")
                ):
                    raise DataTwinError(
                        "INVALID_XLSX", "The workbook contains an unsafe archive path."
                    )
                if info.flag_bits & 0x1:
                    raise DataTwinError("INVALID_XLSX", "Encrypted workbooks are not supported.")
                if normalized_name.lower().endswith("vbaproject.bin"):
                    raise DataTwinError(
                        "MACRO_WORKBOOK_UNSUPPORTED", "Macro-enabled workbooks are not supported."
                    )
                total += info.file_size
                if total > settings.max_xlsx_expanded_bytes:
                    raise DataTwinError(
                        "WORKBOOK_EXPANSION_LIMIT",
                        "The workbook expands beyond the configured safety limit.",
                        status_code=413,
                    )
                if info.compress_size and info.file_size / info.compress_size > 1000:
                    raise DataTwinError(
                        "WORKBOOK_EXPANSION_LIMIT",
                        "The workbook contains a high-expansion archive member.",
                        status_code=413,
                    )
            required = {"[Content_Types].xml", "xl/workbook.xml"}
            if not required.issubset(set(archive.namelist())):
                raise DataTwinError("INVALID_XLSX", "The ZIP archive is not a valid XLSX workbook.")
    except zipfile.BadZipFile as exc:
        raise DataTwinError("INVALID_XLSX", "The workbook archive is malformed.") from exc
    except OSError as exc:
        raise DataTwinError(
            "FILE_READ_ERROR", "The uploaded workbook could not be read.", status_code=400
        ) from exc


def inspect_file(path: Path, file_format: str, settings: Settings) -> dict[str, Any]:
    if file_format == "csv":
        return _inspect_csv(path, settings)
    if file_format == "xlsx":
        return _inspect_xlsx(path, settings)
    raise DataTwinError("UNSUPPORTED_FILE_TYPE", "Only .csv and .xlsx files are supported.")


def _inspect_csv(path: Path, settings: Settings) -> dict[str, Any]:
    with path.open("rb") as file:
        prefix = file.read(4096)
    if b"\x00" in prefix:
        raise DataTwinError(
            "INVALID_CSV", "The file contains binary content and cannot be parsed as CSV."
        )
    delimiter = _detect_csv_delimiter(path)
    headers = _csv_headers(path, settings, delimiter)
    null_counts = Counter({name: 0 for name in headers})
    empty_counts = Counter({name: 0 for name in headers})
    examples: dict[str, list[Any]] = {name: [] for name in headers}
    rows_seen = 0
    reader: Any | None = None
    try:
        reader = pd.read_csv(
            path,
            sep=delimiter,
            encoding="utf-8-sig",
            dtype=str,
            keep_default_na=False,
            na_values=["\\N"],
            on_bad_lines="error",
            chunksize=25_000,
        )
        for chunk in reader:
            if list(chunk.columns) != headers:
                raise DataTwinError(
                    "INVALID_CSV", "The CSV header could not be preserved by the parser."
                )
            rows_seen += len(chunk)
            if rows_seen > settings.max_rows:
                raise DataTwinError(
                    "ROW_LIMIT_EXCEEDED",
                    f"The file exceeds the configured limit of {settings.max_rows:,} rows.",
                    status_code=413,
                )
            for column in headers:
                series = chunk[column]
                null_counts[column] += int(series.isna().sum())
                if (series.dropna().astype(str).str.len() > settings.max_field_length).any():
                    raise DataTwinError(
                        "FIELD_LENGTH_LIMIT_EXCEEDED",
                        f"Column {column!r} contains a field longer than the configured limit.",
                        status_code=413,
                    )
                empty_counts[column] += int((series == "").sum())
                if len(examples[column]) < _MAX_SAMPLE_VALUES:
                    examples[column].extend(
                        _display_value(value)
                        for value in series.iloc[: _MAX_SAMPLE_VALUES - len(examples[column])]
                    )
    except DataTwinError:
        raise
    except (UnicodeDecodeError, pd.errors.ParserError, csv.Error, ValueError, OSError) as exc:
        raise DataTwinError(
            "INVALID_CSV", "The CSV file is malformed or uses unsupported quoting/encoding."
        ) from exc
    finally:
        if reader is not None:
            reader.close()
    if rows_seen == 0:
        raise DataTwinError("EMPTY_DATASET", "The CSV contains a header but no data rows.")
    columns = [
        {
            "name": name,
            "inferred_type": "text",
            "null_count": null_counts[name],
            "empty_count": empty_counts[name],
            "examples": examples[name],
        }
        for name in headers
    ]
    return {
        "columns": columns,
        "row_count": rows_seen,
        "column_count": len(headers),
        "delimiter": delimiter,
        "encoding": "utf-8-sig",
        "sheet_name": None,
        "sheet_names": [],
    }


def _inspect_xlsx(path: Path, settings: Settings) -> dict[str, Any]:
    _validate_xlsx_archive(path, settings)
    try:
        workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    except Exception as exc:
        raise DataTwinError("INVALID_XLSX", "The workbook could not be safely parsed.") from exc
    try:
        sheet_names = workbook.sheetnames
        if not sheet_names or len(sheet_names) > 256:
            raise DataTwinError(
                "INVALID_XLSX", "The workbook must contain between 1 and 256 worksheets."
            )
        sheet = next(
            (workbook[name] for name in sheet_names if workbook[name].sheet_state == "visible"),
            None,
        )
        if sheet is None:
            raise DataTwinError(
                "INVALID_XLSX", "The workbook does not contain a visible worksheet."
            )
        iterator = sheet.iter_rows(values_only=True)
        header_row = next(iterator, None)
        if header_row is None:
            raise DataTwinError("EMPTY_DATASET", "The selected worksheet is empty.")
        last_nonempty = max(
            (index for index, value in enumerate(header_row) if value is not None), default=-1
        )
        headers = _validate_headers(list(header_row[: last_nonempty + 1]), settings)
        if all(value is None for value in header_row):
            raise DataTwinError(
                "INVALID_HEADER", "The first worksheet row must contain column headers."
            )
        null_counts: Counter[str] = Counter({name: 0 for name in headers})
        empty_counts: Counter[str] = Counter({name: 0 for name in headers})
        examples: dict[str, list[Any]] = {name: [] for name in headers}
        observed: dict[str, list[Any]] = {name: [] for name in headers}
        rows_seen = 0
        for row in iterator:
            if not any(value is not None for value in row[: len(headers)]):
                rows_seen += 1
                continue
            rows_seen += 1
            if rows_seen > settings.max_rows:
                raise DataTwinError(
                    "ROW_LIMIT_EXCEEDED",
                    f"The worksheet exceeds the configured limit of {settings.max_rows:,} rows.",
                    status_code=413,
                )
            for index, name in enumerate(headers):
                value = row[index] if index < len(row) else None
                if isinstance(value, str) and len(value) > settings.max_field_length:
                    raise DataTwinError(
                        "FIELD_LENGTH_LIMIT_EXCEEDED",
                        f"Column {name!r} contains a field longer than the configured limit.",
                        status_code=413,
                    )
                if value is None:
                    null_counts[name] += 1
                elif value == "":
                    empty_counts[name] += 1
                if value is not None and len(examples[name]) < _MAX_SAMPLE_VALUES:
                    examples[name].append(_display_value(value))
                if value is not None and len(observed[name]) < 500:
                    observed[name].append(value)
        if rows_seen == 0:
            raise DataTwinError(
                "EMPTY_DATASET", "The selected worksheet contains a header but no data rows."
            )
        columns = [
            {
                "name": name,
                "inferred_type": _infer_type(observed[name]),
                "null_count": null_counts[name],
                "empty_count": empty_counts[name],
                "examples": examples[name],
            }
            for name in headers
        ]
        return {
            "columns": columns,
            "row_count": rows_seen,
            "column_count": len(headers),
            "delimiter": None,
            "encoding": None,
            "sheet_name": sheet.title,
            "sheet_names": sheet_names,
            "formula_policy": "Formula cells are preserved as literal formula text; formulas are never evaluated.",
        }
    finally:
        workbook.close()


def load_frame(
    path: Path, file_format: str, schema: dict[str, Any], settings: Settings
) -> pd.DataFrame:
    if file_format == "csv":
        frame = pd.read_csv(
            path,
            sep=schema.get("delimiter") or ",",
            encoding="utf-8-sig",
            dtype=str,
            keep_default_na=False,
            na_values=["\\N"],
            on_bad_lines="error",
        )
    else:
        _validate_xlsx_archive(path, settings)
        try:
            workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        except Exception as exc:
            raise DataTwinError("INVALID_XLSX", "The workbook could not be safely parsed.") from exc
        try:
            sheet_name = schema.get("sheet_name")
            if sheet_name not in workbook.sheetnames:
                raise DataTwinError("INVALID_XLSX", "The selected worksheet is no longer present.")
            sheet = workbook[sheet_name]
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, None)
            if header is None:
                raise DataTwinError("EMPTY_DATASET", "The selected worksheet is empty.")
            headers = [column["name"] for column in schema["columns"]]
            data = [
                list(row[: len(headers)]) + [None] * max(0, len(headers) - len(row)) for row in rows
            ]
            frame = pd.DataFrame(data, columns=headers, dtype=object)
        finally:
            workbook.close()
    if len(frame) > settings.max_rows or frame.shape[1] > settings.max_columns:
        raise DataTwinError(
            "DATASET_LIMIT_EXCEEDED",
            "The dataset exceeds the configured row or column limit.",
            status_code=413,
        )
    if list(frame.columns) != [column["name"] for column in schema["columns"]]:
        raise DataTwinError(
            "SCHEMA_CHANGED", "The uploaded dataset schema changed after its preview was created."
        )
    return frame


def preview_rows(
    path: Path,
    file_format: str,
    schema: dict[str, Any],
    settings: Settings,
    *,
    offset: int,
    limit: int,
) -> list[dict[str, Any]]:
    headers = [column["name"] for column in schema["columns"]]
    if file_format == "csv":
        rows: list[dict[str, Any]] = []
        chunk_iter = pd.read_csv(
            path,
            sep=schema.get("delimiter") or ",",
            encoding="utf-8-sig",
            dtype=str,
            keep_default_na=False,
            na_values=["\\N"],
            chunksize=max(1000, min(25_000, offset + limit)),
        )
        skipped = 0
        for chunk in chunk_iter:
            if skipped + len(chunk) <= offset:
                skipped += len(chunk)
                continue
            start = max(0, offset - skipped)
            selected = chunk.iloc[start : start + limit - len(rows)]
            for local_index, values in enumerate(selected.itertuples(index=False, name=None)):
                index = skipped + start + local_index + 1
                rows.append(
                    {
                        "row_number": index,
                        "values": {
                            name: _display_value(value)
                            for name, value in zip(headers, values, strict=False)
                        },
                    }
                )
                if len(rows) >= limit:
                    return rows
            skipped += len(chunk)
        return rows
    _validate_xlsx_archive(path, settings)
    workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        worksheet = workbook[schema["sheet_name"]]
        rows = []
        for number, values in enumerate(
            worksheet.iter_rows(min_row=offset + 2, max_row=offset + limit + 1, values_only=True),
            start=offset + 1,
        ):
            rows.append(
                {
                    "row_number": number,
                    "values": {
                        name: _display_value(values[index] if index < len(values) else None)
                        for index, name in enumerate(headers)
                    },
                }
            )
        return rows
    finally:
        workbook.close()


def read_source_row(
    path: Path,
    file_format: str,
    schema: dict[str, Any],
    settings: Settings,
    row_number: int,
) -> dict[str, Any]:
    if row_number < 1:
        raise DataTwinError("NOT_FOUND", "The requested source row was not found.", status_code=404)
    rows = preview_rows(path, file_format, schema, settings, offset=row_number - 1, limit=1)
    if not rows:
        raise DataTwinError("NOT_FOUND", "The requested source row was not found.", status_code=404)
    return rows[0]["values"]
