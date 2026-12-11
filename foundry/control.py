"""Authenticated API, persistent run provisioning and dashboard hosting."""
import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit

from . import verify, workflow
from .catalog import Access, Catalog, KINDS
from .store import FoundryError, database, ledger, load

STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/ui.css": ("ui.css", "text/css; charset=utf-8"),
          "/ui.js": ("ui.js", "application/javascript; charset=utf-8"),
          "/spark.svg": ("spark.svg", "image/svg+xml")}
MAX_BODY = 600_000
ROOM_TEXT = re.compile(r"[\x00-\x1f\x7f]")


class Control:
    def __init__(self, home, images=None):
        self.catalog = Catalog(home)
        self.catalog.initialize()
        self.images = dict(images or {name: profile["image"] for name, profile in verify.PROFILES.items()})

    def poll(self):
        with self.catalog.connect() as db:
            queue = [dict(row) for row in db.execute("SELECT * FROM runs WHERE last_error IS NULL")]
        for run in queue:
            location = Path(run["location"])
            if (location / "state.sqlite3").exists():
                continue
            access = Access(run["workspace"], "provisioner", "owner")
            try:
                if location.exists():
                    raise FoundryError("A prior provisioning attempt left an incomplete workspace")
                request = json.loads(run["request"])
                profile = request.get("profile", "python")
                workflow.create(location, request["specification"], mode=request.get("mode", "band"),
                                image=self.images[profile], profile=profile, test_image=self.images.get("python"),
                                retries=request.get("retries", 3), timeout=request.get("timeout", 90),
                                room=request.get("room", ""))
            except (FoundryError, OSError, KeyError) as exc:
                self.catalog.execution_error(access, run["id"], str(exc))
                continue

    def infer_run(self, run, detail=False):
        location = Path(run["location"])
        request = json.loads(run["request"])
        state = None
        if (location / "state.sqlite3").is_file():
            try:
                with database(location) as db:
                    state = load(db)
            except FoundryError:
                if run["last_error"] is None:
                    raise
        payload = {"id": run["id"], "created": run["created"], "project": run["project"],
                   "name": request.get("name", "Engineering run"),
                   "mode": request.get("mode", "band"), "work_type": request.get("work_type", "greenfield"),
                   "room": request.get("room", ""), "status": state["status"] if state else
                   "SETUP_FAILED" if run["last_error"] else "QUEUED",
                   "candidate": state.get("candidate") if state else None,
                   "repairs": state.get("repairs", 0) if state else 0}
        if detail:
            payload["last_error"] = run["last_error"]
            if state:
                payload["controller_id"] = state["id"]
                payload["plan"] = state["plan"]
                payload["gates"] = state["gates"]
        return payload

    def reserve(self, access, payload, key):
        if not isinstance(payload, dict):
            raise FoundryError("Run request must be an object")
        profile = payload.get("profile", "python")
        if not isinstance(profile, str) or profile not in self.images:
            raise FoundryError("The runtime profile has not been enabled")
        benchmark = payload.get("benchmark")
        if benchmark is not None:
            versions = self.catalog.records(access, "benchmarks", benchmark)
            if not any(r["version"] == payload.get("benchmark_version") and
                       r["document"]["specification"] == payload.get("specification") for r in versions):
                raise FoundryError("Run specification does not match the named benchmark version")
        for field, limit in (("name", 150), ("room", 1024)):
            value = payload.get(field, "")
            if not isinstance(value, str) or len(value) > limit or ROOM_TEXT.search(value):
                raise FoundryError(f"Invalid {field}")
        return self.infer_run(self.catalog.reserve_run(access, payload, key))

    def get_run(self, access, run, scope):
        location = Path(run["location"])
        if scope == "costs":
            access.require("owner", "editor", "viewer")
            return self.catalog.costs(access, run)
        if not (location / "state.sqlite3").is_file():
            raise FileNotFoundError("Run is still provisioning")
        with database(location) as db:
            state = load(db)
            if scope == "tasks":
                pending = {key: value for key, value in state["pending"].items()
                           if access.role != "seat" or value["to"] == access.seat}
                graph = [{"id": key, "seat": values[0], "depends_on": values[1],
                          "objective": values[2], "ready": key in pending}
                         for key, values in workflow.TASKS.items()]
                return {"graph": graph, "pending": pending}
            access.require("owner", "editor", "viewer")
            events = ledger(db)
            if scope == "events":
                return events
            if scope in {"evidence", "artifacts"}:
                proof = workflow.proof(location, state, events)
                if scope == "artifacts":
                    return [{"name": "release.zip", "sha256": proof["artifact_digest"],
                             "download": f"/v1/runs/{run['id']}/artifact"}] if proof["artifact_digest"] else []
                return proof
        raise FileNotFoundError("Unknown run resource")

    def benchmarks(self, access, identifier):
        if not self.catalog.records(access, "benchmarks", identifier):
            raise FileNotFoundError("Benchmark not found")
        selected = []
        for run in self.catalog.runs(access):
            payload = json.loads(run["request"])
            if payload.get("benchmark") != identifier:
                continue
            summary = self.infer_run(run, detail=True)
            summary["benchmark_version"] = payload.get("benchmark_version")
            summary["costs"] = self.catalog.costs(access, run)["cost_micros"]
            if summary["status"] == "COMPLETED":
                proof = self.get_run(access, run, "evidence")
                summary["verified"] = proof["requirements_verified"]
                summary["passed"] = proof["tests_passed"]
            selected.append(summary)
        return selected

    def action(self, access, run, scope, payload):
        if not isinstance(payload, dict):
            raise FoundryError("Action needs a JSON object")
        if scope == "costs":
            return self.catalog.record_cost(access, run, payload)
        location = Path(run["location"])
        if scope == "finish":
            access.require("seat")
            task, handoff = payload.get("task"), payload.get("handoff_id")
            if not isinstance(task, str) or task not in workflow.TASKS or not isinstance(handoff, str):
                raise FoundryError("Invalid task or handoff")
            costs = self.catalog.costs(access, run)
            budget = costs["budget_micros"]
            if budget is not None and costs["cost_micros"] > budget:
                workflow.operator(location, "budget", "Recorded model usage exceeded the configured budget")
                raise FoundryError("The run reached its recorded cost limit")
            return workflow.finish(location, access.seat, task, handoff, payload.get("report"))
        access.require("owner", "editor")
        if scope in {"approve", "cancel"}:
            reason = payload.get("reason", "")
            if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
                raise FoundryError("An operator reason of 1–500 characters is required")
            return workflow.operator(location, scope, reason)
        raise FileNotFoundError("Unknown run action")


class HTTPHandler(BaseHTTPRequestHandler):
    server_version = "FOUNDRY"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    @property
    def control(self):
        return self.server.control

    def log_message(self, format, *args):
        logging.debug(format, *args)

    def send_bytes(self, status, body, media, download=None):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="release.zip"')
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, value):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.send_bytes(status, data, "application/json; charset=utf-8")

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise FoundryError("Send an application/json request body")
        size = int(self.headers.get("Content-Length", "0"))
        if size <= 0 or size > MAX_BODY:
            raise FoundryError("Invalid JSON request size")
        def invalid(value):
            raise ValueError(f"Unsupported JSON constant {value}")
        return json.loads(self.rfile.read(size), parse_constant=invalid)

    def dispatch(self, method):
        path = urlsplit(self.path).path
        if method == "GET" and path in STATIC:
            name, media = STATIC[path]
            return self.send_bytes(200, files("foundry").joinpath("web", name).read_bytes(), media)
        if method == "GET" and path == "/v1/health":
            return self.send_json(200, {"status": "ok", "service": "foundry"})
        parts = path.strip("/").split("/")
        if len(parts) < 2 or parts[0] != "v1":
            raise FileNotFoundError("Unknown route")
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return self.send_json(401, {"error": "A workspace bearer key is required"})
        try:
            access = self.control.catalog.authenticate(auth[7:])
        except PermissionError as exc:
            return self.send_json(401, {"error": str(exc)})
        response, status = self.api(method, parts[1:], access)
        if isinstance(response, bytes):
            return self.send_bytes(status, response, "application/zip", download=True)
        return self.send_json(status, response)

    def api(self, method, parts, access):
        catalog = self.control.catalog
        endpoint = parts[0]
        resource = parts[1:]
        if endpoint == "session" and method == "GET" and not resource:
            return {"workspace": access.workspace, "role": access.role, "seat": access.seat}, 200
        if endpoint == "profiles" and method == "GET" and not resource:
            return sorted(self.control.images), 200
        if endpoint == "audit" and method == "GET" and not resource:
            return catalog.audit(access), 200
        if endpoint == "keys" and method == "POST" and not resource:
            payload = self.body()
            if not isinstance(payload, dict):
                raise FoundryError("Key request must be an object")
            return catalog.create_key(access, payload.get("role"), payload.get("seat")), 201
        if endpoint == "keys" and method == "DELETE" and len(resource) == 1:
            return catalog.revoke(access, resource[0]), 200
        if endpoint == "benchmarks" and len(resource) == 2 and resource[1] == "runs" and method == "GET":
            access.require("owner", "editor", "viewer")
            return self.control.benchmarks(access, resource[0]), 200
        if endpoint in KINDS and len(resource) <= 1:
            access.require("owner", "editor", "viewer")
            identifier = resource[0] if resource else None
            if method == "GET":
                return catalog.records(access, endpoint, identifier), 200
            if method == "PUT" and identifier:
                expected = self.headers.get("If-Match")
                return catalog.put(access, endpoint, identifier, self.body(),
                                   int(expected) if expected is not None else None), 200
        if endpoint == "runs":
            if not resource and method == "GET":
                access.require("owner", "editor", "viewer")
                return [self.control.infer_run(r) for r in catalog.runs(access)], 200
            if not resource and method == "POST":
                return self.control.reserve(access, self.body(), self.headers.get("Idempotency-Key")), 202
            if resource:
                run = catalog.runs(access, resource[0])[0]
                if len(resource) == 1 and method == "GET":
                    access.require("owner", "editor", "viewer")
                    return self.control.infer_run(run, detail=True), 200
                if len(resource) == 2 and method == "GET":
                    if resource[1] == "artifact":
                        access.require("owner", "editor", "viewer")
                        if not self.control.get_run(access, run, "artifacts"):
                            raise FileNotFoundError("No verified release")
                        return (Path(run["location"]) / "release.zip").read_bytes(), 200
                    return self.control.get_run(access, run, resource[1]), 200
                if len(resource) == 2 and method == "POST":
                    return self.control.action(access, run, resource[1], self.body()), 200
        raise FileNotFoundError("Unknown route")

    def handle_method(self, method):
        try:
            self.dispatch(method)
        except PermissionError as exc:
            self.send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except FileExistsError as exc:
            self.send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except FileNotFoundError as exc:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except (ValueError, FoundryError) as exc:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            logging.exception("FOUNDRY request failed")
            self.send_json(500, {"error": "The controller could not complete the request"})

    def do_GET(self):
        self.handle_method("GET")

    def do_POST(self):
        self.handle_method("POST")

    def do_PUT(self):
        self.handle_method("PUT")

    def do_DELETE(self):
        self.handle_method("DELETE")


def serve(control, port):
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            try:
                control.poll()
            except Exception:
                logging.exception("Run provisioning failed")
            stop.wait(1)

    with ThreadingHTTPServer(("127.0.0.1", port), HTTPHandler) as server:
        server.control = control
        threading.Thread(target=worker, daemon=True, name="run-provisioner").start()
        print(f"FOUNDRY command center listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        finally:
            stop.set()
