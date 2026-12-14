"""HTTP framing and local-origin policy around journal use cases."""

from __future__ import annotations

import json
import logging
import math
import secrets
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from leanplan.domain import EditConflictError, JournalChangedError, ValidationError, model_contract

from .assets import StaticAssets
from .exports import csv_export


@dataclass(frozen=True)
class Response:
    body: object
    status: int = 200
    mime: str = "application/json; charset=utf-8"
    attachment: str | None = None


def _invalid_constant(value):
    raise ValidationError("JSON numbers must be finite.")


def _finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValidationError("JSON numbers must be finite.")
    return result


class LocalApplication:
    def __init__(self, journal, static_dir):
        self.journal = journal
        self.assets = StaticAssets(static_dir)
        self.token = secrets.token_urlsafe(32)
        self.model = model_contract()

    def state(self):
        return {**self.journal.state(), "model": self.model, "token": self.token}

    def get(self, target):
        parsed = urlsplit(target)
        path = parsed.path
        if path == "/api/state":
            return Response(self.state())
        if path.startswith("/api/archives/"):
            return Response(self.journal.archive(path.rsplit("/", 1)[-1]))
        if path == "/api/export/json":
            return Response(self.journal.export(), attachment="leanplan-backup.json")
        if path == "/api/export/csv":
            archive_id = parse_qs(parsed.query).get("archive", [None])[0]
            snapshot = self.journal.archive(archive_id) if archive_id else self.journal.state()
            return Response(
                csv_export(snapshot),
                mime="text/csv; charset=utf-8",
                attachment="leanplan-history.csv",
            )
        asset = self.assets.read(path)
        return (
            Response(asset[0], mime=asset[1])
            if asset is not None
            else Response({"error": "Not found"}, 404)
        )

    def post(self, target, payload, expected_journal=None):
        path = urlsplit(target).path
        acknowledged = None
        if path == "/api/entry":
            acknowledged = self.journal.save_entry(payload, expected_journal=expected_journal)
        elif path == "/api/settings":
            acknowledged = self.journal.save_settings(payload, expected_journal=expected_journal)
        elif path == "/api/onboard":
            self.journal.onboard(payload, expected_journal=expected_journal)
        elif path == "/api/period/archive":
            self.journal.archive_period(payload, expected_journal=expected_journal)
        elif path == "/api/delete":
            if not isinstance(payload, dict):
                raise ValidationError("Invalid request.")
            self.journal.delete_entry(
                payload.get("date"),
                expected_journal=expected_journal,
                expected_epoch=payload.get("expected_epoch", ...),
                expected_revision=payload.get("expected_revision", ...),
            )
        elif path == "/api/history/clear":
            if not isinstance(payload, dict) or payload.get("confirmation") != "CLEAR":
                raise ValidationError("Confirm clearing your entire history.")
            self.journal.clear_history(
                expected_journal=expected_journal,
                expected_revision=payload.get("expected_revision", ...),
            )
        else:
            return Response({"error": "Not found"}, 404)
        snapshot = self.state()
        if acknowledged is not None:
            snapshot["acknowledged"] = acknowledged
        return Response(snapshot)


def create_server(store, static_dir: Path, port=0):
    application = LocalApplication(store, static_dir)

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, fmt, *args):
            logging.debug(fmt, *args)

        def respond(self, response: Response, *, head=False):
            body = response.body
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(response.status)
            headers = {
                "Content-Type": response.mime,
                "Content-Length": str(len(body)),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "same-origin",
                "Permissions-Policy": "fullscreen=()",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
            if response.attachment:
                headers["Content-Disposition"] = f'attachment; filename="{response.attachment}"'
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            if not head:
                try:
                    self.wfile.write(body)
                except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError):
                    pass

        def valid_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def _get(self, *, head=False):
            if not self.valid_host():
                return self.respond(Response({"error": "Invalid host"}, 403), head=head)
            try:
                self.respond(application.get(self.path), head=head)
            except ValidationError as error:
                self.respond(Response({"error": str(error)}, 404), head=head)
            except Exception:
                logging.exception("GET failed")
                self.respond(
                    Response({"error": "Could not read your data. Please try again."}, 500),
                    head=head,
                )

        def do_GET(self):
            self._get()

        def do_HEAD(self):
            self._get(head=True)

        def do_POST(self):
            candidate = self.headers.get("X-Leanplan-Token", "")
            authenticated = candidate.isascii() and secrets.compare_digest(
                candidate, application.token
            )
            if not self.valid_host() or not authenticated:
                return self.respond(Response({"error": "Refresh the app and try again."}, 403))
            expected_origin = f"http://127.0.0.1:{self.server.server_port}"
            if self.headers.get("Origin") not in (None, expected_origin):
                return self.respond(Response({"error": "Invalid origin"}, 403))
            try:
                header = self.headers.get("Content-Length", "").strip()
                if not header.isascii() or not header.isdecimal() or len(header) > 10:
                    raise ValidationError("Invalid request size (maximum 10 MB).")
                length = int(header)
                if not 0 < length <= 10 * 1024 * 1024:
                    raise ValidationError("Invalid request size (maximum 10 MB).")
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValidationError("Incomplete request body.")
                payload = json.loads(
                    raw, parse_constant=_invalid_constant, parse_float=_finite_float
                )
                expected_model = self.headers.get("X-Leanplan-Model")
                if expected_model is not None and expected_model != application.model["id"]:
                    return self.respond(
                        Response(
                            {"error": "Calculation rules changed. Reopen Lean Plan before saving."},
                            409,
                        )
                    )
                self.respond(
                    application.post(self.path, payload, self.headers.get("X-Leanplan-Journal"))
                )
            except TimeoutError:
                self.respond(Response({"error": "Request body timed out."}, 408))
            except (EditConflictError, JournalChangedError) as error:
                self.respond(Response({"error": str(error)}, 409))
            except (ValidationError, UnicodeDecodeError, ValueError) as error:
                self.respond(Response({"error": str(error)}, 400))
            except Exception:
                logging.exception("POST failed")
                self.respond(Response({"error": "Could not save. Please try again."}, 500))

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
