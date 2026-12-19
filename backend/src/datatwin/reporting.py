from __future__ import annotations

import csv
import html
import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from . import __version__
from .storage import Storage, atomic_output_path, iter_artifact


def _spreadsheet_safe(value: Any) -> str | int | float | bool:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str):
        first = value.lstrip(" \t\r\n")[:1]
        if first in {"=", "+", "-", "@", "\t", "\r"}:
            return "'" + value
    return value


def _iter_category(storage: Storage, job_id: str, category: str) -> Iterable[dict[str, Any]]:
    return iter_artifact(storage, job_id, category)


def generate_export(
    storage: Storage,
    *,
    export_id: str,
    export_format: str,
    categories: list[str],
    job: dict[str, Any],
    dataset_a: dict[str, Any],
    dataset_b: dict[str, Any],
    decisions: list[dict[str, Any]],
    max_bytes: int,
) -> tuple[str, int]:
    extension = {"csv": "csv", "json": "json", "html": "html"}[export_format]
    temp_path, target_path = atomic_output_path(storage, export_id, extension)
    generated_at = datetime.now(UTC).isoformat()
    metadata = {
        "job_id": job["id"],
        "generated_at": generated_at,
        "application_version": __version__,
        "engine_version": job.get("engine_version", "1"),
        "datasets": {
            "a": {
                key: dataset_a.get(key)
                for key in (
                    "id",
                    "filename",
                    "format",
                    "sha256",
                    "size_bytes",
                    "row_count",
                    "column_count",
                )
            },
            "b": {
                key: dataset_b.get(key)
                for key in (
                    "id",
                    "filename",
                    "format",
                    "sha256",
                    "size_bytes",
                    "row_count",
                    "column_count",
                )
            },
        },
        "config": job["config"],
        "summary": job.get("summary") or {},
    }
    try:
        with temp_path.open(
            "w", encoding="utf-8-sig" if export_format == "csv" else "utf-8", newline=""
        ) as file:
            if export_format == "csv":
                writer = csv.DictWriter(
                    file,
                    fieldnames=[
                        "category",
                        "record_id",
                        "reason",
                        "key",
                        "row_numbers",
                        "changed_columns",
                        "changes",
                        "preview_values",
                        "side",
                        "group_type",
                        "count",
                        "decision",
                    ],
                    extrasaction="ignore",
                )
                writer.writeheader()
                for category in categories:
                    if category == "decisions":
                        continue
                    source = "duplicates" if category == "duplicates" else category
                    for record in _iter_category(storage, job["id"], source):
                        row = {
                            "category": source,
                            "record_id": record.get("record_id"),
                            "reason": record.get("reason"),
                            "key": record.get("key"),
                            "row_numbers": record.get("row_numbers"),
                            "changed_columns": record.get("changed_columns"),
                            "changes": record.get("changes"),
                            "preview_values": record.get("preview_values"),
                            "side": record.get("side"),
                            "group_type": record.get("group_type"),
                            "count": record.get("count"),
                        }
                        writer.writerow(
                            {key: _spreadsheet_safe(value) for key, value in row.items()}
                        )
                        if file.tell() > max_bytes:
                            raise ValueError("export storage limit exceeded")
                if "decisions" in categories:
                    for decision in decisions:
                        writer.writerow(
                            {
                                key: _spreadsheet_safe(value)
                                for key, value in {
                                    "category": "decisions",
                                    "record_id": decision.get("record_id"),
                                    "decision": decision.get("decision"),
                                    "changes": {
                                        "selected_values": decision.get("selected_values"),
                                        "comment": decision.get("comment"),
                                    },
                                }.items()
                            }
                        )
                        if file.tell() > max_bytes:
                            raise ValueError("export storage limit exceeded")
            elif export_format == "json":
                file.write('{"metadata":')
                json.dump(metadata, file, ensure_ascii=False, separators=(",", ":"))
                file.write(',"results":{')
                first_category = True
                for category in categories:
                    if category == "decisions":
                        continue
                    if not first_category:
                        file.write(",")
                    first_category = False
                    json.dump(category, file, ensure_ascii=False)
                    file.write(": [")
                    first_record = True
                    source = "duplicates" if category == "duplicates" else category
                    for record in _iter_category(storage, job["id"], source):
                        if not first_record:
                            file.write(",")
                        first_record = False
                        json.dump(record, file, ensure_ascii=False, separators=(",", ":"))
                        if file.tell() > max_bytes:
                            raise ValueError("export storage limit exceeded")
                    file.write("]")
                file.write('},"decisions":')
                json.dump(
                    decisions if "decisions" in categories else [],
                    file,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                file.write("}")
            else:
                summary = metadata.get("summary", {}).get("counts", {})
                file.write(
                    '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DataTwin comparison report</title>'
                )
                file.write(
                    "<style>body{font:16px/1.55 system-ui,sans-serif;max-width:1000px;margin:3rem auto;padding:0 1.5rem;color:#17202c}h1,h2{line-height:1.2}.meta{color:#596579}.counts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1rem}.count{padding:1rem;border:1px solid #dce2ea;border-radius:12px}.count strong{display:block;font-size:1.7rem}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f6f8;padding:1rem;border-radius:8px}</style></head><body>"
                )
                file.write(
                    f'<h1>DataTwin comparison report</h1><p class="meta">Job {html.escape(job["id"])} · Generated {html.escape(generated_at)}</p>'
                )
                file.write('<h2>Summary</h2><div class="counts">')
                for label in (
                    "added",
                    "removed",
                    "modified",
                    "unchanged",
                    "ambiguous",
                    "duplicate_groups",
                ):
                    file.write(
                        f'<div class="count"><strong>{int(summary.get(label, 0)):,}</strong>{html.escape(label.replace("_", " ").title())}</div>'
                    )
                file.write("</div><h2>Datasets</h2>")
                for label, dataset in (("A · Baseline", dataset_a), ("B · Updated", dataset_b)):
                    file.write(
                        f"<h3>{html.escape(label)}</h3><p>{html.escape(str(dataset.get('filename', 'Dataset')))} · {int(dataset.get('row_count', 0)):,} rows · SHA-256 {html.escape(str(dataset.get('sha256', '')))}</p>"
                    )
                file.write("<h2>Configuration snapshot</h2><pre>")
                file.write(html.escape(json.dumps(job["config"], ensure_ascii=False, indent=2)))
                file.write("</pre>")
                file.write("<h2>Schema differences</h2><pre>")
                file.write(
                    html.escape(
                        json.dumps(
                            metadata["summary"].get("schema_differences", {}),
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                )
                file.write("</pre><h2>Changed-field examples</h2>")
                for examples, record in enumerate(
                    _iter_category(storage, job["id"], "modified"), start=1
                ):
                    file.write(
                        f"<h3>Record {html.escape(str(record.get('record_id', '')))}</h3><pre>{html.escape(json.dumps(record, ensure_ascii=False, indent=2))}</pre>"
                    )
                    if examples >= 50:
                        break
                file.write(
                    f'<p class="meta">Showing up to 50 changed records. Reconciliation decisions included: {len(decisions) if "decisions" in categories else 0}.</p>'
                )
                if "decisions" in categories:
                    file.write("<h2>Reconciliation decisions</h2><pre>")
                    file.write(html.escape(json.dumps(decisions, ensure_ascii=False, indent=2)))
                    file.write("</pre>")
                file.write("<h2>Matching and normalization rules</h2><pre>")
                file.write(html.escape(json.dumps(job["config"], ensure_ascii=False, indent=2)))
                file.write("</pre></body></html>")
                if file.tell() > max_bytes:
                    raise ValueError("export storage limit exceeded")

        byte_size = temp_path.stat().st_size
        if byte_size > max_bytes:
            raise ValueError("export storage limit exceeded")
        os.replace(temp_path, target_path)
        return f"exports/{export_id}.{extension}", byte_size
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
