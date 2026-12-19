# Build status

**Updated:** 2026-12-19

## Current state

The previously empty workspace now contains a complete local-first CSV/XLSX comparison and reconciliation application, a secured optional hosted profile, deployment configuration, setup/runbooks, tests, and benchmark tooling. The browser journey and backend integration tests exercise the real local workflow. No hosted service or cloud resource has been created.

## 2026-12-19 full-workbench consolidation

The separate intake showcase and its local data were archived outside the project. The full workbench is now the only supported application. Windows setup and startup use the full interface and API together.

- Backend and frontend suites, Ruff lint and formatting, Mypy, and the production frontend build passed on Windows with Python 3.14.7 and Node 24.21.0. The backend suite passed 31 tests after the readiness and account-provisioning changes. The frontend suite passed 8 tests and the browser suite passed both the synthetic reconciliation journey and the supplied Boston example comparison and export.
- The 100,000-row synthetic smoke benchmark verified ground truth in 15.20 seconds, with 268,398,592 bytes peak sampled RSS. It processed 100,011 and 100,001 rows. This measurement applies to the width-8 fixture and this host.
- An npm audit found a critical Vite development-server advisory. Vite was updated to 8.4.4, and the frontend tests, production build and both browser journeys passed again. The subsequent npm audit reported zero vulnerabilities.
- Container readiness probes were adjusted to supply the configured host and HTTPS proxy scheme in hosted mode. Both Compose configurations passed validation with test settings. Direct local and hosted-mode HTTP smoke checks passed against the built interface and readiness endpoint. Windows temporary-directory cleanup hit a file lock after the hosted smoke check. Container execution and hosted deployment require separate validation on a Docker-capable host because the Docker Linux engine was unavailable.
- The first GitHub Actions run exposed an ambiguous Playwright selector. The selector was corrected and the subsequent [CI run](https://github.com/eshwar-gajula/DataTwin/actions/runs/50489498167) passed the frontend and both Python backend jobs.

## 2026-11-22 workbench refresh

- Reworked the workbench around a three-step path: choose files, map and check keys, then review and export. Added guided progress, clearer history navigation, a reset action that keeps saved files, and a replace-file control that does not remove the previous saved dataset.
- Matching keys now start unselected so a field name that resembles an ID is never treated as proof of record identity. Field mapping has search and mapped/unmapped filters, with blank-rate context for both datasets.
- Preflight now reports row totals, repeated-key groups, rows made ambiguous by duplicate keys across either file, rows with unambiguous nonblank keys, and key values unique in both files. These counts follow the comparison engine's cross-file duplicate rule; it does not automatically pair duplicate or blank keys.
- Responsive UI adjustments add a mobile bottom navigation and larger, more readable controls. Existing profile, advanced normalization, optional fuzzy review, reconciliation, history, and export flows remain available.
- Verification for this refresh: `npm run build` passed; Ruff lint and format checks passed for the changed Python modules; Mypy passed on all 15 backend source files; Python syntax compilation passed for the edited modules.
- A local browser check loaded the two Boston example datasets and displayed the CRIM-key readiness flow. The preflight API was then rechecked after aligning its totals with cross-file duplicate handling: 482/506 previous rows and 473/583 updated rows had unambiguous nonblank keys; 24 and 110 rows were ambiguous because of duplicate keys; the files had 2 and 21 locally repeated key groups, 0 blank keys, and 246 key values unique in both files. This was a preflight check only; a new comparison job was not run for this refresh.
- Automated backend/frontend suites and the end-to-end suite were not rerun for this UI refresh. Earlier results below are dated 2026-10-30 and apply to that verification run.

## Verification

- Host used: Windows 11 build 26300, Python 3.14.7, Node.js 24.21.0, npm 11.19.0.
- Backend suite: python -m pytest backend/tests -q — 27 passed on 2026-11-22.
- Frontend suite: npm --prefix frontend test — 8 passed across 3 files on 2026-11-22.
- Browser workflow: npm run e2e — 2 passed on 2026-11-22. It covers the synthetic upload, preview, preflight, comparison, review decision, and HTML download journey, plus the Boston example upload, duplicate-key preflight, comparison, and JSON download journey.
- Example datasets: both files in examples/ uploaded, previewed, preflighted, compared, and exported through the API; the browser workflow also verifies the duplicate-key warning and JSON download using those exact files. The base file has 506 rows and the augmented file 583; both have the same 14 fields. Using CRIM as an exploratory key reports 2 duplicate-key groups in A and 21 in B, with 24 and 110 rows marked ambiguous. Row accounting holds and the report contains 134 review rows. This run found no matched modified rows. The updated file contains exact duplicate rows and neither file has an explicit record ID, so this pair cannot verify a “half modified” record count reliably without a stable source identifier.
- Development start smoke: npm run dev bound the API at 127.0.0.1:8010 and UI at 127.0.0.1:5173; readiness returned ready and the UI returned HTTP 200.
- Static checks: Ruff lint and formatting checks passed, for the application and scripts; Mypy passed for all 15 backend source files.
- Production frontend build: npm run build passed on 2026-11-22.
- Dependency audit: npm audit --audit-level=high reported 0 vulnerabilities on 2026-11-22.
- Python lock: uv lock --project backend --check passed; CI and the container recipe use the lock.
- Benchmarks: 100K, 500K, and 1M requested baseline rows completed with ground-truth counts verified. Detailed results and caveats are in docs/BENCHMARKS.md; raw reports are in benchmark-results/.

## Benchmark summary

| Requested baseline rows | Actual A / B rows | Total benchmark time | Peak sampled RSS |
|---:|---:|---:|---:|
| 100,000 | 100,011 / 100,001 | 13.98 s | 265,830,400 B |
| 500,000 | 500,051 / 500,001 | 75.33 s | 848,265,216 B |
| 1,000,000 | 1,000,101 / 1,000,001 | 151.04 s | 1,572,429,824 B |

The synthetic fixtures include deliberate duplicate and null-key rows. The 1M benchmark uses a private inspection limit of 1,000,101; the app's default upload limit remains 1,000,000 rows per file. Sampled RSS may miss short-lived peaks. These synthetic measurements do not establish capacity for other datasets or machines.

## Milestone status

| Milestone | Status | Remaining verification |
|---|---|---|
| 0. Inspect and plan | Complete | None. |
| 1. Foundation | Implemented | The hosted Compose image has not been built here. |
| 2. Ingestion and schema | Implemented | Local CSV and XLSX cases are covered by tests. |
| 3. Comparison engine | Implemented | Exact and opt-in fuzzy suggestion rules are covered by tests. |
| 4. Jobs and API | Implemented | Local integration and hosted ownership/auth tests pass. |
| 5. Workbench UI | Implemented | Component suite and browser workflow pass locally. |
| 6. Reconciliation and reports | Implemented | Decision, safe-report, and end-to-end download paths pass. |
| 7. Hosted profile and hardening | Implemented | No external hosted deployment or professional security audit was performed. |
| 8. Verification and handoff | Complete for available environment | CI has not run on GitHub; Docker is unavailable on this host. |

## Environmental limits and risks

- Both Docker Compose files pass `docker compose config --quiet`. Docker Desktop is installed, but its Linux engine did not start. Docker reported that the engine pipe was missing, and wsl --status reported that WSL is not supported with the current machine configuration. Container builds and amd64/arm64 image runs were therefore not possible. Configuration and the OCI archive command are documented.
- A clean locked uv sync was attempted, but package downloads repeatedly retried and the install was stopped. The lock resolves and passes its check; a fresh uv installation is not claimed as completed here.
- The earlier local verification predates the successful GitHub Actions run recorded in the consolidation section above.
- No cloud account, paid resource, or public deployment was created. Provider free capacity and billing are not guaranteed; see docs/DEPLOYMENT.md.
- No professional security audit or penetration test has been run. Hosted operation remains a single-node deployment that requires operator-managed TLS, patching, backups, and access controls.
- The engine keeps input frames and key indexes in memory. The benchmark demonstrates this synthetic width-8 workload only, not a general one-million-row capacity guarantee.
