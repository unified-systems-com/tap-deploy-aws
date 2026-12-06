#!/usr/bin/env python3
"""The scoped container-credentials service (tap#1499; req-tap-aws-secrets, Q81a/Q82a 2026-12-04).

A host tool, run by the `tap-creds-endpoint` systemd unit with the playbook's hash-locked Python
(botocore). It serves the app containers short-lived credentials for the APP SECRETS ROLE only
(GetSecretValue on the declared prefix), through the SDKs' standard container-credential provider:

    AWS_CONTAINER_CREDENTIALS_FULL_URI    = http://169.254.170.2<path>
    AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE = a read-only bind mount of a per-start random token

The host DNATs 169.254.170.2:80 on the app bridge to this listener, which binds only to that
bridge's gateway address. The instance's own credentials (IMDS, hop limit 1) never reach a
container; this service assumes the app secrets role with them and caches the result until shortly
before it expires.

It never logs a credential or the bearer token: request lines are logged without headers, and an
STS failure is logged by its error code only.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import socket
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

LOG = logging.getLogger("tap-creds-endpoint")

# Linux IP_FREEBIND: bind the gateway address even if the bridge comes up after this service.
IP_FREEBIND = 15


class CredentialCache:
    """Assume the role once, reuse until `refresh_before` before expiry, then assume again."""

    def __init__(
        self,
        assume: Callable[[], dict[str, Any]],
        refresh_before: timedelta,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._assume = assume
        self._refresh_before = refresh_before
        self._now = now
        self._lock = threading.Lock()
        self._creds: dict[str, Any] | None = None

    def get(self) -> dict[str, Any]:
        with self._lock:
            if self._creds is None or self._creds["Expiration"] - self._now() <= self._refresh_before:
                self._creds = self._assume()
            return self._creds


def botocore_session() -> Any:
    import botocore.session  # noqa: PLC0415 (host venv only; tests stub it)

    return botocore.session.get_session()


def sts_assumer(session: Any, role_arn: str, session_name: str) -> Callable[[], dict[str, Any]]:
    """Assume `role_arn` with the instance's own credentials (botocore's default chain: IMDS), at the
    region's own STS endpoint. The unit sets AWS_DEFAULT_REGION (what botocore reads; AWS_REGION too) and AWS_STS_REGIONAL_ENDPOINTS=regional:
    without a region botocore falls back to the global commercial endpoint, which does not accept
    GovCloud credentials."""
    client = session.create_client("sts", region_name=session.get_config_variable("region"))

    def assume() -> dict[str, Any]:
        resp = client.assume_role(RoleArn=role_arn, RoleSessionName=session_name)
        return dict(resp["Credentials"])

    return assume


def ecs_body(creds: dict[str, Any]) -> bytes:
    """The ECS container-credentials JSON shape the SDKs read."""
    expiration = creds["Expiration"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps(
        {
            "AccessKeyId": creds["AccessKeyId"],
            "SecretAccessKey": creds["SecretAccessKey"],
            "Token": creds["SessionToken"],
            "Expiration": expiration,
        }
    ).encode()


def make_handler(path: str, token: bytes, cache: CredentialCache) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "tap-creds-endpoint"
        sys_version = ""

        def _send(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            if self.path != path:
                self._send(404, b'{"error":"not found"}')
                return
            presented = (self.headers.get("Authorization") or "").encode()
            if not hmac.compare_digest(presented, token):
                self._send(401, b'{"error":"unauthorized"}')
                return
            try:
                creds = cache.get()
            except Exception as exc:  # noqa: BLE001 - logged by type and code only, never the text
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "") if hasattr(exc, "response") else ""
                LOG.error("assume-role failed: %s %s", type(exc).__name__, code)
                self._send(502, b'{"error":"credentials unavailable"}')
                return
            self._send(200, ecs_body(creds))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - http.server API
            # The request line and status only: no headers (the bearer token), no body (credentials).
            LOG.info("%s %s", self.address_string(), format % args)

    return Handler


def serve(bind: str, port: int, handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def server_bind(self) -> None:
            self.socket.setsockopt(socket.SOL_IP, IP_FREEBIND, 1)
            super().server_bind()

    return Server((bind, port), handler)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="creds_endpoint", description=__doc__.splitlines()[0])
    parser.add_argument("--bind", required=True, help="the app bridge's gateway address")
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--path", required=True, help="the URI path the containers request")
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--role-arn", required=True)
    parser.add_argument("--session-name", required=True)
    parser.add_argument("--refresh-before-seconds", required=True, type=int)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

    token = args.token_file.read_bytes().strip()
    if len(token) < 32:
        LOG.error("token file %s is missing or too short; refusing to start", args.token_file)
        return 2
    session = botocore_session()
    if not session.get_config_variable("region"):
        LOG.error("no AWS region is configured (AWS_DEFAULT_REGION); refusing to start rather than reach the global STS endpoint")
        return 2
    cache = CredentialCache(
        sts_assumer(session, args.role_arn, args.session_name), timedelta(seconds=args.refresh_before_seconds)
    )
    server = serve(args.bind, args.port, make_handler(args.path, token, cache))
    LOG.info("listening on %s:%d for %s", args.bind, args.port, args.path)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
