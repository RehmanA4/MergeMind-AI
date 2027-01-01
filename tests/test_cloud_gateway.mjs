import assert from "node:assert/strict";
import {createHash, createHmac} from "node:crypto";
import {test} from "node:test";
import worker from "../worker/src/index.js";

test("Cloud Lite gateway keeps recorded assets separate and signs stable browser sessions", async () => {
  const origin = "https://public.example";
  const master = "fixture-only-local-key";
  const env = {
    MERGEMIND_RENDER_URL: "https://mergemind-ai-backend.onrender.com",
    MERGEMIND_CLOUD_API_KEY: master, MERGEMIND_ALLOWED_ORIGIN: origin,
    ASSETS: {fetch: () => new Response("recorded asset")},
  };
  const request = (path, options = {}) => new Request(origin + path, options);
  const seed = createHash("sha256").update(master).digest();
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    const target = new URL(url);
    assert.equal(target.origin, env.MERGEMIND_RENDER_URL);
    assert.equal(options.redirect, "error");
    calls.push(target.pathname);
    if (target.pathname === "/capabilities") return Response.json({
      profile:"CLOUD_LITE", session_owned_reports:true, signed_evidence:true,
      docker:false, shell:false, operator_dashboard:false,
    });
    const [id, stamp, signature] = options.headers.Authorization.replace(/^Bearer /, "").split(":");
    assert.equal(signature, createHmac("sha256", seed).update(`${id}:${stamp}`).digest("hex"));
    assert.equal(options.body, options.method === "POST" ? "{}" : undefined);
    return Response.json({session_test:id});
  };
  try {
    assert.equal(await (await worker.fetch(request("/data/state.json"),env)).text(),"recorded asset");
    assert.equal((await worker.fetch(request("/api/state"),env)).status,404);
    assert.equal((await worker.fetch(request("/api/investigations",{method:"POST"}),env)).status,403);
    assert.deepEqual(calls,[]);

    const created = await worker.fetch(request("/api/investigations",{
      method:"POST", headers:{Origin:origin, Authorization:"Bearer ignored"}, body:'{"repo_slug":"ignored"}',
    }),env);
    assert.equal(created.status,200);
    const cookie = created.headers.get("Set-Cookie");
    assert.match(cookie,/Secure; HttpOnly; SameSite=Strict/);
    assert(!cookie.includes(master));
    const first = (await created.json()).session_test;
    const again = await worker.fetch(request("/api/investigations",{
      headers:{Cookie:cookie.split(";")[0]},
    }),env);
    assert.equal((await again.json()).session_test,first);
    assert.equal(again.headers.get("Set-Cookie"),null);
  } finally {
    globalThis.fetch = original;
  }
});
