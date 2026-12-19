# Direct dependency inventory

The exact frontend dependency graph is recorded in `package-lock.json`; Python compatibility ranges and optional extras are in `backend/pyproject.toml`, and the full cross-platform Python resolution is in `backend/uv.lock`. Before deployment, review upstream advisories and license notices for the full transitive graphs. npm audit is run in CI. No proprietary API, telemetry SDK, or external AI service is required.

| Dependency | Purpose | Upstream license |
|---|---|---|
| FastAPI, Pydantic, Uvicorn | Typed API and server | MIT |
| SQLAlchemy, Alembic | Metadata and migrations | MIT |
| Pandas, NumPy | CSV/tabular processing and numeric operations | BSD 3-Clause |
| PyArrow | Arrow columnar ecosystem support | Apache 2.0 |
| openpyxl | `.xlsx` parsing without formula evaluation | MIT |
| RapidFuzz | Opt-in bounded fuzzy candidate scoring | MIT |
| argon2-cffi | Password hashing in hosted mode | MIT |
| itsdangerous | Signed browser-session cookies | BSD 3-Clause |
| psutil | Benchmark process-memory sampling | BSD 3-Clause |
| React, Vite, Tailwind CSS | Frontend and build pipeline | MIT |
| TanStack Table, TanStack Virtual | Tabular display and row virtualization | MIT |
| Vitest, Testing Library | Frontend tests | MIT |
| Playwright | Browser journey tests | Apache 2.0 |
| httpx2 | Starlette TestClient transport in backend tests | BSD 3-Clause |
| pandas-stubs, types-openpyxl | Static typing support for third-party libraries | MIT |
| uv | Reproducible environment and locked container installation (pinned at 0.13.6) | MIT |

The backend tests use `httpx2` with Starlette's TestClient to follow Starlette's current test-client compatibility path.

`python-multipart` parses upload forms and `python-dotenv` reads the optional local `.env` file. The PostgreSQL driver is only installed with the optional `postgres` extra. Dependency license inventory is informational and should be reconfirmed from each current package distribution when redistributing a built image.
