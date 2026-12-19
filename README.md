# DataTwin

DataTwin is a local-first workbench for comparing CSV and `.xlsx` files, reviewing changes, recording reconciliation decisions, and exporting audit-friendly reports. It keeps source files and results in a managed data directory and makes no telemetry or external API calls.

## What is implemented

- CSV and `.xlsx` upload with schema checks, row/field limits, preview rows, file fingerprints, and formula values read as inert text.
- Single and composite unique-key comparison, field mappings, strict normalization rules, null-key and duplicate-key ambiguity, exact-row duplicate groups, and row-accounting invariants.
- Asynchronous single-node jobs, progress, cooperative cancellation, restart recovery, paged result files and retention cleanup.
- Comparison history, saved profiles, versioned reconciliation decisions, and asynchronous CSV, JSON, and escaped HTML exports.
- Optional blocked fuzzy candidate suggestions for unmatched unique-key rows. Suggestions remain ambiguous and require human review; fuzzy matching never joins records automatically.
- React/TypeScript workbench, virtualized result rows, light/dark themes, responsive layout, and keyboard-visible focus.
- Optional hosted mode with Argon2 password hashes, secure sessions, CSRF protection, owner checks, an admin bootstrap command, and HTTPS enforcement.

Exact unique-key matching remains the default. Opt-in fuzzy review uses explicitly configured exact blocking fields and bounded candidate comparisons; oversized blocks are skipped and reported.

## Local setup

Requirements: Python 3.12 or newer and Node.js 20.19 or newer. Python 3.14 and Node 24 are supported by the current dependency ranges and CI configuration.

On Windows, double-click `setup.bat` once to install dependencies and build the full workbench. Then double-click `start_datatwin.bat` and open <http://127.0.0.1:8010>. The API and the complete interface run together on loopback. Keep the terminal open while using the app.

For development on Windows, use the following commands from the project root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e "backend[dev]"
Copy-Item .env.example .env
npm ci
npm run dev
```

On Windows, you can also start the two development servers in separate windows after setup: double-click `start_backend.bat`, then double-click `start_frontend.bat`. The backend listens on `127.0.0.1:8010` and the frontend on `127.0.0.1:5173`; keep both windows open while using the workbench.

The development UI is at <http://127.0.0.1:5173>. The API is at <http://127.0.0.1:8010/docs>. Local API mutations require the app's per-process CSRF token; use the browser workbench or the documented API flow.

For the complete client, backend, comparison, storage, and security layout, see the [full project architecture diagram](docs/ARCHITECTURE.md).

On Linux/macOS:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e 'backend[dev]'
cp .env.example .env
npm ci
npm run dev
```

For a production-style local run, build the UI and start FastAPI on loopback:

```sh
npm run build
python -m uvicorn datatwin.main:app --app-dir backend/src --host 127.0.0.1 --port 8010
```

By default, persistent data is kept at `~/.datatwin` (`%USERPROFILE%\.datatwin` on Windows). Set `DATATWIN_DATA_DIR` to choose another directory. The app applies Alembic migrations at startup. Copy `.env.example` to `.env` to change local resource limits.

## Hosted mode

See [Deployment](docs/DEPLOYMENT.md) and [Security](docs/SECURITY.md). Hosted mode is a secured single-node deployment profile. It has no public registration, no high availability, and no service-level guarantee. Cloud resources are not provisioned by this repository.

## Commands

| Command | Purpose |
|---|---|
| `npm run dev` | Start API and Vite dev server |
| `npm run build` | Type-check and build production assets |
| `npm test` | Run backend and frontend suites |
| `npm run lint` | Ruff lint |
| `npm run format:check` | Check Python formatting |
| `npm run typecheck` | Mypy backend check |
| `npm run benchmark:smoke` | Generate, compare, and measure a 100,000-row synthetic pair |
| `npm run e2e` | Run the local Playwright journey |

For a fully pinned Python dependency graph, use [uv](https://docs.astral.sh/uv/) version 0.13.6. After installing Node dependencies with npm ci, run:

~~~sh
python -m pip install uv==0.13.6
uv sync --project backend --extra dev --locked
uv run --project backend npm run dev
~~~

This uses the exact Python dependency graph in backend/uv.lock. The pip setup above remains available for an editable install using compatible version ranges.

For a benchmark at 500,000 or 1,000,000 rows, activate the Python environment and run `python scripts/benchmark.py --rows 500000` or `--rows 1000000`. See [Benchmarks](docs/BENCHMARKS.md) for how to interpret measurements.

## Data semantics and limits

See [Matching rules](docs/MATCHING_RULES.md). Source values stay unchanged; normalization affects comparison only. Null and empty strings remain distinct unless configured. Rows with null or non-unique matching keys are marked ambiguous. Such rows are excluded from ordinary addition/removal counts, and exact duplicates remain a separate annotation.

The worker is asynchronous and bounded, and result data is written incrementally to indexed JSONL files. **The current comparison engine still loads each source dataset and its canonical key index into memory.** The configured upload and row caps are input safeguards, not a promise that one million wide rows will fit on a particular machine. Run the supplied benchmark with representative widths and values before processing large business files. A single process is supported; SQLite is the default metadata store and is not a multi-node coordination service.

## License

MIT. See [LICENSE](LICENSE).
