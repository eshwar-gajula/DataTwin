"""Readiness probe for the container's local HTTP listener."""

from __future__ import annotations

import os
from urllib.request import Request, urlopen


def readiness_request() -> Request:
    headers: dict[str, str] = {}
    if os.environ.get("DATATWIN_MODE", "local").strip().lower() == "hosted":
        # The app is behind the TLS proxy. Probe its loopback listener using the
        # configured public host and the scheme reported by a trusted proxy.
        host = os.environ.get("DATATWIN_ALLOWED_HOSTS", "").split(",")[0].strip()
        if not host:
            raise ValueError("A hosted health check requires an allowed host.")
        headers = {"Host": host, "X-Forwarded-Proto": "https"}
    return Request("http://127.0.0.1:8000/api/v1/ready", headers=headers)


def main() -> None:
    with urlopen(readiness_request(), timeout=3) as response:  # noqa: S310 - fixed loopback URL
        if response.status != 200:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
