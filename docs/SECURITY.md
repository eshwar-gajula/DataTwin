# Security and privacy notes

## Threat model

Uploads are treated as untrusted. DataTwin does not execute formulas or macros, does not extract embedded objects, and does not make external network calls. XLSX is checked as a ZIP archive for traversal names, excessive expansion, unsupported macro content, and workbook structure before parsing. CSV uses strict UTF-8 parsing, validated headers, and row/field limits. Files are stored with generated internal names; the uploaded name is only display metadata.

## Local profile

The default bind is `127.0.0.1`. Host and browser Origin are checked. State-changing calls require a per-process random CSRF token. Local mode has no account layer: anyone with access to the Windows account and local app can use its data. Use OS account controls and disk encryption for sensitive files.

## Hosted profile

Hosted mode fails closed without a 32-byte secret, explicit host/origin allowlists, and secure cookies. Passwords are hashed with Argon2id. Sessions are signed, HttpOnly, Secure, SameSite=Strict, expire, and can be revoked at logout. CSRF tokens are bound to the session. Public signup is disabled; the first admin is created through `python -m datatwin.cli bootstrap-admin` after setting hosted environment values. Dataset, profile, job, decision, and export routes check owner scope. Login throttling is in-process and resets on restart, so put the service behind a rate-limiting proxy if it is publicly reachable.

The hosted app requires HTTPS as observed by ASGI. When reverse-proxy headers are used, trust forwarded headers only from the proxy/container network. The included Compose setup does not publish the app port directly; Caddy is the public entry point.

## File and browser protections

- Managed paths are resolved beneath `DATATWIN_DATA_DIR`; request identifiers cannot select arbitrary paths.
- HTML reports escape untrusted values. CSV exports prefix formula-like cells with an apostrophe; this changes spreadsheet presentation, not source data.
- API responses are private/no-store, include request IDs and security headers, and hide stack traces from clients.
- Content Security Policy blocks inline scripts and remote resources. Inline style attributes are allowed for the virtualized grid's dynamic row heights; report downloads use a separate restrictive policy.
- Browser localStorage stores only the light/dark preference. Source rows and auth credentials are not stored there.

## Retention, backups, and limits

Cleanup follows `DATATWIN_RETENTION_DAYS`. Source files, SQLite, and artifacts are plaintext unless the host filesystem is encrypted. Back up the entire data directory while the app is stopped or using a consistent filesystem snapshot; keep the SQLite database and associated artifacts together. A completed export can also be downloaded for independent retention.

This implementation has not received a professional security audit or penetration test. Hosted deployment requires the operator to patch the OS/runtime, protect backups, configure TLS and proxy trust, restrict network access, and monitor disk capacity.
