# FOUNDRY

**Specify. Build. Verify. Ship.**

FOUNDRY is an evidence-gated engineering factory for BAND Desktop. Five coding-agent seats use native room mentions to hand off work. A local Python controller keeps the project contract, Git candidates, gate results, infrastructure leases, and Flight Recorder in a per-run directory.

## Quick start

Use Linux or WSL with Python 3.11+, Git 2.38+, and a working local Docker daemon. Use a Linux checkout for bind mounts. The Docker client and daemon need access to the same filesystem.

```bash
docker pull python:3.13-slim
python3 -m foundry doctor
python3 -m unittest discover -s tests -v
python3 benchmarks/practice.py .foundry/receipt-practice > practice-evidence.json
```

A practice run uses a transparent fixture, introduces a wrong total, and repairs it using the independent test finding. The same production controller, Git branches and Docker verifier run every step. This fixture supplies scripted role actions. See [FACTORY.md](FACTORY.md) for the live BAND procedure.

```bash
python3 -m foundry --run .foundry/receipt-practice verify
python3 -m foundry --run .foundry/receipt-practice export > exported-run.json
```

Successful runs produce `release.zip` next to `state.sqlite3`. The archive includes the source, acceptance suite, a generated Dockerfile, and the integrated commit. The proof ties the archive checksum to a fresh verification run.

## Product command center

Use `python3 -m foundry control workspace engineering Engineering`, then
`python3 -m foundry control workforce engineering` and `python3 -m foundry control serve`.
Open the Command Center at `http://127.0.0.1:7810`. The dashboard and authenticated API expose
versioned workspaces, run intake, verification, artifacts, dependencies and usage. See [PRODUCT.md](PRODUCT.md).

## Runtime profiles

This release supports standard-library Python and Node HTTP services. The entry point is `app/main.py` or `app/main.js`. The application listens on port 8080 and returns HTTP 200 at `/health`. Tests use Python `unittest` and exercise the service over loopback. The controller has no Python runtime dependencies. BAND and coding-agent provider access are needed for live engineering. The built application is evaluated with Docker's outbound network disabled.

## Repository map

| Path | Purpose |
|---|---|
| `foundry/` | Workflow, persistence, Git isolation, CLI, and Docker verification |
| `mandates/` | Reusable instructions for the five BAND seats |
| `protocols/` | Machine-readable handoff and project contract schemas |
| `benchmarks/` | Receipt Totals practice specification, fixture, and runner |
| `tests/` | Controller regression checks |
| `FACTORY.md` | Deployment, role protocol, release evidence, and limitations |

FOUNDRY uses the MIT license.
