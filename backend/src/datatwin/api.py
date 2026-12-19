from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import __version__
from .config import Settings
from .engine import preflight as engine_preflight
from .errors import DataTwinError
from .ingestion import inspect_file, load_frame, preview_rows, read_source_row
from .models import (
    AuditEvent,
    AuthSession,
    ComparisonJob,
    ComparisonProfile,
    Dataset,
    ExportJob,
    ReconciliationDecision,
    ResultLocator,
    new_id,
    utcnow,
)
from .schemas import (
    CompareRequest,
    ComparisonConfig,
    DatasetList,
    DecisionCreate,
    ExportCreate,
    LoginRequest,
    PreflightRequest,
    ProfileCreate,
)
from .security import (
    Identity,
    csrf_for_session,
    decode_session_cookie,
    get_identity,
    optional_identity,
    session_cookie_name,
)
from .security import (
    login as create_login,
)
from .storage import Storage, artifact_at, artifact_page, iter_artifact, validate_internal_id

logger = logging.getLogger("datatwin.api")
router = APIRouter(prefix="/api/v1")


def get_db(request: Request) -> Generator[Session, None, None]:
    factory = request.app.state.session_factory
    db = factory()
    try:
        yield db
    finally:
        db.close()


def require_identity(request: Request, db: Session = Depends(get_db)) -> Identity:
    return get_identity(request, db)


def _owner_id(settings: Settings, identity: Identity) -> str | None:
    return identity.user_id if settings.mode == "hosted" else None


def _owned(resource: Any, identity: Identity, settings: Settings) -> bool:
    return resource.owner_id == _owner_id(settings, identity)


def _not_found() -> DataTwinError:
    return DataTwinError("NOT_FOUND", "The requested resource was not found.", status_code=404)


def _get_dataset(db: Session, storage_id: str, identity: Identity, settings: Settings) -> Dataset:
    validate_internal_id(storage_id)
    dataset = db.get(Dataset, storage_id)
    if dataset is None or not _owned(dataset, identity, settings):
        raise _not_found()
    return dataset


def _get_job(db: Session, job_id: str, identity: Identity, settings: Settings) -> ComparisonJob:
    validate_internal_id(job_id)
    job = db.get(ComparisonJob, job_id)
    if job is None or not _owned(job, identity, settings):
        raise _not_found()
    return job


def _get_export(db: Session, export_id: str, identity: Identity, settings: Settings) -> ExportJob:
    validate_internal_id(export_id)
    export = db.get(ExportJob, export_id)
    if export is None or not _owned(export, identity, settings):
        raise _not_found()
    return export


def _dataset_summary(dataset: Dataset) -> dict[str, Any]:
    return {
        "id": dataset.id,
        "filename": dataset.original_filename,
        "format": dataset.file_format,
        "sha256": dataset.sha256,
        "size_bytes": dataset.size_bytes,
        "row_count": dataset.row_count,
        "column_count": dataset.column_count,
        "schema": json.loads(dataset.schema_json),
        "created_at": dataset.created_at.isoformat(),
    }


def _job_summary(job: ComparisonJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "dataset_a_id": job.dataset_a_id,
        "dataset_b_id": job.dataset_b_id,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "summary": json.loads(job.summary_json) if job.summary_json else None,
        "config": json.loads(job.config_json),
        "engine_version": job.engine_version,
        "error": {"code": job.error_code, "message": job.error_message} if job.error_code else None,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def _export_summary(export: ExportJob) -> dict[str, Any]:
    return {
        "id": export.id,
        "job_id": export.job_id,
        "format": export.format,
        "categories": json.loads(export.categories_json),
        "status": export.status,
        "byte_size": export.byte_size,
        "error_code": export.error_code,
        "download_url": f"/api/v1/exports/{export.id}/download"
        if export.status == "completed"
        else None,
        "created_at": export.created_at.isoformat(),
        "finished_at": export.finished_at.isoformat() if export.finished_at else None,
    }


def _parse_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    if len(cursor) > 64:
        raise DataTwinError("INVALID_CURSOR", "The result cursor is invalid.")
    try:
        decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
        offset = int(decoded)
    except (ValueError, UnicodeDecodeError) as exc:
        raise DataTwinError("INVALID_CURSOR", "The result cursor is invalid.") from exc
    if offset < 0 or offset > 2_147_483_647:
        raise DataTwinError("INVALID_CURSOR", "The result cursor is outside the supported range.")
    return offset


def _cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode("ascii")).decode("ascii").rstrip("=")


def _with_decision(db: Session, job_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = [item["record_id"] for item in items]
    if not ids:
        return items
    decisions = list(
        db.scalars(
            select(ReconciliationDecision)
            .where(
                ReconciliationDecision.job_id == job_id, ReconciliationDecision.record_id.in_(ids)
            )
            .order_by(ReconciliationDecision.created_at, ReconciliationDecision.id)
        )
    )
    latest: dict[str, ReconciliationDecision] = {}
    for decision_row in decisions:
        latest[decision_row.record_id] = decision_row
    for item in items:
        decision = latest.get(item["record_id"])
        item["decision_state"] = decision.decision if decision else None
        item["decision"] = (
            {
                "id": decision.id,
                "decision": decision.decision,
                "comment": decision.comment,
                "selected_values": json.loads(decision.selected_values_json or "{}"),
                "actor": decision.actor,
                "created_at": decision.created_at.isoformat(),
                "version": decision.version,
            }
            if decision
            else None
        )
    return items


def _clean_filename(filename: str | None, extension: str) -> str:
    raw = filename or f"dataset.{extension}"
    base = PureWindowsPath(PurePosixPath(raw.replace("\\", "/")).name).name
    safe = "".join(char for char in base if ord(char) >= 32 and ord(char) != 127).strip()
    if not safe:
        safe = f"dataset.{extension}"
    return safe[:255]


def _check_schema_config(dataset_a: Dataset, dataset_b: Dataset, config: ComparisonConfig) -> None:
    schema_a, schema_b = json.loads(dataset_a.schema_json), json.loads(dataset_b.schema_json)
    columns_a = {item["name"] for item in schema_a["columns"]}
    columns_b = {item["name"] for item in schema_b["columns"]}
    for a, b in config.matching.resolved_pairs():
        if a not in columns_a or b not in columns_b:
            raise DataTwinError(
                "INVALID_MATCHING_KEY",
                "One or more matching key columns are missing from the selected datasets.",
            )
    if (
        set(config.matching.column_mapping) - columns_a
        or set(config.matching.column_mapping.values()) - columns_b
    ):
        raise DataTwinError(
            "INVALID_COLUMN_MAPPING",
            "A column mapping references a field missing from the selected datasets.",
        )
    specified_a = (
        set(config.comparison.included_columns)
        | set(config.comparison.ignore_columns)
        | set(config.normalization.case_insensitive_columns)
        | set(config.normalization.column_types)
        | set(config.normalization.date_formats)
        | set(config.normalization.decimal_places)
        | set(config.comparison.numeric_tolerances)
    )
    if specified_a - columns_a:
        raise DataTwinError(
            "INVALID_COMPARISON_RULE",
            "A comparison rule references a field missing from Dataset A.",
        )


def _audit(
    db: Session,
    request: Request,
    owner_id: str | None,
    event_type: str,
    resource_id: str | None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditEvent(
            owner_id=owner_id,
            event_type=event_type,
            resource_id=resource_id,
            request_id=getattr(request.state, "request_id", "unknown"),
            details_json=json.dumps(details or {}, ensure_ascii=False, separators=(",", ":")),
        )
    )


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    return {"status": "ok", "mode": settings.mode, "version": __version__}


@router.get("/ready")
def ready(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    db.execute(select(1))
    storage: Storage = request.app.state.storage
    if not storage.root.is_dir():
        raise DataTwinError(
            "NOT_READY", "The configured data directory is not available.", status_code=503
        )
    return {"status": "ready", "mode": request.app.state.settings.mode}


@router.get("/security/csrf")
def csrf_token(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    if settings.mode == "local":
        return {"token": request.app.state.local_csrf_token}
    identity = optional_identity(request, db)
    if identity is None:
        raise DataTwinError("AUTHENTICATION_REQUIRED", "Sign in is required.", status_code=401)
    cookie = request.cookies.get(session_cookie_name(settings), "")
    session_id = decode_session_cookie(cookie, settings)
    if session_id is None:
        raise DataTwinError("AUTHENTICATION_REQUIRED", "Sign in is required.", status_code=401)
    return {"token": csrf_for_session(session_id, settings)}


@router.post("/auth/login")
def auth_login(
    body: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    user, _session, cookie = create_login(request, db, settings, body.username, body.password)
    db.add(
        AuditEvent(
            owner_id=user.id,
            event_type="auth.login",
            resource_id=user.id,
            request_id=getattr(request.state, "request_id", "unknown"),
            details_json="{}",
        )
    )
    db.commit()
    request.state.login_cookie = cookie
    return {"authenticated": True, "username": user.username, "role": user.role}


@router.post("/auth/logout", status_code=204)
def auth_logout(
    request: Request, identity: Identity = Depends(require_identity), db: Session = Depends(get_db)
) -> Response:
    settings: Settings = request.app.state.settings
    if settings.mode == "hosted":
        cookie = request.cookies.get(session_cookie_name(settings), "")
        session_id = decode_session_cookie(cookie, settings)
        if session_id:
            session = db.get(AuthSession, session_id)
            if session:
                session.revoked = True
                db.commit()
    request.state.clear_session_cookie = True
    return Response(status_code=204)


@router.get("/auth/me")
def auth_me(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    identity = optional_identity(request, db)
    if settings.mode == "local":
        return {"authenticated": False, "mode": "local", "registration_enabled": False}
    if identity is None:
        return {"authenticated": False, "mode": "hosted", "registration_enabled": False}
    return {
        "authenticated": True,
        "mode": "hosted",
        "username": identity.username,
        "role": identity.role,
    }


@router.get("/datasets", response_model=DatasetList)
def list_datasets(
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    rows = db.scalars(
        select(Dataset)
        .where(Dataset.owner_id == _owner_id(settings, identity))
        .order_by(Dataset.created_at.desc())
        .limit(100)
    )
    return {"items": [_dataset_summary(row) for row in rows]}


@router.post("/datasets", status_code=201)
async def upload_dataset(
    request: Request,
    file: UploadFile = File(...),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    storage: Storage = request.app.state.storage
    filename = file.filename or "dataset"
    extension = (
        PureWindowsPath(PurePosixPath(filename.replace("\\", "/")).name).suffix.lower().lstrip(".")
    )
    if extension not in {"csv", "xlsx"}:
        raise DataTwinError(
            "UNSUPPORTED_FILE_TYPE", "Upload a CSV (.csv) or Excel workbook (.xlsx) file."
        )
    display_filename = _clean_filename(filename, extension)
    dataset_id = new_id()
    temporary_dir = storage.path("tmp/uploads")
    temporary_dir.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{dataset_id}-", suffix=f".{extension}", dir=temporary_dir
    )
    os.close(fd)
    temp_path = Path(temp_name).resolve()
    if not temp_path.is_relative_to(storage.root):
        temp_path.unlink(missing_ok=True)
        raise DataTwinError(
            "INVALID_STORAGE_KEY", "The temporary upload path is invalid.", status_code=500
        )
    digest = hashlib.sha256()
    size = 0
    try:
        with temp_path.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise DataTwinError(
                        "UPLOAD_LIMIT_EXCEEDED",
                        f"The upload exceeds the configured {settings.max_upload_bytes // (1024 * 1024)} MiB file limit.",
                        status_code=413,
                    )
                digest.update(chunk)
                destination.write(chunk)
            destination.flush()
            os.fsync(destination.fileno())
        if size == 0:
            raise DataTwinError("EMPTY_FILE", "The uploaded file is empty.")
        schema = await asyncio.to_thread(inspect_file, temp_path, extension, settings)
        directory = storage.make_dataset_directory(dataset_id)
        target = storage.dataset_source_path(dataset_id, extension)
        try:
            os.replace(temp_path, target)
            dataset = Dataset(
                id=dataset_id,
                owner_id=_owner_id(settings, identity),
                storage_key=f"datasets/{dataset_id}/source.{extension}",
                original_filename=display_filename,
                file_format=extension,
                sha256=digest.hexdigest(),
                size_bytes=size,
                row_count=schema["row_count"],
                column_count=schema["column_count"],
                schema_json=json.dumps(schema, ensure_ascii=False, separators=(",", ":")),
                expires_at=utcnow() + timedelta(days=settings.retention_days),
            )
            db.add(dataset)
            _audit(
                db,
                request,
                dataset.owner_id,
                "dataset.uploaded",
                dataset.id,
                {"format": extension, "size_bytes": size, "row_count": schema["row_count"]},
            )
            db.commit()
            db.refresh(dataset)
            return {"dataset": _dataset_summary(dataset)}
        except Exception:
            storage.remove_path(directory)
            raise
    finally:
        temp_path.unlink(missing_ok=True)
        await file.close()


@router.get("/datasets/{dataset_id}")
def dataset_detail(
    dataset_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dataset = _get_dataset(db, dataset_id, identity, request.app.state.settings)
    return {"dataset": _dataset_summary(dataset)}


@router.get("/datasets/{dataset_id}/preview")
def dataset_preview(
    dataset_id: str,
    request: Request,
    limit: int = Query(default=25, ge=1),
    cursor: str | None = Query(default=None),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    if limit > settings.max_page_size:
        raise DataTwinError(
            "PAGE_LIMIT_EXCEEDED", f"Preview page size cannot exceed {settings.max_page_size}."
        )
    dataset = _get_dataset(db, dataset_id, identity, settings)
    offset = _parse_cursor(cursor)
    schema = json.loads(dataset.schema_json)
    rows = preview_rows(
        request.app.state.storage.path(dataset.storage_key),
        dataset.file_format,
        schema,
        settings,
        offset=offset,
        limit=limit,
    )
    next_cursor = _cursor(offset + len(rows)) if offset + len(rows) < dataset.row_count else None
    return {
        "dataset_id": dataset.id,
        "offset": offset,
        "limit": limit,
        "total_rows": dataset.row_count,
        "next_cursor": next_cursor,
        "rows": rows,
    }


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete_dataset(
    dataset_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> Response:
    settings: Settings = request.app.state.settings
    dataset = _get_dataset(db, dataset_id, identity, settings)
    referenced = db.scalar(
        select(ComparisonJob.id)
        .where(
            (ComparisonJob.dataset_a_id == dataset.id) | (ComparisonJob.dataset_b_id == dataset.id)
        )
        .limit(1)
    )
    if referenced:
        raise DataTwinError(
            "DATASET_IN_USE",
            "This dataset is referenced by a comparison. It will be removed after its retained comparison history expires.",
            status_code=409,
        )
    _audit(db, request, dataset.owner_id, "dataset.deleted", dataset.id)
    db.delete(dataset)
    db.commit()
    request.app.state.storage.remove(f"datasets/{dataset.id}")
    return Response(status_code=204)


@router.post("/comparisons/preflight")
def comparison_preflight(
    body: PreflightRequest,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    dataset_a = _get_dataset(db, body.dataset_a_id, identity, settings)
    dataset_b = _get_dataset(db, body.dataset_b_id, identity, settings)
    if dataset_a.id == dataset_b.id:
        raise DataTwinError("INVALID_DATASETS", "Choose two different datasets to compare.")
    _check_schema_config(dataset_a, dataset_b, body.config)
    frame_a = load_frame(
        request.app.state.storage.path(dataset_a.storage_key),
        dataset_a.file_format,
        json.loads(dataset_a.schema_json),
        settings,
    )
    frame_b = load_frame(
        request.app.state.storage.path(dataset_b.storage_key),
        dataset_b.file_format,
        json.loads(dataset_b.schema_json),
        settings,
    )
    result = engine_preflight(
        frame_a,
        frame_b,
        body.config,
        json.loads(dataset_a.schema_json),
        json.loads(dataset_b.schema_json),
    )
    return result


@router.get("/comparisons")
def list_comparisons(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    owner = _owner_id(settings, identity)
    offset = _parse_cursor(cursor)
    filters = ComparisonJob.owner_id == owner
    total = db.scalar(select(func.count()).select_from(ComparisonJob).where(filters)) or 0
    jobs = db.scalars(
        select(ComparisonJob)
        .where(filters)
        .order_by(ComparisonJob.created_at.desc(), ComparisonJob.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = [_job_summary(job) for job in jobs]
    next_cursor = _cursor(offset + len(items)) if offset + len(items) < total else None
    return {"items": items, "total": total, "next_cursor": next_cursor}


@router.post("/comparisons", status_code=202)
def create_comparison(
    body: CompareRequest,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    dataset_a = _get_dataset(db, body.dataset_a_id, identity, settings)
    dataset_b = _get_dataset(db, body.dataset_b_id, identity, settings)
    if dataset_a.id == dataset_b.id:
        raise DataTwinError("INVALID_DATASETS", "Choose two different datasets to compare.")
    _check_schema_config(dataset_a, dataset_b, body.config)
    active = (
        db.scalar(
            select(func.count())
            .select_from(ComparisonJob)
            .where(
                ComparisonJob.status.in_(["queued", "running", "cancel_requested"]),
            )
        )
        or 0
    )
    if active >= settings.max_active_jobs:
        raise DataTwinError(
            "ACTIVE_JOB_LIMIT",
            "The configured number of active comparisons is already running.",
            status_code=429,
        )
    job = ComparisonJob(
        id=new_id(),
        owner_id=_owner_id(settings, identity),
        dataset_a_id=dataset_a.id,
        dataset_b_id=dataset_b.id,
        config_json=body.config.model_dump_json(),
        status="queued",
        stage="queued",
        progress=None,
        expires_at=utcnow() + timedelta(days=settings.retention_days),
    )
    db.add(job)
    _audit(db, request, job.owner_id, "comparison.queued", job.id)
    db.commit()
    try:
        request.app.state.job_manager.submit_comparison(job.id)
    except DataTwinError:
        job.status = "failed"
        job.error_code = "SERVICE_STOPPING"
        job.error_message = "The comparison service is shutting down. Try again shortly."
        job.finished_at = utcnow()
        db.commit()
        raise
    return {
        "id": job.id,
        "status": job.status,
        "status_url": f"/api/v1/comparisons/{job.id}",
        "progress_url": f"/api/v1/comparisons/{job.id}/progress",
    }


@router.get("/comparisons/{job_id}")
def comparison_detail(
    job_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = _get_job(db, job_id, identity, request.app.state.settings)
    return _job_summary(job)


@router.get("/comparisons/{job_id}/progress")
def comparison_progress(
    job_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = _get_job(db, job_id, identity, request.app.state.settings)
    return {
        "id": job.id,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "updated_at": (job.finished_at or job.started_at or job.created_at).isoformat(),
    }


@router.post("/comparisons/{job_id}/cancel")
def cancel_comparison(
    job_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = _get_job(db, job_id, identity, request.app.state.settings)
    if job.status == "cancel_requested":
        return {"id": job.id, "status": job.status}
    if job.status not in {"queued", "running"}:
        raise DataTwinError(
            "INVALID_JOB_STATE",
            "Only queued or running comparisons can be cancelled.",
            status_code=409,
        )
    job.status = "cancel_requested"
    job.stage = "cancellation_requested"
    _audit(db, request, job.owner_id, "comparison.cancel_requested", job.id)
    db.commit()
    request.app.state.job_manager.cancel(job.id)
    return {"id": job.id, "status": job.status}


@router.get("/comparisons/{job_id}/results")
def comparison_results(
    job_id: str,
    request: Request,
    category: Literal["added", "removed", "modified", "unchanged", "ambiguous"] = Query(
        default="modified"
    ),
    limit: int = Query(default=50, ge=1),
    cursor: str | None = Query(default=None),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    job = _get_job(db, job_id, identity, settings)
    if job.status != "completed":
        raise DataTwinError(
            "RESULTS_NOT_READY",
            "Comparison results are available when the job completes.",
            status_code=409,
        )
    if limit > settings.max_page_size:
        raise DataTwinError(
            "PAGE_LIMIT_EXCEEDED", f"Result page size cannot exceed {settings.max_page_size}."
        )
    offset = _parse_cursor(cursor)
    items, total = artifact_page(request.app.state.storage, job.id, category, offset, limit)
    items = _with_decision(db, job.id, items)
    next_cursor = _cursor(offset + len(items)) if offset + len(items) < total else None
    return {
        "job_id": job.id,
        "category": category,
        "items": items,
        "total": total,
        "next_cursor": next_cursor,
    }


@router.get("/comparisons/{job_id}/results/{record_id}")
def comparison_result_detail(
    job_id: str,
    record_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    job = _get_job(db, job_id, identity, settings)
    locator = db.get(ResultLocator, (job.id, record_id))
    if locator is None:
        raise _not_found()
    record, _offset = artifact_at(
        request.app.state.storage, job.id, locator.category, locator.sequence
    )
    dataset_a = db.get(Dataset, job.dataset_a_id)
    dataset_b = db.get(Dataset, job.dataset_b_id)
    if dataset_a is None or dataset_b is None:
        raise _not_found()
    schema_a, schema_b = json.loads(dataset_a.schema_json), json.loads(dataset_b.schema_json)
    row_nums = record.get("row_numbers", {})
    values_a = None
    values_b = None
    if "a" in row_nums:
        values_a = read_source_row(
            request.app.state.storage.path(dataset_a.storage_key),
            dataset_a.file_format,
            schema_a,
            settings,
            row_nums["a"],
        )
    if "b" in row_nums:
        values_b = read_source_row(
            request.app.state.storage.path(dataset_b.storage_key),
            dataset_b.file_format,
            schema_b,
            settings,
            row_nums["b"],
        )
    items = _with_decision(db, job.id, [record])
    return {
        "record": {**items[0], "values_a": values_a, "values_b": values_b},
        "config": json.loads(job.config_json),
    }


@router.get("/comparisons/{job_id}/duplicates")
def comparison_duplicates(
    job_id: str,
    request: Request,
    group_type: Literal["exact_row", "duplicate_key"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1),
    cursor: str | None = Query(default=None),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    job = _get_job(db, job_id, identity, settings)
    if job.status != "completed":
        raise DataTwinError(
            "RESULTS_NOT_READY",
            "Duplicate groups are available when the job completes.",
            status_code=409,
        )
    if limit > settings.max_page_size:
        raise DataTwinError(
            "PAGE_LIMIT_EXCEEDED", f"Result page size cannot exceed {settings.max_page_size}."
        )
    offset = _parse_cursor(cursor)
    if group_type is None:
        items, total = artifact_page(request.app.state.storage, job.id, "duplicates", offset, limit)
        next_cursor = _cursor(offset + len(items)) if offset + len(items) < total else None
        return {"job_id": job.id, "items": items, "total": total, "next_cursor": next_cursor}
    # Group type filtering uses the deterministic artifact order and only retains a bounded page.
    selected: list[dict[str, Any]] = []
    seen = 0
    for item in iter_artifact(request.app.state.storage, job.id, "duplicates"):
        if item.get("group_type") != group_type:
            continue
        if seen >= offset and len(selected) < limit:
            selected.append(item)
        seen += 1
    next_cursor = _cursor(offset + len(selected)) if offset + len(selected) < seen else None
    return {"job_id": job.id, "items": selected, "total": seen, "next_cursor": next_cursor}


@router.get("/comparisons/{job_id}/conflicts")
def comparison_conflicts(
    job_id: str,
    request: Request,
    state: Literal["unresolved", "resolved", "deferred"] = Query(default="unresolved"),
    limit: int = Query(default=50, ge=1),
    cursor: str | None = Query(default=None),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from sqlalchemy.orm import aliased

    settings: Settings = request.app.state.settings
    job = _get_job(db, job_id, identity, settings)
    if job.status != "completed":
        raise DataTwinError(
            "RESULTS_NOT_READY", "Conflicts are available when the job completes.", status_code=409
        )
    if limit > settings.max_page_size:
        raise DataTwinError(
            "PAGE_LIMIT_EXCEEDED", f"Result page size cannot exceed {settings.max_page_size}."
        )
    offset = _parse_cursor(cursor)
    latest_id = (
        select(ReconciliationDecision.id)
        .where(
            ReconciliationDecision.job_id == ResultLocator.job_id,
            ReconciliationDecision.record_id == ResultLocator.record_id,
        )
        .order_by(ReconciliationDecision.created_at.desc(), ReconciliationDecision.id.desc())
        .limit(1)
        .correlate(ResultLocator)
        .scalar_subquery()
    )
    latest = aliased(ReconciliationDecision)
    query = (
        select(ResultLocator, latest)
        .outerjoin(latest, latest.id == latest_id)
        .where(
            ResultLocator.job_id == job.id, ResultLocator.category.in_(["modified", "ambiguous"])
        )
    )
    if state == "unresolved":
        query = query.where(latest.id.is_(None))
    elif state == "deferred":
        query = query.where(latest.decision == "defer")
    else:
        query = query.where(latest.id.is_not(None), latest.decision != "defer")
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(ResultLocator.category, ResultLocator.sequence).offset(offset).limit(limit)
    ).all()
    items: list[dict[str, Any]] = []
    for locator, decision in rows:
        record, _ = artifact_at(
            request.app.state.storage, job.id, locator.category, locator.sequence
        )
        if decision:
            record["decision_state"] = decision.decision
            record["decision"] = {
                "id": decision.id,
                "decision": decision.decision,
                "comment": decision.comment,
                "selected_values": json.loads(decision.selected_values_json or "{}"),
                "actor": decision.actor,
                "created_at": decision.created_at.isoformat(),
                "version": decision.version,
            }
        items.append(record)
    next_cursor = _cursor(offset + len(items)) if offset + len(items) < total else None
    return {
        "job_id": job.id,
        "state": state,
        "items": items,
        "total": total,
        "next_cursor": next_cursor,
    }


@router.get("/comparisons/{job_id}/decisions")
def list_decisions(
    job_id: str,
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = _get_job(db, job_id, identity, request.app.state.settings)
    rows = db.scalars(
        select(ReconciliationDecision)
        .where(ReconciliationDecision.job_id == job.id)
        .order_by(ReconciliationDecision.created_at.desc(), ReconciliationDecision.id.desc())
        .limit(limit)
    )
    return {
        "job_id": job.id,
        "items": [
            {
                "id": item.id,
                "record_id": item.record_id,
                "decision": item.decision,
                "selected_values": json.loads(item.selected_values_json or "{}"),
                "comment": item.comment,
                "actor": item.actor,
                "created_at": item.created_at.isoformat(),
                "version": item.version,
            }
            for item in rows
        ],
    }


@router.post("/comparisons/{job_id}/decisions", status_code=201, response_model=None)
def create_decision(
    job_id: str,
    body: DecisionCreate,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any] | Response:
    settings: Settings = request.app.state.settings
    job = _get_job(db, job_id, identity, settings)
    if job.status != "completed":
        raise DataTwinError(
            "RESULTS_NOT_READY",
            "Reconciliation decisions can be added after the comparison completes.",
            status_code=409,
        )
    locator = db.get(ResultLocator, (job.id, body.record_id))
    if locator is None or locator.category not in {"modified", "ambiguous"}:
        raise DataTwinError(
            "NOT_A_CONFLICT",
            "Decisions can only be recorded for modified or ambiguous records.",
            status_code=409,
        )
    record, _ = artifact_at(request.app.state.storage, job.id, locator.category, locator.sequence)
    if locator.category == "ambiguous" and body.decision not in {"mark_resolved", "defer"}:
        raise DataTwinError(
            "AMBIGUOUS_RECORD",
            "Ambiguous records cannot be accepted or merged until they have a safe counterpart.",
            status_code=409,
        )
    changed_columns = set(record.get("changed_columns", []))
    if body.decision == "merge" and set(body.selected_values) != changed_columns:
        raise DataTwinError(
            "INVALID_MERGE_FIELD",
            "A merge decision must select a value for every changed field and no unchanged fields.",
        )
    existing = db.scalar(
        select(ReconciliationDecision).where(
            ReconciliationDecision.job_id == job.id,
            ReconciliationDecision.idempotency_key == body.idempotency_key,
        )
    )
    values_json = json.dumps(
        body.selected_values, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    if existing is not None:
        if (
            existing.record_id == body.record_id
            and existing.decision == body.decision
            and (existing.selected_values_json or "{}") == values_json
            and existing.comment == body.comment
        ):
            return JSONResponse(
                status_code=200,
                content={
                    "id": existing.id,
                    "record_id": existing.record_id,
                    "decision": existing.decision,
                    "version": existing.version,
                    "idempotent_replay": True,
                },
            )
        raise DataTwinError(
            "IDEMPOTENCY_KEY_REUSED",
            "That idempotency key was already used for a different decision.",
            status_code=409,
        )
    latest = db.scalar(
        select(ReconciliationDecision)
        .where(
            ReconciliationDecision.job_id == job.id,
            ReconciliationDecision.record_id == body.record_id,
        )
        .order_by(ReconciliationDecision.version.desc())
        .limit(1)
    )
    decision = ReconciliationDecision(
        id=new_id(),
        job_id=job.id,
        owner_id=job.owner_id,
        record_id=body.record_id,
        decision=body.decision,
        selected_values_json=values_json if body.decision == "merge" else None,
        comment=body.comment,
        actor=identity.username,
        idempotency_key=body.idempotency_key,
        version=(latest.version + 1) if latest else 1,
    )
    db.add(decision)
    _audit(
        db,
        request,
        job.owner_id,
        "reconciliation.decision_recorded",
        job.id,
        {"decision": body.decision, "record_id": body.record_id, "version": decision.version},
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DataTwinError(
            "IDEMPOTENCY_KEY_REUSED",
            "A decision with that idempotency key already exists.",
            status_code=409,
        ) from None
    return {
        "id": decision.id,
        "record_id": decision.record_id,
        "decision": decision.decision,
        "version": decision.version,
        "idempotent_replay": False,
    }


@router.get("/profiles")
def list_profiles(
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    rows = db.scalars(
        select(ComparisonProfile)
        .where(ComparisonProfile.owner_id == _owner_id(settings, identity))
        .order_by(ComparisonProfile.name)
        .limit(200)
    )
    return {
        "items": [
            {
                "id": row.id,
                "name": row.name,
                "config": json.loads(row.config_json),
                "created_at": row.created_at.isoformat(),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ]
    }


@router.post("/profiles", status_code=201)
def create_profile(
    body: ProfileCreate,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    name = body.name.strip()
    owner = _owner_id(settings, identity)
    duplicate = db.scalar(
        select(ComparisonProfile.id).where(
            ComparisonProfile.owner_id == owner,
            func.lower(ComparisonProfile.name) == name.casefold(),
        )
    )
    if duplicate:
        raise DataTwinError(
            "PROFILE_EXISTS", "A profile with that name already exists.", status_code=409
        ) from None
    profile = ComparisonProfile(
        id=new_id(), owner_id=owner, name=name, config_json=body.config.model_dump_json()
    )
    db.add(profile)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DataTwinError(
            "PROFILE_EXISTS", "A profile with that name already exists.", status_code=409
        ) from None
    return {
        "id": profile.id,
        "name": profile.name,
        "config": json.loads(profile.config_json),
        "created_at": profile.created_at.isoformat(),
    }


@router.delete("/profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> Response:
    validate_internal_id(profile_id)
    settings: Settings = request.app.state.settings
    profile = db.get(ComparisonProfile, profile_id)
    if profile is None or not _owned(profile, identity, settings):
        raise _not_found()
    db.delete(profile)
    db.commit()
    return Response(status_code=204)


@router.post("/comparisons/{job_id}/exports", status_code=202)
def create_export(
    job_id: str,
    body: ExportCreate,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    job = _get_job(db, job_id, identity, settings)
    if job.status != "completed":
        raise DataTwinError(
            "RESULTS_NOT_READY",
            "Reports are available after the comparison completes.",
            status_code=409,
        )
    export = ExportJob(
        id=new_id(),
        job_id=job.id,
        owner_id=job.owner_id,
        format=body.format,
        categories_json=json.dumps(body.categories, separators=(",", ":")),
        status="queued",
        expires_at=utcnow() + timedelta(days=settings.retention_days),
    )
    db.add(export)
    _audit(db, request, job.owner_id, "export.queued", export.id, {"format": body.format})
    db.commit()
    try:
        request.app.state.job_manager.submit_export(export.id)
    except DataTwinError:
        export.status = "failed"
        export.error_code = "SERVICE_STOPPING"
        export.finished_at = utcnow()
        db.commit()
        raise
    return _export_summary(export)


@router.get("/exports/{export_id}")
def export_status(
    export_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    export = _get_export(db, export_id, identity, request.app.state.settings)
    return _export_summary(export)


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: str,
    request: Request,
    identity: Identity = Depends(require_identity),
    db: Session = Depends(get_db),
) -> FileResponse:
    settings: Settings = request.app.state.settings
    export = _get_export(db, export_id, identity, settings)
    if export.status != "completed" or not export.storage_key:
        raise DataTwinError(
            "EXPORT_NOT_READY", "The report is not ready to download.", status_code=409
        )
    path = request.app.state.storage.path(export.storage_key)
    if not path.is_file():
        raise DataTwinError(
            "EXPORT_NOT_FOUND", "The report file is no longer available.", status_code=404
        )
    filename = f"DataTwin-{export.job_id[:8]}-{export.id[:8]}.{export.format}"
    media = {
        "csv": "text/csv; charset=utf-8",
        "json": "application/json",
        "html": "text/html; charset=utf-8",
    }[export.format]
    return FileResponse(
        path, media_type=media, filename=filename, headers={"Cache-Control": "private, no-store"}
    )


@router.get("/version")
def version() -> dict[str, str]:
    return {"version": __version__}
