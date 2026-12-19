# DataTwin development guide

## Project goal

DataTwin is a local-first CSV/XLSX comparison and reconciliation workbench. Deliver working behavior with evidence; do not present scaffolds, placeholder buttons, fabricated results, or unverified deployment claims as complete.

## Architecture boundaries

- Keep the comparison engine independent from FastAPI, SQLAlchemy, and the React client.
- Keep file parsing, comparison, job orchestration, artifact storage, persistence, and API presentation in separate modules.
- Store source files and result artifacts only beneath `DATATWIN_DATA_DIR`, using generated IDs and atomic publication. Validate every resolved path against that root.
- Store result details in partitioned JSONL artifacts with byte-offset indexes. Metadata and locators may live in SQLite; do not store full result payloads in metadata rows.
- Local mode binds to loopback and requires a per-process CSRF token for mutations. Hosted mode requires authenticated sessions, safe cookies, CSRF checks, and owner checks for every resource.
- Do not call external APIs with user files or values. Disable telemetry and fuzzy matching by default.

## Data and security rules

- Treat CSV/XLSX content as untrusted. Never execute spreadsheet formulas, macros, or embedded content. Reject malformed, oversized, macro-enabled, or unsupported workbooks with safe actionable errors.
- Preserve raw values and leading-zero identifiers. Typed key serialization must be unambiguous; null/empty semantics and all normalization must be explicit in a stored config snapshot.
- Duplicate keys and null keys are ambiguous, never silently paired. Exact duplicate rows are a separate category.
- Escape HTML and mitigate CSV formula injection in spreadsheet-friendly exports.
- Never log source values, secrets, credentials, or full uploaded filenames. Never include paths or stack traces in public errors.
- Do not provision cloud resources, enter credentials, publish, or deploy without explicit user authorization.

## Commands

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"  # from backend/
npm ci
npm run dev
```

Linux/macOS:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'  # from backend/
npm ci
npm run dev
```

Use the exact test, lint, type-check, and benchmark commands documented in `docs/TESTING.md` and `docs/BENCHMARKS.md`. The root npm scripts run the frontend checks. Keep lockfiles and pinned dependency versions current when changing dependencies.

## Done criteria

- Exercise the real upload -> schema preview -> preflight -> asynchronous compare -> paginated result -> decision -> safe export workflow.
- Run backend unit/property/integration tests, frontend tests and production build, and the CI smoke benchmark when the environment permits. Record actual outcomes in `docs/BUILD_STATUS.md`.
- Do not state that million-row performance, security, hosted deployment, or free hosting is proven without measured evidence.
- Update `docs/BUILD_STATUS.md` after meaningful milestones and keep known gaps explicit.
