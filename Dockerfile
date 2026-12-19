FROM node:24-alpine AS frontend-build
WORKDIR /build
COPY package.json package-lock.json ./
COPY frontend/package.json ./frontend/package.json
RUN npm ci
COPY frontend ./frontend
RUN npm --prefix frontend run build

FROM python:3.14-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend/src \
    DATATWIN_DATA_DIR=/data
WORKDIR /app
COPY backend ./backend
RUN python -m pip install --no-cache-dir uv==0.13.6 \
    && uv sync --project backend --no-dev --locked --no-editable \
    && python -m pip uninstall -y uv \
    && groupadd --system --gid 10001 datatwin \
    && useradd --system --uid 10001 --gid datatwin --home-dir /nonexistent --shell /usr/sbin/nologin datatwin \
    && mkdir -p /data \
    && chown -R datatwin:datatwin /data
COPY --from=frontend-build /build/frontend/dist ./frontend/dist
ENV PATH="/app/backend/.venv/bin:$PATH"
USER datatwin:datatwin
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -m datatwin.healthcheck
CMD ["python", "-m", "uvicorn", "datatwin.main:app", "--app-dir", "/app/backend/src", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
