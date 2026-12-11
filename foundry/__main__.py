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
    init.add_argument("--image")
    init.add_argument("--mode", choices=("practice", "band", "supervised"), default="practice")
    init.add_argument("--profile", choices=tuple(verify.PROFILES), default="python")
    init.add_argument("--test-image")
    init.add_argument("--base-repository", type=Path)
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
    control = commands.add_parser("control", help="Manage the API and command center")
    control.add_argument("--home", type=Path, default=Path(".foundry/control"))
    actions = control.add_subparsers(dest="control_action", required=True)
    workspace = actions.add_parser("workspace", help="Create a workspace and issue its owner key")
    workspace.add_argument("slug")
    workspace.add_argument("name")
    workforce = actions.add_parser("workforce", help="Load the five bundled mandates into a workspace")
    workforce.add_argument("slug")
    workforce.add_argument("--mandates", type=Path, default=Path("mandates"))
    server = actions.add_parser("serve", help="Run the loopback API and dashboard")
    server.add_argument("--port", type=int, default=7810)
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
    if args.command == "control":
        from .control import Control, serve

        controller = Control(args.home)
        if args.control_action == "workspace":
            return controller.catalog.workspace(args.slug, args.name)
        if args.control_action == "workforce":
            from .catalog import Access
            access = Access(args.slug, "local-operator", "owner")
            roster = []
            for role in source.ROLES:
                identifier = role.lower()
                if not controller.catalog.records(access, "agents", identifier):
                    controller.catalog.put(access, "agents", identifier, {
                        "name": role, "role": role, "runtime": "codex",
                        "mandate": (args.mandates / (identifier + ".md")).read_text(encoding="utf-8"),
                    }, 0)
                roster.append(role)
            return {"workspace": args.slug, "roster": roster}
        serve(controller, args.port)
        return None
    if args.command == "init":
        return workflow.create(root, args.spec.read_text(encoding="utf-8"), mode=args.mode,
                               image=args.image or verify.PROFILES[args.profile]["image"],
                               retries=args.retries, room=args.room, timeout=args.timeout,
                               profile=args.profile, test_image=args.test_image,
                               base_repository=args.base_repository)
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
