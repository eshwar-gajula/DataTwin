from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path

import numpy
import pandas
import psutil
import pyarrow
from datatwin.config import Settings
from datatwin.engine import compare_frames
from datatwin.ingestion import inspect_file, load_frame
from datatwin.schemas import ComparisonConfig
from datatwin.storage import ArtifactWriter, Storage
from generate_benchmark_data import generate_pair


class CountingSink:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def add(self, category: str, record: dict[str, object]) -> None:
        self.counts[category] = self.counts.get(category, 0) + 1


def main() -> int:
    benchmark_started = time.perf_counter()
    parser = argparse.ArgumentParser(
        description="Measure DataTwin with a deterministic synthetic pair."
    )
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--width", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--output", type=Path, help="Optional path for benchmark JSON output"
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    process = psutil.Process(os.getpid())
    peak_rss = [process.memory_info().rss]
    stop = threading.Event()

    def sample_memory() -> None:
        while not stop.wait(0.05):
            peak_rss[0] = max(peak_rss[0], process.memory_info().rss)

    with tempfile.TemporaryDirectory(prefix="datatwin-benchmark-") as temporary:
        root = Path(temporary)
        sources = root / "sources"
        expected = generate_pair(sources, args.rows, args.width, args.seed)
        # The fixture adds duplicate and null-key records to the requested base
        # row count. Raise only this benchmark's parsing limit for those rows.
        benchmark_row_limit = int(expected["counts"]["dataset_a_rows"])
        settings = replace(
            settings, max_rows=max(settings.max_rows, benchmark_row_limit)
        )
        parse_started = time.perf_counter()
        schema_a = inspect_file(sources / "baseline.csv", "csv", settings)
        schema_b = inspect_file(sources / "updated.csv", "csv", settings)
        frame_a = load_frame(sources / "baseline.csv", "csv", schema_a, settings)
        frame_b = load_frame(sources / "updated.csv", "csv", schema_b, settings)
        parse_seconds = time.perf_counter() - parse_started
        config = ComparisonConfig.model_validate(
            {
                "matching": {
                    "mode": "unique_key",
                    "key_columns": ["id"],
                    "column_mapping": {},
                },
                "normalization": {"trim_whitespace": True, "null_equals_empty": False},
                "comparison": {
                    "detect_exact_duplicates": True,
                    "detect_duplicate_keys": True,
                    "fuzzy_matching": False,
                },
            }
        )
        storage = Storage(root / "data")
        job_id = str(uuid.uuid4())
        staging = storage.new_job_directory(job_id)
        writer = ArtifactWriter(
            staging,
            job_id=job_id,
            max_bytes=settings.max_result_storage_bytes,
            locator_sink=lambda _batch: None,
        )
        monitor = threading.Thread(
            target=sample_memory, name="datatwin-benchmark-memory", daemon=True
        )
        monitor.start()
        result = compare_frames(
            frame_a,
            frame_b,
            config,
            writer,
            dataset_a_id="synthetic-a",
            dataset_b_id="synthetic-b",
            schema_a=schema_a,
            schema_b=schema_b,
        )
        manifest = writer.finish()
        storage.publish_job_directory(job_id, staging)
        stop.set()
        monitor.join()
        peak_rss[0] = max(peak_rss[0], process.memory_info().rss)
        expected_counts = expected["counts"]
        assert result["counts"] == expected_counts, (
            f"Ground-truth mismatch: {result['counts']} != {expected_counts}"
        )
        report = {
            "synthetic_data": True,
            "benchmark_total_seconds": round(
                time.perf_counter() - benchmark_started, 6
            ),
            "rows_requested": args.rows,
            "benchmark_row_limit": settings.max_rows,
            "width_requested": args.width,
            "seed": args.seed,
            "os": platform.platform(),
            "processor": platform.processor(),
            "python": sys.version.split()[0],
            "pandas": pandas.__version__,
            "numpy": numpy.__version__,
            "pyarrow": pyarrow.__version__,
            "input_bytes": {
                "a": (sources / "baseline.csv").stat().st_size,
                "b": (sources / "updated.csv").stat().st_size,
            },
            "processed_rows": {"a": len(frame_a), "b": len(frame_b)},
            "parse_seconds": round(parse_seconds, 6),
            "timings_seconds": result["timings_seconds"],
            "peak_sampled_rss_bytes": peak_rss[0],
            "rss_sample_interval_ms": 50,
            "rss_measurement": "psutil process RSS sampled every 50ms; short-lived peaks may be missed",
            "result_artifact_bytes": manifest["result_bytes_with_indexes"],
            "counts": result["counts"],
            "ground_truth_verified": True,
        }
        encoded = json.dumps(report, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(encoded + "\n", encoding="utf-8")
        print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
