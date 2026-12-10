import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from foundry import source, workflow
from foundry.store import FoundryError, database, digest, ledger, load


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / "run"

    @patch("foundry.verify.image_id", return_value="sha256:" + "0" * 64)
    def start(self, _):
        return workflow.create(self.root, "A test specification", mode="practice",
                               image="test-image", retries=1, room="")

    def finish(self, task, report=None):
        with database(self.root) as db:
            handoff = load(db)["pending"][task]
        return workflow.finish(self.root, handoff["to"], task, handoff["handoff_id"], report)

    def test_contract_validation_and_idempotent_receipt(self):
        state = self.start()
        handoff = state["pending"]["plan"]["handoff_id"]
        with self.assertRaises(FoundryError):
            self.finish("plan", {})
        plan = {"architecture": "Python", "delivery": "HTTP", "definition_of_done": "test",
                "assumptions": [], "requirements": [
                    {"id": "REQ-001", "statement": "Health check", "acceptance": "HTTP 200"}]}
        result = self.finish("plan", plan)
        duplicate = workflow.finish(self.root, "ATLAS", "plan", handoff, plan)
        self.assertEqual(result["receipt"], duplicate["receipt"])
        self.assertEqual(result["pending"]["approve-plan"]["artifacts"], [digest(plan)])

    def test_role_scope_includes_intermediate_commits(self):
        state = self.start()
        forge = self.root / "worktrees" / "forge"
        path = forge / "SPEC.md"
        original = path.read_text()
        path.write_text("Attempted contract rewrite")
        source.git(forge, "add", ".")
        source.git(forge, "commit", "-m", "out of scope")
        path.write_text(original)
        (forge / "app").mkdir()
        (forge / "app" / "main.py").write_text("print(42)")
        source.git(forge, "add", ".")
        source.git(forge, "commit", "-m", "implementation")
        with self.assertRaisesRegex(FoundryError, "may change files only"):
            source.submission(self.root, "FORGE", state["base"])

    def test_ledger_rejects_tampering(self):
        self.start()
        with database(self.root, write=True) as db:
            self.assertGreater(len(ledger(db)), 1)
            db.execute("UPDATE events SET hash='tampered' WHERE seq=1")
        with database(self.root) as db:
            with self.assertRaisesRegex(FoundryError, "integrity failure"):
                ledger(db)


if __name__ == "__main__":
    unittest.main()
