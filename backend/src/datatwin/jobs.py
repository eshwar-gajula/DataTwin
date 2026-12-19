from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings
from .engine import compare_frames
from .errors import DataTwinError, JobCancelled
from .ingestion import load_frame
from .models import (
    AuditEvent,
    ComparisonJob,
    Dataset,
    ExportJob,
    ReconciliationDecision,
    ResultLocator,
    utcnow,
)
from .reporting import generate_export
from .schemas import ComparisonConfig
from .storage import ArtifactWriter, Locator, Storage

logger = logging.getLogger("datatwin.jobs")


class JobManager:
    def __init__(
        self, settings: Settings, storage: Storage, session_factory: sessionmaker[Session]
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.session_factory = session_factory
        self._executor = ThreadPoolExecutor(
            max_workers=settings.max_active_jobs, thread_name_prefix="datatwin"
        )
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._futures: set[Future[Any]] = set()
        self._last_progress: dict[str, tuple[str | None, float | None, float]] = {}
        self._closed = False

    def submit_comparison(self, job_id: str) -> None:
        with self._lock:
            if self._closed:
                raise DataTwinError(
                    "SERVICE_STOPPING", "The comparison service is shutting down.", status_code=503
                )
            event = self._cancel_events.setdefault(job_id, threading.Event())
            future = self._executor.submit(self._run_comparison, job_id, event)
            self._futures.add(future)
            future.add_done_callback(self._discard_future)

    def submit_export(self, export_id: str) -> None:
        with self._lock:
            if self._closed:
                raise DataTwinError(
                    "SERVICE_STOPPING", "The export service is shutting down.", status_code=503
                )
            future = self._executor.submit(self._run_export, export_id)
            self._futures.add(future)
            future.add_done_callback(self._discard_future)

    def _discard_future(self, future: Future[Any]) -> None:
        with self._lock:
            self._futures.discard(future)

    def cancel(self, job_id: str) -> None:
        with self._lock:
            event = self._cancel_events.get(job_id)
            if event is None:
                event = threading.Event()
                self._cancel_events[job_id] = event
            event.set()

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for event in self._cancel_events.values():
                event.set()
        self._executor.shutdown(wait=True, cancel_futures=False)

    def _save_locators(self, job_id: str, batch: list[Locator]) -> None:
        with self.session_factory() as db:
            db.execute(
                insert(ResultLocator),
                [
                    {
                        "job_id": job_id,
                        "category": category,
                        "record_id": record_id,
                        "sequence": sequence,
                        "byte_offset": byte_offset,
                    }
                    for category, record_id, sequence, byte_offset in batch
                ],
            )
            db.commit()

    def _progress(
        self, job_id: str, stage: str, progress: float | None, force: bool = False
    ) -> None:
        now = time.monotonic()
        last = self._last_progress.get(job_id, (None, None, 0.0))
        prior_stage, prior_progress, prior_time = last
        if (
            not force
            and prior_stage == stage
            and progress is not None
            and prior_progress is not None
            and abs(progress - prior_progress) < 0.05
            and now - prior_time < 2
        ):
            return
        with self.session_factory() as db:
            job = db.get(ComparisonJob, job_id)
            if job and job.status in {"running", "cancel_requested"}:
                job.stage = stage
                job.progress = progress
                db.commit()
        self._last_progress[job_id] = (stage, progress, now)

    def _run_comparison(self, job_id: str, cancel_event: threading.Event) -> None:
        staging: Path | None = None
        published: Path | None = None
        writer: ArtifactWriter | None = None
        start = time.monotonic()
        try:
            with self.session_factory() as db:
                job = db.get(ComparisonJob, job_id)
                if job is None:
                    return
                if job.status == "cancel_requested":
                    raise JobCancelled
                job.status = "running"
                job.stage = "loading_datasets"
                job.progress = None
                job.started_at = utcnow()
                db.commit()
                dataset_a = db.get(Dataset, job.dataset_a_id)
                dataset_b = db.get(Dataset, job.dataset_b_id)
                if dataset_a is None or dataset_b is None:
                    raise DataTwinError(
                        "DATASET_NOT_FOUND",
                        "One of the source datasets is no longer available.",
                        status_code=404,
                    )
                dataset_a_info = self._dataset_info(dataset_a)
                dataset_b_info = self._dataset_info(dataset_b)
                config_dict = json.loads(job.config_json)
                owner_id = job.owner_id

            def check_cancel() -> None:
                if cancel_event.is_set():
                    raise JobCancelled
                if time.monotonic() - start > self.settings.job_timeout_seconds:
                    raise DataTwinError(
                        "JOB_TIMEOUT",
                        "The comparison exceeded the configured processing time limit.",
                        status_code=408,
                    )

            self._progress(job_id, "loading_datasets", None, force=True)
            load_started = perf_counter()
            frame_a = load_frame(
                self.storage.path(dataset_a_info["storage_key"]),
                dataset_a_info["format"],
                dataset_a_info["schema"],
                self.settings,
            )
            check_cancel()
            frame_b = load_frame(
                self.storage.path(dataset_b_info["storage_key"]),
                dataset_b_info["format"],
                dataset_b_info["schema"],
                self.settings,
            )
            dataset_loading_seconds = perf_counter() - load_started
            check_cancel()
            staging = self.storage.new_job_directory(job_id)
            writer = ArtifactWriter(
                staging,
                job_id=job_id,
                max_bytes=self.settings.max_result_storage_bytes,
                locator_sink=lambda batch: self._save_locators(job_id, batch),
            )
            config = ComparisonConfig.model_validate(config_dict)
            summary = compare_frames(
                frame_a,
                frame_b,
                config,
                writer,
                dataset_a_id=dataset_a_info["id"],
                dataset_b_id=dataset_b_info["id"],
                schema_a=dataset_a_info["schema"],
                schema_b=dataset_b_info["schema"],
                progress=lambda stage, pct: self._progress(job_id, stage, pct),
                cancel_check=check_cancel,
            )
            summary["timings_seconds"]["dataset_loading"] = round(dataset_loading_seconds, 6)
            check_cancel()
            manifest = writer.finish()
            published = self.storage.publish_job_directory(job_id, staging)
            del frame_a, frame_b
            with self.session_factory() as db:
                job = db.get(ComparisonJob, job_id)
                if job is None:
                    self.storage.remove_path(published)
                    return
                if job.status == "cancel_requested" or cancel_event.is_set():
                    self.storage.remove_path(published)
                    db.execute(delete(ResultLocator).where(ResultLocator.job_id == job_id))
                    job.status = "cancelled"
                    job.stage = "cancelled"
                    job.progress = None
                    job.finished_at = utcnow()
                    db.commit()
                    return
                job.status = "completed"
                job.stage = "completed"
                job.progress = 1.0
                job.summary_json = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
                job.manifest_json = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
                job.finished_at = utcnow()
                db.add(
                    AuditEvent(
                        owner_id=owner_id,
                        event_type="comparison.completed",
                        resource_id=job_id,
                        request_id="background",
                        details_json=json.dumps(
                            {"counts": summary["counts"]}, separators=(",", ":")
                        ),
                    )
                )
                db.commit()
        except JobCancelled:
            if writer is not None:
                writer.abort()
            if staging is not None:
                self.storage.remove_path(staging)
            if published is not None:
                self.storage.remove_path(published)
            with self.session_factory() as db:
                job = db.get(ComparisonJob, job_id)
                if job is not None:
                    db.execute(delete(ResultLocator).where(ResultLocator.job_id == job_id))
                    job.status = "cancelled"
                    job.stage = "cancelled"
                    job.progress = None
                    job.finished_at = utcnow()
                    db.commit()
        except DataTwinError as exc:
            if writer is not None:
                writer.abort()
            if staging is not None:
                self.storage.remove_path(staging)
            if published is not None:
                self.storage.remove_path(published)
            logger.warning("comparison stopped", extra={"job_id": job_id, "code": exc.code})
            self._fail_comparison(job_id, exc.code, exc.message)
        except Exception:
            if writer is not None:
                writer.abort()
            if staging is not None:
                self.storage.remove_path(staging)
            if published is not None:
                self.storage.remove_path(published)
            logger.exception("comparison failed unexpectedly", extra={"job_id": job_id})
            self._fail_comparison(
                job_id,
                "INTERNAL_ERROR",
                "The comparison failed unexpectedly. Check the uploaded files and try again.",
            )
        finally:
            with self._lock:
                self._cancel_events.pop(job_id, None)
            getattr(self, "_last_progress", {}).pop(job_id, None)

    def _fail_comparison(self, job_id: str, code: str, message: str) -> None:
        with self.session_factory() as db:
            job = db.get(ComparisonJob, job_id)
            if job is not None:
                db.execute(delete(ResultLocator).where(ResultLocator.job_id == job_id))
                job.status = "failed"
                job.stage = "failed"
                job.progress = None
                job.error_code = code
                job.error_message = message[:512]
                job.finished_at = utcnow()
                db.commit()

    def _run_export(self, export_id: str) -> None:
        try:
            with self.session_factory() as db:
                export = db.get(ExportJob, export_id)
                if export is None:
                    return
                export.status = "running"
                db.commit()
                job = db.get(ComparisonJob, export.job_id)
                dataset_a = db.get(Dataset, job.dataset_a_id) if job else None
                dataset_b = db.get(Dataset, job.dataset_b_id) if job else None
                if job is None or dataset_a is None or dataset_b is None:
                    raise DataTwinError(
                        "RESOURCE_NOT_FOUND",
                        "The report source is no longer available.",
                        status_code=404,
                    )
                decisions = list(
                    db.scalars(
                        select(ReconciliationDecision)
                        .where(ReconciliationDecision.job_id == job.id)
                        .order_by(ReconciliationDecision.created_at, ReconciliationDecision.id)
                    )
                )
                job_info = {
                    "id": job.id,
                    "config": json.loads(job.config_json),
                    "summary": json.loads(job.summary_json or "{}"),
                    "engine_version": job.engine_version,
                }
                dataset_a_info = self._dataset_info(dataset_a)
                dataset_b_info = self._dataset_info(dataset_b)
                categories = json.loads(export.categories_json)
                export_format = export.format
                max_bytes = self.settings.max_result_storage_bytes
                decisions_info = [
                    {
                        "record_id": item.record_id,
                        "decision": item.decision,
                        "selected_values": json.loads(item.selected_values_json or "{}"),
                        "comment": item.comment,
                        "actor": item.actor,
                        "created_at": item.created_at.isoformat(),
                        "version": item.version,
                    }
                    for item in decisions
                ]
            storage_key, byte_size = generate_export(
                self.storage,
                export_id=export_id,
                export_format=export_format,
                categories=categories,
                job=job_info,
                dataset_a=dataset_a_info,
                dataset_b=dataset_b_info,
                decisions=decisions_info,
                max_bytes=max_bytes,
            )
            with self.session_factory() as db:
                export = db.get(ExportJob, export_id)
                if export:
                    export.status = "completed"
                    export.storage_key = storage_key
                    export.byte_size = byte_size
                    export.finished_at = utcnow()
                    db.commit()
        except Exception as exc:
            logger.warning(
                "export failed", extra={"export_id": export_id, "error_type": type(exc).__name__}
            )
            try:
                self.storage.remove(f"exports/{export_id}.csv")
                self.storage.remove(f"exports/{export_id}.json")
                self.storage.remove(f"exports/{export_id}.html")
            except DataTwinError:
                pass
            with self.session_factory() as db:
                export = db.get(ExportJob, export_id)
                if export:
                    export.status = "failed"
                    export.error_code = (
                        exc.code if isinstance(exc, DataTwinError) else "EXPORT_FAILED"
                    )
                    export.finished_at = utcnow()
                    db.commit()

    @staticmethod
    def _dataset_info(dataset: Dataset) -> dict[str, Any]:
        return {
            "id": dataset.id,
            "owner_id": dataset.owner_id,
            "storage_key": dataset.storage_key,
            "filename": dataset.original_filename,
            "format": dataset.file_format,
            "sha256": dataset.sha256,
            "size_bytes": dataset.size_bytes,
            "row_count": dataset.row_count,
            "column_count": dataset.column_count,
            "schema": json.loads(dataset.schema_json),
        }


def recover_interrupted_jobs(session_factory: sessionmaker[Session], storage: Storage) -> None:
    with session_factory() as db:
        jobs = list(
            db.scalars(
                select(ComparisonJob).where(
                    ComparisonJob.status.in_(["queued", "running", "cancel_requested"])
                )
            )
        )
        job_ids = {job.id for job in jobs}
        for job in jobs:
            job.status = "interrupted"
            job.stage = "interrupted"
            job.progress = None
            job.error_code = "SERVICE_RESTARTED"
            job.error_message = "The service restarted before this comparison completed. Start a new comparison to continue."
            job.finished_at = utcnow()
            db.execute(delete(ResultLocator).where(ResultLocator.job_id == job.id))
        exports = list(
            db.scalars(select(ExportJob).where(ExportJob.status.in_(["queued", "running"])))
        )
        for export in exports:
            export.status = "failed"
            export.error_code = "SERVICE_RESTARTED"
            export.finished_at = utcnow()
        db.commit()
    for job_id in job_ids:
        for key in (f"tmp/jobs/{job_id}", f"jobs/{job_id}"):
            with suppress(DataTwinError):
                storage.remove(key)


def cleanup_expired(session_factory: sessionmaker[Session], storage: Storage) -> dict[str, int]:
    now = utcnow()
    removed = {"jobs": 0, "datasets": 0, "exports": 0, "staging": 0}
    with session_factory() as db:
        active_job_ids = set(
            db.scalars(
                select(ComparisonJob.id).where(
                    ComparisonJob.status.in_(["queued", "running", "cancel_requested"])
                )
            )
        )
        expired_exports = list(db.scalars(select(ExportJob).where(ExportJob.expires_at < now)))
        for export in expired_exports:
            if export.storage_key:
                with suppress(DataTwinError):
                    storage.remove(export.storage_key)
            db.delete(export)
            removed["exports"] += 1
        expired_jobs = list(
            db.scalars(
                select(ComparisonJob).where(
                    ComparisonJob.expires_at < now,
                    ComparisonJob.status.not_in(["queued", "running", "cancel_requested"]),
                )
            )
        )
        for job in expired_jobs:
            with suppress(DataTwinError):
                storage.remove(f"jobs/{job.id}")
            db.delete(job)
            removed["jobs"] += 1
        db.flush()
        expired_datasets = list(db.scalars(select(Dataset).where(Dataset.expires_at < now)))
        for dataset in expired_datasets:
            reference = db.scalar(
                select(ComparisonJob.id)
                .where(
                    (ComparisonJob.dataset_a_id == dataset.id)
                    | (ComparisonJob.dataset_b_id == dataset.id)
                )
                .limit(1)
            )
            if reference:
                continue
            with suppress(DataTwinError):
                storage.remove(f"datasets/{dataset.id}")
            db.delete(dataset)
            removed["datasets"] += 1
        db.commit()

    tmp_jobs = storage.path("tmp/jobs")
    if tmp_jobs.exists():
        for candidate in tmp_jobs.iterdir():
            if candidate.name in active_job_ids or not candidate.is_dir():
                continue
            if candidate.stat().st_mtime < (now - timedelta(hours=24)).timestamp():
                storage.remove_path(candidate)
                removed["staging"] += 1
    return removed
