import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from foundry.client import APIError, Client
from foundry.control import Control, HTTPHandler
from foundry.store import FoundryError
from foundry import source, workflow


class ControlTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.control = Control(folder.name)
        owner = self.control.catalog.workspace("steel", "Steel")
        other = self.control.catalog.workspace("copper", "Copper")
        server = ThreadingHTTPServer(("127.0.0.1", 0), HTTPHandler)
        server.control = self.control
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.client = Client(self.url, owner["key"])
        self.other = Client(self.url, other["key"])

    def test_ui_and_api_isolation(self):
        with urlopen(self.url) as response:
            self.assertIn(b"Command Center", response.read())
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        run = self.client.start("Health service", mode="practice", idempotency_key="health-run")
        copy = self.client.start("Health service", mode="practice", idempotency_key="health-run")
        self.assertEqual(run["id"], copy["id"])
        self.assertEqual(self.other.runs(), [])
        with self.assertRaises(APIError) as error:
            self.other.inspect(run["id"])
        self.assertEqual(error.exception.status, 404)
        with self.assertRaises(APIError) as error:
            self.client.start("Different objective", mode="practice", idempotency_key="health-run")
        self.assertEqual(error.exception.status, 409)

    def test_version_and_scoped_keys(self):
        document = {"name": "Build service", "repository": "https://github.com/example/project"}
        created = self.client.request("/v1/projects/steel-api", "PUT", document)
        self.assertEqual(created["version"], 1)
        with self.assertRaises(APIError) as error:
            self.client.request("/v1/projects/steel-api", "PUT", document, headers={"If-Match": "0"})
        self.assertEqual(error.exception.status, 409)
        employee = self.client.request("/v1/keys", "POST", {"role": "viewer"})
        viewer = Client(self.url, employee["key"])
        with self.assertRaises(APIError) as error:
            viewer.request("/v1/projects/steel-api", "PUT", document)
        self.assertEqual(error.exception.status, 403)
        self.client.request("/v1/keys/" + employee["id"], "DELETE")
        with self.assertRaises(APIError) as error:
            viewer.runs()
        self.assertEqual(error.exception.status, 401)

    @patch("foundry.verify.image_id", return_value="sha256:" + "1" * 64)
    def test_controller_provisions_and_checks_seat_scope(self, _):
        run = self.client.start("Health service", mode="band", room="band-room", budget_micros=50)
        self.assertEqual(run["status"], "QUEUED")
        self.control.poll()
        self.assertEqual(self.client.inspect(run["id"])["status"], "PLANNING")
        self.assertIn("plan", self.client.inspect(run["id"], "tasks")["pending"])
        seat_key = self.client.request("/v1/keys", "POST", {"role": "seat", "seat": "FORGE"})
        forge = Client(self.url, seat_key["key"])
        self.assertFalse(forge.inspect(run["id"], "tasks")["pending"])
        with self.assertRaises(APIError) as error:
            forge.inspect(run["id"], "events")
        self.assertEqual(error.exception.status, 403)
        with self.assertRaises(APIError):
            self.client.action(run["id"], "cancel", {"reason": "Unauthorized steering"})
        receipt = {"receipt": "usage-1", "model": "codex", "input_tokens": 10, "output_tokens": 3,
                   "cost_micros": 99}
        forge.action(run["id"], "costs", receipt)
        forge.action(run["id"], "costs", receipt)
        self.assertEqual(self.client.inspect(run["id"], "costs")["cost_micros"], 99)
        with self.assertRaises(APIError):
            forge.action(run["id"], "finish", {"task": "implement", "handoff_id": "unused"})
        self.assertEqual(self.client.inspect(run["id"])["status"], "BUDGET_EXCEEDED")

    @patch("foundry.verify.image_id", return_value="sha256:" + "1" * 64)
    def test_local_base_uses_committed_head_only(self, _):
        base = self.root / "base"
        base.mkdir()
        source.git(base, "init", "-b", "main")
        (base / "service.txt").write_text("committed")
        source.git(base, "add", ".")
        source.git(base, "commit", "-m", "base")
        (base / "service.txt").write_text("uncommitted")
        run = self.root / "adopted"
        workflow.create(run, "Extend local project", mode="practice", image="base",
                        retries=1, room="", base_repository=base)
        self.assertEqual((run / "worktrees/forge/service.txt").read_text(), "committed")
        self.assertEqual((base / "service.txt").read_text(), "uncommitted")


if __name__ == "__main__":
    unittest.main()
