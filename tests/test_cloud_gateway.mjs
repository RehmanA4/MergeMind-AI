import assert from "node:assert/strict";
import {createHash, createHmac} from "node:crypto";
import {test} from "node:test";
import {createGateway} from "../worker/src/index.js";

const origin = "https://public.example";
const backend = "https://mergemind-ai-backend.onrender.com";
const master = "fixture-only-local-key";
const env = {
  MERGEMIND_RENDER_URL:backend, MERGEMIND_CLOUD_API_KEY:master, MERGEMIND_ALLOWED_ORIGIN:origin,
  MERGEMIND_RATE_LIMIT_BURST:"25", ASSETS:{fetch:()=>new Response("recorded asset")},
};
const caps = {profile:"CLOUD_LITE",contract_version:1,gateway_auth_configured:true,
  session_owned_reports:true,signed_evidence:true,docker:false,shell:false,operator_dashboard:false,
  untrusted_code_execution:false};
const request = (path, options={}) => new Request(origin+path,options);
const list = "/api/investigations";

test("gateway accepts the same signed session format as Render and pins every upstream request",async()=>{
  const seed = createHash("sha256").update(master).digest();
  const calls = [];
  const gateway = createGateway(async(url,options)=>{
    const target = new URL(url);
    assert.equal(target.origin,backend);
    assert.equal(options.redirect,"error");
    calls.push(target.pathname);
    if (target.pathname === "/capabilities") return Response.json(caps);
    const [id,stamp,signature] = options.headers.Authorization.replace(/^Bearer /,"").split(":");
    assert.equal(signature,createHmac("sha256",seed).update(id+":"+stamp).digest("hex"));
    assert.equal(options.body,options.method==="POST" ? "{}" : undefined);
    assert.equal(options.headers.Cookie,undefined);
    return Response.json({session_test:id},{status:options.method==="POST" ? 202 : 200});
  });
  assert.equal(await (await gateway.fetch(request("/data/state.json"),env)).text(),"recorded asset");
  for (const path of ["/api","/api/state","/api/run"]) assert.equal((await gateway.fetch(request(path),env)).status,404);
  assert.equal((await gateway.fetch(request(list,{method:"POST"}),env)).status,403);
  assert.deepEqual(calls,[]);
  assert.equal((await gateway.fetch(request(list,{method:"POST",headers:{Origin:origin}}),env)).status,401);
  const initialized = await gateway.fetch(request(list),env);
  const cookie = initialized.headers.get("Set-Cookie");
  assert.match(cookie,/Secure; HttpOnly; SameSite=Strict/);
  assert(!cookie.includes(master));
  const first = (await initialized.json()).session_test;
  const headers = {Origin:origin,Cookie:cookie.split(";")[0],"Content-Type":"application/json",Authorization:"Bearer ignored"};
  assert.equal((await gateway.fetch(request(list,{method:"POST",headers,body:'{"repo_slug":"ignored"}'}),env)).status,400);
  const large = new ReadableStream({start(controller){controller.enqueue(new Uint8Array(1025));controller.close();}});
  assert.equal((await gateway.fetch(request(list,{method:"POST",headers,body:large,duplex:"half"}),env)).status,413);
  const created = await gateway.fetch(request(list,{method:"POST",headers,body:"{}"}),env);
  assert.equal(created.status,202);
  assert.equal((await created.json()).session_test,first);
  assert.equal(created.headers.get("Set-Cookie"),null);
  assert.equal((await gateway.fetch(request(list+"?target=https://example.org"),env)).status,400);
  assert.equal((await gateway.fetch(request(list,{headers:{Cookie:cookie.replace(/=[^;]+/,"=broken")}}),env)).status,401);
});

test("gateway fails closed on a missing key, old backend, malformed response, rate limit and timeout",async()=>{
  const withCaps = createGateway(async()=>Response.json(caps));
  const unavailable = await withCaps.fetch(request("/api/capabilities"),{...env,MERGEMIND_CLOUD_API_KEY:""});
  assert.equal((await unavailable.json()).live_investigation_ready,false);
  const old = createGateway(async()=>Response.json({...caps,contract_version:undefined}));
  assert.equal((await old.fetch(request(list),env)).status,503);
  const malformed = createGateway(async()=>new Response("<html>starting</html>",{status:503}));
  assert.equal((await malformed.fetch(request("/api/health"),env)).status,503);
  const expired = createGateway(async(_url,{signal})=>{
    // Keep the event loop alive while the timeout signal fires in Node.
    await new Promise((_,reject)=>{const timer=setTimeout(()=>reject(Error("deadline")),1000);
      signal.addEventListener("abort",()=>{clearTimeout(timer);reject(signal.reason);},{once:true});});
  },{timeout:10});
  assert.equal((await expired.fetch(request("/api/health"),env)).status,504);
  const one = {...env,MERGEMIND_RATE_LIMIT_BURST:"1"};
  const limited = createGateway(async()=>Response.json(caps));
  assert.equal((await limited.fetch(request("/api/capabilities"),one)).status,200);
  const response = await limited.fetch(request("/api/capabilities"),one);
  assert.equal(response.status,429);
  assert.equal(response.headers.get("Retry-After"),"2");
});
