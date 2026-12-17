"""Runs the real HTTP service on a free port, with a temporary action log."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from app.server import make_server
from app.store import Store

DATA = Path(__file__).resolve().parent.parent / "data"


def raw(name):
    """The untouched data file, so tests do not trust our own cleaning."""
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.log_path = Path(cls._tmp.name) / "actions_log.jsonl"
        cls.server = make_server(Store(DATA, cls.log_path), "127.0.0.1", 0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls._tmp.cleanup()

    def setUp(self):
        self.http("POST", "/reset")

    def http(self, method, path, body=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            connection.request(method, path, body)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def call(self, caller_id, tool, /, **args):
        """Call a tool as a user; the role follows from the id prefix."""
        role = {"S": "teen", "P": "parent", "C": "coach"}[caller_id[0]]
        return self.call_as(caller_id, role, tool, args)

    def call_as(self, caller_id, role, tool, args):
        body = json.dumps({"caller_id": caller_id, "role": role, "args": args})
        return self.http("POST", f"/tools/{tool}", body)[1]

    def ok(self, caller_id, tool, /, **args):
        response = self.call(caller_id, tool, **args)
        self.assertTrue(response["ok"], response)
        return response["data"]

    def refused(self, code, caller_id, tool, /, **args):
        response = self.call(caller_id, tool, **args)
        self.assertFalse(response["ok"], response)
        self.assertEqual(response["error"]["code"], code, response)
        return response["error"]["message"]

    def actions(self):
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]
