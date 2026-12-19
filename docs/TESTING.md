# Testing and verification

## Local checks

Run from an activated virtual environment:

```sh
python -m pytest backend/tests -q
ruff check backend/src backend/tests scripts
ruff format --check backend/src backend/tests scripts
mypy backend/src
npm --prefix frontend test
npm run build
npm audit --audit-level=high
npx playwright install chromium
npm run e2e
```

The backend suites cover typed normalization, result categories and invariants, normalization edge cases, generated properties, upload/API flows, security boundaries, decisions, safe reports, and the CSV files under `examples/`. Vitest/Testing Library covers the workbench components; Playwright covers the synthetic upload-to-reconciliation workflow and the Boston example upload-to-JSON-export workflow. Test server data is stored in isolated temporary directories.

Performance runs are explicit and may require substantial memory/disk. See `docs/BENCHMARKS.md`. CI runs the test, type, lint, frontend-build and dependency-audit checks, plus a 100,000-row synthetic smoke benchmark. A benchmark result is a measurement for that runner only.
