// Run against a local dashboard and an isolated Chrome profile with remote debugging enabled.
import assert from "node:assert/strict";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const [profile, output, isolatedOrigin] = process.argv.slice(2);
const origin = "http://127.0.0.1:8765";
const sleep = (ms) => new Promise((reply) => setTimeout(reply, ms));
const checks = [];
const problems = [];
await mkdir(output, { recursive: true });

let port;
for (let attempt = 0; attempt < 80 && !port; attempt++) {
  try { port = (await readFile(resolve(profile, "DevToolsActivePort"), "utf8")).trim().split(/\r?\n/)[0]; }
  catch { await sleep(250); }
}
assert(port, "Chrome did not expose its local debug port");
const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
const browser = new WebSocket(tabs.find((item) => item.type === "page").webSocketDebuggerUrl);
await new Promise((ok, fail) => {
  browser.addEventListener("open", ok, { once: true });
  browser.addEventListener("error", fail, { once: true });
});
let sequence = 0;
const awaiting = new Map();
browser.addEventListener("message", ({ data }) => {
  const row = JSON.parse(data);
  const request = awaiting.get(row.id);
  if (request) {
    awaiting.delete(row.id);
    if (row.error) request.reject(new Error(row.error.message));
    else request.resolve(row.result);
  } else if (row.method === "Runtime.exceptionThrown") {
    problems.push(row.params.exceptionDetails.exception?.description || row.params.exceptionDetails.text);
  } else if (row.method === "Runtime.consoleAPICalled" && row.params.type === "error") {
    problems.push(row.params.args.map((arg) => arg.value || arg.description).join(" "));
  } else if (row.method === "Log.entryAdded" && row.params.entry.level === "error"
    && !row.params.entry.text.includes("net::ERR_ABORTED")) {
    problems.push(row.params.entry.text + " " + (row.params.entry.url || ""));
  }
});
function send(method, params = {}) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    awaiting.set(id, { resolve, reject });
    browser.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result.value;
}
async function wait(expression, label) {
  for (let index = 0; index < 180; index++) {
    if (await evaluate(expression)) return;
    await sleep(250);
  }
  throw new Error(`${label}: ${await evaluate("document.body?.innerText.slice(0,1200)")}`);
}
async function click(selector) {
  await evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
}
async function page(path, root = origin, viaSidebar = false) {
  if (viaSidebar) await click(`#main-navigation a[href="${path}"]`);
  else await send("Page.navigate", { url: root + path });
  const pathname = new URL(root + path).pathname;
  await wait(`location.pathname === ${JSON.stringify(pathname)} && document.readyState === "complete"
    && document.querySelector("#main-navigation") && document.querySelector("#page-content")?.getAttribute("aria-busy") !== "true"`, "Page did not load");
  if (pathname === "/blast-radius") await wait('document.querySelector("#repository").options.length > 0', "Graph workspace setup");
  if (pathname === "/walkthrough" && root === origin) await wait('document.querySelector("#case-list button")', "Walkthrough run library");
  await evaluate("document.fonts.ready.then(() => true)");
}
async function layout(path, viewport) {
  const inspection = await evaluate(`(() => {
    const viewport = window.innerWidth;
    const visible = (node) => node.getClientRects().length && getComputedStyle(node).visibility !== "hidden" && !node.closest("[inert]");
    const unnamed = [...document.querySelectorAll("button, a[href], input, select, textarea")].filter(node =>
      visible(node) && !node.getAttribute("aria-label") && !node.getAttribute("aria-labelledby") &&
      !node.title && !node.labels?.length && !node.textContent.trim() && node.type !== "hidden");
    return { overflow: document.documentElement.scrollWidth - viewport, unnamed: unnamed.map(node => node.outerHTML.slice(0,160)),
      font: document.fonts.check("500 14px Inter") };
  })()`);
  assert(inspection.overflow <= 1, `${viewport} ${path} horizontal overflow: ${inspection.overflow}px`);
  assert.deepEqual(inspection.unnamed, [], `${viewport} ${path} unnamed controls`);
  assert(inspection.font, `${viewport} ${path} font did not load`);
  checks.push(`${viewport} layout and controls: ${path}`);
}
async function image(filename) {
  await evaluate("window.scrollTo(0, 0)");
  const screenshot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  await writeFile(resolve(output, filename), Buffer.from(screenshot.data, "base64"));
}

const routes = ["/", "/repositories", "/pull-requests", "/ci-repair", "/issue-triage", "/activity", "/evidence",
  "/integrations", "/settings", "/walkthrough", "/blast-radius"];
const expected = ["Engineering overview", "Repositories", "Pull request review", "CI repair", "Issue triage", "Agent activity",
  "Evidence explorer", "Integrations", "Settings", "Run walkthrough", "Blast Radius Intelligence"];

try {
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Log.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 960, deviceScaleFactor: 1, mobile: false });
  const downloads = resolve(profile, "downloads");
  await mkdir(downloads, { recursive: true });
  await send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  await page("/");
  await wait('document.querySelector(".run-title a")', "Overview run data");
  await image("desktop-overview.png");
  await click('button[aria-label="Toggle navigation"]');
  assert(await evaluate('document.body.classList.contains("side-collapsed")'));
  await page("/repositories", origin, true);
  assert(await evaluate('document.body.classList.contains("side-collapsed")'));
  await click('button[aria-label="Toggle navigation"]');
  await evaluate(`const ownerSelect=document.querySelector(".context-select");
    ownerSelect.selectedIndex=1; ownerSelect.dispatchEvent(new Event("change"))`);
  await wait('Array.from(document.querySelectorAll("button")).some(button => button.textContent === "Current repository")', "Repository context selection");
  await evaluate(`ownerSelect.selectedIndex=0; ownerSelect.dispatchEvent(new Event("change"))`);
  checks.push("Sidebar collapse persists and repository context filters the repository workspace");
  for (const [index, path] of routes.entries()) {
    await page(path, origin, true);
    await wait(`document.querySelector("h1")?.textContent === ${JSON.stringify(expected[index])}`, "Page heading");
    if (path === "/pull-requests" || path === "/ci-repair" || path === "/issue-triage") {
      await wait('document.querySelector(".work-detail .tabs")', "Inherited run detail");
      await evaluate('Array.from(document.querySelectorAll(".tab")).find(button => button.textContent==="Timeline").click()');
      await wait('document.querySelector(".run-timeline details")', "Agent timeline");
      await evaluate('Array.from(document.querySelectorAll(".tab")).find(button => button.textContent==="Artifacts").click()');
      await wait('document.querySelector(".detail-body details, .detail-body .empty-box")', "Run artifacts");
      if (path === "/pull-requests") await image("desktop-pull-requests.png");
    }
    if (path === "/evidence") {
      await wait('Array.from(document.querySelectorAll("button")).some(button => button.textContent === "Verify again")', "Signed audit data");
      await evaluate('Array.from(document.querySelectorAll("button")).find(button => button.textContent === "Verify again").click()');
      await wait('document.querySelector(".detail-body").textContent.includes("Verification refreshed")', "Audit verification");
      await evaluate('Array.from(document.querySelectorAll("button")).find(button => button.textContent === "Download trace").click()');
      await wait('document.querySelector(".detail-body").textContent.includes("Original trace downloaded")', "Original trace download");
      await image("desktop-evidence.png");
    }
    if (path === "/integrations") {
      await wait('document.querySelectorAll(".provider-card").length === 3', "Live provider status response");
      assert(await evaluate('document.querySelector("#page-content").innerText.includes("Replay")'));
    }
    if (path === "/walkthrough") {
      await wait('!document.querySelector("#case-body").hidden', "Walkthrough case details");
      await click("#replay");
      await wait('!document.querySelector("#replaying").hidden', "Replay progression");
    }
    if (path === "/blast-radius") {
      await click('[data-scenario="auth"]');
      await wait('document.querySelector("#risk")?.textContent.startsWith("High")', "Real high-impact demonstration");
      await click('button[title="tests/test_api.py"]');
      assert.match(await evaluate('document.querySelector("#node").textContent'), /Shortest import path.*shop\/auth\.py/);
      await click('button[aria-label="Zoom in"]');
      await click('button[aria-label="Zoom in"]');
      await click('button[aria-label="Zoom in"]');
      await click('button[aria-label="Zoom in"]');
      const point = await evaluate(`(() => {
        const graph = document.querySelector("#graph-scroll");
        graph.scrollIntoView({block:"center"});
        graph.scrollLeft = 0;
        const rect = graph.getBoundingClientRect();
        for (let y = Math.floor(Math.min(rect.bottom-30, innerHeight-20)); y > rect.top+35; y -= 15) {
          const x = Math.floor(rect.left+rect.width*.65);
          const hit = document.elementFromPoint(x,y);
          if (graph.contains(hit) && !hit.closest("button")) return {x,y,left:graph.scrollLeft,max:graph.scrollWidth-graph.clientWidth};
        }
        return null;
      })()`);
      assert(point?.max > 100, "Zoomed graph should offer horizontal pan space");
      const { x, y, left: before } = point;
      await send("Input.dispatchMouseEvent", { type: "mousePressed", x, y, button: "left", buttons: 1, clickCount: 1 });
      await wait('document.querySelector("#graph-scroll").classList.contains("panning")', "Graph pointer capture");
      await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: x - 95, y, buttons: 1 });
      await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: x - 95, y, button: "left", buttons: 0, clickCount: 1 });
      assert(await evaluate('document.querySelector("#graph-scroll").scrollLeft') > before, "Graph pointer pan");
      await click('button[aria-label="Fit graph"]');
      await evaluate('const impact=document.querySelector("#impact-filter"); impact.value="changed"; impact.dispatchEvent(new Event("change"));');
      assert.equal(await evaluate('document.querySelectorAll(".graph-node").length'), 1);
      await evaluate('impact.value=""; impact.dispatchEvent(new Event("change")); const pathFilter=document.querySelector("#node-filter"); pathFilter.value="test_api"; pathFilter.dispatchEvent(new Event("input"));');
      assert.equal(await evaluate('document.querySelectorAll(".graph-node").length'), 1);
      await evaluate('pathFilter.value=""; pathFilter.dispatchEvent(new Event("input")); const snapshot=document.querySelector("#snapshot"); snapshot.value="base"; snapshot.dispatchEvent(new Event("change"));');
      assert(await evaluate('document.querySelectorAll(".graph-node").length') > 1);
      await evaluate('snapshot.value="head"; snapshot.dispatchEvent(new Event("change"));');
      await click('button[title="tests/test_api.py"]');
      await click("#export");
      for (let index = 0; index < 80 && !(await readdir(downloads)).some((name) => /^blast-.*\.json$/.test(name)); index++) await sleep(200);
      const reportFile = (await readdir(downloads)).find((name) => /^blast-.*\.json$/.test(name));
      assert(reportFile, "Graph signed report download");
      const report = JSON.parse(await readFile(resolve(downloads, reportFile), "utf8"));
      assert.equal(report.risk.level, "high");
      assert.equal(report.external_evidence.mode, "replay");
      await image("desktop-blast-radius.png");
      checks.push("Graph zoom, pointer panning, filters, evidence inspection, snapshot switching and signed report export");
      globalThis.openReport = report.investigation_id;
    }
    await layout(path, "desktop");
  }
  assert((await readdir(downloads)).some((name) => /^trace-.*\.jsonl$/.test(name)), "Trace file downloaded");
  await send("Emulation.setDeviceMetricsOverride", { width: 820, height: 1024, deviceScaleFactor: 1, mobile: true });
  for (const path of routes) {
    await page(path === "/blast-radius" ? path + "?id=" + globalThis.openReport : path);
    if (path === "/blast-radius") {
      await wait('document.querySelector("#risk")?.textContent.startsWith("High")', "Saved tablet graph");
      await image("tablet-blast-radius.png");
    }
    await layout(path, "tablet");
  }
  await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await page("/");
  await image("mobile-overview.png");
  await click('button[aria-label="Toggle navigation"]');
  assert(await evaluate('document.body.classList.contains("drawer-open")'));
  await page("/repositories", origin, true);
  assert(!(await evaluate('document.body.classList.contains("drawer-open")')));
  for (const path of routes) {
    await page(path === "/blast-radius" ? path + "?id=" + globalThis.openReport : path);
    if (path === "/blast-radius") {
      await wait('document.querySelector("#risk")?.textContent.startsWith("High")', "Saved mobile graph");
      await click('button[aria-label="Fit graph"]');
      await image("mobile-blast-radius.png");
    }
    if (path === "/walkthrough") {
      await wait('!document.querySelector("#case-body").hidden', "Mobile walkthrough");
      await image("mobile-walkthrough.png");
    }
    await layout(path, "mobile");
  }
  if (isolatedOrigin) {
    await page("/settings", isolatedOrigin);
    const control = (label) => `Array.from(document.querySelectorAll("button")).find(button => button.textContent === ${JSON.stringify(label)})`;
    await click('button[aria-label="Stop agent"]');
    await wait('document.querySelector(".system-label").textContent === "Paused"', "Stop epoch applied");
    await evaluate(control("Resume execution") + ".click()");
    await wait('document.querySelector(".inline-message").textContent === "Workspace resumed."', "Resume applied");
    await page("/issue-triage", isolatedOrigin);
    await evaluate(`const form=document.querySelector("#page-content form");
      form.querySelector("input").value="Phase 5 browser smoke";
      form.querySelector("textarea").value="Controlled issue submitted to the isolated regression queue.";
      form.requestSubmit()`);
    await wait('document.querySelector("#page-content form .inline-message").textContent.includes("Issue saved")', "Issue queued in isolated runtime");
    assert(await evaluate('fetch("/api/state").then(response => response.json()).then(state => state.pending.some(item => item.title.includes("Phase 5 browser smoke")))'));
    await page("/integrations", isolatedOrigin);
    await wait('document.querySelector("#page-content")?.textContent.includes("Key missing")', "Disconnected provider state");
    checks.push("Disconnected provider state reported by the isolated runtime");
    checks.push("Stop and Resume state mutations and issue handover on the isolated runtime");
  }
  assert.deepEqual(problems, [], "Browser console and resource errors");
  checks.push("No browser console or resource errors");
  await writeFile(resolve(output, "browser-verification.json"), JSON.stringify(checks, null, 2));
  console.log(checks.join("\n"));
} finally {
  if (problems.length) console.error("Browser errors:", problems);
  await Promise.race([send("Browser.close").catch(() => {}), sleep(1200)]);
  browser.close();
}
