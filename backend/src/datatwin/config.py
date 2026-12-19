from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

from .errors import DataTwinError

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_PROJECT_ROOT / ".env", override=False)


def _csv_env(name: str, default: str) -> tuple[str, ...]:
    raw = os.environ.get(name, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError as exc:
            raise DataTwinError(
                "INVALID_CONFIGURATION", f"{name} must be an integer.", status_code=500
            ) from exc
    if not minimum <= value <= maximum:
        raise DataTwinError(
            "INVALID_CONFIGURATION",
            f"{name} must be between {minimum} and {maximum}.",
            status_code=500,
        )
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    mode: Literal["local", "hosted"]
    data_dir: Path
    database_url: str
    secret_key: str
    allowed_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]
    max_upload_bytes: int
    max_rows: int
    max_columns: int
    max_field_length: int
    max_xlsx_expanded_bytes: int
    max_active_jobs: int
    job_timeout_seconds: int
    retention_days: int
    session_ttl_hours: int
    secure_cookies: bool
    max_result_storage_bytes: int
    max_page_size: int

    @classmethod
    def from_env(cls) -> Settings:
        mode = os.environ.get("DATATWIN_MODE", "local").strip().lower()
        if mode not in {"local", "hosted"}:
            raise DataTwinError(
                "INVALID_CONFIGURATION", "DATATWIN_MODE must be local or hosted.", status_code=500
            )

        configured_data_dir = os.environ.get("DATATWIN_DATA_DIR")
        default_data_dir = Path.home() / ".datatwin"
        data_dir = (
            Path(configured_data_dir).expanduser() if configured_data_dir else default_data_dir
        )
        data_dir = data_dir.resolve()

        secret_key = os.environ.get("DATATWIN_SECRET_KEY", "")
        if mode == "hosted" and len(secret_key.encode("utf-8")) < 32:
            raise DataTwinError(
                "INVALID_CONFIGURATION",
                "Hosted mode requires DATATWIN_SECRET_KEY with at least 32 bytes of entropy.",
                status_code=500,
            )
        if not secret_key:
            secret_key = secrets.token_urlsafe(48)

        db_url = os.environ.get("DATATWIN_DATABASE_URL", "").strip()
        if not db_url:
            db_url = f"sqlite:///{(data_dir / 'datatwin.db').as_posix()}"

        allowed_hosts = _csv_env(
            "DATATWIN_ALLOWED_HOSTS",
            "127.0.0.1,localhost" if mode == "local" else "",
        )
        allowed_origins = _csv_env(
            "DATATWIN_ALLOWED_ORIGINS",
            "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8010,http://localhost:8010"
            if mode == "local"
            else "",
        )
        if mode == "hosted" and (not allowed_hosts or not allowed_origins):
            raise DataTwinError(
                "INVALID_CONFIGURATION",
                "Hosted mode requires explicit DATATWIN_ALLOWED_HOSTS and DATATWIN_ALLOWED_ORIGINS.",
                status_code=500,
            )
        if any(host == "*" for host in allowed_hosts) or any(
            origin == "*" for origin in allowed_origins
        ):
            raise DataTwinError(
                "INVALID_CONFIGURATION",
                "Wildcard hosts and origins are not allowed.",
                status_code=500,
            )

        secure_raw = os.environ.get("DATATWIN_SECURE_COOKIES", "true").strip().lower()
        secure_cookies = secure_raw not in {"0", "false", "no"}
        if mode == "hosted" and not secure_cookies:
            raise DataTwinError(
                "INVALID_CONFIGURATION", "Hosted mode requires secure cookies.", status_code=500
            )

        return cls(
            mode=mode,  # type: ignore[arg-type]
            data_dir=data_dir,
            database_url=db_url,
            secret_key=secret_key,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
            max_upload_bytes=_int_env(
                "DATATWIN_MAX_UPLOAD_BYTES", 500 * 1024 * 1024, 1024, 8 * 1024**3
            ),
            max_rows=_int_env("DATATWIN_MAX_ROWS", 1_000_000, 1, 10_000_000),
            max_columns=_int_env("DATATWIN_MAX_COLUMNS", 500, 1, 10_000),
            max_field_length=_int_env("DATATWIN_MAX_FIELD_LENGTH", 100_000, 1, 10_000_000),
            max_xlsx_expanded_bytes=_int_env(
                "DATATWIN_MAX_XLSX_EXPANDED_BYTES", 2 * 1024**3, 1024, 20 * 1024**3
            ),
            max_active_jobs=_int_env("DATATWIN_MAX_ACTIVE_JOBS", 1, 1, 16),
            job_timeout_seconds=_int_env("DATATWIN_JOB_TIMEOUT_SECONDS", 3600, 10, 86_400),
            retention_days=_int_env("DATATWIN_RETENTION_DAYS", 30, 1, 3650),
            session_ttl_hours=_int_env("DATATWIN_SESSION_TTL_HOURS", 12, 1, 720),
            secure_cookies=secure_cookies,
            max_result_storage_bytes=_int_env(
                "DATATWIN_MAX_RESULT_STORAGE_BYTES", 10 * 1024**3, 1024, 100 * 1024**3
            ),
            max_page_size=_int_env("DATATWIN_MAX_PAGE_SIZE", 200, 10, 1000),
        )
