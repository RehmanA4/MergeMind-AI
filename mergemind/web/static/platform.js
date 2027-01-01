import { api, button, context, h, icon, link, mountShell, pages, refresh, route, selectedRepo, setRepository,
  state, titleFor, recorded } from "./shell.js";

const $ = (id) => document.getElementById(id);
const content = $("page-content");
const kinds = { pull_request: ["Pull request", "pull", "/pull-requests"], ci_failure: ["CI failure", "ci", "/ci-repair"],
  issue: ["Issue", "issue", "/issue-triage"] };
const headings = {
  "/": ["Engineering overview", "Monitor repository activity, agent outcomes, and evidence from this workspace."],
  "/repositories": ["Repositories", "Inspect watched checkouts and the engineering work associated with each repository."],
  "/pull-requests": ["Pull request review", "Review findings, base and head test evidence, and staged GitHub actions."],
  "/ci-repair": ["CI repair", "Inspect failed checks, proposed fixes, and independent verification."],
  "/issue-triage": ["Issue triage", "Hand an issue to the agent and inspect the resulting investigation."],
  "/activity": ["Agent activity", "Follow agent executions, queued work, and watcher signals."],
  "/evidence": ["Evidence explorer", "Inspect run artifacts and verify signed audit records."],
  "/integrations": ["Integrations", "Inspect hosted Produck provider discovery and connection status."],
  "/settings": ["Settings", "Control agent execution and inspect workspace configuration."],
};
const [pageTitle, pageDescription] = headings[route] || headings["/"];
let connected = false;
if (route !== "/") document.title = `${pageTitle} · MergeMind AI`;
const mainHeading = h("div", "", h("p", "eyebrow", route === "/" ? "Workspace" : pages[route]?.[0]), h("h1", "", pageTitle),
  h("p", "", pageDescription));
$("page-heading").replaceChildren(mainHeading);
if (route === "/") $("page-heading").append(link("/blast-radius", "Blast Radius Intelligence", "graph", "button button-primary"));
mountShell();

function human(value) {
  if (value == null || value === "") return "Not recorded";
  const labels = { running: "Running", "report:review": "Review recorded", "report:triage": "Triage recorded",
    fix_proposed: "Fix proposed", backend_error: "Backend error", killed: "Stopped", done: "Complete",
    not_checked: "Not checked", connect_required: "Connection required", check_failed: "Check failed",
    not_configured: "Key missing", not_listed: "Not listed", dry_run: "Dry run", replay: "Replay",
    unverified: "Unverified", stale: "Stale", signed: "Signed", ready: "Ready",
  };
  return labels[value] || String(value).replace(/[_:]/g, " ").replace(/^[a-z]/, (letter) => letter.toUpperCase());
}

function tag(text, tone) {
  const out = h("span", "tag", text);
  if (tone) out.dataset.tone = tone;
  return out;
}

function outcome(run) {
  const value = run.state;
  const tone = ["error", "backend_error", "killed"].includes(value) ? "error" : value === "escalated" ? "warn"
    : value === "running" ? "sky" : value?.startsWith("report:") || value === "fix_proposed" ? "ok" : undefined;
  return tag(human(value), tone);
}

function kindTag(kind) { return tag(kinds[kind]?.[0] || "Agent run", kind === "pull_request" ? "accent" : kind === "ci_failure" ? "sky" : undefined); }
function statusBox(text, css = "loading-box") { const node = h("div", css, text); node.setAttribute("role", css === "error-box" ? "alert" : "status"); return node; }
function empty(title, note) { return h("div", "empty-box", h("strong", "", title), h("p", "", note)); }
function cardHead(title, subtitle, action) {
  return h("div", "card-head", h("div", "", h("h2", "", title), subtitle ? h("p", "", subtitle) : null), action);
}

function panel(title, subtitle, ...children) { return h("section", "card", cardHead(title, subtitle), ...children); }
function rows(pairs, cls = "row-stack") {
  return h("div", cls, pairs.map(([label, value]) => h("div", "info-row", h("span", "", label), h("span", "", value))));
}
function runDate(value) {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}
function when(value) {
  return runDate(value)?.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) || "—";
}
function repoMatches(run, repo) {
  if (!repo) return true;
  const clean = (value) => String(value || "").replaceAll("\\", "/").replace(/\/$/, "");
  const left = clean(run.repo), right = clean(repo);
  return left === right || (left && right && (left.endsWith("/" + right) || right.endsWith("/" + left)));
}
function activeRuns(repo = selectedRepo) {
  return (state?.runs || []).filter((run) => Object.hasOwn(kinds, run.type) && repoMatches(run, repo));
}
function runLink(run, target) {
  return `${target || kinds[run.type]?.[2] || "/activity"}?run=${encodeURIComponent(run.id)}`;
}
function detailKind(run) { return kinds[run.type]?.[1] || "activity"; }

function table(runs, noData = "Recorded agent outcomes appear here when the watcher handles a repository event.") {
  if (!runs.length) return empty("No recorded runs", noData);
  const header = h("thead", "", h("tr", "", ["Run", "Type", "Outcome", "Repository", "Started"].map((label) => {
    const th = h("th", "", label); th.scope = "col"; return th;
  })));
  const body = h("tbody", "", runs.map((run) => h("tr", "",
    h("td", "", h("div", "run-title", h("span", "row-icon", icon(detailKind(run), 15)), link(runLink(run), run.title))),
    h("td", "", kindTag(run.type)), h("td", "", outcome(run)), h("td", "nowrap", titleFor(run.repo)),
    h("td", "nowrap", when(run.started)))));
  const out = h("div", "table-scroll", h("table", "", header, body));
  out.tabIndex = 0;
  out.setAttribute("aria-label", "Recent run table");
  return out;
}

function metric(label, value, note, graphic) {
  return h("article", "card metric", h("span", "metric-icon", icon(graphic, 16)), h("p", "metric-label", label),
    h("p", "metric-value", value), h("small", "", note));
}

function activityChart(runs) {
  const day = new Date((state.now || Date.now() / 1000) * 1000);
  day.setHours(0, 0, 0, 0);
  const dates = Array.from({ length: 7 }, (_, index) => {
    const start = new Date(day);
    start.setDate(day.getDate() + index - 6);
    const end = new Date(start);
    end.setDate(start.getDate() + 1);
    const count = runs.filter((run) => { const time = runDate(run.started); return time && time >= start && time < end; }).length;
    return { label: start.toLocaleDateString(undefined, { month: "short", day: "numeric" }), count };
  });
  const chart = h("div", "chart-area");
  if (!dates.some((date) => date.count)) return empty("No runs in the last 7 days", "Older runs can still appear in the table below.");
  const ns = "http://www.w3.org/2000/svg";
  function item(tagName, attributes) {
    const node = document.createElementNS(ns, tagName);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    return node;
  }
  const svg = item("svg", { viewBox: "0 0 600 150", preserveAspectRatio: "none", role: "img", "aria-label":
    `Recorded runs. ${dates.map((date) => `${date.label}: ${date.count}`).join(", ")}.` });
  for (const y of [22, 56, 90, 124]) svg.append(item("line", { x1: 0, x2: 600, y1: y, y2: y, stroke: "#33333a", "stroke-dasharray": "4 4" }));
  const max = Math.max(...dates.map((date) => date.count), 1);
  const points = dates.map((date, index) => [8 + index * 584 / 6, 124 - date.count / max * 95]);
  const line = points.map(([x, y], index) => `${index ? "L" : "M"}${x},${y}`).join(" ");
  svg.append(item("path", { d: `${line} L592,124 L8,124 Z`, fill: "#818cf8", "fill-opacity": ".13" }));
  svg.append(item("path", { d: line, fill: "none", stroke: "#9ca7ff", "stroke-width": 2, "stroke-linejoin": "round" }));
  for (const [index, [x, y]] of points.entries()) {
    if (!dates[index].count) continue;
    const dot = item("circle", { cx: x, cy: y, r: 4, fill: "#adb6ff", stroke: "#262745", "stroke-width": 2 });
    const tip = item("title", {}); tip.textContent = `${dates[index].label}: ${dates[index].count} runs`;
    dot.append(tip);
    svg.append(dot);
  }
  chart.append(svg, h("div", "chart-labels", dates.map((date) => h("span", "", date.label))));
  return chart;
}

function overview() {
  const runs = activeRuns();
  const reviews = runs.filter((run) => run.type === "pull_request");
  const recordedReviews = reviews.filter((run) => run.state === "report:review").length;
  const verified = runs.filter((run) => run.verified === true).length;
  const running = runs.filter((run) => run.state === "running").length;
  const repos = selectedRepo ? [selectedRepo] : state.allowed_repos;
  const health = rows([
    ["Repository watcher", tag(state.killed ? "Paused" : state.watcher.alive ? "Online" : "Offline", state.killed ? "warn" : state.watcher.alive ? "ok" : "error")],
    ["Execution", recorded ? "Recorded only" : tag(state.killed ? "Stopped" : "Enabled", state.killed ? "error" : "ok")],
    ["GitHub publishing", tag(state.publishing ? state.approval_required ? "Approval required" : "Enabled" : "Dry run", state.publishing ? "warn" : "accent")],
    ["Queue", `${state.pending.length} pending or processing`],
  ], "health-rows");
  return h("div", "stack",
    h("div", "metrics",
      metric("Recorded runs", runs.length, `${running} currently running`, "activity"),
      metric("Pull request runs", reviews.length, `${recordedReviews} ${recordedReviews === 1 ? "review" : "reviews"} recorded`, "pull"),
      metric("Verified outcomes", verified, "Independent verification passed", "evidence"),
      metric(recorded ? "Recorded repositories" : "Watched repositories", repos.length, selectedRepo ? "Current repository context" : "Included in this workspace", "repo")),
    h("div", "overview-grid",
      h("section", "card", cardHead("Run activity", "Recorded starts from the last seven days", tag("7 days", "accent")), activityChart(runs)),
      h("section", "card", cardHead("Workspace health", selectedRepo ? titleFor(selectedRepo) : "Agent services and operator controls", link("/settings", "Controls", null, "text-link")), health)),
    h("section", "card", cardHead("Recent runs", "Latest repository activity collected by MergeMind", link("/activity", "View activity", "arrow", "text-link")),
      table(runs.slice(0, 8))), recorded ? architecture() : null);
}

function architecture() {
  return panel("Platform architecture", "GitHub changes enter the private operator. The public workspaces show its recorded results.",
    h("div", "recorded-architecture pad",
      h("div", "arch-node", h("strong", "", "GitHub"), h("p", "", "Pull requests, commits and issues")),
      h("div", "arch-node", h("strong", "", "MergeMind AI"), h("p", "", "Agent workflows and pinned Blast Radius analysis")),
      h("div", "arch-branches",
        h("div", "arch-node", h("strong", "", "Docker"), h("p", "", "Isolated test execution")),
        h("div", "arch-node", h("strong", "", "Produck"), h("p", "", "Read-only GitHub and OSV evidence")),
        h("div", "arch-node", h("strong", "", "NVIDIA Nemotron"), h("p", "", "Tool output cites verified evidence"))),
      h("div", "arch-node", h("strong", "", "Signed evidence engine"), h("p", "", "Joins recorded checks, findings, and risk for the workspaces"))),
    h("div", "pad stack", h("p", "muted", "The prOwl baseline supplies the watcher, agent workflows, sandbox and audit trail. MergeMind adds the premium workspaces, Produck lookup, import and package impact analysis, OSV correlation, and evidence-backed NVIDIA review."),
      link("/notices.txt", "Upstream attribution and licenses", "file", "text-link")));
}

function repositories() {
  const choices = selectedRepo ? [selectedRepo] : state.allowed_repos;
  if (!choices.length) return panel("Watched checkouts", null, empty("No repositories configured", "Start the MergeMind watcher with a local checkout to populate this workspace."));
  return h("div", "stack", choices.map((repo) => {
    const runs = activeRuns(repo);
    const view = button("Use repository context", "repo", () => setRepository(repo), "button button-subtle");
    if (selectedRepo === repo) { view.disabled = true; view.textContent = "Current repository"; }
    return h("section", "card",
      cardHead(titleFor(repo), repo, view),
      h("div", "pad mini-grid", Object.entries(kinds).map(([type, [label, graphic, path]]) => h("div", "mini-card",
        h("small", "", label), h("strong", "", runs.filter((run) => run.type === type).length),
        h("div", "", link(path, "Open workspace", graphic, "text-link"))))),
      table(runs.slice(0, 5)));
  }));
}

function download(name, text, mime = "text/plain") {
  const blobUrl = URL.createObjectURL(new Blob([text], { type: mime }));
  const anchor = link(blobUrl, "");
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
}

function proof(detail) {
  if (recorded) return h("div", "stack", h("p", "", "The source trace chain passed verification before the timeline was sanitized. The original trace and its private signing material are kept in the local application."),
    h("div", "toolbar", evidenceDownloads()));
  const chain = detail.chain;
  if (!chain) return empty("Audit record unavailable", "No trace file is attached to this run.");
  const check = h("p", "inline-message");
  check.setAttribute("role", "status");
  const receipt = button("Download trace", "download", async () => {
    receipt.disabled = true;
    try {
      const response = await fetch("/api/run/trace?id=" + encodeURIComponent(detail.summary.id), {
        headers: { "X-Prowl-Token": document.querySelector('meta[name="prowl-token"]').content }, cache: "no-store",
      });
      if (!response.ok) throw new Error((await response.json()).error || "Trace download failed.");
      const url = URL.createObjectURL(await response.blob());
      const anchor = link(url, ""); anchor.download = "trace-" + detail.summary.id + ".jsonl"; anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      check.textContent = "Original trace downloaded.";
    } catch (error) { check.textContent = error.message; check.dataset.error = "true"; }
    finally { receipt.disabled = false; }
  });
  const verify = button("Verify again", "refresh", async () => {
    verify.disabled = true;
    check.textContent = "Checking the stored trace…";
    try {
      const result = await api("/api/run?id=" + encodeURIComponent(detail.summary.id));
      check.replaceChildren(proofTag(result.chain), document.createTextNode(" Verification refreshed."));
    } catch (error) { check.textContent = error.message; check.dataset.error = "true"; }
    finally { verify.disabled = false; }
  });
  return h("div", "stack", h("div", "toolbar", proofTag(chain), verify, receipt),
    rows([["Trace records", chain.records ?? "—"], ["Hash chain", human(chain.status)],
      ["HMAC signature", chain.signed ? "Verified by the signing installation" : "No verified signature"]]),
    chain.head ? h("code", "proof-hash", chain.head) : null,
    h("code", "proof-hash", `python -m mergemind audit --strict ${detail.summary.id}`), check);
}

function evidenceDownloads() {
  return [["evidence.json", "Signed Blast Radius evidence"], ["evidence.json.sig", "Detached signature"], ["allowed-signers.txt", "Public verification key"]]
    .map(([path, title]) => { const a = link("/" + path, title, "download", "button button-subtle"); a.download = path; return a; });
}

function proofTag(chain) {
  return chain?.ok && chain?.signed ? tag("Signed and verified", "ok")
    : chain?.ok ? tag("Intact chain · unsigned", "warn") : tag(human(chain?.status || "unverified"), "error");
}

function formatReport(text) {
  const output = h("div", "report-document");
  let code = null, bullets = null;
  for (const line of text.split("\n")) {
    if (line.startsWith("```")) {
      if (code) { output.append(h("pre", "artifact", code.join("\n"))); code = null; }
      else code = [];
      bullets = null;
    } else if (code) {
      code.push(line);
    } else if (/^[-*] /.test(line)) {
      if (!bullets) { bullets = h("ul", "report-list"); output.append(bullets); }
      bullets.append(h("li", "", line.slice(2)));
    } else {
      bullets = null;
      const heading = /^(#{1,6})\s+(.*)$/.exec(line);
      if (heading) output.append(h("h" + Math.min(5, heading[1].length + 2), "", heading[2]));
      else if (line.trim()) output.append(h("p", "", line));
    }
  }
  if (code) output.append(h("pre", "artifact", code.join("\n")));
  return output;
}

function artifacts(detail) {
  const entries = Object.entries(detail.outbox || {});
  return h("div", "stack", entries.length ? entries.map(([name, text]) => {
    const details = h("details", "record", h("summary", "", name),
      name.endsWith(".md") ? formatReport(text) : h("pre", "artifact", text));
    return h("div", "", h("div", "toolbar", button("Download " + name, "download", () => download(name, text))), details);
  }) : empty("No exported artifacts", "Reports, patches and handoff notes appear here once the agent writes them."));
}

function reviewSummary(review) {
  if (!review) return empty("No review evidence", "Base and head comparisons appear here after the agent records them.");
  const evidence = review.evidence || {};
  function result(side) {
    const tests = evidence.tests?.[side];
    return tests ? `Exit ${tests[0]} · ${tests[1]} tests reported` : "Not recorded";
  }
  const summary = h("div", "mini-grid", [
    ["Verdict", human(review.verdict)], ["Files changed", evidence.files_changed ?? "—"], ["Patches opened", evidence.patches_opened ?? "—"],
    ["Base tests", result("base")], ["Head tests", result("head")], ["New failures", evidence.new_failures ?? "—"],
  ].map(([label, value]) => h("div", "mini-card", h("small", "", label), h("strong", "", value))));
  return h("div", "stack", summary, rows([["Base", review.base || "—"], ["Head", review.head || "—"]]),
    h("h3", "", "Findings"), review.findings?.length ? h("ul", "item-list", review.findings.map((item) => h("li", "record",
      h("div", "toolbar", tag(human(item.severity), item.severity === "high" ? "error" : "warn"),
        h("code", "", [item.path, item.line].filter(Boolean).join(":"))),
      h("p", "", item.body || "Finding recorded"),
      item.source_line ? h("pre", "", item.source_line) : null)))
      : empty("No findings recorded", review.completed ? "The saved review reported no findings." : "There is no completed findings report."),
    evidence.coverage?.length ? h("details", "record", h("summary", "", "Review coverage"),
      rows(evidence.coverage.map((item) => [item.path || item.reason || "File", human(item.status)]))) : null);
}

function externalUrl(value) {
  try { const url = new URL(value); return url.protocol === "https:" && url.hostname === "github.com" ? url.href : null; }
  catch { return null; }
}

function publication(detail, reselect) {
  const actions = detail.github_actions || [];
  if (!actions.length) return null;
  const canApprove = () => connected && detail.publishing && state?.publishing && !state.killed
    && detail.delivery === "staged" && detail.chain?.ok && detail.chain?.signed
    && actions.some((action) => action.status === "dry-run");
  const message = h("p", "inline-message");
  message.setAttribute("role", "status");
  const approve = button("Approve and publish", "check", async () => {
    if (!canApprove()) return;
    if (!confirm("Publish the staged actions to GitHub?")) return;
    approve.disabled = true;
    message.textContent = "Publishing staged actions…";
    try {
      const data = await api("/api/approve", { data: { run_id: detail.summary.id } });
      if (data.ok) await reselect();
      else message.textContent = `GitHub delivery: ${human(data.delivery)}.`;
    } catch (error) { message.textContent = error.message; message.dataset.error = "true"; }
    finally { approve.disabled = !canApprove(); }
  });
  approve.disabled = !canApprove();
  return h("section", "mini-card stack", h("h3", "", "GitHub delivery"), h("div", "toolbar", tag(human(detail.delivery)), approve),
    h("ul", "item-list", actions.map((item) => {
      const url = externalUrl(item.url || item.html_url || item.result?.html_url);
      return h("li", "record", h("div", "toolbar", tag(human(item.status)), h("span", "", item.what || item.path || item.do || "GitHub action"),
        url ? link(url, "GitHub receipt", "arrow", "text-link") : null));
    })), !canApprove() ? h("p", "muted", !detail.publishing ? "Publishing is disabled for the current watcher." :
      !detail.chain?.ok || !detail.chain?.signed ? "Publishing requires a verified signed trace." : "No staged actions are eligible for approval.") : null, message);
}

function timeline(detail, problemsOnly) {
  const isProblem = (record) => /error|stop|block|kill|fail/.test(record.kind) || record.ok === false;
  const records = (detail.records || []).filter((record) => !problemsOnly || isProblem(record));
  if (!records.length) return empty("No matching timeline entries", "Clear the filter to see all recorded steps.");
  return h("ol", "item-list run-timeline", records.map((record) => {
    const descriptive = record.tool || record.outcome || record.action || record.reason;
    const visible = Object.fromEntries(Object.entries(record).filter(([key]) => !["sig", "prev", "run", "kind", "step", "t"].includes(key)));
    return h("li", "", h("details", "record", h("summary", "", `${record.step ?? 0}. ${human(record.kind)}`,
      descriptive ? ` · ${String(descriptive).slice(0, 100)}` : "", isProblem(record) ? " · Attention" : ""),
    h("p", "muted", when(record.t)), h("pre", "", JSON.stringify(visible, null, 2))));
  }));
}

function overviewDetail(detail, reselect) {
  const summary = detail.summary;
  const verification = detail.records.find((entry) => entry.kind === "independent_verification");
  const blast = detail.records.find((entry) => entry.kind === "blast_investigation");
  return h("div", "stack",
    h("div", "mini-grid", [["Tool calls", summary.tools ?? 0], ["Guard blocks", summary.blocks ?? 0],
      ["Independent verification", summary.verified === true ? "Passed" : summary.verified === false ? "Failed" : "Not recorded"],
      ["Reported model cost", typeof summary.cost_usd === "number" ? `$${summary.cost_usd.toFixed(3)}` : "—"]]
      .map(([label, value]) => h("div", "mini-card", h("small", "", label), h("strong", "", value)))),
    summary.type === "pull_request" ? reviewSummary(detail.review_overview) : null,
    verification ? h("details", "record", h("summary", "", "Independent verification details"),
      h("pre", "", JSON.stringify(verification, null, 2))) : null,
    blast?.investigation_id ? link(`/blast-radius?id=${encodeURIComponent(blast.investigation_id)}`, "Open blast radius investigation", "graph", "text-link") : null,
    publication(detail, reselect),
    h("div", "toolbar", link(`/walkthrough#run=${encodeURIComponent(summary.id)}`, "Open walkthrough", "demo", "button button-subtle"),
      route !== "/evidence" ? link(runLink(summary, "/evidence"), "Inspect evidence", "evidence", "button button-subtle") : null));
}

function runBrowser(kind) {
  const query = new URLSearchParams(location.search);
  const oldHash = new URLSearchParams(location.hash.slice(1));
  let selected = query.get("run") || oldHash.get("run") || "";
  let current = route === "/activity" ? "Timeline" : route === "/evidence" ? "Audit" : "Overview";
  let detail = null, request, key, seenRevision, problemsOnly = false;
  const list = h("div", "run-items");
  const detailCard = h("section", "card work-detail", empty("Select a run", "Choose a recorded run to inspect."));
  const search = h("input", "input"); search.type = "search"; search.placeholder = "Find a run…"; search.setAttribute("aria-label", "Find a run");
  const filter = h("select", "input"); filter.setAttribute("aria-label", "Run type");
  filter.append(new Option("All run types", ""), ...Object.entries(kinds).map(([value, label]) => new Option(label[0], value)));
  const browser = h("div", "workspace-grid", h("section", "card work-list", cardHead("Run library"), h("div", "toolbar", search, kind ? null : filter), list), detailCard);
  function updateDetail() {
    if (!detail) return;
    const run = detail.summary;
    const refreshRun = button("Refresh run", "refresh", () => load(true), "button button-subtle");
    const header = cardHead(run.title, [titleFor(run.repo), when(run.started)].join(" · "), refreshRun);
    header.firstElementChild.append(h("div", "run-meta", kindTag(run.type), outcome(run), run.backend ? tag(human(run.backend), "accent") : null));
    const tabNames = ["Overview", "Timeline", "Artifacts", "Audit"];
    const tabs = h("div", "tabs", tabNames.map((name) => {
      const opt = button(name, null, () => { current = name; updateDetail(); detailCard.querySelector('.tab[aria-pressed="true"]')?.focus(); }, "tab");
      opt.setAttribute("aria-pressed", String(current === name)); return opt;
    }));
    let body;
    if (current === "Timeline") {
      const checkbox = h("input", ""); checkbox.type = "checkbox"; checkbox.checked = problemsOnly;
      checkbox.addEventListener("change", () => { problemsOnly = checkbox.checked; updateDetail(); detailCard.querySelector('input[type="checkbox"]')?.focus(); });
      body = h("div", "stack", h("label", "toolbar", checkbox, "Show problems only"), timeline(detail, problemsOnly));
    } else if (current === "Artifacts") body = artifacts(detail);
    else if (current === "Audit") body = proof(detail);
    else body = overviewDetail(detail, () => load(true));
    detailCard.replaceChildren(header, tabs, h("div", "detail-body", body));
  }
  async function load(force = false) {
    if (!selected) return;
    const id = selected, revision = activeRuns().find((run) => run.id === id)?.revision;
    if (!force && request?.id === id) return;
    if (!force && detail?.summary.id === id && revision === seenRevision) return;
    if (detail?.summary.id !== id) {
      detail = null;
      detailCard.replaceChildren(statusBox("Loading run evidence…"));
    }
    request?.controller.abort();
    const controller = new AbortController(); request = { id, controller };
    try {
      const result = await api(`/api/run?id=${encodeURIComponent(id)}`, { signal: controller.signal });
      if (id !== selected || controller.signal.aborted) return;
      detail = result; seenRevision = revision; updateDetail();
    } catch (error) {
      if (controller.signal.aborted) return;
      detailCard.replaceChildren(h("div", "pad stack", statusBox(error.message, "error-box"), button("Retry run", "refresh", () => load(true))));
    } finally {
      if (request?.controller === controller) request = null;
    }
  }
  function updateList() {
    const pool = activeRuns().filter((run) => !(kind || filter.value) || run.type === (kind || filter.value));
    const term = search.value.toLowerCase().trim();
    const shown = term ? pool.filter((run) => `${run.title} ${run.repo} ${run.state}`.toLowerCase().includes(term)) : pool;
    if (!selected && shown[0]) selected = shown[0].id;
    const fingerprint = JSON.stringify([selected, shown.map((run) => [run.id, run.state])]);
    if (key !== fingerprint) {
      key = fingerprint;
      list.replaceChildren(...(shown.length ? shown.map((run) => {
        const entry = button("", null, () => {
          selected = run.id;
          const url = new URL(location.href); url.searchParams.set("run", selected); url.hash = ""; history.replaceState(null, "", url);
          updateList(); Array.from(list.querySelectorAll("button")).find((item) => item.getAttribute("aria-current") === "true")?.focus();
        }, "run-item");
        entry.setAttribute("aria-current", String(run.id === selected));
        entry.append(h("span", "item-title", run.title), h("span", "item-meta", outcome(run), when(run.started)));
        return entry;
      }) : [empty("No matching runs", "Change the repository or filter to see recorded activity.")]));
    }
    load();
  }
  search.addEventListener("input", updateList);
  filter.addEventListener("change", updateList);
  let approvalState = "";
  context.addEventListener("state", () => {
    updateList();
    const changed = `${connected}:${state.killed}:${state.publishing}`;
    if (changed !== approvalState && current === "Overview" && detail?.github_actions?.length) updateDetail();
    approvalState = changed;
  });
  context.addEventListener("connection", () => {
    if (current === "Overview" && detail?.github_actions?.length) updateDetail();
  });
  context.addEventListener("repository", () => { selected = ""; detail = null; detailCard.replaceChildren(empty("Select a run", "Choose a recorded run to inspect.")); updateList(); });
  updateList();
  return browser;
}

function issueForm() {
  const repo = h("select", ""); repo.required = true;
  const title = h("input", ""); title.required = true; title.minLength = 3; title.maxLength = 200;
  const body = h("textarea", ""); body.required = true; body.minLength = 10; body.maxLength = 20000;
  const submit = h("button", "button button-primary", icon("plus", 15), "Queue issue"); submit.type = "submit";
  const note = h("p", "inline-message"); note.setAttribute("role", "status");
  if (recorded) {
    [repo, title, body, submit].forEach(control => { control.disabled = true; });
    note.textContent = "Issue submission is available in the full local application. Explore the recorded triage below.";
    return panel("Hand over an issue", null, h("div", "pad stack", submit, note));
  }
  let sending = false;
  const form = h("form", "form-grid pad", h("label", "", "Repository", repo), h("label", "", "Issue title", title),
    h("label", "", "Context and reproduction details", body), submit, note);
  function repos() {
    const options = state?.allowed_repos || [];
    const previous = repo.value || selectedRepo;
    if ([...repo.options].map((option) => option.value).join("\n") !== options.join("\n")) {
      repo.replaceChildren(...options.map((value) => new Option(titleFor(value), value)));
    }
    if (options.includes(previous)) repo.value = previous;
    submit.disabled = sending || !options.length;
  }
  context.addEventListener("state", repos);
  context.addEventListener("repository", () => { if (selectedRepo) repo.value = selectedRepo; });
  repos();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (sending) return;
    sending = true; submit.disabled = true; note.textContent = "Queueing issue…"; note.dataset.error = "false";
    try {
      const result = await api("/api/issue", { data: { repo: repo.value, title: title.value.trim(), body: body.value.trim() } });
      title.value = ""; body.value = "";
      note.textContent = result.watcher ? "Issue queued for the watcher." : "Issue saved. Start the watcher to process it.";
      await refresh();
    } catch (error) { note.textContent = error.message; note.dataset.error = "true"; }
    finally { sending = false; repos(); }
  });
  return panel("Hand over an issue", "Submit repository context to the existing local agent queue.", form);
}

function signals() {
  const output = h("div", "telemetry");
  const queued = h("div", "telemetry");
  function update() {
    queued.replaceChildren(state.pending.length ? h("ul", "item-list", state.pending.map((item) => h("li", "record",
      h("div", "toolbar", kindTag(item.type), tag(item.active ? "Processing" : "Queued", item.active ? "sky" : "accent"),
        item.title || "Untitled event"), h("p", "muted", `Attempt ${item.attempt}`))))
      : empty("Queue is empty", "There are no pending or in-progress inbox events."));
    const eventRows = [...state.sentinel].reverse().map((item) => {
      const description = item.kind === "base_tested" ? (item.exit_code === 0 ? "Base tests passed" : "Base tests failed")
        : item.kind === "base_untested" ? item.reason || "Base tests were not run" : item.branch || item.reason;
      return h("li", "record", h("div", "toolbar", tag(human(item.kind)), h("span", "", titleFor(item.repo)), h("small", "", when(item.t))),
        description ? h("p", "muted", description) : null);
    });
    output.replaceChildren(eventRows.length ? h("ul", "item-list", eventRows)
      : empty("No watcher signals", "Watcher checks appear here as they are logged."));
  }
  context.addEventListener("state", update); update();
  return h("div", "overview-grid", panel("Event queue", null, queued), panel("Watcher signals", null, output));
}

function integrations() {
  const body = h("div", "stack");
  const reload = button("Refresh status", "refresh", load, "button button-subtle");
  function card(title, status, tone, ...details) {
    return h("article", "card pad provider-card",
      h("div", "panel-title", h("span", "provider-icon", icon("integration", 20)), h("h2", "", title)),
      tag(status, tone), ...details.map(detail => typeof detail === "string" ? h("p", "", detail) : detail));
  }
  function execution(title, evidence, explanation) {
    if (!evidence) return card(title, "No signed execution recorded", undefined, explanation);
    const verified = ["verified", "verified_tool_output"].includes(evidence.status);
    const status = evidence.http.map(code => `HTTP ${code}`).join(" · ");
    return card(title, verified ? "Recorded · verified" : `Recorded · ${human(evidence.status)}`,
      verified ? "ok" : "warn", explanation, [evidence.model, status].filter(Boolean).join(" · "),
      link(`/blast-radius?id=${encodeURIComponent(evidence.run_id)}`, "Open signed investigation", "arrow", "text-link"));
  }
  async function load() {
    reload.disabled = true;
    body.replaceChildren(statusBox("Checking the Produck router…"));
    try {
      const result = await api("/api/produck/status");
      const notices = {
        replay: "Replay is active. This workspace does not check live provider connections.",
        recorded: "Recorded execution results from signed investigations. This public workspace makes no provider calls.",
        not_configured: "A hosted Produck key has not been configured for this process.",
        paused: "Stop is active. Resume the workspace to check live connections.",
        checking: "A provider status check is already running. Refresh to see the result.",
        ok: "Router discovery completed. Connection state reflects the inspected route metadata.",
      };
      const open = link("https://agentic.tryproduck.com/dashboard", "Open Produck", "arrow", "text-link");
      open.target = "_blank"; open.rel = "noopener noreferrer";
      const managed = result.providers.github;
      const executions = result.executions || {};
      const optional = [["Sentry", result.providers.sentry], ["Vercel", result.providers.vercel]];
      body.replaceChildren(h("section", "card", cardHead("Hosted Produck router", notices[result.router] || "Provider discovery is currently unavailable.", open),
        h("div", "health-rows", rows([["Router", tag(human(result.router), result.router === "ok" ? "ok" : "warn")],
          ["Execution mode", tag(human(result.mode), "accent")], ["Hosted API key", recorded ? "Private application only" : result.configured ? "Configured" : "Not configured"]]))),
        h("div", "provider-grid",
          execution("GitHub public access", executions.github_public, "Public repository metadata and pull request listing via Produck."),
          card("GitHub managed access", "Execution unverified", "warn",
            managed.operation ? `Route metadata: ${human(managed.state)} · ${managed.operation}` : "Managed route metadata has not been checked in this session.",
            managed.error ? human(managed.error) : "Prior managed execution returned HTTP 401."),
          execution("OSV", executions.osv, "Exact-version package advisory lookups via Produck."),
          execution("NVIDIA Nemotron", executions.nvidia, "Authenticated NIM inference with evidence-citing tool output."),
          ...optional.map(([name, provider]) => card(name, "Optional", undefined,
            provider.operation ? `Route metadata: ${human(provider.state)} · ${provider.operation}` : "No live route check in this session."))));
    } catch (error) { body.replaceChildren(statusBox(error.message, "error-box")); }
    finally { reload.disabled = false; }
  }
  $("page-heading").append(reload);
  load();
  return body;
}

function investigate() {
  const body = h("div", "stack");
  const message = h("p", "inline-message"); message.setAttribute("role", "status");
  let busy = false;

  if (recorded) {
    body.append(panel("Live Investigation", "Live investigations are available in the full local application. Explore the recorded investigation below.",
      h("div", "pad stack", h("p", "The recorded demonstration shows a controlled dependency downgrade from requests 2.32.5 to 2.19.1. Live provider calls (Produck, OSV, NVIDIA) require the full local application with configured credentials."))));
    return body;
  }

  const repoInput = h("input", ""); repoInput.type = "text"; repoInput.placeholder = "owner/repo (e.g. octocat/Hello-World)";
  repoInput.maxLength = 200;
  repoInput.value = "octocat/Hello-World";
  const baseInput = h("input", ""); baseInput.type = "text"; baseInput.placeholder = "Base commit SHA (optional)";
  baseInput.maxLength = 40;
  const headInput = h("input", ""); headInput.type = "text"; headInput.placeholder = "Head commit SHA (optional)";
  headInput.maxLength = 40;
  const createBtn = button("Start Investigation", "plus", async () => {
    if (busy) return;
    const repo = repoInput.value.trim();
    if (!repo) { message.textContent = "Enter a repository slug."; return; }
    busy = true; createBtn.disabled = true; message.dataset.error = "false";
    message.textContent = "Starting investigation…";
    try {
      const result = await api("/api/investigations", { data: { repo_slug: repo, base: baseInput.value.trim() || undefined, head: headInput.value.trim() || undefined } });
      message.textContent = `Investigation started: ${result.investigation_id}`;
      loadInvestigation(result.investigation_id);
    } catch (error) { message.textContent = error.message; message.dataset.error = "true"; }
    finally { busy = false; createBtn.disabled = false; }
  }, "button button-primary");

  const investigationId = h("span", "", "");
  const statusBadge = h("span", "", "");
  const riskScore = h("span", "", "");
  const riskLevel = h("span", "", "");
  const readiness = h("span", "", "");
  const findingsList = h("ul", "item-list");
  const evidenceLinks = h("div", "toolbar");
  const pollInterval = h("span", "", "");

  let pollTimer = null;

  function loadInvestigation(id) {
    investigationId.textContent = id;
    message.textContent = "Loading investigation…";
    clearInterval(pollTimer);
    pollTimer = setInterval(async () => {
      try {
        const detail = await api(`/api/investigations/${id}`);
        statusBadge.textContent = detail.status || "unknown";
        statusBadge.dataset.status = detail.status;
        if (detail.status === "completed") {
          clearInterval(pollTimer);
          loadFindings(id);
          loadEvidence(id);
          message.textContent = "Investigation completed.";
        } else if (detail.status === "failed") {
          clearInterval(pollTimer);
          message.textContent = `Investigation failed: ${detail.error || "unknown error"}`;
        } else {
          message.textContent = `Investigation ${detail.status}…`;
        }
      } catch (error) {
        clearInterval(pollTimer);
        message.textContent = error.message;
      }
    }, 3000);
    // Initial load
    api(`/api/investigations/${id}`).then(detail => {
      statusBadge.textContent = detail.status || "unknown";
      if (detail.status === "completed") {
        clearInterval(pollTimer);
        loadFindings(id);
        loadEvidence(id);
      }
    }).catch(() => {});
  }

  function loadFindings(id) {
    api(`/api/investigations/${id}/findings`).then(f => {
      riskScore.textContent = f.risk_score ?? "—";
      riskLevel.textContent = f.risk_level ?? "—";
      readiness.textContent = f.readiness ?? "—";
      findingsList.replaceChildren(...f.findings.map(finding => h("li", "record",
        h("div", "toolbar", tag(f.severity, f.severity === "high" ? "error" : f.severity === "medium" ? "warn" : "ok"),
          h("code", "", [finding.path, finding.line].filter(Boolean).join(":"))),
        h("p", "", finding.body || "Finding recorded"))));
    }).catch(error => {
      message.textContent = `Failed to load findings: ${error.message}`;
    });
  }

  function loadEvidence(id) {
    api(`/api/investigations/${id}/evidence`).then(ev => {
      evidenceLinks.replaceChildren();
      const download = button("Download evidence JSON", "download", async () => {
        try {
          const result = await api(`/api/investigations/${id}/evidence`);
          const blob = new Blob([JSON.stringify(result, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = link(url, `evidence-${id}.json`, "download", "button button-subtle");
          a.download = `evidence-${id}.json`;
          a.click();
          URL.revokeObjectURL(url);
        } catch (error) { message.textContent = error.message; }
      });
      evidenceLinks.append(download);

      // Show external evidence
      const ext = ev.external_evidence || {};
      if (ext.operations && ext.operations.length) {
        const ops = h("ul", "item-list", ...ext.operations.map(op => h("li", "record",
          h("div", "toolbar", tag(op.status, op.status === "verified" ? "ok" : "warn"),
            h("code", "", op.operation)),
          h("p", "", `Upstream HTTP ${op.upstream_status || "—"}`))));
      }
    }).catch(error => {
      message.textContent = `Failed to load evidence: ${error.message}`;
    });
  }

  function tag(text, tone) {
    const out = h("span", "tag", text);
    if (tone) out.dataset.tone = tone;
    return out;
  }

  body.append(panel("Create Investigation",
    "Start a new Blast Radius investigation against a public repository. The investigation performs static dependency analysis, Produck read-only lookups, OSV vulnerability checks, and NVIDIA Nemotron reasoning.",
    h("div", "pad stack",
      h("div", "toolbar", h("label", "", "Repository"), repoInput),
      h("div", "toolbar", h("label", "", "Base SHA (optional)"), baseInput),
      h("div", "toolbar", h("label", "", "Head SHA (optional)"), headInput),
      h("div", "toolbar", createBtn)),
    message));

  const resultsPanel = panel("Investigation Results",
    h("div", "pad stack",
      h("div", "toolbar", h("strong", "Investigation ID:"), investigationId, h("strong", "Status:"), statusBadge),
      h("div", "toolbar", h("strong", "Risk Score:"), riskScore, h("strong", "Level:"), riskLevel, h("strong", "Readiness:"), readiness),
      h("strong", "Findings:"), findingsList,
      h("strong", "Evidence:"), evidenceLinks)));
  body.append(resultsPanel);

  return body;
}
function settings() {
  const body = h("div", "stack");
  const message = h("p", "inline-message"); message.setAttribute("role", "status");
  let busy = false;
  const stop = button("Stop execution", "stop", () => control("/api/kill"), "button button-danger");
  const resume = button("Resume execution", "check", () => control("/api/resume"), "button button-primary");
  const execution = h("div", "pad stack", h("div", "toolbar", stop, resume), message);
  const runtime = h("div", "health-rows");
  const settingsContent = h("div", "overview-grid", panel("Execution controls",
    recorded ? "Stop, Resume and GitHub publishing are available in the full local application." :
      "Stop cancels work in the current epoch. Resume allows new work.", execution), panel("Workspace configuration",
    recorded ? "Recorded demonstration · no public agent runtime." : "Current settings reported by the running process.", runtime));
  const credits = link("https://github.com/TushxrTxndon/prOwl", "Upstream prOwl repository", "arrow", "text-link");
  body.append(settingsContent, panel("About this workspace", "MergeMind AI incorporates prOwl under the MIT license. Agentware Trap Pack fixtures retain their CC BY 4.0 attribution.",
    h("div", "pad toolbar", credits, link("/Inter-OFL.txt", "Inter font license", "file", "text-link"))));

  // API key configuration for cloud API access
  const apiKeyInput = h("input", ""); apiKeyInput.type = "password"; apiKeyInput.placeholder = "Enter cloud API key";
  apiKeyInput.maxLength = 200;
  const saveKey = button("Save API key", "check", () => {
    const key = apiKeyInput.value.trim();
    if (!key) { message.textContent = "Enter an API key."; return; }
    try { localStorage.setItem("mm-api-key", key); } catch { message.textContent = "Local storage unavailable."; return; }
    location.reload();
  }, "button button-primary");
  const clearKey = button("Clear API key", "stop", () => {
    try { localStorage.removeItem("mm-api-key"); } catch {}
    apiKeyInput.value = "";
    location.reload();
  }, "button button-danger");
  const hasKey = !!localStorage.getItem("mm-api-key");
  const keyPanel = panel("Cloud API authentication",
    recorded ? "API key configuration is available in the full local application." :
      "Enter the cloud API key to authenticate with the Render backend. The key is stored in browser localStorage only and is never transmitted to any third party.",
    h("div", "pad stack",
      h("div", "toolbar", apiKeyInput, hasKey ? clearKey : saveKey),
      hasKey ? h("p", "inline-message", "API key is configured. Reload the page to apply changes.") :
        h("p", "inline-message", "No API key configured. Investigation creation and other authenticated endpoints will be unavailable.")
    ));
  body.append(keyPanel);

  async function control(path) {
    if (busy) return;
    busy = true; update(); message.dataset.error = "false";
    message.textContent = path.endsWith("/kill") ? "Stopping work…" : "Resuming execution…";
    try {
      const response = await api(path, { data: {} });
      message.textContent = response.killed ? "Stop engaged." : "Workspace resumed.";
      await refresh();
    } catch (error) { message.textContent = error.message; message.dataset.error = "true"; }
    finally { busy = false; update(); }
  }
  function update() {
    stop.disabled = recorded || busy || state.killed; resume.disabled = recorded || busy || !state.killed;
    runtime.replaceChildren(rows([["Execution", recorded ? "Recorded only" : tag(state.killed ? "Stopped" : "Enabled", state.killed ? "error" : "ok")],
      ["Current epoch", recorded ? "Private application only" : state.epoch], ["Watcher", state.watcher.alive ? "Online" : "Offline"],
      ["Watched repositories", state.allowed_repos.length],
      ["GitHub publication", state.publishing ? state.approval_required ? "Requires approval" : "Enabled" : "Dry run"],
      ...(state.stop_reason ? [["Stop reason", state.stop_reason]] : [])]));
  }
  context.addEventListener("state", update); update();
  return body;
}

let initialized = false;
const connectionAlert = h("div", "error-box");
connectionAlert.hidden = true;
content.before(connectionAlert);
function initialize() {
  if (initialized) {
    if (route === "/" || route === "/repositories") renderSummary();
    return;
  }
  initialized = true;
  content.setAttribute("aria-busy", "false");
  if (route === "/" || route === "/repositories") renderSummary();
  else if (route === "/integrations") content.replaceChildren(integrations());
  else if (route === "/settings") content.replaceChildren(settings());
  else if (route === "/activity") content.replaceChildren(h("div", "stack", runBrowser(), signals()));
  else if (route === "/issue-triage") content.replaceChildren(h("div", "stack", issueForm(), runBrowser("issue")));
  else if (route === "/investigate") content.replaceChildren(investigate());
  else content.replaceChildren(runBrowser(route === "/pull-requests" ? "pull_request" : route === "/ci-repair" ? "ci_failure" : null));
}
let lastSummary = "";
function renderSummary() {
  const fingerprint = JSON.stringify([selectedRepo, state.killed, state.watcher.alive, state.publishing, state.approval_required,
    state.allowed_repos, state.pending.length, activeRuns().map((run) => [run.id, run.revision, run.state])]);
  if (fingerprint === lastSummary) return;
  lastSummary = fingerprint;
  content.replaceChildren(route === "/" ? overview() : repositories());
}
context.addEventListener("state", () => { connected = true; connectionAlert.hidden = true; initialize(); });
context.addEventListener("repository", () => { if (state && (route === "/" || route === "/repositories")) renderSummary(); });
context.addEventListener("connection", (event) => {
  connected = false;
  connectionAlert.hidden = false;
  connectionAlert.replaceChildren(h("p", "", `Workspace connection interrupted. ${event.detail}`),
    button("Retry", "refresh", () => refresh().catch(() => {})));
  if (!initialized) { content.setAttribute("aria-busy", "false"); content.replaceChildren(empty("Workspace unavailable", "Reconnect to the local MergeMind dashboard.")); }
});
const earlierRun = new URLSearchParams(location.hash.slice(1)).get("run");
if (route === "/" && earlierRun) location.replace("/activity?run=" + encodeURIComponent(earlierRun));
if (state) initialize();
