"""HTTP layer: routing and the response envelope. No business rules live here."""

import json
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .access import authenticate
from .catalog import TOOLS, describe_tools, validate_args
from .errors import INVALID_REQUEST, NOT_FOUND, ToolError

MAX_BODY = 100_000


def call_tool(store, name, request):
    """Run one tool call: identity first, then arguments, then the tool."""
    try:
        if name not in TOOLS:
            raise ToolError(NOT_FOUND, f"There is no tool with this name. Tools: {', '.join(TOOLS)}.")
        if not isinstance(request, dict):
            raise ToolError(INVALID_REQUEST, "The request body must be a JSON object.")
        caller = authenticate(store, request.get("caller_id"), request.get("role"))
        args = validate_args(TOOLS[name], request.get("args"))
        return {"ok": True, "data": TOOLS[name]["run"](store, caller, args)}
    except ToolError as error:
        return _failure(error.code, error.message)


def _failure(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self._path() == "/tools":
            self._send(200, describe_tools())
        else:
            self._send(404, _failure(NOT_FOUND, "Unknown endpoint."))

    def do_POST(self):
        try:
            body = self._read_body()
            path = self._path()
            # One lock: checking a slot and booking it must not interleave with another call.
            with self.server.lock:
                if path == "/reset":
                    self.server.store.reset()
                    status, response = 200, {"ok": True, "data": {}}
                elif path.startswith("/tools/"):
                    status, response = 200, call_tool(self.server.store, path[len("/tools/"):], _parse(body))
                else:
                    status, response = 404, _failure(NOT_FOUND, "Unknown endpoint.")
        except ToolError as error:
            status, response = 200, _failure(error.code, error.message)
        except Exception:
            traceback.print_exc()
            status, response = 500, _failure(INVALID_REQUEST, "The service could not process this call.")
        self._send(status, response)

    def log_message(self, *_):
        """Stay quiet: request logs are noise in test runs."""

    def _path(self):
        return self.path.split("?")[0].rstrip("/")

    def _read_body(self):
        length = self.headers.get("Content-Length") or "0"
        if not length.isdigit() or int(length) > MAX_BODY:
            self.close_connection = True
            raise ToolError(INVALID_REQUEST, "The request body is too large or has no valid length.")
        return self.rfile.read(int(length))

    def _send(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _parse(body):
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        raise ToolError(INVALID_REQUEST, "The request body is not valid JSON.") from None


def make_server(store, host, port):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.store = store
    server.lock = threading.Lock()
    return server
