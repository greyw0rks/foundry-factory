"""Workspace control plane and versioned engineering resources."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import uuid

from .source import ROLES
from .store import canonical, digest, now, reject

KINDS = frozenset({"agents", "projects", "memory", "models", "policies", "integrations", "benchmarks"})
ROLES_ALLOWED = frozenset({"owner", "editor", "viewer", "seat"})
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
TASK_MODES = frozenset({
    "greenfield", "maintenance", "bug-hunter", "security-audit", "refactor",
    "migration", "feature", "benchmark", "research", "recovery", "continuous",
})


@dataclass(frozen=True)
class Access:
    workspace: str
    id: str
    role: str
    seat: str | None = None

    def require(self, *roles):
        if self.role not in roles:
            raise PermissionError("This key lacks the required access")


class Catalog:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.file = self.directory / "catalog.sqlite3"

    def initialize(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect(write=True) as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS workspaces (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, created TEXT NOT NULL
              );
              CREATE TABLE IF NOT EXISTS credentials (
                digest TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL, workspace TEXT NOT NULL,
                role TEXT NOT NULL, seat TEXT, created TEXT NOT NULL, revoked TEXT,
                FOREIGN KEY(workspace) REFERENCES workspaces(id)
              );
              CREATE TABLE IF NOT EXISTS records (
                workspace TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL,
                version INTEGER NOT NULL, document TEXT NOT NULL, created TEXT NOT NULL,
                PRIMARY KEY(workspace,kind,id,version), FOREIGN KEY(workspace) REFERENCES workspaces(id)
              );
              CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, workspace TEXT NOT NULL, project TEXT, request TEXT NOT NULL,
                fingerprint TEXT NOT NULL, idempotency TEXT, created TEXT NOT NULL,
                location TEXT NOT NULL, last_error TEXT, FOREIGN KEY(workspace) REFERENCES workspaces(id),
                UNIQUE(workspace,idempotency)
              );
              CREATE TABLE IF NOT EXISTS usage (
                workspace TEXT NOT NULL, run_id TEXT NOT NULL, receipt TEXT NOT NULL,
                model TEXT NOT NULL, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                cost_micros INTEGER NOT NULL, created TEXT NOT NULL,
                PRIMARY KEY(run_id,receipt), FOREIGN KEY(run_id) REFERENCES runs(id)
              );
              CREATE TABLE IF NOT EXISTS audit (
                workspace TEXT NOT NULL, sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                actor TEXT NOT NULL, action TEXT NOT NULL, resource TEXT NOT NULL, created TEXT NOT NULL
              );
            """)
        self.file.chmod(0o600)

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.file, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    @staticmethod
    def log(db, access, action, resource):
        db.execute("INSERT INTO audit(workspace,actor,action,resource,created) VALUES(?,?,?,?,?)",
                   (access.workspace, access.id, action, resource, now()))

    @staticmethod
    def issue(db, workspace, role, seat=None):
        secret = secrets.token_urlsafe(42)
        identifier = str(uuid.uuid4())
        db.execute("INSERT INTO credentials VALUES(?,?,?,?,?,?,NULL)",
                   (hashlib.sha256(secret.encode()).hexdigest(), identifier, workspace, role, seat, now()))
        return {"key": secret, "id": identifier, "workspace": workspace, "role": role, "seat": seat}

    def workspace(self, slug, name):
        validate_slug(slug)
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            reject("Workspace name must be 1–100 characters")
        with self.connect(write=True) as db:
            if db.execute("SELECT 1 FROM workspaces WHERE id=?", (slug,)).fetchone():
                reject("Workspace already exists")
            db.execute("INSERT INTO workspaces VALUES(?,?,?)", (slug, name, now()))
            return self.issue(db, slug, "owner")

    def authenticate(self, key):
        if not key or len(key) > 256:
            raise PermissionError("A workspace bearer key is required")
        with self.connect() as db:
            row = db.execute("SELECT id,workspace,role,seat FROM credentials "
                             "WHERE digest=? AND revoked IS NULL",
                             (hashlib.sha256(key.encode()).hexdigest(),)).fetchone()
        if row is None:
            raise PermissionError("Workspace key is invalid or revoked")
        return Access(**dict(row))

    def create_key(self, access, role, seat=None):
        access.require("owner")
        if not isinstance(role, str) or role not in ROLES_ALLOWED or (seat not in ROLES if role == "seat" else seat is not None):
            reject("Invalid key role or seat")
        with self.connect(write=True) as db:
            key = self.issue(db, access.workspace, role, seat)
            self.log(db, access, "key_issued", key["id"])
            return key

    def revoke(self, access, identifier):
        access.require("owner")
        if identifier == access.id:
            reject("Use a second owner key to revoke the current key")
        with self.connect(write=True) as db:
            cursor = db.execute("UPDATE credentials SET revoked=? WHERE workspace=? AND id=? "
                                "AND revoked IS NULL", (now(), access.workspace, identifier))
            if cursor.rowcount != 1:
                raise FileNotFoundError("Key not found")
            self.log(db, access, "key_revoked", identifier)
        return {"revoked": identifier}

    def records(self, access, kind, identifier=None):
        validate_kind(kind)
        if identifier is not None:
            validate_slug(identifier)
            query = ("SELECT id,version,document,created FROM records WHERE workspace=? AND kind=? "
                     "AND id=? ORDER BY version DESC")
            args = (access.workspace, kind, identifier)
        else:
            query = ("SELECT r.id,r.version,r.document,r.created FROM records r WHERE r.workspace=? AND "
                     "r.kind=? AND r.version=(SELECT MAX(version) FROM records v WHERE "
                     "v.workspace=r.workspace AND v.kind=r.kind AND v.id=r.id) ORDER BY r.id")
            args = (access.workspace, kind)
        with self.connect() as db:
            return [record(row) for row in db.execute(query, args)]

    def put(self, access, kind, identifier, document, expected=None):
        access.require("owner" if kind in {"policies", "integrations"} else "editor", "owner")
        validate_kind(kind)
        validate_slug(identifier)
        if not isinstance(document, dict) or len(canonical(document).encode()) > 512_000:
            reject("Resource must be a JSON object of at most 512000 bytes")
        name = document.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 150:
            reject("Resource needs a name of 1–150 characters")
        if kind == "agents":
            if (not isinstance(document.get("mandate"), str) or not document["mandate"].strip()
                    or not isinstance(document.get("runtime"), str)
                    or document.get("role") not in (*ROLES, "specialist")):
                reject("Agent needs a role, runtime and nonempty mandate")
        if kind == "policies" and document.get("production_access", False) is not False:
            reject("Production access is outside the supported execution boundary")
        if kind == "benchmarks":
            if not isinstance(document.get("specification"), str) or not document["specification"].strip():
                reject("Benchmark needs a specification")
        with self.connect(write=True) as db:
            current = db.execute("SELECT COALESCE(MAX(version),0) FROM records WHERE workspace=? "
                                 "AND kind=? AND id=?", (access.workspace, kind, identifier)).fetchone()[0]
            if expected is not None and current != expected:
                raise FileExistsError("Resource changed since it was loaded")
            db.execute("INSERT INTO records VALUES(?,?,?,?,?,?)",
                       (access.workspace, kind, identifier, current + 1, canonical(document), now()))
            self.log(db, access, "record_written", f"{kind}/{identifier}/{current + 1}")
        return self.records(access, kind, identifier)[0]

    def reserve_run(self, access, request, key=None):
        access.require("owner", "editor")
        if not isinstance(request, dict):
            reject("Run request must be an object")
        specification = request.get("specification")
        if (not isinstance(specification, str) or not specification.strip()
                or len(specification.encode()) > 512_000):
            reject("Run requires a specification of at most 512000 bytes")
        mode = request.get("mode", "band")
        if not isinstance(mode, str) or mode not in {"practice", "band", "supervised"}:
            reject("Unknown supervision mode")
        work_type = request.get("work_type", "greenfield")
        if not isinstance(work_type, str) or work_type not in TASK_MODES:
            reject("Unknown engineering work type")
        if mode == "band" and (not isinstance(request.get("room"), str) or not request["room"].strip()):
            reject("BAND mode requires the room reference")
        for field, lo, hi, default in (("retries", 0, 10, 3), ("timeout", 10, 300, 90),
                                        ("budget_micros", 0, 10**12, None)):
            value = request.get(field, default)
            if value is None and default is None:
                continue
            if type(value) is not int or not lo <= value <= hi:
                reject(f"Invalid {field}")
        project = request.get("project")
        if project is not None and not self.records(access, "projects", project):
            raise FileNotFoundError("Project not found")
        if key is not None and (not isinstance(key, str) or not 1 <= len(key) <= 128):
            reject("Invalid idempotency key")
        fingerprint = digest(request)
        identifier = str(uuid.uuid4())
        location = self.directory / "runs" / access.workspace / identifier
        with self.connect(write=True) as db:
            if key is not None:
                existing = db.execute("SELECT * FROM runs WHERE workspace=? AND idempotency=?",
                                      (access.workspace, key)).fetchone()
                if existing is not None:
                    if existing["fingerprint"] != fingerprint:
                        raise FileExistsError("Idempotency key was used for a different request")
                    return dict(existing)
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,NULL)",
                       (identifier, access.workspace, project, canonical(request), fingerprint,
                        key, now(), str(location)))
            self.log(db, access, "run_reserved", identifier)
            return dict(db.execute("SELECT * FROM runs WHERE id=?", (identifier,)).fetchone())

    def runs(self, access, identifier=None):
        with self.connect() as db:
            if identifier is None:
                rows = db.execute("SELECT * FROM runs WHERE workspace=? ORDER BY created DESC,id",
                                  (access.workspace,))
            else:
                rows = db.execute("SELECT * FROM runs WHERE workspace=? AND id=?",
                                  (access.workspace, identifier))
            result = [dict(row) for row in rows]
        if identifier is not None and not result:
            raise FileNotFoundError("Run not found")
        return result

    def execution_error(self, access, identifier, detail):
        with self.connect(write=True) as db:
            db.execute("UPDATE runs SET last_error=? WHERE workspace=? AND id=?",
                       (detail[:1000], access.workspace, identifier))
            self.log(db, access, "run_setup_failed", identifier)

    def audit(self, access):
        access.require("owner")
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM audit WHERE workspace=? "
                    "ORDER BY sequence DESC LIMIT 500", (access.workspace,))]

    def costs(self, access, run):
        with self.connect() as db:
            rows = [dict(row) for row in db.execute("SELECT receipt,model,input_tokens,"
                    "output_tokens,cost_micros,created FROM usage WHERE workspace=? AND run_id=? "
                    "ORDER BY created,receipt", (access.workspace, run["id"]))]
        return {"entries": rows, "input_tokens": sum(r["input_tokens"] for r in rows),
                "output_tokens": sum(r["output_tokens"] for r in rows),
                "cost_micros": sum(r["cost_micros"] for r in rows),
                "budget_micros": json.loads(run["request"]).get("budget_micros")}

    def record_cost(self, access, run, payload):
        access.require("owner", "seat")
        if not isinstance(payload, dict):
            reject("Usage receipt must be an object")
        for field in ("receipt", "model"):
            if not isinstance(payload.get(field), str) or not 1 <= len(payload[field]) <= 150:
                reject(f"Invalid {field}")
        values = [payload.get(key) for key in ("input_tokens", "output_tokens", "cost_micros")]
        if any(type(value) is not int or not 0 <= value <= 10**12 for value in values):
            reject("Usage figures must be nonnegative integers")
        with self.connect(write=True) as db:
            previous = db.execute("SELECT model,input_tokens,output_tokens,cost_micros FROM usage "
                                  "WHERE run_id=? AND receipt=?", (run["id"], payload["receipt"])).fetchone()
            data = (payload["model"], *values)
            if previous is not None and tuple(previous) != data:
                raise FileExistsError("Usage receipt already has different figures")
            if previous is None:
                db.execute("INSERT INTO usage VALUES(?,?,?,?,?,?,?,?)", (access.workspace, run["id"],
                            payload["receipt"], *data, now()))
                self.log(db, access, "usage_recorded", run["id"])
        return self.costs(access, run)


def record(row):
    return {"id": row["id"], "version": row["version"], "created": row["created"],
            "document": json.loads(row["document"])}


def validate_slug(value):
    if not isinstance(value, str) or not SLUG.fullmatch(value):
        reject("Use 1–64 lowercase letters, digits or hyphens for identifiers")


def validate_kind(kind):
    if kind not in KINDS:
        raise FileNotFoundError("Unknown resource collection")
