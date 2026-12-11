"""Role-gated engineering workflow used by the five BAND Desktop seats."""
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

from . import source, verify
from .store import append, canonical, database, digest, initialize, ledger, load, reject, save

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "SAFETY_TERMINATED", "BUDGET_EXCEEDED"}
TASKS = {
    "plan": ("ATLAS", (), "Create the project contract, architecture and acceptance criteria"),
    "approve-plan": ("SENTINEL", ("plan",), "Review requirements coverage and architecture"),
    "implement": ("FORGE", ("approve-plan",), "Implement the contract in app/"),
    "write-tests": ("PROBE", ("approve-plan",), "Write independent tests in acceptance/"),
    "test": ("PROBE", ("implement", "write-tests"), "Run the independent suite on the candidate"),
    "review": ("SENTINEL", ("implement", "write-tests"), "Review the candidate and test coverage"),
    "repair": ("FORGE", ("test", "review"), "Repair findings referenced by the current handoff"),
    "release": ("RELAY", ("test", "review"), "Recheck the reviewed candidate in a clean container"),
}


def transition(db, state, actor, target, reason, evidence=None):
    old = state["status"]
    state["status"] = target
    append(db, actor, "transition", {"from": old, "to": target, "reason": reason,
                                      "evidence": evidence or []})


def assign(db, state, actor, tasks, refs=()):
    for task in tasks:
        role, deps, objective = TASKS[task]
        handoff = {
            "handoff_id": uuid.uuid4().hex, "run_id": state["id"], "from": actor,
            "to": role, "task_id": task, "dependencies": deps, "summary": objective,
            "candidate": state["candidate"], "attempt": state["repairs"],
            "artifacts": list(refs), "required_response": task, "known_limitations": [],
            "acceptance_criteria": [item["id"] for item in state["plan"]["requirements"]]
            if state["plan"] else [],
        }
        state["pending"][task] = handoff
        append(db, actor, "handoff", handoff)


def create(root, specification, *, mode, image, retries, room, timeout=90,
           profile="python", test_image=None, base_repository=None):
    if mode not in {"practice", "band", "supervised"}:
        reject("Unsupported supervision mode")
    if profile not in verify.PROFILES:
        reject("Unknown runtime profile")
    if mode == "band" and not room.strip():
        reject("BAND mode requires a room reference")
    if not specification.strip() or len(specification.encode()) > 512_000:
        reject("The specification must contain between 1 and 512000 bytes")
    if not 0 <= retries <= 10 or not 10 <= timeout <= 300:
        reject("Retries must be 0–10 and verification timeout 10–300 seconds")
    if root.exists():
        reject("Choose a new run directory")
    pin = verify.image_id(image)
    test_pin = verify.image_id(test_image or verify.PROFILES["python"]["image"]) if profile != "python" else pin
    root.mkdir(parents=True, mode=0o700)
    base = source.seed(root, specification, base_repository)
    initialize(root / "state.sqlite3")
    state = {
        "id": str(uuid.uuid4()), "mode": mode, "room": room, "specification_digest": digest(specification),
        "status": "CREATED", "base": base, "image": pin, "timeout": timeout, "max_retries": retries,
        "profile": profile, "test_image": test_pin, "human_interventions": 0,
        "repairs": 0, "plan_revisions": 0, "pending": {}, "plan": None, "candidate": None,
        "forge": None, "probe": None, "gates": {}, "receipts": {}, "leases": {},
    }
    with database(root, write=True) as db:
        append(db, "ATLAS", "run_created", {k: state[k] for k in (
            "id", "mode", "room", "specification_digest", "base", "image", "profile", "test_image", "max_retries", "timeout")})
        transition(db, state, "ATLAS", "VALIDATING", "Specification and runtime policy captured")
        transition(db, state, "ATLAS", "PLANNING", "Planning work is ready")
        assign(db, state, "ATLAS", ("plan",), [base])
        save(db, state)
    return public(state)


def validate_plan(plan):
    if not isinstance(plan, dict):
        reject("Plan must be a JSON object")
    for field in ("architecture", "delivery", "definition_of_done"):
        if not isinstance(plan.get(field), str) or not plan[field].strip():
            reject(f"Plan needs {field}")
    if not isinstance(plan.get("assumptions"), list) or any(
            not isinstance(item, str) for item in plan["assumptions"]):
        reject("Plan needs an assumptions list")
    requirements = plan.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        reject("Plan needs at least one requirement")
    seen = set()
    for item in requirements:
        if (not isinstance(item, dict) or not re.fullmatch(r"REQ-[0-9]{3,}", str(item.get("id")))
                or any(not isinstance(item.get(field), str) or not item[field].strip()
                       for field in ("statement", "acceptance"))):
            reject("Requirements need a REQ-NNN ID, statement and acceptance criterion")
        if item["id"] in seen:
            reject(f"Duplicate requirement {item['id']}")
        seen.add(item["id"])


def review_payload(payload):
    if not isinstance(payload, dict) or type(payload.get("approved")) is not bool:
        reject("Review needs an approved boolean")
    summary = payload.get("summary")
    findings = payload.get("findings")
    if not isinstance(summary, str) or not summary.strip() or not isinstance(findings, list):
        reject("Review needs a summary and findings array")
    for finding in findings:
        if (not isinstance(finding, dict)
                or finding.get("severity") not in {"low", "medium", "high", "critical"}
                or not all(isinstance(finding.get(k), str) and finding[k].strip()
                           for k in ("location", "description"))):
            reject("Each finding needs severity, location and description")
    if payload["approved"] and any(f["severity"] in {"high", "critical"} for f in findings):
        reject("High and critical findings block approval")
    if not payload["approved"] and not findings:
        reject("A rejection needs an actionable finding")


def public(state):
    return {key: value for key, value in state.items() if key not in {"receipts", "leases"}}


def authorize(state, role, task, handoff):
    if state["status"] in TERMINAL:
        reject("Run has reached a terminal state")
    pending = state["pending"].get(task)
    if not pending or pending["handoff_id"] != handoff or pending["to"] != role:
        reject("Handoff is stale or does not belong to this role")


def advance(db, state, root, role):
    if state["status"] in {"EXECUTING", "REPAIRING"} and state["forge"] and state["probe"]:
        if {"implement", "write-tests", "repair"} & state["pending"].keys():
            return
        commit = source.candidate(root, state["forge"], state["probe"])
        state["candidate"] = commit
        state["gates"] = {}
        transition(db, state, role, "VERIFYING", "New candidate built from both branches", [commit])
        assign(db, state, role, ("test", "review"), [commit])
    elif state["status"] == "VERIFYING" and {"test", "review"} <= state["gates"].keys():
        test = state["gates"]["test"]
        review = state["gates"]["review"]
        evidence = [state["candidate"], test["event"], review["event"]]
        if test["result"]["ok"] and review["result"]["approved"]:
            if state["mode"] == "supervised":
                transition(db, state, role, "AWAITING_APPROVAL", "Operator release checkpoint", evidence)
            else:
                queue_release(db, state, role, evidence)
        else:
            repair(db, state, role, evidence, "Independent verification found a defect")


def queue_release(db, state, actor, evidence):
    transition(db, state, actor, "INTEGRATING", "Independent gates accepted the candidate", evidence)
    transition(db, state, actor, "PACKAGING", "Candidate selected for release validation", evidence)
    transition(db, state, actor, "RELEASE_CHECK", "Release engineer must reproduce verification", evidence)
    assign(db, state, actor, ("release",), evidence)


def operator(root, action, reason):
    with database(root, write=True) as db:
        state = load(db)
        if state["status"] in TERMINAL:
            reject("Run has reached a terminal state")
        if action == "approve":
            if state["mode"] != "supervised" or state["status"] != "AWAITING_APPROVAL":
                reject("An operator may approve only a supervised release checkpoint")
            state["human_interventions"] = state.get("human_interventions", 0) + 1
            event = append(db, "OPERATOR", "intervention", {"action": action, "reason": reason})
            queue_release(db, state, "OPERATOR", [event["hash"], state["candidate"]])
        elif action == "cancel":
            if state["mode"] == "band":
                reject("The evaluated run does not accept operator steering")
            state["pending"] = {}
            state["human_interventions"] = state.get("human_interventions", 0) + 1
            event = append(db, "OPERATOR", "intervention", {"action": action, "reason": reason})
            transition(db, state, "OPERATOR", "CANCELLED", reason, [event["hash"]])
        elif action == "budget":
            state["pending"] = {}
            transition(db, state, "CONTROLLER", "BUDGET_EXCEEDED", reason)
        else:
            reject("Unsupported operator action")
        save(db, state)
        return public(state)


def repair(db, state, role, evidence, reason):
    if state["repairs"] >= state["max_retries"]:
        transition(db, state, role, "FAILED", "Repair budget exhausted: " + reason, evidence)
        return
    state["repairs"] += 1
    transition(db, state, role, "REPAIRING", reason, evidence)
    assign(db, state, role, ("repair",), evidence)


def result_for(db, state, root, role, task, payload):
    if task == "plan":
        validate_plan(payload)
        state["plan"] = payload
        return {"plan_digest": digest(payload), "plan": payload}
    if task in {"approve-plan", "review"}:
        review_payload(payload)
        expected = digest(state["plan"]) if task == "approve-plan" else state["candidate"]
        if payload.get("reference") != expected:
            reject(f"Review reference must be {expected}")
        return payload
    if task in {"implement", "repair", "write-tests"}:
        baseline = state["forge"] if task == "repair" else state["base"]
        commit = source.submission(root, role, baseline)
        key = "probe" if role == "PROBE" else "forge"
        required = ("acceptance/coverage.json",) if role == "PROBE" else (f"app/{verify.PROFILES[state.get('profile', 'python')]['entry']}",)
        for name in required:
            source.git(root / "repository", "cat-file", "-e", f"{commit}:{name}")
        if role == "PROBE":
            coverage = source.git(root / "repository", "show", f"{commit}:acceptance/coverage.json")
            verify.coverage_map(coverage, [item["id"] for item in state["plan"]["requirements"]])
        state[key] = commit
        return {"commit": commit, "incorporates": state["pending"][task]["artifacts"]}


def complete(db, state, root, role, task, handoff, result):
    state["pending"].pop(task)
    event = append(db, role, "task_completed", {"task_id": task, "handoff_id": handoff,
                   "candidate": state["candidate"], "result": result})
    if task == "plan":
        assign(db, state, role, ("approve-plan",), [result["plan_digest"]])
    elif task == "approve-plan":
        if result["approved"]:
            transition(db, state, role, "EXECUTING", "Plan approved", [event["hash"]])
            assign(db, state, role, ("implement", "write-tests"), [event["hash"]])
        elif state["plan_revisions"] >= state["max_retries"]:
            transition(db, state, role, "FAILED", "Plan revision budget exhausted", [event["hash"]])
        else:
            state["plan_revisions"] += 1
            assign(db, state, role, ("plan",), [event["hash"]])
    elif task in {"review", "test", "release"}:
        state["gates"][task] = {"result": result, "event": event["hash"]}
        if task == "release":
            if result["ok"]:
                transition(db, state, role, "COMPLETED", "Release verified and integrated",
                           [event["hash"], result["artifact_digest"]])
            else:
                repair(db, state, role, [event["hash"]], "Release verification found a defect")
    advance(db, state, root, role)
    state["receipts"][handoff] = {"actor": role, "task": task, "event": event["hash"]}
    save(db, state)
    return {"receipt": state["receipts"][handoff], "status": state["status"],
            "pending": state["pending"]}


def finish(root, role, task, handoff, payload=None):
    with database(root, write=True) as db:
        state = load(db)
        previous = state["receipts"].get(handoff)
        if previous and previous["actor"] == role and previous["task"] == task:
            return {"receipt": previous, "status": state["status"], "pending": state["pending"]}
        authorize(state, role, task, handoff)
        if task not in {"test", "release"}:
            result = result_for(db, state, root, role, task, payload)
            return complete(db, state, root, role, task, handoff, result)
        if payload is not None:
            reject("Execution results are produced by the verifier")
        now = datetime.now(timezone.utc)
        lease = state["leases"].get(handoff)
        if lease and datetime.fromisoformat(lease["until"]) > now:
            reject("This verification is already running")
        token = uuid.uuid4().hex
        state["leases"][handoff] = {
            "token": token, "until": (now + timedelta(seconds=state["timeout"] + 180)).isoformat()
        }
        append(db, role, "execution_started", {"task": task, "handoff_id": handoff,
                                                "candidate": state["candidate"]})
        save(db, state)
    try:
        requirements = [item["id"] for item in state["plan"]["requirements"]]
        result = verify.run(root, state["candidate"], state["image"], requirements, state["timeout"],
                            profile=state.get("profile", "python"), test_image=state.get("test_image"))
    except Exception:
        with database(root, write=True) as db:
            current = load(db)
            if current["leases"].get(handoff, {}).get("token") == token:
                current["leases"].pop(handoff)
                append(db, role, "execution_error", {"task": task, "handoff_id": handoff})
                save(db, current)
        raise
    with database(root, write=True) as db:
        current = load(db)
        authorize(current, role, task, handoff)
        if (current["candidate"] != result["commit"]
                or current["leases"].get(handoff, {}).get("token") != token):
            reject("Execution results do not match the active lease and candidate")
        current["leases"].pop(handoff)
        if task == "release" and result["ok"]:
            result["artifact_digest"] = verify.package(root, current["candidate"], profile=current.get("profile", "python"))
            source.promote(root, current["candidate"], current["base"])
        return complete(db, current, root, role, task, handoff, result)


def proof(root, state, events):
    gates = state["gates"]
    test = gates.get("test", {}).get("result", {})
    release = gates.get("release", {}).get("result", {})
    findings = gates.get("review", {}).get("result", {}).get("findings", [])
    artifact = release.get("artifact_digest")
    if artifact:
        try:
            with (root / "release.zip").open("rb") as stream:
                valid = hashlib.file_digest(stream, "sha256").hexdigest() == artifact
        except FileNotFoundError:
            valid = False
        if not valid:
            reject("Release artifact is missing or its checksum changed")
    return {
        "run_id": state["id"], "status": state["status"], "run_mode": state["mode"],
        "source_commit": state["candidate"], "requirements_total": len((state["plan"] or {}).get("requirements", [])),
        "requirements_verified": (len(release.get("coverage", {})) if state["status"] == "COMPLETED"
                                  else len(test.get("coverage", {}))),
        "tests_passed": len(test.get("passed", [])), "tests_failed": len(test.get("failures", {})),
        "verification_gates_passed": sum(gate["result"].get("ok", gate["result"].get("approved", False))
                                          for gate in gates.values()),
        "unresolved_critical_findings": sum(f["severity"] == "critical" for f in findings),
        "offline_runtime_verified": bool(release.get("ok") and release.get("network") == "none"),
        "human_interventions": (None if state["mode"] == "band"
                                else state.get("human_interventions", 0)), "artifact_digest": artifact,
        "flight_recorder_head": events[-1]["hash"], "room_reference": state["room"] or None,
        "repairs": state["repairs"], "gate_evidence": gates, "known_limitations": findings,
        "autonomy_attestation": "BAND room history is required to assess human intervention.",
    }
