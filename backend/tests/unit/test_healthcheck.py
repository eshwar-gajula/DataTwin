from __future__ import annotations

import pytest

from datatwin.healthcheck import readiness_request


def test_local_probe_uses_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATATWIN_MODE", "local")
    request = readiness_request()
    assert request.full_url == "http://127.0.0.1:8000/api/v1/ready"
    assert request.get_header("X-forwarded-proto") is None


def test_hosted_probe_uses_configured_host_and_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATATWIN_MODE", "hosted")
    monkeypatch.setenv("DATATWIN_ALLOWED_HOSTS", "data.example.org,localhost")
    request = readiness_request()
    assert request.get_header("Host") == "data.example.org"
    assert request.get_header("X-forwarded-proto") == "https"


def test_hosted_probe_rejects_missing_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATATWIN_MODE", "hosted")
    monkeypatch.delenv("DATATWIN_ALLOWED_HOSTS", raising=False)
    with pytest.raises(ValueError, match="allowed host"):
        readiness_request()
