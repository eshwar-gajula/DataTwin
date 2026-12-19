# API

FastAPI publishes OpenAPI at `/docs` and `/openapi.json`. All application routes are under `/api/v1`.

## Main routes

- `GET /health`, `GET /ready`, `GET /version`
- `GET /security/csrf`; hosted-only `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`
- `POST /datasets` (multipart `file`), `GET /datasets`, `GET /datasets/{id}`, `GET /datasets/{id}/preview`, `DELETE /datasets/{id}`
- `POST /comparisons/preflight`, `POST /comparisons` (202), `GET /comparisons`, `GET /comparisons/{id}`, `GET /comparisons/{id}/progress`, `POST /comparisons/{id}/cancel`
- `GET /comparisons/{id}/results?category=...`, direct result detail, duplicates, conflicts, and decisions
- `GET/POST /profiles`, `DELETE /profiles/{id}`
- `POST /comparisons/{id}/exports` (202), `GET /exports/{id}`, `GET /exports/{id}/download`

Comparison and export responses are asynchronous. Result and preview routes use stable offset cursors over bounded pages; the browser never requests the full result set. Cursors are opaque Base64-encoded offsets, not authorization tokens. Every route still checks the requested job or dataset owner.

Errors use `{ "error": { "code", "message", "details", "request_id" } }`. Error details contain validation metadata only, not source cell values or stack traces. State-changing requests require `X-DataTwin-CSRF`; browser uploads use the session cookie and CSRF token.

For a local API upload, first GET `/api/v1/security/csrf`, then send the returned token and an allowed `Origin` header with the multipart request. Hosted mode additionally requires login.
