# FOUNDRY operating manual

## One room, five seats

BAND Desktop owns the conversation, seat identities, and agent runtimes. FOUNDRY owns the work state, Git isolation and conditions for moving a candidate to `main`.

| Seat | Role | Outputs |
|---|---|---|
| ATLAS | Engineering director | Versioned contract and architecture |
| FORGE | Implementation engineer | Application commits and repairs |
| PROBE | Independent test engineer | Frozen acceptance commit and measured results |
| SENTINEL | Independent reviewer | Contract decision and candidate review |
| RELAY | Release engineer | Fresh offline checks, source archive and completion proof |

## Set up an evaluated run

1. Install [BAND Desktop](https://docs.band.ai/band-desktop) and sign in. Configure five distinct owned coding-agent seats. Link each seat to its file under `mandates/`. Use provider configurations that reject requests outside approved capabilities without interactive prompts. Rehearse these settings on the practice spec before an evaluated run. See [BAND agent settings](https://docs.band.ai/band-desktop/agents).
2. Use one host for the seats and the shared factory directory. Give the seats a consistent way to run the CLI from the factory checkout and to reach the same Git worktrees. On Windows with WSL, call the Linux CLI using `wsl.exe -d Debian --cd /absolute/checkout -- python3 -m foundry` and use Linux paths in its arguments. Use an account with Docker access for PROBE and RELAY. Keep this environment isolated from credentials and production systems.
3. Create one room with the five seats as participants. Preload a trusted Python image and run `python3 -m foundry doctor` in the environment that will execute verification. Record the room reference for the run.
4. Send ATLAS a single native BAND mention containing the specification reference, room reference, absolute checkout, absolute run path, and approved runtime image. The specification can be a Markdown file present on the shared host. The factory accepts the task brief through this initial job message. Seat instructions remain generic.

ATLAS uses this command from the factory checkout:

```bash
python3 -m foundry --run /absolute/new-run init /absolute/spec.md \
  --mode band --room '<BAND room reference>' --image python:3.13-slim
```

The initial mention can also ask ATLAS to post the terminal proof link and commit in the room. Seat-to-seat mentions drive subsequent work. Use the member picker during setup to confirm the displayed names resolve to the five distinct seat identities. Enable the room activity detail needed for the recording. Follow any competition-specific qualification rules when the kickoff package arrives.

## Seat message protocol

Read `status` for current assignments and `logs` for details behind referenced event hashes. Complete an assignment by passing the seat name, task name and handoff ID:

```bash
python3 -m foundry --run /absolute/run status
python3 -m foundry --run /absolute/run finish SEAT TASK HANDOFF_ID
```

A completion returns a receipt and the pending handoffs. Send each new handoff to its named recipient using the runtime's native BAND room send tool (for example `band_send_message`). Include the run location, task ID, handoff ID, current candidate or plan digest, and the artifact or event reference. Each recipient compares the current assignment and sender with this information. If the completion already happened but its message was interrupted, any active seat can relay the pending handoff by reading the state and citing the originating event. Duplicate completions return their prior receipt and cannot re-open a finished task. The room export is the source for checking participant identity and human intervention.

### Reports and worktrees

- `plan` takes `--report plan.json` with `architecture`, `delivery`, `definition_of_done`, `assumptions`, and `requirements`. Each requirement includes a unique `REQ-NNN` ID, a `statement`, and an `acceptance` criterion. The approved plan binds implementation and test authoring.
- `approve-plan` and `review` take `--report review.json` with `reference` (plan digest or candidate commit), `approved`, `summary`, and `findings`. Each finding includes `severity`, `location`, and `description`. High and critical findings block approval. Read the exact candidate with `git -C /absolute/run/repository show COMMIT`.
- `implement` and `repair` use the committed HEAD of `worktrees/forge`. Put all application files under `app/`. Commit each submission. A repair reads the failing evidence referenced by its handoff and posts what changed in the room.
- `write-tests` uses the committed HEAD of `worktrees/probe`. Put tests under `acceptance/` and include `coverage.json` mapping each requirement ID to one or more fully qualified unittest IDs. Tests may use `http://127.0.0.1:8080` and the standard library. A repair uses the frozen acceptance commit.
- `test` and `release` run the verifier directly. The runtime measures health and test outcomes inside containers. The CLI accepts no report argument for these tasks.

Place transient reports outside the implementation and test worktrees. Use `status` to recover pending assignments after a runtime restart. A verification lease expires after the configured execution deadline and cleanup allowance. A seat that encounters an infrastructure error can retry the same assignment. Record persistent infrastructure errors in-band.

## Release gates

1. ATLAS produces a structured plan. SENTINEL reviews that exact plan before implementation and test authoring start in parallel.
2. The controller validates role-owned paths throughout submission history and constructs one candidate from FORGE and PROBE commits. PROBE verifies it in Docker while SENTINEL reviews the same commit.
3. A gate failure carries report hashes into a bounded FORGE repair. Each new candidate clears prior gates and requires fresh results.
4. RELAY repeats verification independently before archive packaging and promotion. Docker starts a fresh nonroot application container with no outbound network, a read-only filesystem, CPU/memory/process limits and no host credentials. A separate test container shares only the application's network namespace. It mounts the frozen test suite without the application source.
5. Proof of Completion records the exact candidate, measured requirement coverage, release digest and Flight Recorder head. When sharing evidence, preserve the official BAND export alongside the factory evidence. The local event chain detects edits when compared with an independently retained head hash.

## Competition handoff

Capture the real BAND room while the evaluated agents work, and retain the room export. Collect the official benchmark's release archive, Proof of Completion, run export, and final Git revision. Follow the organizer's handoff structure. The presentation and video should use evidence from that evaluated run. The local practice artifacts may help rehearse the presentation.

## Operational boundaries

This release targets the hackathon-style workflow for Python HTTP services. Local roles are process conventions enforced by handoff matching. Seats share a trusted host, so an operator with write access could alter files, impersonate a CLI role or rewrite the local event store. BAND room history provides separate identity and autonomy evidence. Worktrees separate changes, and the Docker sandbox isolates generated application execution. The controller does not authenticate BAND senders, administer seats, record the room, measure model spend, or restart an unavailable seat. If scheduled recovery or multitenant access is required, those belong behind a service boundary with authenticated runtime identities.

The full product roadmap includes hosted administration, repository import and provider adapters, model/cost accounting, SDKs, dashboard and enterprise controls. This repository contains the practice benchmark and the reusable factory core. The official benchmark and evaluated room evidence depend on the organizer package and a live BAND run.
