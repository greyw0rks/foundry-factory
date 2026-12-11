from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from foundry import workflow
from foundry.band_bridge import SeatBridge
from foundry.store import FoundryError, digest


class BridgeTests(unittest.TestCase):
    @patch("foundry.verify.image_id", return_value="sha256:" + "0" * 64)
    def test_bridge_uses_fixed_role_and_paths(self, _):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            initial = workflow.create(directory / "job", "Add a health service", mode="band",
                                      image="python", retries=1, room="rehearsal")
            atlas = SeatBridge("ATLAS", directory)
            forge = SeatBridge("FORGE", directory)
            sentinel = SeatBridge("SENTINEL", directory)
            self.assertEqual(atlas.call("inspect_run", {"run": "job"})["specification"],
                             "Add a health service")
            plan = {"architecture": "HTTP", "delivery": "Container", "definition_of_done": "Health",
                    "assumptions": [], "requirements": [
                        {"id": "REQ-001", "statement": "Health", "acceptance": "HTTP 200"}]}
            task = initial["pending"]["plan"]
            request = {"run": "job", "task": "plan", "handoff_id": task["handoff_id"], "report": plan}
            with self.assertRaises(FoundryError):
                forge.call("complete_handoff", request)
            result = atlas.call("complete_handoff", request)
            review_id = result["pending"]["approve-plan"]["handoff_id"]
            reply = {"reference": digest(plan), "approved": True, "summary": "Approved", "findings": []}
            next_steps = sentinel.call("complete_handoff", {
                "run": "job", "task": "approve-plan", "handoff_id": review_id, "report": reply
            })
            for forbidden in ("../escape.py", "/app/main.py", "acceptance/fixture.py", "app/../secret"):
                with self.assertRaises(FoundryError):
                    forge.call("write_source", {"run": "job", "path": forbidden, "content": "hello"})
            forge.call("write_source", {"run": "job", "path": "app/main.py", "content": "# service\n"})
            commit = next_steps["pending"]["implement"]["handoff_id"]
            forge.call("complete_handoff", {"run": "job", "task": "implement", "handoff_id": commit})
            with self.assertRaises(FoundryError):
                forge.call("write_source", {"run": "job", "path": "app/main.py", "content": "too late"})
