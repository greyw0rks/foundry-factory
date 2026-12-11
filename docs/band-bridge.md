# BAND Desktop seat bridge

The stdio MCP bridge lets a BAND-owned seat use the shared controller without spawning a coding shell on its host. Every process receives a fixed role and one approved jobs directory. The tool API accepts run slugs, current handoff IDs and bounded text source files. It exposes no shell or arbitrary Git arguments.

## Prepare a host

1. Use a trusted checkout and a trusted local Docker daemon. Keep the jobs directory under an operator-controlled filesystem boundary and out of the agent shell workspace. Keep the official task in job data.
2. Configure a separate stdio server for each existing BAND agent. Its command runs `python3 -m foundry.band_bridge ROLE /absolute/jobs-dir` from the trusted checkout. A Windows BAND host can launch it through WSL using the appropriate distribution and a trusted shell-free command with separate arguments.
3. Verify that the provider exposes the bridge tools to each exact seat. Allow only the bridge tools required by that seat using provider tool-level approval configuration. Keep generic shell restrictions and interactive approval disabled during evaluation. Run a rehearsal and confirm `bridge_health`, `inspect_run`, and an assigned handoff complete through BAND before depending on the bridge.
4. After authenticating the official package and confirming the build window, create the empty controller state with the policy and official specification. Send the run slug to ATLAS in one native BAND room message. Agents carry subsequent handoffs through native BAND mentions.

When using the bridge, FORGE and PROBE call `write_source` only against their assigned worktrees. Completing an applicable handoff commits owned source and routes it through the ordinary verification gates. SENTINEL reads the committed candidate and PROBE and RELAY request the real Docker verifier. Logs and proof remain available to the trusted operator via the CLI.

## Capture and retain official evidence

Before the kickoff message, open the correct BAND room and verify that a window-only capture shows the chat. On Windows, `scripts/band-room-record.ps1` records the specifically titled BAND window through FFmpeg. Use a known local script location that meets the Windows execution policy. Keep raw captures private until reviewed. Select the full transcript from the room's Download action in BAND Desktop. The separate `scripts/band-room-export.ps1` reads paginated BAND CLI messages and can preserve structured supporting evidence.

Use the final room export, real recording and measured gate outcomes to prepare the competition package. Keep the demo within the organizer's length limit. The practice evidence ships with the product only to demonstrate controller behavior.
