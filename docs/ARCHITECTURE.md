# Architecture

![DataTwin full project architecture](media/DATATWIN_ARCHITECTURE.svg)

The diagram covers the full comparison workbench from upload through review and export. The local-first profile is the default; the hosted security profile is optional.

## Components

- `backend/src/datatwin/engine.py` contains the comparison logic and depends on Pandas/NumPy and typed configuration, not FastAPI or SQLAlchemy.
- FastAPI routes validate input and ownership, then call ingestion, storage, job, and reporting services.
- SQLAlchemy/Alembic store metadata and audit decisions. SQLite uses WAL and foreign keys by default. PostgreSQL can be configured with the optional `postgres` extra but is not required.
- The bounded worker executes comparison and export jobs. State is persisted; process restart marks unfinished work interrupted and removes partial output.
- Each comparison writes category-partitioned JSONL records and fixed-width byte-offset indexes under the managed storage root. SQLite keeps compact record locators for direct detail lookup.
- React and TypeScript use typed API helpers, TanStack Table and TanStack Virtual; each server request returns a bounded page.

## Comparison path

```mermaid
flowchart LR
  A[CSV or XLSX upload] --> B[Validate and inspect]
  B --> C[Managed source file]
  C --> D[Preflight]
  D --> E[Queued comparison job]
  E --> F[Typed canonical keys]
  F --> G[Unique matches and ambiguity]
  G --> H[Incremental result artifacts]
  H --> I[Invariant checks]
  I --> J[Paginated workbench and exports]
```

The current engine materializes Pandas frames and Python key structures while processing. It checks cooperative cancellation and configured limits, but this is not an out-of-core million-row engine. DuckDB was not added without evidence that its joins preserve all configured typed normalization semantics and materially improve the measured workload. PyArrow is a declared runtime dependency for the supported data stack and future columnar paths; current result artifacts use JSONL with byte-offset indexes because this provides direct bounded pagination and inspection.

## State and lifecycle

Dataset and job identifiers are random UUIDs. Storage paths are derived from identifiers and checked against the configured root; user filenames are display metadata only. Uploads and reports are written through temporary files and published atomically. Expiring uploads, results, exports, interrupted jobs, and stale staging directories are cleaned during startup and periodically. Datasets referenced by retained jobs cannot be manually deleted.

The app is a single process and a single node. SQLite WAL helps concurrent local reads and one writer at a time; it does not provide distributed locking, high availability, or multi-node worker coordination. Run one application instance per data directory. PostgreSQL changes metadata persistence only; the worker is still single-node.
