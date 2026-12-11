"use strict";

const $ = selector => document.querySelector(selector);
const content = $("#content");
const modal = $("#modal");
const pageNames = {
  overview: "Command Center", runs: "Engineering runs", agents: "Agent Workforce",
  projects: "Repositories", memory: "Memory Vault", models: "Model Lab",
  integrations: "Integrations", policies: "Policies", benchmarks: "Benchmarks", audit: "Workspace audit",
};
const collections = {
  agents: ["Configure role mandates and runtime profiles.", {name: "", role: "specialist", runtime: "codex", mandate: ""}],
  projects: ["Keep repository references and project ownership together.", {name: "", repository: "", description: ""}],
  memory: ["Keep versioned engineering decisions, outcomes and provenance.", {name: "", source: "", notes: ""}],
  models: ["Record model, provider and pricing metadata for your seats.", {name: "", provider: "", model: "", description: ""}],
  integrations: ["Keep connection metadata and readiness notes for approved tools.", {name: "", provider: "BAND", reference: ""}],
  policies: ["Record versioned workspace policy for team review.", {name: "", production_access: false, description: ""}],
  benchmarks: ["Compare repeated runs against a saved engineering specification.", {name: "", specification: ""}],
};
const runTabs = {
  live: "Live run", tasks: "Task graph", evidence: "Verification", repair: "Repair Center",
  events: "Flight Recorder", artifacts: "Artifacts", costs: "Cost Center",
};
const terminal = new Set(["COMPLETED", "FAILED", "CANCELLED", "SAFETY_TERMINATED", "BUDGET_EXCEEDED", "SETUP_FAILED"]);
let key = sessionStorage.getItem("foundry-session") || "";
let session = null;
let drawId = 0;

function el(tag, attrs = {}, ...children) {
  const item = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (name === "class") item.className = value;
    else if (name === "click") item.addEventListener("click", value);
    else if (value !== undefined && value !== null) item.setAttribute(name, value);
  }
  item.append(...children.flat().filter(child => child !== undefined && child !== null));
  return item;
}

function label(text, id, control) { return [el("label", {for: id}, text), control]; }
function button(name, click, css = "secondary") { return el("button", {type: "button", class: css, click}, name); }
function group(...children) { return el("div", {class: "stack"}, children); }
function note(text) { return el("p", {class: "empty"}, text); }
function code(text) { return el("span", {class: "mono"}, text); }
function asTitle(text) { return String(text).toLowerCase().replaceAll("_", " ").replace(/^./, a => a.toUpperCase()); }
function badge(status) {
  const mood = status === "COMPLETED" || status === "PASSED" ? " good"
    : terminal.has(status) || status === "REPAIRING" || status === "AWAITING_APPROVAL" ? " attn" : "";
  return el("span", {class: "chip" + mood}, asTitle(status));
}
function date(value) {
  const when = new Date(value);
  return Number.isNaN(+when) ? "—" : new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"}).format(when);
}
function dollars(micros) {
  return new Intl.NumberFormat(undefined, {style: "currency", currency: "USD", maximumFractionDigits: 6}).format(Number(micros) / 1000000);
}

async function api(path, options = {}) {
  const headers = {Authorization: "Bearer " + key, ...(options.headers || {})};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/v1" + path, {
    method: options.method, headers, body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (!response.ok) {
    const reason = await response.json().catch(() => ({}));
    throw new Error(reason.error || "The server could not complete this request.");
  }
  return options.binary ? response.blob() : response.json();
}

function notify(message = "") {
  const banner = $("#banner");
  banner.textContent = message;
  banner.hidden = !message;
}

function writable() { return ["owner", "editor"].includes(session?.role); }

function hero(kicker, title, caption, action) {
  return el("header", {class: "hero"}, el("div", {}, el("p", {class: "eyebrow"}, kicker),
    el("h1", {}, title), el("p", {}, caption)), action);
}

function panel(title, body, action) {
  return el("section", {class: "panel"}, el("header", {class: "panel-head"}, el("h2", {}, title), action), body);
}

function table(columns, rows, defaultText) {
  if (!rows.length) return note(defaultText);
  const th = columns.map(name => el("th", {scope: "col"}, name));
  const tr = rows.map(row => el("tr", {}, row.map(cell => el("td", {}, cell))));
  return el("div", {class: "table-wrap", tabindex: "0"}, el("table", {},
    el("thead", {}, el("tr", {}, th)), el("tbody", {}, tr)));
}

function cards(values) {
  return el("div", {class: "metrics"}, values.map(([label, value]) =>
    el("div", {class: "metric"}, el("span", {}, label), el("strong", {}, String(value)))));
}

function runRows(runs) {
  return runs.map(run => [el("a", {href: "#run/" + run.id}, run.name),
    badge(run.status), asTitle(run.work_type), date(run.created)]);
}

async function renderOverview(draw, runList = false) {
  const runs = await api("/runs");
  const collection = runList ? null : await api("/agents");
  if (draw !== drawId) return;
  const active = runs.filter(run => !terminal.has(run.status)).length;
  const completed = runs.filter(run => run.status === "COMPLETED").length;
  const heading = hero(runList ? "Run history" : "Workspace", runList ? "Engineering runs" : "Command Center",
    runList ? "Find a run and inspect its dependency graph, evidence and release." :
      "Follow engineering work from the project contract to a verified release.",
    writable() ? button("New run", () => editRun(), "primary") : undefined);
  const recent = panel(runList ? "All runs" : "Recent runs", table(["Run", "Status", "Work type", "Created"],
    runRows(runList ? runs : runs.slice(0, 7)), "No engineering runs yet."),
    runList ? button("Refresh", () => render()) : el("a", {href: "#runs"}, "View all"));
  content.replaceChildren(heading);
  if (runList) { content.append(recent); return; }
  content.append(cards([["Active runs", active], ["Verified releases", completed],
    ["Recorded repairs", runs.reduce((n, run) => n + run.repairs, 0)], ["Configured agents", collection.length]]),
    el("div", {class: "cols"}, recent, panel("Agent Workforce",
      el("div", {class: "panel-body"}, collection.length ? collection.slice(0, 6).map(record =>
        el("div", {class: "record"}, el("strong", {}, record.document.name), badge(record.document.role))) :
        note("Add or import agent profiles to track mandates and runtimes.")),
      el("a", {href: "#agents"}, "Open workforce"))));
}

function openDialog(title, inputs, submit) {
  const error = el("p", {class: "error", role: "alert"});
  const save = el("button", {type: "submit", class: "primary"}, "Save");
  const form = el("form", {}, inputs, error, el("div", {class: "buttons"},
    save, button("Cancel", () => modal.close())));
  form.addEventListener("submit", async event => {
    event.preventDefault();
    save.disabled = true;
    error.textContent = "";
    try { await submit(new FormData(form)); modal.close(); }
    catch (problem) { error.textContent = problem.message; }
    finally { save.disabled = false; }
  });
  modal.replaceChildren(el("h2", {id: "modal-title"}, title), form);
  modal.showModal();
}

async function editRun(benchmark) {
  try {
    const [profiles, projects] = await Promise.all([api("/profiles"), api("/projects")]);
    const option = (value, name) => el("option", {value}, name);
    const specification = el("textarea", {id: "specification", name: "specification", required: "", maxlength: 500000},
      benchmark?.document.specification || "");
    openDialog(benchmark ? "Run " + benchmark.document.name : "New engineering run", [
      label("Run name", "name", el("input", {id: "name", name: "name", value: benchmark?.document.name || "",
        required: "", maxlength: 150})),
      label("Supervision", "mode", el("select", {id: "mode", name: "mode"},
        option("band", "Dark Factory · BAND"), option("supervised", "Supervised release"), option("practice", "Practice"))),
      label("Engineering work", "work-type", el("select", {id: "work-type", name: "work_type"},
        ["greenfield","maintenance","bug-hunter","security-audit","refactor","migration","feature",
          "benchmark","research","recovery","continuous"].map(value => option(value, asTitle(value))))),
      label("Runtime profile", "profile", el("select", {id: "profile", name: "profile"},
        profiles.map(value => option(value, value)))),
      label("Project", "project", el("select", {id: "project", name: "project"}, option("", "No project"),
        projects.map(value => option(value.id, value.document.name)))),
      label("BAND room reference", "room", el("input", {id: "room", name: "room", maxlength: 1024})),
      label("Project specification", "specification", specification)
    ].flat(), async form => {
      const payload = Object.fromEntries(form);
      payload.project ||= null;
      if (benchmark) {
        payload.work_type = "benchmark";
        payload.benchmark = benchmark.id;
        payload.benchmark_version = benchmark.version;
      }
      const run = await api("/runs", {method: "POST", body: payload,
        headers: {"Idempotency-Key": crypto.randomUUID()}});
      location.hash = "run/" + run.id;
    });
    if (benchmark) $("#work-type").value = "benchmark";
    if (profiles.includes("python")) $("#profile").value = "python";
  } catch (error) { notify(error.message); }
}

function editRecord(kind, record) {
  const documentValue = record?.document || collections[kind][1];
  const options = [
    label("Identifier", "record-id", el("input", {id: "record-id", name: "id", required: "",
      value: record?.id || "", pattern: "[a-z0-9][a-z0-9-]{0,63}", readonly: record ? "" : undefined})),
    label("Resource details as JSON", "document", el("textarea", {id: "document", name: "document", required: ""},
      JSON.stringify(documentValue, null, 2))),
  ].flat();
  openDialog(record ? "Edit " + documentValue.name : "New " + pageNames[kind].toLowerCase() + " entry",
    options, async form => {
      await api("/" + kind + "/" + encodeURIComponent(form.get("id")), {method: "PUT",
        body: JSON.parse(form.get("document")), headers: {"If-Match": String(record?.version || 0)}});
      await render();
    });
}

async function history(kind, id) {
  try {
    const records = await api("/" + kind + "/" + encodeURIComponent(id));
    modal.replaceChildren(el("h2", {id: "modal-title"}, "Version history"),
      el("div", {class: "stack"}, records.map(record => el("details", {},
        el("summary", {}, "#" + record.version + " · " + date(record.created)),
        el("pre", {}, JSON.stringify(record.document, null, 2))))),
      button("Close", () => modal.close()));
    modal.showModal();
  } catch (error) { notify(error.message); }
}

async function benchmarkResults(identifier) {
  try {
    const runs = await api("/benchmarks/" + encodeURIComponent(identifier) + "/runs");
    modal.replaceChildren(el("h2", {id: "modal-title"}, "Benchmark results"),
      table(["Run", "Revision", "Verified", "Recorded cost"], runs.map(run => [
        el("a", {href: "#run/" + run.id, click: () => modal.close()}, run.name),
        String(run.benchmark_version), run.verified === undefined ? badge(run.status) : String(run.verified),
        dollars(run.costs)
      ]), "No runs for this benchmark yet."), button("Close", () => modal.close()));
    modal.showModal();
  } catch (error) { notify(error.message); }
}

async function renderCollection(draw, kind) {
  const records = await api("/" + kind);
  if (draw !== drawId) return;
  const canEdit = writable() && (!["policies", "integrations"].includes(kind) || session.role === "owner");
  content.replaceChildren(hero("Configuration", pageNames[kind], collections[kind][0],
    canEdit ? button("Add entry", () => editRecord(kind), "primary") : undefined),
    panel("Workspace entries", table(["Name", "Version", "Updated", "Actions"], records.map(record => [
      group(el("strong", {}, record.document.name), code(record.id)), "#" + record.version, date(record.created),
      group(button("History", () => history(kind, record.id)),
        canEdit ? button("Edit", () => editRecord(kind, record)) : undefined,
        kind === "benchmarks" ? button("Results", () => benchmarkResults(record.id)) : undefined,
        kind === "benchmarks" && writable() ? button("Start run", () => editRun(record)) : undefined)
    ]), "No entries have been added.")));
}

async function alarm(run, action) {
  openDialog(action === "approve" ? "Approve supervised release" : "Cancel engineering run", [
    ...label("Reason", "reason", el("textarea", {id: "reason", name: "reason", required: "", maxlength: 500}))
  ], async form => {
    await api("/runs/" + run.id + "/" + action, {method: "POST", body: {reason: form.get("reason")}});
    await render();
  });
}

function runBody(run, tab, data) {
  if (tab === "live") {
    const summary = panel("Run overview", el("div", {class: "panel-body"},
      el("div", {class: "record"}, el("strong", {}, "Status"), badge(run.status)),
      el("div", {class: "record"}, el("strong", {}, "Candidate"), code(run.candidate || "Pending")),
      el("div", {class: "record"}, el("strong", {}, "Room"), code(run.room || "No room")),
      el("div", {class: "record"}, el("strong", {}, "Repairs"), String(run.repairs)),
      run.last_error ? el("p", {role: "alert"}, run.last_error) : undefined));
    const requirements = panel("Project contract", run.plan ? el("div", {class: "panel-body"},
      el("p", {}, run.plan.architecture), el("ol", {}, run.plan.requirements.map(item =>
        el("li", {}, el("strong", {}, item.id + " "), item.statement)))) : note("Waiting for the approved project contract."));
    return el("div", {class: "cols"}, summary, requirements);
  }
  if (tab === "tasks") return panel("Dependencies", el("div", {class: "panel-body"}, data.graph.map(task =>
    el("div", {class: "graph-row"}, el("strong", {}, asTitle(task.id)), badge(task.ready ? "READY" : task.seat),
      el("small", {class: "dim"}, task.depends_on.length ? "Depends on " + task.depends_on.join(", ") : task.objective)))));
  if (tab === "evidence") return el("div", {}, cards([["Verified requirements", data.requirements_verified + "/" + data.requirements_total],
    ["Tests passed", data.tests_passed], ["Tests failed", data.tests_failed], ["Gates passed", data.verification_gates_passed]]),
    panel("Gate evidence", el("div", {class: "panel-body"},
      Object.entries(data.gate_evidence).length ? Object.entries(data.gate_evidence).map(([name, gate]) =>
        el("details", {}, el("summary", {}, name + " · " + gate.event.slice(0, 12)),
          el("pre", {}, JSON.stringify(gate.result, null, 2)))) : note("No gate evidence yet."))));
  if (tab === "costs") return el("div", {}, cards([["Recorded cost", dollars(data.cost_micros)],
    ["Run budget", data.budget_micros === null ? "—" : dollars(data.budget_micros)],
    ["Input tokens", data.input_tokens], ["Output tokens", data.output_tokens]]),
    panel("Provider receipts", table(["Model", "Cost", "Recorded"], data.entries.map(entry =>
      [entry.model, dollars(entry.cost_micros), date(entry.created)]), "No model usage receipts have been recorded.")));
  if (tab === "artifacts") return panel("Verified release artifacts",
    table(["Name", "SHA-256", "Download"], data.map(file => [file.name, code(file.sha256),
      button("Download ZIP", async () => {
        try {
          const binary = await api(file.download.slice(3), {binary: true});
          const url = URL.createObjectURL(binary);
          el("a", {href: url, download: file.name}).click();
          setTimeout(() => URL.revokeObjectURL(url), 30000);
        } catch (error) { notify(error.message); }
      })]), "No release has cleared verification."));
  const events = tab === "repair" ? data.filter(event => event.payload.task_id === "repair" ||
    event.payload.to === "REPAIRING" || event.kind === "execution_error") : data;
  return panel(tab === "repair" ? "Repair history" : "Chronological event ledger",
    events.length ? el("div", {class: "panel-body"}, events.toReversed().map(event =>
      el("details", {}, el("summary", {}, event.sequence + " · " + asTitle(event.kind) + " · " + event.actor +
        " · " + date(event.timestamp)), el("pre", {}, JSON.stringify(event, null, 2))))) : note("No relevant events yet."));
}

async function renderRun(draw, id, tab) {
  const run = await api("/runs/" + id);
  const scope = {tasks: "tasks", evidence: "evidence", events: "events", repair: "events", artifacts: "artifacts", costs: "costs"}[tab];
  const data = scope && (!["QUEUED", "SETUP_FAILED"].includes(run.status) || tab === "costs")
    ? await api("/runs/" + id + "/" + scope) : null;
  if (draw !== drawId) return;
  const actions = [button("Refresh", () => render())];
  if (writable() && run.status === "AWAITING_APPROVAL") actions.push(button("Approve release", () => alarm(run, "approve"), "primary"));
  if (writable() && run.mode !== "band" && !terminal.has(run.status) && run.status !== "QUEUED") {
    actions.push(button("Cancel run", () => alarm(run, "cancel")));
  }
  const navigation = el("nav", {class: "details", "aria-label": "Run sections"}, Object.entries(runTabs).map(
    ([part, title]) => el("a", {href: "#run/" + id + "/" + part, "aria-current": tab === part ? "page" : undefined}, title)));
  content.replaceChildren(hero(asTitle(run.mode) + " run", run.name,
    "Inspect the work and evidence attached to this engineering run.", group(...actions)), navigation,
    scope && !data ? note("Run evidence will appear when provisioning completes.") : runBody(run, tab, data));
}

function renderLogin() {
  session = null;
  $("#connectivity").textContent = "Signed out";
  $("#workspace-name").textContent = "Local workspace";
  $("#role-name").textContent = "Workspace access";
  $("#sign-out").hidden = true;
  $("#nav").hidden = true;
  $("#breadcrumb").textContent = "Workspace access";
  content.replaceChildren($("#login").content.cloneNode(true));
  $("#login-form").addEventListener("submit", async event => {
    event.preventDefault();
    key = new FormData(event.target).get("key").trim();
    try {
      session = await api("/session");
      if (session.role === "seat") throw new Error("Use a workspace owner, editor, or viewer key here.");
      sessionStorage.setItem("foundry-session", key);
      await render();
    } catch (problem) { key = ""; session = null; notify(problem.message); }
  });
}

async function render() {
  const draw = ++drawId;
  notify();
  if (!key) { renderLogin(); return; }
  try {
    session ||= await api("/session");
    if (session.role === "seat") throw new Error("Seat keys use the API.");
  } catch (error) {
    key = "";
    sessionStorage.removeItem("foundry-session");
    renderLogin();
    notify(error.message);
    return;
  }
  $("#workspace-name").textContent = session.workspace;
  $("#role-name").textContent = asTitle(session.role);
  $("#nav").hidden = false;
  $("#sign-out").hidden = false;
  const [view = "overview", id, section] = (location.hash.slice(1) || "overview").split("/");
  const tab = section && runTabs[section] ? section : "live";
  for (const anchor of $("#nav").querySelectorAll("a")) {
    anchor.toggleAttribute("data-owner", anchor.dataset.view === "audit");
    anchor.hidden = anchor.hasAttribute("data-owner") && session.role !== "owner";
    if (anchor.dataset.view === (view === "run" ? "runs" : view)) anchor.setAttribute("aria-current", "page");
    else anchor.removeAttribute("aria-current");
  }
  $("#breadcrumb").textContent = "Workspace / " + (view === "run" ? runTabs[tab] : pageNames[view] || pageNames.overview);
  $("#connectivity").textContent = "Connected";
  try {
    if (view === "run" && id && /^[a-f0-9-]{36}$/.test(id)) await renderRun(draw, id, tab);
    else if (view === "audit" && session.role === "owner") {
      const audit = await api("/audit");
      if (draw !== drawId) return;
      content.replaceChildren(hero("Configuration", pageNames.audit, "Review workspace activity and access changes."),
        panel("Recent activity", table(["Action", "Resource", "Time"], audit.map(event =>
          [asTitle(event.action), code(event.resource), date(event.created)]), "No activity to display.")));
    } else if (Object.hasOwn(collections, view)) await renderCollection(draw, view);
    else await renderOverview(draw, view === "runs");
  } catch (error) {
    if (draw !== drawId) return;
    $("#connectivity").textContent = "Request failed";
    content.replaceChildren(note("The requested view could not be loaded."));
    notify(error.message);
  }
}

$("#sign-out").addEventListener("click", () => {
  key = "";
  sessionStorage.removeItem("foundry-session");
  render();
});
window.addEventListener("hashchange", render);
render();
