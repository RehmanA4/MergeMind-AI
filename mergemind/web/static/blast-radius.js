import { api, button, context, h, icon, link, recorded, selectedRepo } from "./shell.js";

const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="prowl-token"]').content;
const svgNS = "http://www.w3.org/2000/svg";
let report;
let active = false;
let reportRequest = 0;
let chosenPath;
let scale = 1;
let dimensions = [205, 150];
const scroll = $("graph-scroll");
const zoomValue = h("output", "", "100%");
$("empty-icon").append(icon("graph", 24));
$("export").prepend(icon("download", 15));

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function list(parent, values, empty = "None recorded") {
  parent.replaceChildren(...(values.length ? values : [empty]).map((value) => element("li", value)));
}

function recordFor(records, key) {
  return records && Object.hasOwn(records, key) ? records[key] : [];
}

function inspect(path, snapshot) {
  const panel = $("node");
  const depth = snapshot.distance[path] ?? 0;
  const impact = element("span", ["Changed file", "Direct impact"][depth] || "Transitive impact");
  impact.className = "tag";
  impact.dataset.tone = depth === 0 ? "accent" : depth === 1 ? "sky" : "";
  panel.replaceChildren(element("h2", "Evidence inspector"), impact, element("code", path));
  const chain = recordFor(snapshot.paths, path);
  if (chain.length) panel.append(element("p", `Shortest import path: ${chain.join(" → ")}`));
  const upstream = Object.entries(snapshot.dependency_paths || {})
    .filter(([, dependencyPath]) => dependencyPath.length > 1 && dependencyPath[0] === path)
    .map(([, dependencyPath]) => dependencyPath.join(" → "));
  const related = snapshot.dependencies.filter((edge) => edge.importer === path || edge.dependency === path);
  const tests = [...report.verification.pytest_paths, ...report.verification.javascript_test_paths];
  const importers = new Map();
  for (const edge of snapshot.dependencies) {
    if (!importers.has(edge.dependency)) importers.set(edge.dependency, new Set());
    importers.get(edge.dependency).add(edge.importer);
  }
  const reached = new Set([path]);
  const pending = [path];
  for (const current of pending) {
    for (const importer of importers.get(current) || []) {
      if (!reached.has(importer)) {
        reached.add(importer);
        pending.push(importer);
      }
    }
  }
  const groups = [
    ["Pinned source excerpts", recordFor(snapshot.source_excerpts, path).map((row) => `${row.line}  ${row.text}`)],
    ["Import evidence", related.map((edge) => `${edge.importer}:${edge.line} → ${edge.dependency}`)],
    ["Changed symbols", recordFor(report.symbols, path).map((symbol) =>
      `${symbol.kind} ${symbol.symbol} · ${symbol.status} · base ${symbol.base_line ?? "—"} / head ${symbol.head_line ?? "—"}`)],
    ["Affected tests", tests.filter((test) => reached.has(test))],
    ["Reachable dependencies", upstream],
  ];
  for (const [title, values] of groups) {
    const rows = document.createElement("ul");
    list(rows, values);
    if (title === "Pinned source excerpts") {
      for (const row of rows.children) row.className = "source-row";
    }
    const section = h("details", "record", h("summary", "", `${title} · ${values.length}`), rows);
    section.open = title === "Pinned source excerpts" || title === "Import evidence" || title === "Affected tests";
    panel.append(section);
  }
}

function category(depth) {
  return depth === 0 ? "changed" : depth === 1 ? "direct" : "transitive";
}

function zoomTo(value, atX = scroll.clientWidth / 2, atY = scroll.clientHeight / 2) {
  const old = scale;
  const left = scroll.scrollLeft, top = scroll.scrollTop;
  scale = Math.max(.4, Math.min(2, value));
  const [width, height] = dimensions;
  $("graph-canvas").style.width = `${Math.ceil(width * scale)}px`;
  $("graph-canvas").style.height = `${Math.ceil(height * scale)}px`;
  $("graph").style.transform = `scale(${scale})`;
  scroll.scrollLeft = (left + atX) * scale / old - atX;
  scroll.scrollTop = (top + atY) * scale / old - atY;
  zoomValue.textContent = `${Math.round(scale * 100)}%`;
}

function iconControl(name, graphic, callback) {
  const control = button("", graphic, callback, "icon-button");
  control.title = name;
  control.setAttribute("aria-label", name);
  return control;
}

$("zoom-controls").append(
  iconControl("Zoom out", "minus", () => zoomTo(scale - .15)),
  zoomValue,
  iconControl("Zoom in", "plus", () => zoomTo(scale + .15)),
  iconControl("Fit graph", "fit", () => {
    zoomTo(Math.min(1, scroll.clientWidth / dimensions[0], scroll.clientHeight / dimensions[1]), 0, 0);
    scroll.scrollTo(0, 0);
  }));

scroll.addEventListener("wheel", (event) => {
  if (!event.shiftKey && !event.ctrlKey) return;
  event.preventDefault();
  const rect = scroll.getBoundingClientRect();
  zoomTo(scale * (event.deltaY > 0 ? .88 : 1.14), event.clientX - rect.left, event.clientY - rect.top);
}, { passive: false });
let drag;
scroll.addEventListener("pointerdown", (event) => {
  if (event.pointerType !== "mouse" || event.button !== 0 || event.target.closest("button")) return;
  drag = [event.pointerId, event.clientX, event.clientY, scroll.scrollLeft, scroll.scrollTop];
  scroll.setPointerCapture(event.pointerId);
  scroll.classList.add("panning");
});
scroll.addEventListener("pointermove", (event) => {
  if (!drag || drag[0] !== event.pointerId) return;
  scroll.scrollLeft = drag[3] + drag[1] - event.clientX;
  scroll.scrollTop = drag[4] + drag[2] - event.clientY;
});
scroll.addEventListener("lostpointercapture", () => { drag = null; scroll.classList.remove("panning"); });
scroll.addEventListener("keydown", (event) => {
  if (event.target !== scroll) return;
  const directions = { ArrowLeft: [-80, 0], ArrowRight: [80, 0], ArrowUp: [0, -80], ArrowDown: [0, 80] };
  if (directions[event.key]) { event.preventDefault(); scroll.scrollBy(...directions[event.key]); }
  if (event.key === "+" || event.key === "=") { event.preventDefault(); zoomTo(scale + .15); }
  if (event.key === "-") { event.preventDefault(); zoomTo(scale - .15); }
});

function renderGraph() {
  const side = $("snapshot").value;
  const snapshot = report.snapshots[side];
  const graph = $("graph");
  const distances = new Map(Object.entries(snapshot.distance));
  const omittedStatus = side === "head" ? "D" : "A";
  for (const [path, status] of Object.entries(report.changed)) {
    if (!distances.has(path) && status !== omittedStatus) distances.set(path, 0);
  }
  const ordered = [...distances].sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0]));
  const search = $("node-filter").value.trim().toLowerCase();
  const impact = $("impact-filter").value;
  const matches = ordered.filter(([path, depth]) => (!impact || impact === category(depth)) && path.toLowerCase().includes(search));
  const positions = new Map();
  const rows = [0, 0, 0, 0, 0];
  const plotted = matches.slice(0, 160);
  for (const [path, depth] of plotted) {
    const column = impact ? 0 : Math.min(depth, rows.length - 1);
    positions.set(path, [16 + column * 198, 18 + rows[column]++ * 56]);
  }
  const width = Math.max(205, ...[...positions.values()].map(([x]) => x + 190));
  const height = Math.max(150, ...[...positions.values()].map(([, y]) => y + 60));
  graph.style.width = `${width}px`;
  graph.style.height = `${height}px`;
  dimensions = [width, height];
  const edges = document.createElementNS(svgNS, "svg");
  edges.setAttribute("width", width);
  edges.setAttribute("height", height);
  edges.setAttribute("aria-hidden", "true");
  const drawn = new Set();
  for (const edge of snapshot.imports) {
    if (!positions.has(edge.importer) || !positions.has(edge.dependency)) continue;
    const pair = JSON.stringify([edge.importer, edge.dependency]);
    if (drawn.has(pair)) continue;
    drawn.add(pair);
    const [x1, y1] = positions.get(edge.importer);
    const [x2, y2] = positions.get(edge.dependency);
    const link = document.createElementNS(svgNS, "path");
    link.setAttribute("d", `M${x1},${y1 + 20} C${x1 - 22},${y1 + 20} ${x2 + 190},${y2 + 20} ${x2 + 169},${y2 + 20}`);
    link.setAttribute("stroke", distances.get(edge.importer) > 1 ? "#777297" : "#6979b3");
    link.setAttribute("stroke-width", "1.5");
    link.setAttribute("fill", "none");
    edges.append(link);
  }
  graph.replaceChildren(edges);
  if (!plotted.length) graph.append(element("p", ordered.length ? "No nodes match the filters." : "No visible source changes in this snapshot."));
  const buttons = new Map();
  for (const [path, depth] of plotted) {
    const [x, y] = positions.get(path);
    const button = h("button", "graph-node", icon("file", 14), h("span", "", path.split("/").at(-1)));
    button.type = "button";
    button.title = path;
    button.setAttribute("aria-label", path);
    button.setAttribute("aria-pressed", "false");
    button.dataset.impact = category(depth);
    button.style.left = `${x}px`;
    button.style.top = `${y}px`;
    button.addEventListener("click", () => {
      chosenPath = path;
      for (const other of buttons.values()) other.setAttribute("aria-pressed", String(other === button));
      inspect(path, snapshot);
    });
    buttons.set(path, button);
    graph.append(button);
  }
  $("coverage").textContent = `${plotted.length} of ${ordered.length} nodes · ${snapshot.coverage.parsed} files parsed · ${snapshot.coverage.skipped} skipped`
    + (matches.length > plotted.length ? " · export for all matching nodes" : "");
  $("node").replaceChildren(element("h2", "Evidence inspector"), element("p", "Select a node to inspect it."));
  if (buttons.size) (buttons.get(chosenPath) || buttons.values().next().value).click();
  zoomTo(scale, 0, 0);
}

function storedValue(value) {
  if (!value) return "Not recorded";
  return String(value).replaceAll("_", " ").replace(/^[a-z]/, (letter) => letter.toUpperCase());
}

function renderSecurity(outer) {
  const dimensions = outer.dependencies?.changes || [];
  const security = outer.security || { status: "not_requested", lookups: [], advisories: [] };
  const badge = $("security-status");
  badge.textContent = storedValue(security.status);
  badge.dataset.tone = security.status === "verified" ? "ok" : security.status === "partial" ? "warn" : "accent";
  const explanatory = h("p", "muted", dimensions.length
    ? "OSV confirms matches for package versions. Import paths indicate potential application impact."
    : "No dependency changes were identified in supported manifests for this report.");
  const rows = dimensions.map((item) => {
    const paths = Object.values(item.head_impact?.paths || {}).map((chain) => chain.join(" → "));
    const tests = item.head_impact?.tests || [];
    const badge = h("span", "tag", storedValue(item.security_coverage || "unchecked"));
    const summary = h("summary", "", `${item.ecosystem} · ${item.name} · ${item.base.join(", ") || "No exact base version"} → ${item.head.join(", ") || "No exact head version"}`);
    return h("details", "record", summary, h("p", "muted", item.manifests.join(", ")), badge,
      h("p", "", paths.length ? "Potential import paths" : "No application import path traced."),
      paths.length ? h("ul", "item-list", paths.map((path) => h("li", "", path))) : null,
      tests.length ? h("p", "", "Candidate tests · " + tests.join(", ")) : null);
  });
  const findings = security.advisories.map((finding) => {
    const details = [...finding.head.map((row) => ["Head", row]), ...finding.base.map((row) => ["Base", row])];
    return h("article", "record", h("div", "toolbar", h("strong", "", finding.id), h("span", "tag", storedValue(finding.status)),
      h("span", "", finding.package)), h("p", "muted", "Application impact · " + storedValue(finding.application_impact)),
      ...details.map(([side, row]) => h("p", "", `${side} ${row.affected_version} · ${row.severity || row.vectors?.[0] || "Severity unavailable"} · ${row.fixed_versions.length ? "Evaluate reported fixed versions " + row.fixed_versions.join(", ") : "No fixed version returned"} · Evidence ${row.evidence_id}`)));
  });
  $("security-content").replaceChildren(explanatory, ...findings, ...rows, dimensions.length && !findings.length
    ? h("p", "muted", security.status === "verified" ? "No advisories were returned for the checked versions." : "No confirmed advisory yet. Coverage is incomplete.") : null);
  const timeline = [...(outer.external_evidence.operations || []), ...security.lookups];
  $("provider-timeline").replaceChildren(...(timeline.length ? timeline.map((row) => h("article", "record",
    h("div", "toolbar", h("strong", "", row.operation), h("span", "tag", storedValue(row.status))),
    h("p", "", [row.evidence_id, row.package && `${row.package}@${row.version}`, row.upstream_status && "HTTP " + row.upstream_status,
      row.duration_ms != null && row.duration_ms + " ms", row.error?.code].filter(Boolean).join(" · ")),
    row.matching_pull_numbers?.length ? h("p", "", "Matched PRs · " + row.matching_pull_numbers.join(", ")) : null,
    row.request_ids?.length ? h("p", "muted", "Request IDs · " + row.request_ids.join(" · ")) : null,
    row.references?.length ? h("p", "muted", row.references.join(" · ")) : null))
    : [h("p", "muted", "No external provider requests in this investigation.")]));
  const model = outer.model_reasoning || {};
  $("model-reasoning").replaceChildren(h("div", "toolbar", h("span", "tag", storedValue(model.status || "not_requested")),
    h("span", "muted", [model.served_model || model.requested_model, model.http_status && "HTTP " + model.http_status,
      model.request_id].filter(Boolean).join(" · "))), ...(model.findings || []).map((item) => h("div", "record",
    h("p", "", item.recommendation), h("p", "muted", "Evidence · " + item.evidence_id))));
}

function render() {
  const { risk, readiness, verification, comparison, external_evidence: external, local_evidence: local } = report;
  $("results").hidden = false;
  $("blast-empty").hidden = true;
  $("export").hidden = false;
  $("risk").textContent = `${risk.level[0].toUpperCase()}${risk.level.slice(1)} impact · ${risk.score}/100`;
  $("risk-meter").value = risk.score;
  $("risk-meter").dataset.level = risk.level;
  $("readiness-state").textContent = readiness.status.replaceAll("_", " ").replace(/^[a-z]/, (letter) => letter.toUpperCase());
  $("readiness").textContent = readiness.reason;
  const badge = element("span", recorded && report.mode === "live" ? "Recorded live" :
    report.mode[0].toUpperCase() + report.mode.slice(1));
  badge.className = "tag"; badge.dataset.tone = report.mode === "live" ? "ok" : "accent";
  const coverage = element("span", external.status === "partial" ? "Partial external evidence"
    : external.status === "verified" ? "Verified external evidence" : "Local evidence");
  coverage.className = "tag";
  if (external.status === "partial") coverage.dataset.tone = "warn";
  $("modes").replaceChildren(badge, coverage);
  $("mode").textContent = `${report.duration_ms.toLocaleString()} ms · ${external.status === "not_requested" ? "No external reads" : external.status.replaceAll("_", " ")}`;
  list($("files"), Object.entries(report.changed).map(([path, code]) => `${{ A: "Added", M: "Modified", D: "Deleted" }[code] || code} · ${path} · ${recordFor(report.symbols, path).length} symbols`));
  if (risk.factors.length) {
    $("factors").replaceChildren(...risk.factors.map((item) => {
      const bar = h("progress", "risk-factor-meter");
      bar.max = 100; bar.value = item.points; bar.setAttribute("aria-label", item.reason + " score contribution");
      return h("li", "", h("div", "risk-factor-heading", h("strong", "", item.reason), h("span", "", `+${item.points}`)),
        bar, item.paths.length ? h("p", "", item.paths.join(", ")) : null);
    }));
  } else list($("factors"), []);
  list($("tests"), [...verification.pytest_paths.map((path) => `pytest · ${path}`),
    ...verification.javascript_test_paths.map((path) => `Repository JS/TS runner · ${path}`)], verification.fallback);
  list($("comparison"), [
    ...comparison.added_edges.map((pair) => `Added import · ${pair.join(" → ")}`),
    ...comparison.removed_edges.map((pair) => `Removed import · ${pair.join(" → ")}`),
    ...comparison.introduced_cycles.map((cycle) => `New cycle members · ${cycle.join(", ")}`),
    ...(comparison.resolved_cycles || []).map((cycle) => `Resolved cycle members · ${cycle.join(", ")}`),
    ...comparison.newly_affected.map((path) => `Newly affected · ${path}`),
    ...comparison.no_longer_affected.map((path) => `No longer affected · ${path}`),
  ]);
  list($("evidence"), [
    `Pinned base ${report.base}`, `Pinned head ${report.head}`,
    `Local review · ${local.status}${local.review_mode ? ` · ${local.review_mode}` : ""}${local.run_id ? ` · ${local.run_id}` : ""}`,
    ...Object.entries(local.tests || {}).map(([side, tests]) => `${side} tests · exit ${tests.exit_code} · ${tests.reported_test_count} reported`),
    ...((external.operations || []).map((op) => `${op.operation} · ${op.status}${op.upstream_status ? ` · HTTP ${op.upstream_status}` : ""}${op.error ? ` · ${op.error.code}` : ""}`)),
    ...(external.missing || []),
    ...report.plan.map((step) => step.replaceAll("_", " ")),
    ...report.limitations,
  ]);
  renderSecurity(report);
  renderGraph();
}

async function start(data) {
  if (active || recorded) return;
  active = true;
  reportRequest++;
  $("status").textContent = "Investigating pinned snapshots…";
  const buttons = [...document.querySelectorAll("[data-scenario]"), $("investigate")];
  for (const button of buttons) button.disabled = true;
  try {
    report = await api("/api/blast-radius", { data });
    const option = element("option", `${new Date().toLocaleString()} · ${report.investigation_id.slice(6, 14)}`);
    option.value = report.investigation_id;
    $("recent").append(option);
    $("recent").value = report.investigation_id;
    $("snapshot").value = "head";
    chosenPath = null;
    scale = 1;
    render();
    $("setup").open = false;
    $("status").textContent = "Investigation complete. The signed report is available.";
  } catch (error) {
    $("status").textContent = error.message;
  } finally {
    for (const button of buttons) button.disabled = false;
    active = false;
  }
}

for (const button of document.querySelectorAll("[data-scenario]")) {
  button.addEventListener("click", () => {
    const scenario = button.dataset.scenario;
    start({ scenario, live_security: scenario === "security" && $("live-security").checked,
      public_github: scenario === "security" ? $("github").value.trim() : "" });
  });
}
$("request").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!$("repository").value) return;
  start({ repository: Number($("repository").value), base: $("base").value, head: $("head").value,
    review_run: $("review").value.trim(), public_github: $("github").value.trim(), live_security: $("live-security").checked });
});
$("snapshot").addEventListener("change", renderGraph);
$("impact-filter").addEventListener("change", renderGraph);
$("node-filter").addEventListener("input", renderGraph);
$("show-investigation").addEventListener("click", () => {
  $("setup").open = true;
  $("setup").querySelector("summary").focus();
});
$("export").addEventListener("click", async () => {
  if (recorded) {
    const receipt = link("/evidence.json", "");
    receipt.download = "evidence.json";
    receipt.click();
    return;
  }
  try {
    const id = report.investigation_id;
    const response = await fetch(`/api/blast-radius/export?id=${encodeURIComponent(id)}`, {
      headers: { "X-Prowl-Token": token },
    });
    if (!response.ok) throw new Error((await response.json()).error || "Export failed.");
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `${id}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (error) { $("status").textContent = error.message; }
});
async function openReport(id) {
  if (!id || active) return;
  const request = ++reportRequest;
  $("status").textContent = recorded ? "Loading recorded investigation…" : "Verifying saved investigation…";
  try {
    const loaded = await api(`/api/blast-radius/export?id=${encodeURIComponent(id)}`);
    if (request !== reportRequest) return;
    report = loaded;
    $("setup").open = false;
    $("snapshot").value = "head";
    chosenPath = null;
    scale = 1;
    render();
    $("status").textContent = recorded ? "Recorded assessment. No live execution." : "Opened a verified investigation report.";
  } catch (error) { if (request === reportRequest) $("status").textContent = error.message; }
}
$("recent").addEventListener("change", () => openReport($("recent").value));

function pickContext() {
  for (const option of $("repository").options) {
    if (option.value && option.dataset.name === selectedRepo.replaceAll("\\", "/").split("/").at(-1)) {
      $("repository").value = option.value;
      return;
    }
  }
}
context.addEventListener("repository", pickContext);
api("/api/blast-radius/options").then(({ repositories, recent, comparison }) => {
  const initial = element("option", repositories.length ? "Select a repository" : "No watched repository");
  initial.value = "";
  $("repository").replaceChildren(initial);
  repositories.forEach((name, index) => {
    const option = element("option", name);
    option.value = index;
    option.dataset.name = name;
    $("repository").append(option);
  });
  for (const item of recent || []) {
    const option = element("option", item.label || `${new Date(item.updated * 1000).toLocaleString()} · ${item.id.slice(6, 14)}`);
    option.value = item.id;
    $("recent").append(option);
  }
  if (recorded) {
    $("setup").hidden = true;
    $("show-investigation").disabled = true;
    $("show-investigation").title = "New investigations require the full local application.";
    $("export").textContent = "Download signed evidence";
    const downloads = [["/evidence.json.sig", "Detached signature"], ["/allowed-signers.txt", "Public verification key"]]
      .map(([url, title]) => { const item = link(url, title, "download", "button button-subtle"); item.download = ""; return item; });
    $("setup").after(h("section", "card pad stack", h("h2", "", "Recorded risk comparison"),
      h("p", "", `${comparison.local}/100 local · ${comparison.live}/100 recorded with live evidence`),
      h("p", "muted", "New investigations and provider calls are available in the full local application."),
      h("div", "toolbar", downloads)));
  }
  const linked = new URLSearchParams(location.search).get("id") || (recorded ? recent[0]?.id : null);
  pickContext();
  if (linked) { $("recent").value = linked; openReport(linked); }
}).catch((error) => { $("status").textContent = error.message; });
