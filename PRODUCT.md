# FOUNDRY control plane

## Run locally

```bash
python3 -m foundry control workspace engineering Engineering
python3 -m foundry control workforce engineering
python3 -m foundry control serve
```

Open [Command Center](http://127.0.0.1:7810) and enter the owner key returned when the workspace was created. Store the key in a password manager or a protected file. The dashboard keeps it in the current browser tab's session storage. Create separate viewer, editor and seat keys through the API. Retain a second owner key for controlled credential rotation.

The server binds to loopback. Its database and runs default to `.foundry/control`. Use `control --home /absolute/directory` for another data location. Provision a trusted Docker image on the local Docker host for each enabled runtime. Use a host security boundary and a TLS reverse proxy before offering access to peers.

### What you can do

- Create a durable run with a Markdown project specification, supervision policy, engineering work type, runtime profile and an optional project reference.
- Track a run's tasks, dependencies, current candidate, contract, gate outcomes, repairs and chronological evidence.
- Run supervised workflows with an explicit operator checkpoint after the independent gates. Dark mode rejects operator cancellation and approval. An infrastructure-level cost cap can terminate a control-plane run when recorded usage exceeds the budget.
- Run packaged Python and Node services in fixed, clean Docker runtime profiles. The independent Python acceptance harness exercises each profile through HTTP.
- Seed a maintenance run from the committed HEAD of a local Git repository. The submitted changes are still constrained to `app/` and `acceptance/`.
- Maintain versioned projects, workforce mandates, engineering memory, model profiles, policies, integration metadata and benchmark specifications. Compare successive runs against a frozen benchmark revision.
- Issue and revoke workspace-scoped credentials. Seat keys can query only their assigned handoffs and report results for their configured role.
- Download the verified release and check its digest against Proof of Completion. Record model usage receipts with unique provider identifiers and view cost totals per run.

## HTTP API and client

`GET /v1/health` reports that the server is reachable. Other endpoints accept `Authorization: Bearer <workspace key>`. JSON writes accept `Content-Type: application/json`. Run creation supports `Idempotency-Key`. Resource versions use numeric `If-Match`.

| Method and path | Function |
|---|---|
| `GET /v1/session` | Current workspace and role |
| `GET /v1/profiles` | Available runtime profiles |
| `GET /v1/runs`, `POST /v1/runs` | List and reserve runs |
| `GET /v1/runs/{id}` | Run details |
| `GET /v1/runs/{id}/tasks` | Task dependencies and assigned handoffs |
| `GET /v1/runs/{id}/events` | Hash-linked events |
| `GET /v1/runs/{id}/evidence` | Proof of Completion |
| `GET /v1/runs/{id}/artifacts`, `GET /v1/runs/{id}/artifact` | Release metadata and download |
| `GET /v1/runs/{id}/costs`, `POST /v1/runs/{id}/costs` | Model usage receipts |
| `POST /v1/runs/{id}/finish` | Complete a handoff using its assigned seat credential |
| `POST /v1/runs/{id}/approve`, `POST /v1/runs/{id}/cancel` | Supervised operator actions |
| `GET /v1/{collection}`, `GET /v1/{collection}/{id}` | Current resources and version history |
| `PUT /v1/{collection}/{id}` | Write a new resource version |
| `GET /v1/benchmarks/{id}/runs` | Compare results for the benchmark's revisions |
| `POST /v1/keys`, `DELETE /v1/keys/{id}` | Issue and revoke credentials |
| `GET /v1/audit` | Workspace audit trail |

The Python SDK is in `foundry.client`. Set a local API root and read the workspace key from your chosen secret store.

```python
import os
from foundry.client import Client

client = Client("http://127.0.0.1:7810", os.environ["FOUNDRY_WORKSPACE_KEY"])
job = client.start("Create a Python health service", mode="supervised",
                   idempotency_key="health-service-v1")
print(client.inspect(job["id"]))
```

## Release engineering

For a local base repository, use `python3 -m foundry --run /new/run init spec.md --base-repository /existing/checkout`. The original checkout is not modified. For Node set `--profile node` and preload `node:24-slim` and `python:3.13-slim`. The Node application entry is `app/main.js`. The health and acceptance contracts are the same as for Python.

Live BAND seats are provisioned separately in Desktop and authenticate through their own runtime. Catalog agent records describe intended configuration, not BAND seat presence. Model costs use submitted receipts and report USD in millionths. This does not grant provider access or interrupt a provider invocation already in flight.

Current external dependencies include BAND account and runtime credentials, organizer benchmark release, and recording access on the desktop. PostgreSQL hosting, enterprise SSO, production tenancy controls, provider billing, marketplace, model gateway and certification remain separate roadmap work.
