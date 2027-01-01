import assert from "node:assert/strict";
import {createHash, createHmac, randomBytes} from "node:crypto";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {mkdir, readFile, readdir, writeFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {join, resolve} from "node:path";

const root = process.cwd();
const local = resolve(".local/phase10a");
const require = createRequire(join(local, "tools", "package.json"));
const {Miniflare,convertV4MiniflareOptions} = require("miniflare");
const {chromium} = require("playwright-core");
const python = process.env.MERGEMIND_TEST_PYTHON || join(root, ".local/p7/venv/Scripts/python.exe");
const chrome = process.env.MERGEMIND_TEST_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const origin = "http://127.0.0.1:8791";
const render = "http://127.0.0.1:8792";
const host = "https://mergemind-ai-backend.onrender.com";
const live = process.argv.includes("--live");
const providerFault = process.argv.includes("--provider-fault");
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const master = randomBytes(32).toString("hex");
const home = join(local, "browser-" + randomBytes(4).toString("hex"));
const env = {...process.env, PYTHONPATH:[root,join(local,"python-tools")].join(process.platform === "win32" ? ";" : ":"),
  PROWL_HOME:home, PROWL_TRACE_KEY:join(home,".trace.key"), MERGEMIND_PROFILE:"CLOUD_LITE",
  MERGEMIND_CLOUD_API_KEY:master, MERGEMIND_UPSTASH_REST_URL:"https://browser-test.upstash.io",
  MERGEMIND_UPSTASH_REST_TOKEN:"local-test-transport-only", MERGEMIND_REDIS_PREFIX:"mergemind:browser-test:",
  MERGEMIND_GLOBAL_DAILY_BUDGET:"2", MERGEMIND_SESSION_QUOTA_PER_DAY:"1",
  PROWL_GITHUB_PUBLISH:"0", PROWL_NOTIFY_WEBHOOK:""};
const assets = join(local, "assets");
const pages = [["/","Engineering overview"],["/repositories","Repositories"],["/pull-requests","Pull request review"],
  ["/ci-repair","CI repair"],["/issue-triage","Issue triage"],["/blast-radius","Blast Radius Intelligence"],
  ["/activity","Agent activity"],["/evidence","Evidence explorer"],["/integrations","NVIDIA Nemotron"],
  ["/settings","Settings"],["/walkthrough","Run walkthrough"],["/investigate","Live Investigation"]];
const files = new Set((await readdir(assets,{recursive:true})).map(path=>path.replaceAll("\\","/")));
const contentTypes = {html:"text/html",js:"text/javascript",css:"text/css",json:"application/json",
  svg:"image/svg+xml",woff2:"font/woff2",txt:"text/plain"};
let cold = 1;
let timeout = false;
const events = [];
const browserErrors = [];
const processList = [];

await mkdir(home,{recursive:true});
function launch(mode, missing = false, fault = false) {
  const overrides = missing ? {PRODUCK_API_KEY:"", NVIDIA_API_KEY:"", OPENAI_API_KEY:""} : {};
  const child = spawn(python,["-Bu","tests/cloud_lite_local.py"],{cwd:root,
    env:{...env,...overrides,MERGEMIND_BROWSER_TEST_MODE:mode,
      MERGEMIND_BROWSER_TEST_PROVIDER_FAULT:fault ? "1" : "0"},stdio:["ignore","ignore","pipe"]});
  child.stderr.on("data", () => {}); // The harness never emits private provider diagnostics.
  processList.push(child);
  return child;
}
async function stop(child) {
  if (child?.exitCode === null && child.signalCode === null) {
    const exit = once(child,"exit");
    child.kill();
    await exit;
  }
}
async function waitBackend() {
  for (let retry=0;retry<60;retry++) {
    try { if ((await (await fetch(render + "/health")).json()).storage === "ok") return; } catch {}
    await delay(250);
  }
  throw Error("Loopback backend or test storage did not start.");
}

const miniflare = new Miniflare(convertV4MiniflareOptions({host:"127.0.0.1",port:8791,workers:[{
  name:"phase10a-browser", modulesRoot:root, compatibilityDate:"2026-12-31",
  modules:[{type:"ESModule",path:join(root,"cloud-browser-entry.mjs"),contents:`import {createGateway} from "./worker/src/index.js";
    let gateway;
    export default {fetch(request, env) {
      gateway ||= createGateway((url, options) => env.TEST_RENDER.fetch(url, options), {timeout:3500});
      return gateway.fetch(request, env);
    }};`},{type:"ESModule",path:join(root,"worker/src/index.js"),contents:await readFile("worker/src/index.js","utf8")}],
  bindings:{MERGEMIND_RENDER_URL:host,MERGEMIND_CLOUD_API_KEY:master,
    MERGEMIND_RATE_LIMIT_RPS:"2",MERGEMIND_RATE_LIMIT_BURST:"5"},
  serviceBindings:{
    TEST_RENDER:async request => {
      const url = new URL(request.url);
      assert.equal(url.origin,host);
      if (url.pathname === "/health" && cold-- > 0) return new Response("<html>Starting</html>",{status:503});
      if (timeout && url.pathname === "/health") {
        await delay(5000);
        return Response.json({status:"ok",profile:"CLOUD_LITE",storage:"ok"});
      }
      const headers = Object.fromEntries(request.headers);
      assert(!headers.cookie && !headers["x-api-key"]);
      if (url.pathname.startsWith("/investigations")) assert.match(headers.authorization,/^Bearer [a-f0-9]{32}:\d{10}:[a-f0-9]{64}$/);
      const result = await fetch(render + url.pathname,{method:request.method,headers,
        body:request.method === "POST" ? await request.text() : undefined,redirect:"error"});
      events.push([request.method,url.pathname,result.status]);
      return result;
    },
    ASSETS:async request => {
      const path = new URL(request.url).pathname.slice(1) || "index.html";
      const file = files.has(path) ? path : path + ".html";
      if (!files.has(file)) return new Response("Not found",{status:404});
      return new Response(await readFile(join(assets,file)),{headers:{"Content-Type":contentTypes[file.split(".").at(-1)] || "text/plain"}});
    },
  },
}]}));
const storage = launch("storage");
let backend = launch("backend", !live);
let browser;
let activePage;
try {
  await miniflare.ready;
  await waitBackend();
  browser = await chromium.launch({executablePath:chrome,headless:true});
  function monitor(page) {
    page.on("pageerror", error => browserErrors.push(error.message));
    page.on("request", request => {
      const url = new URL(request.url());
      const headers = request.headers();
      if (url.origin !== origin || headers.authorization || headers["x-api-key"] ||
          (url.pathname.startsWith("/api") && !/^\/api\/(?:health|capabilities|investigations(?:\/|$))/.test(url.pathname))) {
        browserErrors.push("Unexpected browser request");
      }
    });
  }
  let regular;
  for (const width of [1440,390]) {
    const context = await browser.newContext({viewport:{width,height:900},isMobile:width < 500,acceptDownloads:true});
    const page = await context.newPage();
    if (width === 1440) activePage = page;
    monitor(page);
    if (width === 1440) {
      await page.goto(origin + "/investigate");
      await page.getByText("Waiting for the live service to start…").waitFor();
      await page.getByText(live ? /Cloud Lite is ready\. Report/ : /ready with partial/).waitFor();
    }
    await page.goto(origin + "/");
    for (const [route,heading] of pages) {
      if (route !== "/") {
        if (width < 500) await page.getByRole("button",{name:"Toggle navigation"}).click();
        await page.locator(".side-nav a[href='" + route + "']").click();
      }
      await page.waitForURL(url=>url.pathname === route);
      await page.getByText(heading,{exact:true}).and(page.locator(":visible")).first().waitFor();
      assert.equal(await page.locator(".side-nav a").count(),12);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 1), route);
      if (route === "/blast-radius") {
        await page.getByText("GHSA-9hjg-9r4m-mvj7",{exact:true}).first().waitFor();
        assert((await page.locator("main").innerText()).includes("24/100"));
        await page.locator(".graph-node").first().click();
      }
    }
    await page.waitForFunction(()=>[...document.querySelectorAll("main button")].some(b=>b.textContent.trim()==="Run live investigation"&&!b.disabled));
    console.log("All twelve workspaces verified at width " + width);
    if (width === 1440) regular = {page,context};
    else await context.close();
  }

  const {page,context} = regular;
  const get = async (ctx,path,code) => {
    await delay(550);
    const response = await ctx.request.get(origin + path);
    assert.equal(response.status(),code,path);
    return response.json();
  };
  const post = async (ctx,data={},code=202,headers={}) => {
    await delay(550);
    const response = await ctx.request.post(origin+"/api/investigations",{data,headers:{Origin:origin,...headers}});
    assert.equal(response.status(),code,await response.text());
    return response.json();
  };
  const outsider = await browser.newContext();
  assert.equal((await post(outsider,{},401)).code,"session_required");
  assert.equal((await post(context,{},403,{Origin:"https://invalid.example"})).code,"origin_not_allowed");
  assert.equal((await post(context,{repo_slug:"not-a-public-fixture"},400)).code,"invalid_request");
  assert.equal((await post(context,{padding:"x".repeat(1024)},413)).code,"payload_too_large");
  for (const path of ["/api","/api/state","/api/run","/api/run/trace"]) assert.equal((await get(context,path,404)).code,"not_found");
  assert.equal((await context.request.get(origin+"/.env")).status(),404);
  assert.equal((await get(context,"/api/capabilities",200)).live_investigation_ready,true);
  assert.equal((await get(outsider,"/api/investigations",200)).investigations.length,0);

  const began = performance.now();
  await page.getByRole("button",{name:"Run live investigation"}).click();
  await page.getByRole("button",{name:"Download signed evidence"}).waitFor({timeout:145000});
  const [download] = await Promise.all([page.waitForEvent("download"),page.getByRole("button",{name:"Download signed evidence"}).click()]);
  const proof = JSON.parse(await readFile(await download.path(),"utf8"));
  const signingKey = createHash("sha256").update(master).digest();
  const signature = text=>createHmac("sha256",signingKey).update("mergemind-evidence-v1\0").update(text).digest("hex");
  assert.equal(signature(proof.payload),proof.signature);
  assert.notEqual(signature(proof.payload+" "),proof.signature);
  assert.equal(createHash("sha256").update(proof.payload).digest("hex"),proof.sha256);
  const evidence = JSON.parse(proof.payload);
  const id = evidence.investigation_id;
  assert.equal(evidence.mode,"live");
  const audit = {id,risk:evidence.risk.score,coverage:evidence.external_evidence.status,
    operations:evidence.external_evidence.operations,osv:evidence.security.lookups,
    advisories:evidence.security.advisories.map(row=>({id:row.id,status:row.status})),
    model:evidence.model_reasoning,sha256:proof.sha256,browserSeconds:Math.round((performance.now()-began)/100)/10};
  await writeFile(join(local,live ? "browser-result.json" : "browser-no-credentials.json"),JSON.stringify(audit,null,2));
  if (live) {
    assert.equal(evidence.model_reasoning.status,"verified_tool_output",JSON.stringify(audit));
    assert.equal(evidence.model_reasoning.http_status,200);
    assert(evidence.external_evidence.operations.filter(row=>row.upstream_status===200).length>=2);
    assert(evidence.security.lookups.filter(row=>row.status==="verified").length>=2);
  } else {
    assert.equal(evidence.external_evidence.status,"partial");
    assert.notEqual(evidence.model_reasoning.status,"verified_tool_output");
  }
  const path = "/api/investigations/" + id;
  for (const suffix of ["","/findings","/evidence"]) assert.equal((await get(outsider,path+suffix,404)).code,"not_found");
  assert.equal((await get(outsider,"/api/investigations",200)).investigations.length,0);
  assert.equal((await post(context,{},429)).code,"session_quota");
  const cookie = (await context.cookies()).find(row=>row.name==="__Host-mergemind_session");
  assert(cookie?.secure && cookie.httpOnly && cookie.sameSite==="Strict");
  assert.equal(await page.evaluate(()=>document.cookie.includes("mergemind_session")),false);

  const expired = await browser.newContext();
  const since = Math.floor(Date.now()/1000)-86401;
  const nonce = randomBytes(16).toString("hex");
  const digest = createHmac("sha256",signingKey).update("cookie:v1:"+nonce+":"+since).digest("hex");
  await expired.addCookies([{...cookie,value:nonce+"."+since+"."+digest,expires:-1}]);
  assert.equal((await get(expired,"/api/investigations",401)).code,"session_expired");
  assert.deepEqual((await get(expired,"/api/investigations",200)).investigations,[]);

  await stop(backend);
  backend = launch("backend",true,providerFault);
  await waitBackend();
  assert.equal((await get(context,path+"/evidence",200)).signed_export.signature,proof.signature);
  assert((await get(context,"/api/investigations",200)).investigations.includes(id));
  assert.equal((await post(context,{},429)).code,"session_quota");
  await page.reload();
  await page.getByRole("button",{name:"Open investigation"}).click();
  await page.getByRole("button",{name:"Download signed evidence"}).waitFor();
  const second = await post(outsider);
  let secondStatus;
  for (let attempt=0;attempt<35;attempt++) {
    const report = await get(outsider,"/api/investigations/"+second.investigation_id,200);
    secondStatus = report.status;
    if (secondStatus === "completed") break;
    assert.notEqual(secondStatus,"failed");
    await delay(3000);
  }
  assert.equal(secondStatus,"completed");
  const partial = await get(outsider,"/api/investigations/"+second.investigation_id+"/evidence",200);
  assert.equal(partial.external_evidence.status,"partial");
  assert.notEqual(partial.model_reasoning.status,"verified_tool_output");
  if (providerFault) {
    await readFile(join(home,"provider-fault-observed"));
    assert(partial.external_evidence.operations.every(row=>row.status==="unavailable"));
    assert(partial.security.lookups.every(row=>row.status!=="verified"));
    console.log("Injected provider HTTP 503 yielded a signed partial report.");
  }
  const third = await browser.newContext();
  await get(third,"/api/investigations",200);
  assert.equal((await post(third,{},429)).code,"global_quota");
  const burst = await Promise.all(Array.from({length:10},()=>third.request.get(origin+"/api/capabilities")));
  assert(burst.some(response=>response.status()===429));
  await delay(1400);
  timeout = true;
  assert.equal((await get(context,"/api/health",504)).code,"timeout");
  timeout = false;
  await stop(storage);
  assert.equal((await get(context,"/api/health",200)).storage,"unavailable");
  assert.equal((await get(context,path,503)).code,"storage_unavailable");
  assert.equal((await post(third,{},503)).code,"storage_unavailable");
  assert.deepEqual(browserErrors,[]);
  await writeFile(join(local,live ? "browser-transport.json" : "browser-fault-transport.json"),JSON.stringify(events,null,2));
  console.log(JSON.stringify(audit));
  console.log("Verified signed export, tamper detection, session isolation and expiry, restart persistence, quotas, missing providers, gateway timeout, cold-start recovery and storage outage.");
} catch (error) {
  console.error("Last local Render responses:", JSON.stringify(events.slice(-10)));
  if (activePage) console.error("Workspace status:", await activePage.getByRole("status").allTextContents().catch(()=>[]));
  throw error;
} finally {
  await browser?.close();
  await miniflare.dispose();
  for (const child of processList.reverse()) await stop(child);
}
