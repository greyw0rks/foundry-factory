"""Narrow BAND MCP tools for seat runtimes without shell access to the controller."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile

from . import source, verify, workflow
from .store import FoundryError, database, ledger, load, reject

SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
MAX_FILE = 128_000
MAX_REQUEST = 1_000_000
STRING = {"type": "string", "minLength": 1}
OBJECT = {"type": "object"}


def tool(name, description, props, required):
    return {"name": name, "description": description, "annotations": {
        "readOnlyHint": name not in {"complete_handoff", "write_source"},
        "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,
    }, "inputSchema": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False,
    }}


INSPECT = tool("inspect_run", "Read your current assignment, specification, plan and recent evidence.",
               {"run": STRING}, ["run"])
EXECUTE = tool("complete_handoff", "Submit the exact assigned handoff. Probe and release verification run in Docker.",
               {"run": STRING, "task": STRING, "handoff_id": STRING, "report": OBJECT},
               ["run", "task", "handoff_id"])
FILES = tool("list_sources", "List tracked source paths in the current candidate or your assigned worktree.",
             {"run": STRING}, ["run"])
READ = tool("read_source", "Read one current candidate or assigned worktree text file.",
            {"run": STRING, "path": STRING}, ["run", "path"])
WRITE = tool("write_source", "Write a text file inside your active role's allowed source directory.",
             {"run": STRING, "path": STRING, "content": {"type": "string"}}, ["run", "path", "content"])
HEALTH = tool("bridge_health", "Report the fixed seat identity and controller dependencies.", {}, [])
OPEN = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def source_path(name):
    if not isinstance(name, str) or len(name) > 250 or "\\" in name:
        reject("Use a short project-relative source path")
    path = PurePosixPath(name)
    if (path.is_absolute() or ".." in path.parts or "." in path.parts or path.as_posix() != name
            or not path.parts or any(part.startswith(".") for part in path.parts)
            or (name != "SPEC.md" and path.parts[0] not in {"app", "acceptance"})):
        reject("Path is outside the allowed source directories")
    return path


class SeatBridge:
    def __init__(self, role, jobs):
        self.role = role
        self.jobs = jobs.resolve()

    def root(self, slug):
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            reject("Invalid run slug")
        root = self.jobs / slug
        if root.is_symlink() or not root.is_dir():
            reject("The operator has not prepared this run")
        return root

    def tools(self):
        return [HEALTH, INSPECT, FILES, READ, EXECUTE] + ([WRITE] if self.role in source.PREFIX else [])

    def call(self, name, arguments):
        if not isinstance(arguments, dict):
            reject("Tool arguments must be an object")
        specification = next((item["inputSchema"] for item in self.tools() if item["name"] == name), None)
        if specification is None:
            reject("Tool is unavailable for this seat")
        if not set(specification["required"]) <= arguments.keys() <= specification["properties"].keys():
            reject("Tool arguments do not match its schema")
        if name == HEALTH["name"]:
            return {"seat": self.role, "git": source.git(self.jobs, "--version").decode().strip(),
                    "docker": verify.must("info", "--format={{.ServerVersion}}")}
        root = self.root(arguments["run"])
        with database(root, write=name == WRITE["name"]) as db:
            state = load(db)
            pending = {key: value for key, value in state["pending"].items() if value["to"] == self.role}
            tree = root / "worktrees" / self.role.lower()
            repo = root / "repository"
            commit = state["candidate"] or state["base"]
            editing = bool(pending.keys() & {"implement", "repair", "write-tests"})
            if name == INSPECT["name"]:
                return {
                    "seat": self.role, "status": state["status"], "candidate": state["candidate"],
                    "plan": state["plan"], "assignments": pending, "pending_handoffs": state["pending"],
                    "specification": source.git(repo, "show", state["base"] + ":SPEC.md").decode(),
                    "recent_evidence": ledger(db)[-20:], "gates": state["gates"],
                }
            if name == FILES["name"]:
                paths = (source.git(tree, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
                         if editing else source.git(repo, "ls-tree", "--name-only", "-rz", commit))
                return sorted({p.decode() for p in paths.split(b"\0") if p == b"SPEC.md" or
                               p.startswith((b"app/", b"acceptance/"))})[:1500]
            if name in {READ["name"], WRITE["name"]}:
                path = source_path(arguments["path"])
                local = tree.joinpath(*path.parts)
                if local.resolve() != local or any(p.is_symlink() for p in [local, *local.parents]):
                    reject("Source links are outside the bridge's file boundary")
                if name == READ["name"]:
                    data = (local.read_bytes() if editing and local.is_file() else
                            source.git(repo, "show", f"{commit}:{path}"))
                    if len(data) > MAX_FILE:
                        reject("Source exceeds the bridge's per-file limit")
                    return {"path": str(path), "content": data.decode()}
                if not editing or not str(path).startswith(source.PREFIX[self.role]):
                    reject("This seat has no matching write assignment")
                content = arguments["content"]
                if not isinstance(content, str) or len(content.encode()) > MAX_FILE:
                    reject("File must be UTF-8 text of at most 128000 bytes")
                local.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=local.parent,
                                                 prefix=".foundry-", delete=False) as temp:
                    temp.write(content)
                Path(temp.name).replace(local)
                return {"path": str(path), "bytes": len(content.encode())}
            task = arguments["task"]
            handoff = arguments["handoff_id"]
            if not isinstance(task, str) or not isinstance(handoff, str):
                reject("Task and handoff must be strings")
            previous = state["receipts"].get(handoff)
            if not previous or previous["actor"] != self.role or previous["task"] != task:
                workflow.authorize(state, self.role, task, handoff)
                if editing and task in {"implement", "repair", "write-tests"}:
                    source.git(tree, "add", "--", source.PREFIX[self.role])
                    if source.git(tree, "diff", "--cached", "--name-only"):
                        source.git(tree, "commit", "-m", f"{self.role} completes {task}")
        return workflow.finish(root, self.role, task, handoff, arguments.get("report"))


def serve(bridge):
    for line in sys.stdin.buffer:
        request = None
        tool_response = False
        try:
            if len(line) > MAX_REQUEST:
                reject("MCP request exceeds the size limit")
            request = json.loads(line)
            if not isinstance(request, dict) or "id" not in request:
                continue
            method = request.get("method")
            params = request.get("params", {})
            if method == "initialize":
                version = params.get("protocolVersion")
                result = {"protocolVersion": version if version in OPEN else OPEN[-1],
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "foundry-seat-bridge", "version": "1.0.0"}}
            elif method == "tools/list":
                result = {"tools": bridge.tools()}
            elif method == "tools/call":
                tool_response = True
                outcome = bridge.call(params.get("name"), params.get("arguments", {}))
                result = {"content": [{"type": "text", "text": json.dumps(outcome, ensure_ascii=False)}]}
            elif method == "ping":
                result = {}
            else:
                print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                                  "error": {"code": -32601, "message": "Unknown method"}}), flush=True)
                continue
        except (FoundryError, OSError, ValueError, subprocess.TimeoutExpired, AttributeError) as exc:
            if not isinstance(request, dict) or "id" not in request:
                continue
            if not tool_response:
                print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                                  "error": {"code": -32602, "message": str(exc)[:1000]}}), flush=True)
                continue
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)[:1500]}]}
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=source.ROLES)
    parser.add_argument("jobs", type=Path)
    args = parser.parse_args()
    serve(SeatBridge(args.role, args.jobs))


if __name__ == "__main__":
    main()
