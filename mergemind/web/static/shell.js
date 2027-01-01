const NS = "http://www.w3.org/2000/svg";
const shapes = {
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M14 14h7v7h-7z M3 14h7v7H3z",
  repo: "M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  pull: "M6 6v12m12 0v-5a5 5 0 0 0-5-5h-2m0 0 3-3m-3 3 3 3 M6 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z M18 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z",
  ci: "M7 7h10M7 12h6M7 17h4m4-1 2 2 4-4M5 3h14v8M5 3v18h10",
  issue: "M20 11a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 14-5Z M12 8v4m0 3h.01",
  graph: "M12 3v5m-6 8v-3h12v3M9 8h6v4H9z M3 16h6v5H3z M15 16h6v5h-6z",
  activity: "M3 12h4l3-7 4 14 3-7h4",
  evidence: "M12 22s7-3 7-9V5l-7-3-7 3v8c0 6 7 9 7 9Z m-3-10 2 2 4-4",
  integration: "M8 3v4m8-4v4M5 7h14v3a7 7 0 0 1-14 0zM12 17v4",
  settings: "M4 7h16M4 17h16M9 4v6m6 4v6",
  demo: "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z M10 8l6 4-6 4z",
  panel: "M3 5h18v14H3z M9 5v14",
  chevron: "m9 18 6-6-6-6",
  down: "m6 9 6 6 6-6",
  arrow: "M5 12h14m-6-6 6 6-6 6",
  refresh: "M20 11a8 8 0 0 0-14-5L3 9m0-5v5h5m-4 4a8 8 0 0 0 14 5l3-3m0 5v-5h-5",
  search: "M15 15l5 5M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Z",
  clock: "M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  check: "m5 12 5 5L20 7",
  file: "M6 3h8l4 4v14H6z m8 0v5h4M9 12h6m-6 4h6",
  download: "M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4",
  stop: "M7 7h10v10H7z",
  investigate: "M9 19v-6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2a2 2 0 0 0 2-2z M9 12l2 2 4-4",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  fit: "M9 4H4v5m11-5h5v5m0 6v5h-5m-6 0H4v-5",
  close: "m6 6 12 12M6 18 18 6",
};

export const pages = {
  "/": ["Overview", "overview"], "/repositories": ["Repositories", "repo"],
  "/pull-requests": ["Pull requests", "pull"], "/ci-repair": ["CI repair", "ci"],
  "/issue-triage": ["Issue triage", "issue"], "/blast-radius": ["Blast radius", "graph"],
  "/activity": ["Agent activity", "activity"], "/evidence": ["Evidence", "evidence"],
  "/integrations": ["Integrations", "integration"], "/settings": ["Settings", "settings"],
  "/walkthrough": ["Walkthrough", "demo"], "/investigate": ["Live Investigation", "investigate"],
};

export function icon(name, size = 18) {
  const svg = document.createElementNS(NS, "svg");
  for (const [key, value] of Object.entries({ width: size, height: size, viewBox: "0 0 24 24", fill: "none",
    stroke: "currentColor", "stroke-width": "1.65", "stroke-linecap": "round", "stroke-linejoin": "round",
    "aria-hidden": "true" })) svg.setAttribute(key, value);
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", shapes[name] || shapes.activity);
  svg.append(path);
  return svg;
}

export function h(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

export function button(label, graphic, handler, cls = "button") {
  const node = h("button", cls, graphic ? icon(graphic, 16) : null, label);
  node.type = "button";
  if (handler) node.addEventListener("click", handler);
  return node;
}

export function link(url, label, graphic, cls = "") {
  const node = h("a", cls, graphic ? icon(graphic, 16) : null, label);
  node.href = url;
  return node;
}

export const recorded = !!document.querySelector('meta[name="mergemind-recorded"]');
export const cloud = recorded && !!document.querySelector('meta[name="mergemind-cloud"]');
const pathname = location.pathname.replace(/\/$/, "").replace(/\.html$/, "");
export const route = pathname === "/index" || !pathname ? "/" : pathname;
const token = document.querySelector('meta[name="prowl-token"]')?.content;
function recordedPath(path) {
  const url = new URL(path, location.origin);
  const files = { "/api/state": "state", "/api/produck/status": "integrations", "/api/blast-radius/options": "investigations" };
  if (Object.hasOwn(files, url.pathname)) return `/data/${files[url.pathname]}.json`;
  const id = url.searchParams.get("id");
  if (!id || !/^[\w-]{1,128}$/.test(id)) throw new Error("Recorded evidence is unavailable.");
  if (url.pathname === "/api/run") return `/data/runs/${id}.json`;
  if (url.pathname === "/api/blast-radius/export") return `/data/investigations/${id}.json`;
  throw new Error("Available in the full local application.");
}

export async function api(path, { data, signal } = {}) {
  if (recorded) {
    if (data !== undefined) throw new Error("Available in the full local application.");
    const response = await fetch(recordedPath(path), { signal });
    if (!response.ok) throw new Error("Recorded evidence is unavailable.");
    return response.json();
  }
  const headers = { Accept: "application/json" };
  if (token) headers["X-Prowl-Token"] = token;
  if (data !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method: data !== undefined ? "POST" : "GET", headers,
    body: data !== undefined ? JSON.stringify(data) : undefined, signal, cache: "no-store" });
  if (res.ok) return res.json();
  const error = await res.json().catch(() => ({}));
  throw new Error(error.error || `Request failed (HTTP ${res.status}).`);
}

export async function cloudApi(path, {create = false, signal} = {}) {
  if (!cloud || !/^\/api\/(?:health|capabilities|investigations(?:\/blast-[a-f0-9]{32}(?:\/(?:findings|evidence))?)?)$/.test(path)
      || (create && path !== "/api/investigations")) throw new Error("Live investigation is unavailable.");
  const deadline = AbortSignal.timeout(28000);
  const headers = {Accept:"application/json"};
  if (create) headers["Content-Type"] = "application/json";
  let response, value;
  try {
    response = await fetch(path, {method:create ? "POST" : "GET", headers, body:create ? "{}" : undefined,
      credentials:"same-origin", cache:"no-store", redirect:"error", signal:signal ? AbortSignal.any([signal, deadline]) : deadline});
    value = await response.json();
  } catch (error) {
    if (signal?.aborted) throw error;
    if (deadline.aborted) throw new CloudApiError("timeout", 504);
    throw new CloudApiError("unavailable", 503);
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new CloudApiError("unavailable", 503);
  if (!response.ok) throw new CloudApiError(value.code, response.status);
  return value;
}

const cloudMessages = {
  session_expired:"This browser session expired. Check the connection to start a new session.",
  session_required:"Check the connection to start a browser session.",
  not_found:"This investigation is unavailable in the current browser session.",
  session_quota:"This browser session has reached its investigation quota.",
  global_quota:"The public investigation quota has been reached. Try again after the quota resets.",
  rate_limited:"Too many requests. Wait briefly and try again.",
  busy:"The service is already running an investigation. Wait briefly and try again.",
  storage_unavailable:"The live service cannot reach its report storage. Recorded workspaces are available.",
  timeout:"The live service did not respond in time. Render may be starting up.",
  unavailable:"The live investigation service is temporarily unavailable. Recorded workspaces are available.",
};

export class CloudApiError extends Error {
  constructor(code, status) {
    super(Object.hasOwn(cloudMessages, code) ? cloudMessages[code] : cloudMessages.unavailable);
    this.code = code;
    this.status = status;
  }
}

export const context = new EventTarget();
export let state = null;
export let selectedRepo = readSetting("mm-repo");
let pending;

function readSetting(key) {
  try { return localStorage.getItem(key) || ""; } catch { return ""; }
}
function writeSetting(key, value) {
  try { localStorage.setItem(key, value); } catch { /* storage may be disabled */ }
}

export function titleFor(repo) {
  return typeof repo === "string" && repo ? repo.replaceAll("\\", "/").replace(/\/$/, "").split("/").at(-1) : "Unassigned";
}

export function setRepository(repo) {
  selectedRepo = repo;
  writeSetting("mm-repo", repo);
  context.dispatchEvent(new Event("repository"));
}

export async function refresh() {
  if (pending) return pending;
  pending = api("/api/state").then((value) => {
    state = value;
    if (selectedRepo && !value.allowed_repos.includes(selectedRepo)) setRepository("");
    context.dispatchEvent(new Event("state"));
    return value;
  }).catch((error) => {
    context.dispatchEvent(new CustomEvent("connection", { detail: error.message }));
    throw error;
  }).finally(() => { pending = null; });
  return pending;
}

let mounted = false;
export function mountShell() {
  if (mounted || (!recorded && document.querySelector('meta[name="prowl-static"]'))) return;
  mounted = true;
  document.body.classList.add("app-ui");
  const groups = [
    ["Workspace", ["/", "/repositories", "/pull-requests", "/ci-repair", "/issue-triage"]],
    ["Intelligence", ["/blast-radius", ...(cloud ? ["/investigate"] : []), "/activity", "/evidence"]],
    ["Administration", ["/integrations", "/settings", "/walkthrough"]],
  ];
  const mark = h("img", "brand-mark");
  mark.src = "/mergemind.svg"; mark.width = 34; mark.height = 34; mark.alt = "";
  const brand = link("/", h("span", "brand-text", "MergeMind", h("em", "", " AI")), null, "brand-lockup");
  brand.prepend(mark);
  const nav = h("nav", "side-nav");
  nav.setAttribute("aria-label", "Main navigation");
  for (const [group, routes] of groups) {
    const section = h("div", "nav-group", h("div", "nav-caption", group));
    for (const path of routes) {
      const [name, graphic] = pages[path];
      const item = link(path, h("span", "nav-label", name), graphic, "nav-item");
      item.title = name;
      if (path === route) item.setAttribute("aria-current", "page");
      section.append(item);
    }
    nav.append(section);
  }
  const sidebar = h("aside", "app-sidebar", brand, nav, h("div", "sidebar-foot",
    h("div", "workspace-avatar", "M"), h("div", "sidebar-label", h("strong", "", recorded ? "Recorded demo" : "Local workspace"), h("small", "", "MergeMind AI"))));
  sidebar.id = "main-navigation";
  const overlay = h("div", "nav-overlay");
  overlay.hidden = true;
  const toggle = button("", "panel", toggleSidebar, "icon-button");
  toggle.title = "Toggle navigation";
  toggle.setAttribute("aria-label", "Toggle navigation");
  toggle.setAttribute("aria-controls", sidebar.id);
  const mobile = matchMedia("(max-width: 760px)");
  let drawerOpen = false;
  let collapsed = readSetting("mm-sidebar") === "collapsed";
  function applySidebar() {
    document.body.classList.toggle("side-collapsed", !mobile.matches && collapsed);
    document.body.classList.toggle("drawer-open", mobile.matches && drawerOpen);
    sidebar.inert = mobile.matches && !drawerOpen;
    overlay.hidden = !mobile.matches || !drawerOpen;
    toggle.setAttribute("aria-expanded", String(mobile.matches ? drawerOpen : !collapsed));
  }
  function toggleSidebar() {
    if (mobile.matches) {
      drawerOpen = !drawerOpen;
      applySidebar();
      if (drawerOpen) nav.querySelector('a[aria-current="page"]')?.focus();
    } else {
      collapsed = !collapsed;
      writeSetting("mm-sidebar", collapsed ? "collapsed" : "");
      applySidebar();
    }
  }
  function closeDrawer() { if (drawerOpen) { drawerOpen = false; applySidebar(); toggle.focus(); } }
  mobile.addEventListener("change", applySidebar);
  overlay.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeDrawer(); });

  const chooser = h("select", "context-select");
  chooser.setAttribute("aria-label", "Repository context");
  const status = h("span", "system-status", h("i", "status-dot"), h("span", "system-label", "Connecting"));
  status.setAttribute("role", "status");
  let controlPending = false;
  let online = false;
  const controlError = h("span", "top-error");
  controlError.setAttribute("role", "alert");
  controlError.hidden = true;
  const stopToggle = button("", "stop", async () => {
    if (!state || !online || controlPending) return;
    controlPending = true;
    controlError.hidden = true;
    showShell();
    try {
      await api(state.killed ? "/api/resume" : "/api/kill", { data: {} });
      await refresh();
    } catch (error) {
      controlError.textContent = error.message;
      controlError.hidden = false;
    } finally {
      controlPending = false;
      showShell();
    }
  }, "icon-button top-stop");
  const contextWrap = h("div", "context-box", icon("repo", 16), chooser);
  const controls = link("/settings", h("span", "controls-label", "Controls"), "settings", "button button-subtle");
  controls.setAttribute("aria-label", "System controls");
  const top = h("header", "app-top", h("div", "top-left", toggle, h("span", "top-divider"),
    h("span", "breadcrumb-title", pages[route]?.[0] || "Workspace"), contextWrap),
    h("div", "top-right", status, stopToggle, controls), controlError);
  const skip = link("#main", "Skip to content", null, "app-skip");
  if (!document.getElementById("main")) document.querySelector("main").id = "main";
  document.body.prepend(skip, sidebar, overlay, top);
  function showShell() {
    if (!state) return;
    const options = ["", ...state.allowed_repos];
    if ([...chooser.options].map((option) => option.value).join("\n") !== options.join("\n")) {
      chooser.replaceChildren(...options.map((value) => new Option(value ? titleFor(value) : "All repositories", value)));
    }
    chooser.value = selectedRepo;
    status.dataset.status = state.killed ? "stop" : state.watcher?.alive ? "ok" : "offline";
    status.lastElementChild.textContent = cloud && route === "/investigate" ? "Cloud Lite" :
      recorded ? "Recorded demo" : state.killed ? "Paused" : state.watcher?.alive ? "Watcher online" : "Watcher offline";
    const action = state.killed ? "Resume agent" : "Stop agent";
    stopToggle.title = recorded ? "Stop and Resume are available in the full local application." : action;
    stopToggle.setAttribute("aria-label", action);
    stopToggle.replaceChildren(icon(state.killed ? "check" : "stop", 16));
    stopToggle.dataset.action = state.killed ? "resume" : "stop";
    stopToggle.disabled = recorded || controlPending || !online;
  }
  chooser.append(new Option("All repositories", ""));
  chooser.addEventListener("change", () => setRepository(chooser.value));
  stopToggle.disabled = true;
  stopToggle.setAttribute("aria-label", "Stop agent");
  context.addEventListener("state", () => { online = true; showShell(); });
  context.addEventListener("repository", showShell);
  context.addEventListener("connection", () => {
    online = false;
    stopToggle.disabled = true;
    status.dataset.status = "offline";
    status.lastElementChild.textContent = "Disconnected";
  });
  applySidebar();
  showShell();
  refresh().catch(() => {});
  if (!recorded) {
    setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 5500);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh().catch(() => {}); });
  }
}

if (document.querySelector("[data-shared-shell]")) mountShell();
