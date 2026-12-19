from __future__ import annotations

import json
import os
import re
import shutil
import struct
import tempfile
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from .errors import DataTwinError

_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
_CATEGORY_FILES = {
    "added": "added.jsonl",
    "removed": "removed.jsonl",
    "modified": "modified.jsonl",
    "unchanged": "unchanged.jsonl",
    "ambiguous": "ambiguous.jsonl",
    "duplicates": "duplicates.jsonl",
}


def validate_internal_id(value: str) -> str:
    if not _ID_RE.fullmatch(value):
        raise DataTwinError("NOT_FOUND", "The requested resource was not found.", status_code=404)
    return value


class Storage:
    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ("datasets", "jobs", "exports", "tmp"):
            (self.root / name).mkdir(exist_ok=True)
        try:
            if os.name != "nt":
                self.root.chmod(0o700)
        except OSError:
            pass

    def path(self, key: str) -> Path:
        if not key or "\\" in key:
            raise DataTwinError(
                "INVALID_STORAGE_KEY", "The storage reference is invalid.", status_code=500
            )
        pure_parts = Path(key).parts
        if Path(key).is_absolute() or any(part in {"..", "."} for part in pure_parts):
            raise DataTwinError(
                "INVALID_STORAGE_KEY", "The storage reference is invalid.", status_code=500
            )
        resolved = (self.root / key).resolve(strict=False)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise DataTwinError(
                "INVALID_STORAGE_KEY", "The storage reference is invalid.", status_code=500
            ) from exc
        return resolved

    def dataset_source_path(self, dataset_id: str, file_format: str) -> Path:
        validate_internal_id(dataset_id)
        if file_format not in {"csv", "xlsx"}:
            raise DataTwinError(
                "INVALID_FILE_FORMAT", "The stored dataset format is invalid.", status_code=500
            )
        return self.path(f"datasets/{dataset_id}/source.{file_format}")

    def make_dataset_directory(self, dataset_id: str) -> Path:
        validate_internal_id(dataset_id)
        directory = self.path(f"datasets/{dataset_id}")
        directory.mkdir(parents=True, exist_ok=False)
        return directory

    def new_job_directory(self, job_id: str) -> Path:
        validate_internal_id(job_id)
        staging = self.path(f"tmp/jobs/{job_id}")
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.mkdir(parents=True, exist_ok=False)
        return staging

    def publish_job_directory(self, job_id: str, staging: Path) -> Path:
        validate_internal_id(job_id)
        target = self.path(f"jobs/{job_id}")
        target.parent.mkdir(parents=True, exist_ok=True)
        staging_resolved = staging.resolve()
        if not staging_resolved.is_relative_to(self.root):
            raise DataTwinError(
                "INVALID_STORAGE_KEY",
                "The staging directory is outside managed storage.",
                status_code=500,
            )
        os.replace(staging_resolved, target)
        return target

    def export_path(self, export_id: str, extension: str) -> Path:
        validate_internal_id(export_id)
        if extension not in {"csv", "json", "html"}:
            raise DataTwinError(
                "INVALID_FILE_FORMAT", "The export format is invalid.", status_code=500
            )
        return self.path(f"exports/{export_id}.{extension}")

    def remove(self, key: str) -> None:
        path = self.path(key)
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()

    def remove_path(self, path: Path) -> None:
        resolved = path.resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise DataTwinError(
                "INVALID_STORAGE_KEY",
                "The requested cleanup path is outside managed storage.",
                status_code=500,
            )
        if resolved.is_dir():
            shutil.rmtree(resolved)
        elif resolved.exists():
            resolved.unlink()


Locator = tuple[str, str, int, int]
LocatorSink = Callable[[list[Locator]], None]


class ArtifactWriter:
    """Write partitioned JSONL with fixed-width byte-offset indexes."""

    def __init__(
        self,
        directory: Path,
        *,
        job_id: str,
        max_bytes: int,
        locator_sink: LocatorSink,
    ) -> None:
        self.directory = directory / "results"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.job_id = job_id
        self.max_bytes = max_bytes
        self.locator_sink = locator_sink
        self.counts: dict[str, int] = {category: 0 for category in _CATEGORY_FILES}
        self._handles: dict[str, tuple[Any, Any, Path, Path]] = {}
        self._locators: list[Locator] = []
        self._bytes_written = 0
        self._finished = False

    def add(self, category: str, record: dict[str, Any]) -> None:
        if category not in _CATEGORY_FILES:
            raise ValueError(f"Unsupported result category: {category}")
        if self._finished:
            raise RuntimeError("Artifact writer has already been finalized")
        jsonl, index, _, _ = self._get_handles(category)
        payload = (
            json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        ).encode("utf-8")
        offset = jsonl.tell()
        jsonl.write(payload)
        index.write(struct.pack("<Q", offset))
        self.counts[category] += 1
        self._bytes_written += len(payload) + 8
        if self._bytes_written > self.max_bytes:
            raise DataTwinError(
                "RESULT_STORAGE_LIMIT",
                "The comparison result exceeded the configured storage limit. Increase the local limit or reduce the selected columns.",
                status_code=413,
            )
        if category != "duplicates":
            self._locators.append(
                (category, str(record["record_id"]), self.counts[category] - 1, offset)
            )
            if len(self._locators) >= 1000:
                self._flush_locators()

    def _get_handles(self, category: str) -> tuple[Any, Any, Path, Path]:
        handles = self._handles.get(category)
        if handles is not None:
            return handles
        filename = _CATEGORY_FILES[category]
        jsonl_tmp = self.directory / f"{filename}.tmp"
        index_tmp = self.directory / f"{filename}.idx.tmp"
        jsonl = jsonl_tmp.open("wb")
        index = index_tmp.open("wb")
        handles = (jsonl, index, jsonl_tmp, index_tmp)
        self._handles[category] = handles
        return handles

    def _flush_locators(self) -> None:
        if self._locators:
            batch = self._locators
            self._locators = []
            self.locator_sink(batch)

    def finish(self) -> dict[str, Any]:
        if self._finished:
            raise RuntimeError("Artifact writer has already been finalized")
        try:
            for category, (jsonl, index, jsonl_tmp, index_tmp) in self._handles.items():
                for handle in (jsonl, index):
                    handle.flush()
                    os.fsync(handle.fileno())
                    handle.close()
                filename = _CATEGORY_FILES[category]
                os.replace(jsonl_tmp, self.directory / filename)
                os.replace(index_tmp, self.directory / f"{filename}.idx")
            self._flush_locators()
            manifest = {
                "job_id": self.job_id,
                "format": "jsonl-offset-index-v1",
                "categories": self.counts,
                "result_bytes_with_indexes": self._bytes_written,
                "files": {
                    category: _CATEGORY_FILES[category]
                    for category, count in self.counts.items()
                    if count > 0
                },
            }
            manifest_tmp = self.directory / "manifest.json.tmp"
            manifest_tmp.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            os.replace(manifest_tmp, self.directory / "manifest.json")
            self._finished = True
            return manifest
        except Exception:
            self.abort()
            raise

    def abort(self) -> None:
        for jsonl, index, jsonl_tmp, index_tmp in self._handles.values():
            for handle in (jsonl, index):
                with suppress(OSError):
                    handle.close()
            for path in (jsonl_tmp, index_tmp):
                with suppress(OSError):
                    path.unlink(missing_ok=True)
        self._handles.clear()
        self._finished = True


def artifact_page(
    storage: Storage,
    job_id: str,
    category: str,
    offset: int,
    limit: int,
) -> tuple[list[dict[str, Any]], int]:
    validate_internal_id(job_id)
    if category not in _CATEGORY_FILES:
        raise DataTwinError("INVALID_FILTER", "The requested result category is not supported.")
    filename = _CATEGORY_FILES[category]
    index_path = storage.path(f"jobs/{job_id}/results/{filename}.idx")
    jsonl_path = storage.path(f"jobs/{job_id}/results/{filename}")
    if not index_path.exists() or not jsonl_path.exists():
        return [], 0
    total = index_path.stat().st_size // 8
    if offset >= total:
        return [], total
    count = min(limit, total - offset)
    rows: list[dict[str, Any]] = []
    with index_path.open("rb") as index, jsonl_path.open("rb") as data:
        index.seek(offset * 8)
        for _ in range(count):
            packed = index.read(8)
            if len(packed) != 8:
                break
            data.seek(struct.unpack("<Q", packed)[0])
            line = data.readline()
            rows.append(json.loads(line))
    return rows, total


def artifact_at(
    storage: Storage, job_id: str, category: str, sequence: int
) -> tuple[dict[str, Any], int]:
    rows, _total = artifact_page(storage, job_id, category, sequence, 1)
    if not rows:
        raise DataTwinError(
            "NOT_FOUND", "The requested result record was not found.", status_code=404
        )
    index_path = storage.path(f"jobs/{job_id}/results/{_CATEGORY_FILES[category]}.idx")
    with index_path.open("rb") as index:
        index.seek(sequence * 8)
        packed = index.read(8)
    return rows[0], struct.unpack("<Q", packed)[0]


def iter_artifact(storage: Storage, job_id: str, category: str) -> Iterator[dict[str, Any]]:
    offset = 0
    while True:
        rows, total = artifact_page(storage, job_id, category, offset, 500)
        yield from rows
        offset += len(rows)
        if offset >= total or not rows:
            return


def atomic_output_path(storage: Storage, export_id: str, extension: str) -> tuple[Path, Path]:
    target = storage.export_path(export_id, extension)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=f"{export_id}-", suffix=".tmp", dir=target.parent)
    os.close(handle)
    temp = Path(temp_name).resolve()
    if not temp.is_relative_to(storage.root):
        temp.unlink(missing_ok=True)
        raise DataTwinError(
            "INVALID_STORAGE_KEY", "The export path is outside managed storage.", status_code=500
        )
    return temp, target
