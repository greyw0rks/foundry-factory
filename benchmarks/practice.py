"""Drive a local fixture through the real workflow and a deliberate functional repair."""
import argparse
import json
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from foundry import source, verify, workflow
from foundry.store import database, digest, ledger, load

FIXTURE = PROJECT / "benchmarks" / "fixture"
SPEC = PROJECT / "benchmarks" / "receipt-totals.md"
PLAN = {
    "architecture": "Standard-library HTTP server with stateless integer arithmetic.",
    "delivery": "Run app/main.py on port 8080 and exercise it from a separate test container.",
    "assumptions": ["A local Python container image is preloaded."],
    "definition_of_done": "All four acceptance criteria, source review and fresh offline verification pass.",
    "requirements": [
        {"id": "REQ-001", "statement": "Report health", "acceptance": "Return 200 and status ok."},
        {"id": "REQ-002", "statement": "Total receipt cents", "acceptance": "Sum integers, including zero."},
        {"id": "REQ-003", "statement": "Reject invalid inputs", "acceptance": "Return 400 for invalid items."},
        {"id": "REQ-004", "statement": "Reject unknown routes", "acceptance": "Return 404 and retain no state."},
    ],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--profile", choices=tuple(verify.PROFILES), default="python")
    parser.add_argument("--image")
    args = parser.parse_args()
    root = args.run.resolve()
    runtime = verify.PROFILES[args.profile]
    specification = SPEC.read_text().replace("Python HTTP service", f"{args.profile.title()} HTTP service")
    gold_plan = dict(PLAN, architecture=f"{args.profile.title()} standard-library HTTP server with stateless integer arithmetic.",
                     delivery=f"Run app/{runtime['entry']} on port 8080 and exercise it from a separate test container.")
    view = workflow.create(root, specification, mode="practice", image=args.image or runtime["image"],
                           retries=1, room="", profile=args.profile)

    def send(task, payload=None, role=None, handoff_id=None):
        nonlocal view
        handoff = view["pending"][task]
        result = workflow.finish(root, role or handoff["to"], task,
                                 handoff_id or handoff["handoff_id"], payload)
        view.update(result)
        return result

    def inspect():
        with database(root) as db:
            return load(db)

    def commit(role, message):
        tree = root / "worktrees" / role
        source.git(tree, "add", ".")
        source.git(tree, "commit", "-m", message)
        return tree

    def review(reference):
        return {"approved": True, "reference": reference,
                "summary": "Fixture review covers the requirements and permitted paths.", "findings": []}

    send("plan", gold_plan)
    send("approve-plan", review(digest(gold_plan)))
    assert set(view["pending"]) == {"implement", "write-tests"}
    forge = root / "worktrees" / "forge"
    probe = root / "worktrees" / "probe"
    (forge / "app").mkdir()
    for name in (runtime["entry"], "LICENSE"):
        shutil.copy2(FIXTURE / "app" / name, forge / "app" / name)
    shutil.copytree(FIXTURE / "acceptance", probe / "acceptance")
    program = forge / "app" / runtime["entry"]
    corrected = program.read_text()
    if args.profile == "python":
        broken = corrected.replace("sum(items)", "sum(items) + 1")
    else:
        broken = corrected.replace("{total}", "{total: total + 1}")
    program.write_text(broken)
    commit("forge", "Implement receipt totals with a seeded functional regression")
    commit("probe", "Specify black-box receipt acceptance")
    send("implement")
    send("write-tests")
    original = inspect()["candidate"]
    first_review = view["pending"]["review"]["handoff_id"]
    from foundry.store import FoundryError
    try:
        send("review", review(original), role="FORGE")
    except FoundryError:
        pass
    else:
        raise AssertionError("The implementer could approve its own work")
    send("review", review(original))
    test = send("test")
    state = inspect()
    assert view["status"] == "REPAIRING" and "release" not in view["pending"]
    assert "test_receipts.Receipts.test_totals" in state["gates"]["test"]["result"]["failures"]
    assert test["receipt"]["event"] in view["pending"]["repair"]["artifacts"]
    program.write_text(corrected)
    commit("forge", "Repair off-by-one in independently reported total")
    send("repair")
    revised = inspect()["candidate"]
    assert original != revised
    duplicate = send("review", review(original), handoff_id=first_review)
    assert duplicate["pending"]["review"]["handoff_id"] != first_review
    try:
        send("review", review(original))
    except FoundryError:
        pass
    else:
        raise AssertionError("Stale review was accepted")
    send("review", review(revised))
    send("test")
    assert view["status"] == "RELEASE_CHECK"
    send("release")
    with database(root) as db:
        state = load(db)
        events = ledger(db)
        proof = workflow.proof(root, state, events)
    assert proof["status"] == "COMPLETED"
    assert source.head(root / "repository") == revised
    assert proof["requirements_verified"] == proof["tests_passed"] == 4
    assert proof["offline_runtime_verified"] and proof["repairs"] == 1
    print(json.dumps({"proof_of_completion": proof, "events": events,
                      "plan": state["plan"]}, indent=2))


if __name__ == "__main__":
    main()
