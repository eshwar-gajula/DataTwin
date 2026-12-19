from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from datatwin.config import Settings
from datatwin.main import create_app
from datatwin.security import create_user

ORIGIN = "https://testserver"


def test_hosted_login_csrf_and_resource_ownership(tmp_path: Path) -> None:
    settings = Settings(
        mode="hosted",
        data_dir=tmp_path / "data",
        database_url=f"sqlite:///{(tmp_path / 'data' / 'test.db').as_posix()}",
        secret_key="hosted-test-secret-with-at-least-32-bytes",  # noqa: S106 - test-only key
        allowed_hosts=("testserver",),
        allowed_origins=(ORIGIN,),
        max_upload_bytes=2 * 1024 * 1024,
        max_rows=100_000,
        max_columns=100,
        max_field_length=10_000,
        max_xlsx_expanded_bytes=16 * 1024 * 1024,
        max_active_jobs=1,
        job_timeout_seconds=60,
        retention_days=30,
        session_ttl_hours=12,
        secure_cookies=True,
        max_result_storage_bytes=16 * 1024 * 1024,
        max_page_size=100,
    )
    app = create_app(settings)
    with TestClient(app, base_url=ORIGIN) as client:
        with app.state.session_factory() as db:
            create_user(db, "alice@example.test", "alice-test-password-12345", role="admin")
            create_user(db, "bob@example.test", "bob-test-password-123456", role="user")

        unauthenticated = client.get("/api/v1/auth/me").json()
        assert unauthenticated["registration_enabled"] is False
        assert client.get("/api/v1/datasets").status_code == 401

        alice_login = client.post(
            "/api/v1/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": "Alice@Example.Test", "password": "alice-test-password-12345"},
        )
        assert alice_login.status_code == 200, alice_login.text
        cookie = alice_login.headers["set-cookie"].lower()
        assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
        assert client.get("/api/v1/auth/me").json()["username"] == "alice@example.test"

        csrf = client.get("/api/v1/security/csrf").json()["token"]
        rejected_without_csrf = client.post(
            "/api/v1/profiles",
            headers={"Origin": ORIGIN},
            json={"name": "No CSRF", "config": _config()},
        )
        assert rejected_without_csrf.status_code == 403

        baseline = _upload(client, csrf, "baseline.csv", b"id,name\n00123,Ravi\n")
        updated = _upload(client, csrf, "updated.csv", b"id,name\n00123,Ravi K\n")
        profile = client.post(
            "/api/v1/profiles",
            headers=_mutation_headers(csrf),
            json={"name": "People", "config": _config()},
        )
        assert profile.status_code == 201, profile.text
        profile_id = profile.json()["id"]

        created = client.post(
            "/api/v1/comparisons",
            headers=_mutation_headers(csrf),
            json={
                "dataset_a_id": baseline["id"],
                "dataset_b_id": updated["id"],
                "config": _config(),
            },
        )
        assert created.status_code == 202, created.text
        job_id = created.json()["id"]
        expires = time.monotonic() + 10
        while time.monotonic() < expires:
            job = client.get(f"/api/v1/comparisons/{job_id}").json()
            if job["status"] not in {"queued", "running", "cancel_requested"}:
                break
            time.sleep(0.025)
        assert job["status"] == "completed", job

        modified = client.get(
            f"/api/v1/comparisons/{job_id}/results?category=modified&limit=1"
        ).json()["items"][0]
        decision = client.post(
            f"/api/v1/comparisons/{job_id}/decisions",
            headers=_mutation_headers(csrf),
            json={
                "record_id": modified["record_id"],
                "decision": "accept_new",
                "idempotency_key": "hosted-decision-0001",
            },
        )
        assert decision.status_code == 201, decision.text

        queued = client.post(
            f"/api/v1/comparisons/{job_id}/exports",
            headers=_mutation_headers(csrf),
            json={"format": "json", "categories": ["modified", "decisions"]},
        )
        assert queued.status_code == 202, queued.text
        export_id = queued.json()["id"]
        expires = time.monotonic() + 10
        while time.monotonic() < expires:
            export = client.get(f"/api/v1/exports/{export_id}").json()
            if export["status"] not in {"queued", "running"}:
                break
            time.sleep(0.025)
        assert export["status"] == "completed", export
        assert client.get(f"/api/v1/exports/{export_id}/download").status_code == 200

        logout = client.post("/api/v1/auth/logout", headers=_mutation_headers(csrf))
        assert logout.status_code == 204
        client.cookies.clear()
        bob_login = client.post(
            "/api/v1/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": "bob@example.test", "password": "bob-test-password-123456"},
        )
        assert bob_login.status_code == 200, bob_login.text
        bob_csrf = client.get("/api/v1/security/csrf").json()["token"]
        assert client.get("/api/v1/datasets").json()["items"] == []
        assert client.get(f"/api/v1/datasets/{baseline['id']}").status_code == 404
        assert client.get(f"/api/v1/comparisons/{job_id}").status_code == 404
        assert client.get(f"/api/v1/comparisons/{job_id}/decisions").status_code == 404
        assert (
            client.delete(
                f"/api/v1/profiles/{profile_id}", headers=_mutation_headers(bob_csrf)
            ).status_code
            == 404
        )
        assert client.get(f"/api/v1/exports/{export_id}").status_code == 404
        assert client.get(f"/api/v1/exports/{export_id}/download").status_code == 404


def test_hosted_login_rate_limit_and_https_required(tmp_path: Path) -> None:
    settings = Settings(
        mode="hosted",
        data_dir=tmp_path / "data",
        database_url=f"sqlite:///{(tmp_path / 'data' / 'test.db').as_posix()}",
        secret_key="another-hosted-test-secret-with-at-least-32-bytes",  # noqa: S106 - test-only key
        allowed_hosts=("testserver",),
        allowed_origins=(ORIGIN,),
        max_upload_bytes=2 * 1024 * 1024,
        max_rows=100_000,
        max_columns=100,
        max_field_length=10_000,
        max_xlsx_expanded_bytes=16 * 1024 * 1024,
        max_active_jobs=1,
        job_timeout_seconds=60,
        retention_days=30,
        session_ttl_hours=12,
        secure_cookies=True,
        max_result_storage_bytes=16 * 1024 * 1024,
        max_page_size=100,
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://testserver") as insecure_client:
        response = insecure_client.get("/api/v1/health")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "HTTPS_REQUIRED"

    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        for _ in range(5):
            response = client.post(
                "/api/v1/auth/login",
                headers={"Origin": ORIGIN},
                json={"username": "missing-user", "password": "wrong-password"},
            )
            assert response.status_code == 401
        limited = client.post(
            "/api/v1/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": "missing-user", "password": "wrong-password"},
        )
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "LOGIN_RATE_LIMITED"


def _config() -> dict[str, object]:
    return {
        "matching": {"mode": "unique_key", "key_columns": ["id"], "column_mapping": {}},
        "comparison": {"detect_duplicate_keys": True, "fuzzy_matching": False},
    }


def _mutation_headers(csrf: str) -> dict[str, str]:
    return {"Origin": ORIGIN, "X-DataTwin-CSRF": csrf}


def _upload(client: TestClient, csrf: str, filename: str, content: bytes) -> dict[str, str]:
    response = client.post(
        "/api/v1/datasets",
        headers=_mutation_headers(csrf),
        files={"file": (filename, content, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return response.json()["dataset"]
