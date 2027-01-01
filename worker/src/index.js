/** Public assets and the Cloud Lite investigation gateway. */
const HOST = "https://mergemind-ai-backend.onrender.com";
const COOKIE = "__Host-mergemind_session";
const COOKIE_TTL = 86400;
const COOKIE_FLAGS = "; Path=/; Secure; HttpOnly; SameSite=Strict";
const LIST = "/api/investigations";
const DETAIL = /^\/api\/investigations\/blast-[a-f0-9]{32}(?:\/(?:findings|evidence))?$/;
const encoder = new TextEncoder();
const errors = {
  not_found: [404, "Route or investigation not found."],
  method_not_allowed: [405, "Method not allowed."],
  origin_not_allowed: [403, "Origin not allowed."],
  invalid_request: [400, "Send an empty JSON object for the controlled investigation."],
  payload_too_large: [413, "Request body is too large."],
  session_required: [401, "Open a browser session before running an investigation."],
  session_expired: [401, "This browser session expired."],
  not_completed: [409, "The investigation has not completed."],
  rate_limited: [429, "Too many requests. Try again shortly."],
  busy: [429, "The investigation service is busy. Try again shortly."],
  session_quota: [429, "This browser session has used its investigation quota."],
  global_quota: [429, "The public investigation quota has been reached."],
  storage_unavailable: [503, "Investigation storage is temporarily unavailable."],
  unavailable: [503, "The live investigation service is temporarily unavailable."],
  timeout: [504, "The live service did not respond in time."],
};

function json(payload, status, headers = {}) {
  return Response.json(payload, {status, headers: {
    "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer", ...headers,
  }});
}

function fail(code, headers) {
  const [status, error] = errors[code];
  return json({code, error}, status, headers);
}

function limited(buckets, request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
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
async function sign(key, message) {
  return hex(await crypto.subtle.sign("HMAC", key, encoder.encode(message)));
}

async function session(request, key, bootstrap) {
  const header = request.headers.get("Cookie") || "";
  const token = header.split(";").map(piece => piece.trim())
    .find(piece => piece.startsWith(COOKIE + "="))?.slice(COOKIE.length + 1);
  const now = Math.floor(Date.now() / 1000);
  if (token !== undefined) {
    const match = /^([a-f0-9]{32})\.(\d{10})\.([a-f0-9]{64})$/.exec(token);
    if (match && Number(match[2]) <= now && now - Number(match[2]) < COOKIE_TTL) {
      const signature = Uint8Array.from(match[3].match(/../g), pair => Number.parseInt(pair, 16));
      if (await crypto.subtle.verify("HMAC", key, signature, encoder.encode("cookie:v1:" + match[1] + ":" + match[2]))) {
        return {id: match[1], now};
      }
    }
    return {error:"session_expired", headers:{"Set-Cookie":COOKIE + "=; Max-Age=0" + COOKIE_FLAGS}};
  }
  if (!bootstrap) return {error:"session_required"};
  const id = hex(crypto.getRandomValues(new Uint8Array(16)));
  const signature = await sign(key, "cookie:v1:" + id + ":" + now);
  return {id, now, headers:{"Set-Cookie":COOKIE + "=" + id + "." + now + "." + signature + "; Max-Age=" + COOKIE_TTL + COOKIE_FLAGS}};
}

async function checkBody(request) {
  const length = request.headers.get("Content-Length");
  if (length !== null && Number(length) > 1024) return "payload_too_large";
  const reader = request.body?.getReader();
  if (!reader) return null;
  let size = 0;
  let body = "";
  const decoder = new TextDecoder("utf-8", {fatal:true});
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > 1024) {
        void reader.cancel().catch(() => {});
        return "payload_too_large";
      }
      body += decoder.decode(value, {stream:true});
    }
    body += decoder.decode();
    if (!body.trim()) return null;
    if (request.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
      return "invalid_request";
    }
    const parsed = JSON.parse(body);
    return parsed && Object.getPrototypeOf(parsed) === Object.prototype && Object.keys(parsed).length === 0
      ? null : "invalid_request";
  } catch {
    return "invalid_request";
  } finally {
    reader.releaseLock();
  }
}

function compatible(caps) {
  return caps.contract_version === 1 && caps.gateway_auth_configured === true &&
    caps.profile === "CLOUD_LITE" && caps.session_owned_reports === true &&
    caps.signed_evidence === true && caps.docker === false && caps.shell === false &&
    caps.untrusted_code_execution === false && caps.operator_dashboard === false;
}

export function createGateway(fetchUpstream = (url, options) => fetch(url, options), {timeout = 25000} = {}) {
  const buckets = new Map();
  let support;

  async function backend(path, options = {}) {
    const response = await fetchUpstream(HOST + path, {
      ...options, redirect: "error", signal: AbortSignal.timeout(timeout),
    });
    if (!response.headers.get("Content-Type")?.toLowerCase().startsWith("application/json")) throw Error("Unexpected format");
    const data = await response.json();
    if (!data || typeof data !== "object" || Array.isArray(data)) throw Error("Unexpected payload");
    return {status:response.status, data};
  }

  async function capabilities() {
    if (support && support.until > Date.now()) return support.data;
    const {status, data} = await backend("/capabilities");
    if (status !== 200) throw Error("Capability check failed");
    if (compatible(data)) support = {data, until:Date.now() + 15000};
    return data;
  }

  return {
    async fetch(request, env) {
      const url = new URL(request.url);
      const path = url.pathname;
      const method = request.method;
      if (path !== "/api" && !path.startsWith("/api/")) return env.ASSETS.fetch(request);
      const API_ROUTES = [
        "/api/health", "/api/capabilities", "/api/investigations",
        "/api/state", "/api/produck/status",
        "/api/blast-radius/options", "/api/blast-radius/export",
        "/api/run", "/api/run/trace",
        "/api/kill", "/api/resume", "/api/issue", "/api/approve",
      ];
      if (path !== "/api/health" && path !== "/api/capabilities" && path !== LIST && !DETAIL.test(path) && !API_ROUTES.includes(path)) {
        return fail("not_found");
      }
      const create = path === LIST && method === "POST";
      if (method !== "GET" && !create) return fail("method_not_allowed", {Allow:path === LIST ? "GET, POST" : "GET"});
      const origin = env.MERGEMIND_ALLOWED_ORIGIN || url.origin;
      const supplied = request.headers.get("Origin");
      if ((supplied && supplied !== origin) || (create && supplied !== origin)) return fail("origin_not_allowed");
      if (url.search) return fail("invalid_request");
      if (limited(buckets, request, env)) return fail("rate_limited", {"Retry-After":"2"});
      try {
        const target = path.slice(4);
        if (new URL(env.MERGEMIND_RENDER_URL).href !== HOST + "/") return fail("unavailable");
        if (path === "/api/health") {
          const {status, data} = await backend(target);
          if (status !== 200 || data.profile !== "CLOUD_LITE") return fail("unavailable");
          const healthy = data.status === "ok" && data.storage === "ok";
          return json({profile:"CLOUD_LITE", status:healthy ? "ok" : "degraded",
            storage:healthy ? "ok" : "unavailable"}, 200);
        }
        const caps = await capabilities();
        const secret = env.MERGEMIND_CLOUD_API_KEY?.trim();
        const ready = !!secret && compatible(caps);
        if (path === "/api/capabilities") {
          return json({profile:caps.profile === "CLOUD_LITE" ? "CLOUD_LITE" : "unavailable",
            contract_version:caps.contract_version === 1 ? 1 : null, live_investigation_ready:ready,
            providers_configured:{produck:caps.providers_configured?.produck === true,
              model:caps.providers_configured?.model === true},
            docker:caps.docker === true, shell:caps.shell === true, operator_dashboard:caps.operator_dashboard === true,
            untrusted_code_execution:caps.untrusted_code_execution === true, signed_evidence:caps.signed_evidence === true,
            session_owned_reports:caps.session_owned_reports === true}, 200);
        }
        if (!ready) return fail("unavailable");
        const key = await keyFor(secret);
        const browser = await session(request, key, path === LIST && !create);
        if (browser.error) return fail(browser.error, browser.headers);
        const stamp = browser.id + ":" + browser.now;
        const headers = {Accept:"application/json", Authorization:"Bearer " + stamp + ":" + await sign(key, stamp)};
        let body;
        if (create) {
          const invalid = await checkBody(request);
          if (invalid) return fail(invalid);
          body = "{}";
          headers["Content-Type"] = "application/json";
        }
        const reply = await backend(target, {method, headers, body});
        if (reply.status === (create ? 202 : 200)) return json(reply.data, reply.status, browser.headers);
        switch (reply.status) {
          case 400: return fail("invalid_request");
          // A valid browser cookie cannot repair a Worker-to-Render signing mismatch.
          case 401: return fail("unavailable");
          case 404: return fail("not_found");
          case 409: return fail("not_completed");
          case 413: return fail("payload_too_large");
          case 429: {
            const code = ["busy", "session_quota", "global_quota"].includes(reply.data.code) ? reply.data.code : "rate_limited";
            return fail(code, ["busy", "rate_limited"].includes(code) ? {"Retry-After":"2"} : {});
          }
          case 503: return fail(reply.data.code === "storage_unavailable" ? "storage_unavailable" : "unavailable");
          default: return fail("unavailable");
        }
      } catch (error) {
        if (error?.name === "TimeoutError" || error?.name === "AbortError") return fail("timeout");
        return fail("unavailable");
      }
    },
  };
}

export default createGateway();
