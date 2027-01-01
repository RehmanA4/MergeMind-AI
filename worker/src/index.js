/** Public assets and the Cloud Lite investigation gateway. */
const HOST = "https://mergemind-ai-backend.onrender.com";
const COOKIE = "__Host-mergemind_session";
const ID = /^\/api\/investigations\/blast-[a-f0-9]{32}(?:\/(?:findings|evidence))?$/;
const ALLOWED = new Set(["/api/health", "/api/capabilities", "/api/investigations"]);
const buckets = new Map();
const encoder = new TextEncoder();
const COOKIE_TTL = 86400;
let support;

function json(payload, status, headers = {}) {
  return Response.json(payload, {status, headers: {
    "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer", ...headers,
  }});
}

function limited(ip, env) {
  const now = Date.now();
  const rps = Number(env.MERGEMIND_RATE_LIMIT_RPS) || 2;
  const burst = Number(env.MERGEMIND_RATE_LIMIT_BURST) || 5;
  const row = buckets.get(ip) || {tokens: burst, now};
  row.tokens = Math.min(burst, row.tokens + (now - row.now) / 1000 * rps);
  row.now = now;
  if (buckets.size >= 10000 && !buckets.has(ip)) {
    for (const [id, item] of buckets) if (now - item.now > 60000) buckets.delete(id);
    if (buckets.size >= 10000) return true;
  }
  buckets.set(ip, row);
  if (row.tokens < 1) return true;
  row.tokens--;
  return false;
}

async function keyFor(secret) {
  const material = await crypto.subtle.digest("SHA-256", encoder.encode(secret));
  return crypto.subtle.importKey("raw", material, {name: "HMAC", hash: "SHA-256"}, false, ["sign", "verify"]);
}
function hex(bytes) {
  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, "0")).join("");
}
function fromHex(text) {
  return Uint8Array.from(text.match(/../g), pair => Number.parseInt(pair, 16));
}
async function sign(key, message) {
  return hex(await crypto.subtle.sign("HMAC", key, encoder.encode(message)));
}

async function session(request, key) {
  const header = request.headers.get("Cookie") || "";
  const token = header.split(";").map(piece => piece.trim()).find(piece => piece.startsWith(COOKIE + "="))?.slice(COOKIE.length + 1);
  const match = /^([a-f0-9]{32})\.(\d{10})\.([a-f0-9]{64})$/.exec(token || "");
  const now = Math.floor(Date.now() / 1000);
  if (match && Number(match[2]) <= now && now - Number(match[2]) < COOKIE_TTL &&
      await crypto.subtle.verify("HMAC", key, fromHex(match[3]), encoder.encode(`cookie:v1:${match[1]}:${match[2]}`))) {
    return {id: match[1], now, cookie: ""};
  }
  const id = hex(crypto.getRandomValues(new Uint8Array(16)));
  const signature = await sign(key, `cookie:v1:${id}:${now}`);
  return {id, now, cookie: `${COOKIE}=${id}.${now}.${signature}; Max-Age=${COOKIE_TTL}; Path=/; Secure; HttpOnly; SameSite=Strict`};
}

async function backend(path, options) {
  const response = await fetch(HOST + path, {
    ...options, redirect: "error", signal: AbortSignal.timeout(25000),
  });
  if (!response.headers.get("Content-Type")?.includes("application/json")) throw Error("bad response");
  return {status: response.status, data: await response.json()};
}

async function capabilities() {
  if (!support || support.until < Date.now()) {
    const response = await backend("/capabilities");
    if (response.status !== 200) throw Error("capability lookup failed");
    support = {data: response.data, until: Date.now() + 15000};
  }
  return support.data;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    if (!path.startsWith("/api/")) return env.ASSETS.fetch(request);
    if (!ALLOWED.has(path) && !ID.test(path)) return json({error:"not found"}, 404);
    const canCreate = path === "/api/investigations";
    if (request.method !== "GET" && !(canCreate && request.method === "POST")) {
      return json({error:"method not allowed"}, 405);
    }
    const origin = env.MERGEMIND_ALLOWED_ORIGIN || url.origin;
    const supplied = request.headers.get("Origin");
    if ((supplied && supplied !== origin) || (request.method === "POST" && supplied !== origin)) {
      return json({error:"origin not allowed"}, 403);
    }
    try {
      if (new URL(env.MERGEMIND_RENDER_URL).origin !== HOST) throw Error("unexpected backend");
      if (limited(request.headers.get("CF-Connecting-IP") || "unknown", env)) {
        return json({error:"rate limit exceeded"}, 429);
      }
      const target = path.slice(4);
      if (path === "/api/health") {
        const reply = await backend(target);
        return json({status:reply.data.status, profile:reply.data.profile, storage:reply.data.storage}, reply.status);
      }
      const caps = await capabilities();
      const ready = caps.profile === "CLOUD_LITE" && caps.session_owned_reports === true &&
        caps.signed_evidence === true && caps.docker === false && caps.shell === false && caps.operator_dashboard === false;
      if (path === "/api/capabilities") return json({...caps, live_investigation_ready: ready}, 200);
      if (!ready || !env.MERGEMIND_CLOUD_API_KEY) return json({error:"live investigation unavailable"}, 503);
      const key = await keyFor(env.MERGEMIND_CLOUD_API_KEY.trim());
      const browser = await session(request, key);
      const stamp = `${browser.id}:${browser.now}`;
      const authorization = `Bearer ${stamp}:${await sign(key, stamp)}`;
      const headers = {"Authorization":authorization};
      let body;
      if (request.method === "POST") {
        // The public page launches only the bounded, pinned dependency fixture.
        // Never relay client-supplied targets, credentials, or request bytes.
        const length = request.headers.get("Content-Length");
        if (length !== null && Number(length) > 1024) return json({error:"request body too large"}, 413);
        await request.body?.cancel();
        body = "{}";
        headers["Content-Type"] = "application/json";
      }
      const reply = await backend(target, {method: request.method, headers, body});
      const result = reply.status >= 500 ? {error:"backend unavailable"} : reply.data;
      return json(result, reply.status, browser.cookie ? {"Set-Cookie":browser.cookie} : {});
    } catch {
      return json({error:"backend unavailable"}, 502);
    }
  },
};
