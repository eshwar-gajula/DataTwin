from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datatwin.config import Settings
from datatwin.main import create_app


@pytest.fixture
def local_settings(tmp_path: Path) -> Settings:
    return Settings(
        mode="local",
        data_dir=tmp_path / "data",
        database_url=f"sqlite:///{(tmp_path / 'data' / 'test.db').as_posix()}",
        secret_key="test-secret-key-that-is-long-enough-123456",  # noqa: S106 - test-only key
        allowed_hosts=("testserver",),
        allowed_origins=("http://testserver",),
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


@pytest.fixture
def local_app(local_settings: Settings):
    return create_app(local_settings)


@pytest.fixture
def local_client(local_app):
    with TestClient(local_app, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def csrf(local_client: TestClient) -> str:
    response = local_client.get("/api/v1/security/csrf", headers={"Origin": "http://testserver"})
    assert response.status_code == 200
    return response.json()["token"]
