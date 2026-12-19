from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


def _row(
    record_id: str, index: int, side: str, width: int, seed: int
) -> dict[str, str]:
    amount = index % 100_000
    if side == "b" and index % 20 == 0:
        amount += 1
    values = {
        "id": record_id,
        "amount": f"{amount / 100:.2f}",
        "note": f"sample-{(index * 1_103_515_245 + seed) % 1_000_000:06d}",
    }
    for column in range(max(0, width - 4)):
        values[f"field_{column:02d}"] = str((index * (column + 3)) % 1_000_003)
    values["baseline_only" if side == "a" else "updated_only"] = "schema-marker"
    return values


def generate_pair(
    output_dir: Path, rows: int, width: int, seed: int = 42
) -> dict[str, object]:
    if rows < 1 or width < 5:
        raise ValueError("rows must be positive and width must be at least 5")
    output_dir.mkdir(parents=True, exist_ok=True)
    columns_a = [
        "id",
        "amount",
        "note",
        *(f"field_{i:02d}" for i in range(width - 4)),
        "baseline_only",
    ]
    columns_b = [
        "id",
        "amount",
        "note",
        *(f"field_{i:02d}" for i in range(width - 4)),
        "updated_only",
    ]
    removed_ids = {i for i in range(rows) if i % 100 == 99}
    duplicate_ids = [i for i in range(rows) if i % 10_000 == 7]
    additions = max(1, rows // 100)
    with (output_dir / "baseline.csv").open(
        "w", encoding="utf-8", newline=""
    ) as baseline:
        writer = csv.DictWriter(baseline, fieldnames=columns_a, lineterminator="\n")
        writer.writeheader()
        for index in range(rows):
            item = _row(f"row-{index:09d}", index, "a", width, seed)
            writer.writerow(item)
            if index % 10_000 == 7:
                writer.writerow(item)
        writer.writerow(_row(r"\N", rows, "a", width, seed))

    with (output_dir / "updated.csv").open(
        "w", encoding="utf-8", newline=""
    ) as updated:
        writer = csv.DictWriter(updated, fieldnames=columns_b, lineterminator="\n")
        writer.writeheader()
        for index in range(rows):
            if index in removed_ids:
                continue
            writer.writerow(_row(f"row-{index:09d}", index, "b", width, seed))
        for index in range(additions):
            writer.writerow(_row(f"new-{index:09d}", rows + index, "b", width, seed))
        writer.writerow(_row(r"\N", rows, "b", width, seed))

    matched = rows - len(removed_ids) - len(duplicate_ids)
    changed = sum(
        1
        for index in range(rows)
        if index % 20 == 0 and index not in removed_ids and index not in duplicate_ids
    )
    expected: dict[str, object] = {
        "synthetic_data": True,
        "seed": seed,
        "requested_rows_per_baseline": rows,
        "width": width,
        "counts": {
            "dataset_a_rows": rows + len(duplicate_ids) + 1,
            "dataset_b_rows": rows - len(removed_ids) + additions + 1,
            "added": additions,
            "removed": len(removed_ids),
            "matched": matched,
            "modified": changed,
            "unchanged": matched - changed,
            "ambiguous_a": len(duplicate_ids) * 2 + 1,
            "ambiguous_b": len(duplicate_ids) + 1,
            "ambiguous": len(duplicate_ids) * 3 + 2,
            "duplicate_groups": len(duplicate_ids) * 2,
        },
        "duplicate_key_groups_a": len(duplicate_ids),
        "exact_duplicate_row_groups_a": len(duplicate_ids),
        "schema_difference": {"only_a": ["baseline_only"], "only_b": ["updated_only"]},
        "null_key_rows_per_dataset": 1,
        "null_token": r"\N",
    }
    (output_dir / "expected-summary.json").write_text(
        json.dumps(expected, indent=2) + "\n", encoding="utf-8"
    )
    return expected


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Write deterministic synthetic DataTwin benchmark CSV files."
    )
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--width", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path, default=Path("benchmark-data"))
    arguments = parser.parse_args()
    expected = generate_pair(
        arguments.output_dir, arguments.rows, arguments.width, arguments.seed
    )
    print(
        json.dumps(
            {"output_dir": str(arguments.output_dir.resolve()), **expected}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
