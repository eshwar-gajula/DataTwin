from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from openpyxl import Workbook

from datatwin.errors import DataTwinError
from datatwin.ingestion import inspect_file, load_frame, preview_rows
from datatwin.reporting import _spreadsheet_safe


def test_csv_keeps_leading_zeroes_and_distinguishes_null_from_empty(
    tmp_path: Path, local_settings
) -> None:
    path = tmp_path / "source.csv"
    path.write_text("id,value\n00123,\n\\N,empty-token\n", encoding="utf-8")
    schema = inspect_file(path, "csv", local_settings)
    assert schema["columns"][0]["null_count"] == 1
    assert schema["columns"][1]["empty_count"] == 1
    frame = load_frame(path, "csv", schema, local_settings)
    assert frame.iloc[0]["id"] == "00123"
    assert frame.iloc[0]["value"] == ""
    assert frame.iloc[1]["id"] is None or str(frame.iloc[1]["id"]) == "nan"
    preview = preview_rows(path, "csv", schema, local_settings, offset=0, limit=2)
    assert preview[0]["values"]["id"] == "00123"
    assert preview[1]["values"]["id"] is None


def test_csv_reader_closes_when_row_limit_is_exceeded(tmp_path: Path, local_settings) -> None:
    path = tmp_path / "over-limit.csv"
    path.write_text("id\n1\n2\n", encoding="utf-8")
    with pytest.raises(DataTwinError, match="configured limit of 1 rows"):
        inspect_file(path, "csv", replace(local_settings, max_rows=1))

    # On Windows this also detects an open pandas chunk reader left behind by
    # the error path, since an open handle prevents deleting the file.
    path.unlink()


def test_xlsx_formula_is_read_as_literal_not_calculated(tmp_path: Path, local_settings) -> None:
    path = tmp_path / "formula.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "formula", "empty"])
    sheet.append(["00123", "=1+1", None])
    workbook.save(path)
    workbook.close()
    schema = inspect_file(path, "xlsx", local_settings)
    frame = load_frame(path, "xlsx", schema, local_settings)
    assert frame.iloc[0]["id"] == "00123"
    assert frame.iloc[0]["formula"] == "=1+1"
    assert frame.iloc[0]["empty"] is None


def test_csv_formula_cells_are_prefixed_for_spreadsheet_exports() -> None:
    assert _spreadsheet_safe("=1+1") == "'=1+1"
    assert _spreadsheet_safe("  @SUM(A1:A2)") == "'  @SUM(A1:A2)"
    assert _spreadsheet_safe("ordinary text") == "ordinary text"
    assert _spreadsheet_safe({"cell": "=1+1"}) == '{"cell":"=1+1"}'


def test_duplicate_and_blank_csv_headers_are_rejected(tmp_path: Path, local_settings) -> None:
    duplicate = tmp_path / "duplicate.csv"
    duplicate.write_text("id,ID\n1,2\n", encoding="utf-8")
    try:
        inspect_file(duplicate, "csv", local_settings)
    except Exception as error:
        assert error.code == "DUPLICATE_HEADER"
    else:
        raise AssertionError("duplicate header accepted")

    blank = tmp_path / "blank.csv"
    blank.write_text("id, \n1,2\n", encoding="utf-8")
    try:
        inspect_file(blank, "csv", local_settings)
    except Exception as error:
        assert error.code == "INVALID_HEADER"
    else:
        raise AssertionError("blank header accepted")
