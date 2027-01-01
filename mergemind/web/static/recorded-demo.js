"use strict";
const element = id => document.getElementById(id);
const label = value => value.replaceAll("_", " ");
const add = (parent, tag, text, className) => {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  parent.append(item);
  return item;
};

function assessment(parent, title, result) {
  const card = add(parent, "article", "", "risk-card");
  add(card, "h2", title);
  if (!result) { add(card, "p", "No live assessment was recorded."); return; }
  add(card, "strong", `${result.risk_score}/100`);
  const bar = add(card, "progress", String(result.risk_score));
  bar.max = 100;
  bar.value = result.risk_score;
  bar.setAttribute("aria-label", `${title} risk score`);
  add(card, "p", `${label(result.readiness)} · ${label(result.external_coverage)} external coverage`);
}

function drawGraph(result) {
  const graph = element("graph");
  const inspector = element("inspector");
  graph.replaceChildren();
  inspector.replaceChildren();
  const longest = [...result.dependency_paths].sort((a, b) => b.length - a.length)[0];
  if (!longest) {
    add(graph, "p", "No affected import path was recorded.");
    return;
  }
  const path = ["requests", ...longest.slice().reverse()];
  const nodes = [];
  function inspect(index) {
    nodes.forEach((node, current) => node.setAttribute("aria-pressed", String(current === index)));
    inspector.replaceChildren();
    add(inspector, "h3", path[index]);
    if (index === 0) {
      add(inspector, "p", "Changed dependency · 2.32.5 → 2.19.1");
      add(inspector, "p", `${result.advisories.length} advisories in this assessment.`);
    } else {
      add(inspector, "p", result.candidate_tests.includes(path[index]) ? "Candidate regression test" : "Potential source impact");
      add(inspector, "p", path.slice(0, index + 1).reverse().join(" → "));
    }
  }
  path.forEach((name, index) => {
    if (index) add(graph, "span", index === 1 ? "↑ imports changed dependency" : "↑ imports affected source", "edge");
    const node = add(graph, "button", name, "node");
    node.type = "button";
    node.addEventListener("click", () => inspect(index));
    nodes.push(node);
  });
  inspect(0);
}

async function show() {
  const response = await fetch("evidence.json");
  if (!response.ok) throw Error("Evidence could not be loaded");
  const data = await response.json();
  assessment(element("risk"), "Local assessment", data.local);
  assessment(element("risk"), "Recorded live assessment", data.live);
  const select = element("assessment");
  select.value = data.live ? "live" : "local";
  select.options[0].disabled = !data.live;
  select.disabled = !data.live;
  select.addEventListener("change", () => drawGraph(data[select.value]));
  drawGraph(data[select.value]);
  const advisories = element("advisories");
  const providers = element("providers");
  if (data.live?.advisories.length) {
    for (const entry of data.live.advisories) add(advisories, "li", `${entry.id} · ${label(entry.comparison)}`);
  } else add(advisories, "li", "No live advisories included in this recording.");
  for (const row of data.live?.operations || []) {
    add(providers, "li", `${row.operation} · ${row.upstream_http ? "HTTP " + row.upstream_http : "no upstream HTTP response"} · ${label(row.status)}`);
  }
  if (data.live?.model) {
    add(providers, "li", `${data.live.model} · ${data.live.model_http ? "HTTP " + data.live.model_http + " · " : ""}${label(data.live.model_status)}`);
  }
  if (data.detached_signature) {
    for (const id of ["signature", "signers", "verify"]) element(id).hidden = false;
  }
  element("load").hidden = true;
}
show().catch(() => { element("load").textContent = "The recorded evidence could not be displayed. The evidence file remains available below."; });
