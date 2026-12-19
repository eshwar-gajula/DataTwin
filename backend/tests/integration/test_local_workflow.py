from __future__ import annotations

import io
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

ORIGIN = "http://testserver"


def mutation_headers(token: str) -> dict[str, str]:
    return {"Origin": ORIGIN, "X-DataTwin-CSRF": token}


def upload(client: TestClient, token: str, filename: str, contents: bytes):
    response = client.post(
        "/api/v1/datasets",
        headers=mutation_headers(token),
        files={
            "file": (
                filename,
                io.BytesIO(contents),
                "text/csv"
                if filename.endswith(".csv")
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    return response


def wait_for_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    expires = time.monotonic() + timeout
    while time.monotonic() < expires:
        response = client.get(f"/api/v1/comparisons/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] not in {"queued", "running", "cancel_requested"}:
            return job
        time.sleep(0.025)
    raise AssertionError("comparison did not finish before the test timeout")


def test_upload_preflight_compare_reconcile_export_and_history(
    local_client: TestClient, csrf: str
) -> None:
    baseline = b"id,name,amount\n1,Ada,1.00\n2,Bo,2.00\n"
    updated = b"id,name,amount\n1,<script>alert(1)</script>,1.00\n3,=1+1,3.00\n"
    dataset_a = upload(local_client, csrf, "<img src=x onerror=alert(1)>.csv", baseline)
    dataset_b = upload(local_client, csrf, "updated.csv", updated)
    assert dataset_a.status_code == dataset_b.status_code == 201
    a = dataset_a.json()["dataset"]
    b = dataset_b.json()["dataset"]
    assert a["schema"]["columns"][0]["examples"][0] == "1"
    assert local_client.get("/api/v1/datasets", headers={"Origin": ORIGIN}).json()["items"]

    config = {
        "matching": {"mode": "unique_key", "key_columns": ["id"], "column_mapping": {}},
        "normalization": {"trim_whitespace": True, "null_equals_empty": False},
        "comparison": {
            "detect_exact_duplicates": True,
            "detect_duplicate_keys": True,
            "fuzzy_matching": False,
        },
    }
    preflight = local_client.post(
        "/api/v1/comparisons/preflight",
        headers=mutation_headers(csrf),
        json={"dataset_a_id": a["id"], "dataset_b_id": b["id"], "config": config},
    )
    assert preflight.status_code == 200, preflight.text
    assert preflight.json()["can_compare"] is True
    assert (
        local_client.get(f"/api/v1/datasets/{a['id']}/preview?limit=1").json()["rows"][0]["values"][
            "id"
        ]
        == "1"
    )

    created = local_client.post(
        "/api/v1/comparisons",
        headers=mutation_headers(csrf),
        json={"dataset_a_id": a["id"], "dataset_b_id": b["id"], "config": config},
    )
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]
    job = wait_for_job(local_client, job_id)
    assert job["status"] == "completed"
    assert job["summary"]["counts"]["added"] == 1
    assert job["summary"]["counts"]["removed"] == 1
    assert job["summary"]["counts"]["modified"] == 1
    assert "dataset_loading" in job["summary"]["timings_seconds"]

    modified = local_client.get(
        f"/api/v1/comparisons/{job_id}/results?category=modified&limit=1"
    ).json()
    assert len(modified["items"]) == 1
    record_id = modified["items"][0]["record_id"]
    details = local_client.get(f"/api/v1/comparisons/{job_id}/results/{record_id}").json()["record"]
    assert details["values_b"]["name"] == "<script>alert(1)</script>"
    decision_request = {
        "record_id": record_id,
        "decision": "accept_new",
        "comment": "Reviewed by the integration test.",
        "idempotency_key": "e2e-decision-0001",
    }
    first = local_client.post(
        f"/api/v1/comparisons/{job_id}/decisions",
        headers=mutation_headers(csrf),
        json=decision_request,
    )
    assert first.status_code == 201, first.text
    replay = local_client.post(
        f"/api/v1/comparisons/{job_id}/decisions",
        headers=mutation_headers(csrf),
        json=decision_request,
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    resolved_conflicts = local_client.get(f"/api/v1/comparisons/{job_id}/conflicts?state=resolved")
    assert resolved_conflicts.status_code == 200, resolved_conflicts.text
    assert resolved_conflicts.json()["total"] == 1

    queued_export = local_client.post(
        f"/api/v1/comparisons/{job_id}/exports",
        headers=mutation_headers(csrf),
        json={"format": "html", "categories": ["modified", "added", "decisions"]},
    )
    assert queued_export.status_code == 202, queued_export.text
    export_id = queued_export.json()["id"]
    expiry = time.monotonic() + 10
    export = None
    while time.monotonic() < expiry:
        export = local_client.get(f"/api/v1/exports/{export_id}").json()
        if export["status"] not in {"queued", "running"}:
            break
        time.sleep(0.025)
    assert export and export["status"] == "completed", export
    report = local_client.get(export["download_url"])
    assert report.status_code == 200
    assert "&lt;img src=x onerror=alert(1)&gt;" in report.text
    assert "<script>alert(1)</script>" not in report.text
    history = local_client.get("/api/v1/comparisons?limit=5").json()
    assert history["items"][0]["id"] == job_id


def test_example_boston_datasets_upload_compare_and_export_with_ambiguous_keys(
    local_client: TestClient, csrf: str
) -> None:
    examples = Path(__file__).resolve().parents[3] / "examples"
    baseline = upload(
        local_client,
        csrf,
        "Boston-house-price-data.csv",
        (examples / "Boston-house-price-data.csv").read_bytes(),
    )
    updated = upload(
        local_client,
        csrf,
        "boston_house_prices_group_augmented_half_modified.csv",
        (examples / "boston_house_prices_group_augmented_half_modified.csv").read_bytes(),
    )
    assert baseline.status_code == updated.status_code == 201
    dataset_a = baseline.json()["dataset"]
    dataset_b = updated.json()["dataset"]
    assert (dataset_a["row_count"], dataset_b["row_count"]) == (506, 583)
    assert [column["name"] for column in dataset_a["schema"]["columns"]] == [
        column["name"] for column in dataset_b["schema"]["columns"]
    ]
    for dataset in (dataset_a, dataset_b):
        preview = local_client.get(f"/api/v1/datasets/{dataset['id']}/preview?limit=3")
        assert preview.status_code == 200
        assert len(preview.json()["rows"]) == 3

    # CRIM is used only as an exploratory key: duplicate groups must remain
    # ambiguous because these source files do not provide a stable record ID.
    config = {
        "matching": {"mode": "unique_key", "key_columns": ["CRIM"], "column_mapping": {}},
        "comparison": {
            "detect_exact_duplicates": True,
            "detect_duplicate_keys": True,
            "fuzzy_matching": False,
        },
    }
    body = {
        "dataset_a_id": dataset_a["id"],
        "dataset_b_id": dataset_b["id"],
        "config": config,
    }
    preflight = local_client.post(
        "/api/v1/comparisons/preflight", headers=mutation_headers(csrf), json=body
    )
    assert preflight.status_code == 200, preflight.text
    assert preflight.json()["can_compare"] is True
    assert preflight.json()["duplicate_key_count_a"] == 2
    assert preflight.json()["duplicate_key_count_b"] == 21

    created = local_client.post("/api/v1/comparisons", headers=mutation_headers(csrf), json=body)
    assert created.status_code == 202, created.text
    job = wait_for_job(local_client, created.json()["id"])
    assert job["status"] == "completed"
    counts = job["summary"]["counts"]
    assert counts["modified"] == 0
    assert counts["ambiguous_a"] == 24
    assert counts["ambiguous_b"] == 110
    assert counts["dataset_a_rows"] == counts["removed"] + counts["matched"] + counts["ambiguous_a"]
    assert counts["dataset_b_rows"] == counts["added"] + counts["matched"] + counts["ambiguous_b"]

    queued_export = local_client.post(
        f"/api/v1/comparisons/{job['id']}/exports",
        headers=mutation_headers(csrf),
        json={
            "format": "json",
            "categories": ["added", "removed", "modified", "ambiguous", "duplicates"],
        },
    )
    assert queued_export.status_code == 202, queued_export.text
    export_id = queued_export.json()["id"]
    expires = time.monotonic() + 10
    export = None
    while time.monotonic() < expires:
        export = local_client.get(f"/api/v1/exports/{export_id}").json()
        if export["status"] not in {"queued", "running"}:
            break
        time.sleep(0.025)
    assert export and export["status"] == "completed", export
    report = local_client.get(f"/api/v1/exports/{export_id}/download")
    assert report.status_code == 200
    exported = json.loads(report.content)
    assert exported["metadata"]["summary"]["counts"] == counts
    assert exported["results"]["modified"] == []
    assert exported["results"]["ambiguous"]


def test_rejects_bad_headers_csrf_origin_and_same_dataset(
    local_client: TestClient, csrf: str
) -> None:
    denied = local_client.post(
        "/api/v1/datasets",
        headers={"Origin": ORIGIN},
        files={"file": ("valid.csv", io.BytesIO(b"id,value\n1,x\n"), "text/csv")},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

    bad_header = upload(local_client, csrf, "bad.csv", b"id,ID\n1,2\n")
    assert bad_header.status_code == 400
    assert bad_header.json()["error"]["code"] == "DUPLICATE_HEADER"

    dataset = upload(local_client, csrf, "ok.csv", b"id,value\n1,x\n").json()["dataset"]
    same = local_client.post(
        "/api/v1/comparisons/preflight",
        headers=mutation_headers(csrf),
        json={
            "dataset_a_id": dataset["id"],
            "dataset_b_id": dataset["id"],
            "config": {"matching": {"key_columns": ["id"], "column_mapping": {}}},
        },
    )
    assert same.status_code == 400
    assert same.json()["error"]["code"] == "INVALID_DATASETS"

    wrong_origin = local_client.get(
        "/api/v1/health", headers={"Origin": "https://attacker.example"}
    )
    assert wrong_origin.status_code == 403


def test_xlsx_upload_rejects_invalid_archive_and_preserves_formula_literal(
    local_client: TestClient, csrf: str
) -> None:
    invalid = upload(local_client, csrf, "bad.xlsx", b"not a zip file")
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "INVALID_XLSX"

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "formula"])
    sheet.append(["00123", "=SUM(1,1)"])
    stream = io.BytesIO()
    workbook.save(stream)
    workbook.close()
    response = upload(local_client, csrf, "formula.xlsx", stream.getvalue())
    assert response.status_code == 201, response.text
    dataset = response.json()["dataset"]
    assert dataset["schema"]["formula_policy"].startswith("Formula cells are preserved")
    row = local_client.get(f"/api/v1/datasets/{dataset['id']}/preview?limit=1").json()["rows"][0]
    assert row["values"]["formula"] == "=SUM(1,1)"


def test_database_recovery_marks_in_flight_jobs_interrupted(local_settings, local_app) -> None:
    from datatwin.jobs import recover_interrupted_jobs
    from datatwin.models import ComparisonJob, new_id, utcnow

    with TestClient(local_app, base_url="http://testserver"):
        factory = local_app.state.session_factory
        job_id = new_id()
        with factory() as db:
            from datatwin.models import Dataset

            dataset_a = Dataset(
                id=new_id(),
                owner_id=None,
                storage_key="datasets/a/source.csv",
                original_filename="a.csv",
                file_format="csv",
                sha256="a" * 64,
                size_bytes=1,
                row_count=1,
                column_count=1,
                schema_json='{"columns":[{"name":"id"}]}',
                expires_at=utcnow(),
            )
            dataset_b = Dataset(
                id=new_id(),
                owner_id=None,
                storage_key="datasets/b/source.csv",
                original_filename="b.csv",
                file_format="csv",
                sha256="b" * 64,
                size_bytes=1,
                row_count=1,
                column_count=1,
                schema_json='{"columns":[{"name":"id"}]}',
                expires_at=utcnow(),
            )
            db.add_all([dataset_a, dataset_b])
            db.flush()
            db.add(
                ComparisonJob(
                    id=job_id,
                    owner_id=None,
                    dataset_a_id=dataset_a.id,
                    dataset_b_id=dataset_b.id,
                    config_json="{}",
                    status="running",
                    stage="field_compare",
                    progress=0.5,
                    expires_at=utcnow(),
                )
            )
            db.commit()
        recover_interrupted_jobs(factory, local_app.state.storage)
        with factory() as db:
            job = db.get(ComparisonJob, job_id)
            assert job is not None and job.status == "interrupted"
            assert job.error_code == "SERVICE_RESTARTED"
