"""Command-line entry point for FOUNDRY."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import source, verify, workflow
from .store import FoundryError, database, ledger, load


def arguments():
    parser = argparse.ArgumentParser(prog="foundry")
    parser.add_argument("--run", type=Path, default=Path(".foundry/run"), help="Run directory")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create a run from a specification")
    init.add_argument("spec", type=Path)
    init.add_argument("--image", default="python:3.13-slim")
    init.add_argument("--mode", choices=("practice", "band"), default="practice")
    init.add_argument("--room", default="")
    init.add_argument("--retries", type=int, default=3)
    init.add_argument("--timeout", type=int, default=90)
    doctor = commands.add_parser("doctor", help="Check local prerequisites")
    doctor.add_argument("--image", default="python:3.13-slim")
    finish = commands.add_parser("finish", help="Complete an assigned task")
    finish.add_argument("role", choices=source.ROLES)
    finish.add_argument("task", choices=workflow.TASKS)
    finish.add_argument("handoff_id")
    finish.add_argument("--report", type=Path)
    for name in ("status", "logs", "verify", "export", "agents"):
        commands.add_parser(name)
    return parser.parse_args()


def execute(args):
    root = args.run.resolve()
    if args.command == "doctor":
        return {"git": source.git(Path.cwd(), "--version").decode().strip(),
                "docker": verify.must("info", "--format={{.ServerVersion}}"),
                "image": verify.image_id(args.image)}
    if args.command == "agents":
        return [{"role": role, "tasks": [name for name, values in workflow.TASKS.items()
                                         if values[0] == role]} for role in source.ROLES]
    if args.command == "init":
        return workflow.create(root, args.spec.read_text(encoding="utf-8"), mode=args.mode,
                               image=args.image, retries=args.retries, room=args.room,
                               timeout=args.timeout)
    if args.command == "finish":
        payload = json.loads(args.report.read_text(encoding="utf-8")) if args.report else None
        return workflow.finish(root, args.role, args.task, args.handoff_id, payload)
    with database(root) as db:
        state = load(db)
        if args.command == "status":
            return workflow.public(state)
        events = ledger(db)
        if args.command == "logs":
            return events
        proof = workflow.proof(root, state, events)
        if args.command == "verify":
            return proof
        return {"proof_of_completion": proof, "events": events, "plan": state["plan"]}


def main():
    try:
        print(json.dumps(execute(arguments()), indent=2, ensure_ascii=False))
    except (FoundryError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
