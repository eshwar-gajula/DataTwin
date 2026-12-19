# DataTwin implementation plan

## Repository baseline

The provided workspace was empty at the start of this task: no source files, Git repository, existing instructions, tests, or build scripts were present. The available host runtime is Python 3.14.7 and Node.js 24.21.0. No existing user work is being replaced.

## Architecture decisions

1. Use a Python package under `backend/src/datatwin`, with FastAPI API adapters, Pydantic contracts, SQLAlchemy metadata, Alembic migrations, a pure comparison engine, and managed local storage.
2. Use a bounded single-worker job manager. Persist job transitions and mark in-flight jobs interrupted during startup recovery. Publish generated artifacts atomically.
3. Use Pandas for parsing and vector-style tabular operations, openpyxl for safe read-only workbook inspection, NumPy where useful, and PyArrow-backed Parquet for compact normalized staging/artifact support where measurements justify it. Evaluate DuckDB rather than assuming it improves this workload.
4. Store source uploads and partitioned JSONL detail artifacts beneath the configured data root. Keep a byte-offset index for stable bounded pagination and a small metadata locator for direct record lookup.
5. Use React, TypeScript, Vite, Tailwind CSS, TanStack Table/Virtual, and Vitest. Serve the built frontend from FastAPI for a same-origin local/hosted deployment; use Vite proxying during development.
6. Local mode is the default and loopback-only. Hosted mode requires explicit configuration, a strong secret, admin bootstrap, cookie sessions, CSRF checks, and row-level ownership checks. Registration stays disabled.
7. Keep exact matching as the default and add opt-in, bounded fuzzy review that never auto-pairs rows. All candidate edges, including hidden candidates beyond the display cap, must affect ambiguity and row accounting.

## Milestones and acceptance criteria

Checkboxes record implemented scope. Verification evidence and environment-specific gaps are listed in docs/BUILD_STATUS.md.

### 0. Inspect and plan

- [x] Inspect the workspace, applicable instructions, and installed runtimes.
- [x] Record this plan, build status, and durable repository guidance.

### 1. Foundation

- [x] Pinned Python and JavaScript dependencies, root scripts, environment validation, structured request IDs, database migration, health/readiness endpoints, frontend shell, container build, and CI.
- [x] Fresh local setup and repeatable start/stop instructions.

### 2. Ingestion and schema

- [x] Safe CSV/XLSX parsing, signatures, header/encoding/workbook validation, configured resource limits, hashes, metadata, schema preview, bounded preview pagination, and cleanup.
- [x] Reject unsupported, malformed, oversized, macro-enabled, or excessive-expansion input before comparison.

### 3. Deterministic engine

- [x] Single/composite keys, mappings, raw-value preservation, explicit normalization, null/empty handling, Decimal tolerances, strict date rules, ignored/included fields, and stable IDs/order.
- [x] Additions, removals, modifications, unchanged records, duplicate groups, duplicate keys, null-key ambiguity, schema differences, and field-level explanations.
- [x] Validate category invariants and summary/artifact consistency; no arbitrary many-to-many matching.

### 4. Jobs and API

- [x] Upload, dataset metadata/preview/delete, preflight, async create/status/progress/cancel, paged result/detail/duplicate/conflict, profile, decision, and export endpoints.
- [x] Persist state, recover interrupted jobs safely, bound job concurrency, checkpoint cancellation, and enforce host/CSRF/auth/ownership controls.

### 5. Workbench UI

- [x] Accessible responsive upload, schema/key setup, preflight warnings, live job state, filters, paged/virtualized results, detail inspection, and error/loading/empty states.
- [x] Wire every control to the real API; keyboard, focus, and reduced-motion support.

### 6. Reconciliation and reports

- [x] Versioned/idempotent decisions with explicit merge values, comments, actor/timestamp, and audit events.
- [x] Asynchronous filtered CSV/JSON/HTML exports with formula-injection mitigation, HTML escaping, expiry, and secure download.

### 7. Hosted mode and hardening

- [x] Argon2id login, signed HttpOnly/SameSite cookies, secure hosted cookies, expiry/logout, rate limiting, CSRF, disabled registration, admin bootstrap, and owner isolation.
- [x] Docker Compose persistent storage, non-root runtime, health checks, bounded resource settings, proxy example, retention cleanup, backup/restore, and provider-specific no-cost guidance based on current official docs.

### 8. Verification and handoff

- [x] Unit, integration, property, frontend, and end-to-end coverage for the real workflows and security boundaries.
- [x] Run format/type/lint/build checks and deterministic 100K/500K/1M benchmark generation; report only measurements actually obtained.
- [x] Review artifacts, dependencies, secrets, fake behavior, and all status claims; document environmental gaps.

## Acceptance summary

The complete requested scope is the master prompt supplied by the user. Final acceptance is based on working local CSV and XLSX comparison, deterministic classification and reconciliation, async/paged behavior, safely exported reports, a secured optional hosted profile, reproducible docs, and observed verification. Cloud provisioning, account creation, entering secrets, and public deployment are explicitly excluded.
