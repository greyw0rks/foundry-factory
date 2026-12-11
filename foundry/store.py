"""Persistent checkpoints and a hash-linked event ledger."""
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone


class FoundryError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def reject(message):
    raise FoundryError(message)


@contextmanager
def database(root, write=False):
    path = root / "state.sqlite3"
    if not path.is_file():
        reject("No run at that location")
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
    finally:
        connection.close()


def initialize(path):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript("""
            CREATE TABLE checkpoint (id INTEGER PRIMARY KEY CHECK(id=1), document TEXT NOT NULL);
            CREATE TABLE events (seq INTEGER PRIMARY KEY, document TEXT NOT NULL, hash TEXT NOT NULL);
        """)


def load(connection):
    row = connection.execute("SELECT document FROM checkpoint WHERE id=1").fetchone()
    if row is None:
        reject("Run initialization did not complete")
    return json.loads(row["document"])


def save(connection, state):
    connection.execute("INSERT INTO checkpoint VALUES (1, ?) ON CONFLICT(id) "
                       "DO UPDATE SET document=excluded.document", (canonical(state),))


def append(connection, actor, kind, payload):
    last = connection.execute("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    sequence = 1 if last is None else last["seq"] + 1
    event = {"sequence": sequence, "timestamp": now(), "actor": actor, "kind": kind,
             "payload": payload, "previous_hash": last["hash"] if last else None}
    checksum = digest(event)
    connection.execute("INSERT INTO events VALUES (?, ?, ?)", (sequence, canonical(event), checksum))
    return {**event, "hash": checksum}


def ledger(connection):
    previous = None
    events = []
    for sequence, row in enumerate(connection.execute("SELECT * FROM events ORDER BY seq"), 1):
        event = json.loads(row["document"])
        if (row["seq"] != sequence or event["sequence"] != sequence
                or event["previous_hash"] != previous or digest(event) != row["hash"]):
            reject(f"Flight Recorder integrity failure at event {sequence}")
        previous = row["hash"]
        events.append({**event, "hash": previous})
    return events
