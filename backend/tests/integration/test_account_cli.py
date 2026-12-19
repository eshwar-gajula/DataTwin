from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from datatwin import cli
from datatwin.config import Settings
from datatwin.db import make_engine, make_session_factory
from datatwin.models import User


def test_hosted_account_provisioning_requires_admin_and_preserves_roles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATATWIN_MODE", "hosted")
    monkeypatch.setenv("DATATWIN_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATATWIN_DATABASE_URL", "")
    monkeypatch.setenv("DATATWIN_SECRET_KEY", "test-only-secret-for-account-cli-123456789")
    monkeypatch.setenv("DATATWIN_ALLOWED_HOSTS", "data.example.org")
    monkeypatch.setenv("DATATWIN_ALLOWED_ORIGINS", "https://data.example.org")
    monkeypatch.setenv("DATATWIN_SECURE_COOKIES", "true")
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: "test-only-password-123456")

    def run(command: str, username: str) -> int:
        monkeypatch.setattr(sys, "argv", ["datatwin.cli", command, username])
        return cli.main()

    assert run("create-user", "reviewer") == 2
    assert run("bootstrap-admin", "admin") == 0
    assert run("bootstrap-admin", "second-admin") == 2
    assert run("create-user", "reviewer") == 0
    assert run("create-user", "reviewer") == 2
    engine = make_engine(Settings.from_env())
    try:
        with make_session_factory(engine)() as db:
            accounts = dict(db.execute(select(User.username, User.role)).all())
            assert accounts == {"admin": "admin", "reviewer": "user"}
    finally:
        engine.dispose()
