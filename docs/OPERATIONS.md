# Operations

## Start and stop

Use `npm run dev` for local development. The API binds to `127.0.0.1:8010` and the Vite UI to `127.0.0.1:5173`. For a built local app, run `npm run build` then `uvicorn datatwin.main:app --app-dir backend/src --host 127.0.0.1 --port 8010`. Stop with Ctrl+C; the worker cooperatively cancels active jobs during normal shutdown. The Compose sample also publishes its local UI/API service on host port 8010.

## Health and jobs

`/api/v1/health` indicates process health; `/api/v1/ready` verifies metadata access and the data directory. A running job reports its current stage and progress. Cancellation is cooperative at ingestion, key scan, duplicate scan, field and output checkpoints. Hard process termination marks the job interrupted on the next start; partial artifacts are removed.

## Cleanup and backups

Expired content is cleaned at startup and every six hours. Run `python -m datatwin.cli cleanup` for a manual cleanup. Back up the full `DATATWIN_DATA_DIR`; restore the database and artifacts from the same backup point. Test restores before relying on them. Source dataset deletion is blocked while a retained comparison references it.

## Troubleshooting

- `NOT_READY`: verify the data directory is writable and has free space.
- `UPLOAD_LIMIT_EXCEEDED`, `ROW_LIMIT_EXCEEDED`, or `FIELD_LENGTH_LIMIT_EXCEEDED`: increase limits only after checking memory and disk capacity.
- `COMPARISON_INVARIANT_FAILED`: retain the job ID and request ID from the UI/log; the job is not published as complete.
- `SERVICE_RESTARTED`: start a fresh comparison; unfinished work is not resumed from a checkpoint.
- Hosted login/bootstrap: verify `DATATWIN_MODE=hosted`, allowed hosts/origins, a strong secret, HTTPS proxy scheme, and that no admin already exists.

Logs are bounded JSON records. Do not enable request-body logging or attach source files to support reports.
