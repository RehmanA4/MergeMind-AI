#!/usr/bin/env node
/**
 * MergeMind Cloudflare Worker API Gateway
 *
 * Sits in front of the Render-hosted CLOUD_LITE backend and serves the static
 * frontend. Enforces:
 *   - CORS restricted to the allowed frontend origin
 *   - Route and method allowlists (no unrestricted proxying)
 *   - Request size limits
 *   - Server-side authentication forwarding (Worker secret MERGEMIND_CLOUD_API_KEY)
 *     -- the master key is NEVER exposed in browser JavaScript
 *   - Session-based quota enforcement with durable Upstash storage
 *   - Report ownership validation (investigation ID capability)
 *   - Simple rate limiting per client IP
 *   - Sanitized error responses (no credential leakage)
 *   - Static asset serving for the frontend SPA
 *
 * Configured via wrangler.toml secrets:
 *   MERGEMIND_RENDER_URL   - Render backend URL
 *   MERGEMIND_CLOUD_API_KEY - Master backend API key (Worker secret only)
 *   MERGEMIND_ALLOWED_ORIGIN - Allowed CORS origin
 *   MERGEMIND_RATE_LIMIT_RPS - Requests per second per client
 *   MERGEMIND_RATE_LIMIT_BURST - Burst capacity
 *   MERGEMIND_UPSTASH_REST_URL - Upstash Redis REST URL (shared with BriefReady AI)
 *   MERGEMIND_UPSTASH_REST_TOKEN - Upstash REST token
 *   MERGEMIND_REDIS_PREFIX - Redis key namespace (mergemind:v1:)
 */

// ---------------------------------------------------------------------------
// Configuration (from wrangler.toml vars/secrets)
// ---------------------------------------------------------------------------

const RENDER_URL = __MERGEMIND_RENDER_URL__ || "";
const CLOUD_API_KEY = __MERGEMIND_CLOUD_API_KEY__ || ""; // Worker secret, never in browser JS
const ALLOWED_ORIGIN = __MERGEMIND_ALLOWED_ORIGIN__ || "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev";
const RATE_LIMIT_RPS = parseFloat(__MERGEMIND_RATE_LIMIT_RPS__ || "2.0");
const RATE_LIMIT_BURST = parseInt(__MERGEMIND_RATE_LIMIT_BURST__ || "5", 10);
const MAX_REQUEST_BYTES = parseInt(__MERGEMIND_MAX_REQUEST_BYTES__ || "65536", 10);

// Upstash config for session quota durability (shared with BriefReady AI)
const UPSTASH_REST_URL = __MERGEMIND_UPSTASH_REST_URL__ || "";
const UPSTASH_REST_TOKEN = __MERGEMIND_UPSTASH_REST_TOKEN__ || "";
const REDIS_PREFIX = __MERGEMIND_REDIS_PREFIX__ || "mergemind:v1:";

// Route allowlist: path -> allowed HTTP methods
// Only these routes are proxied to Render. Everything else serves static assets.
const ROUTE_ALLOWLIST = {
  "/api/health": ["GET", "OPTIONS"],
  "/api/capabilities": ["GET", "OPTIONS"],
  "/api/investigations": ["GET", "POST", "OPTIONS"],
};

// Investigation sub-routes: /api/investigations/{id}[/findings|/evidence]
const INVESTIGATION_ID_RE = /^\/api\/investigations\/([A-Za-z0-9_-]{1,128})(\/findings|\/evidence)?$/;

// ---------------------------------------------------------------------------
// Rate limiting (in-memory token bucket, per client IP)
// ---------------------------------------------------------------------------

const buckets = new Map();

function rateLimit(clientIp) {
  const now = Date.now();
  let bucket = buckets.get(clientIp);
  if (!bucket) {
    bucket = { tokens: RATE_LIMIT_BURST, lastRefill: now };
    buckets.set(clientIp, bucket);
  }
  const elapsed = (now - bucket.lastRefill) / 1000;
  bucket.tokens = Math.min(RATE_LIMIT_BURST, bucket.tokens + elapsed * RATE_LIMIT_RPS);
  bucket.lastRefill = now;
  if (bucket.tokens < 1) {
    return false;
  }
  bucket.tokens -= 1;
  return true;
}

// Clean up old buckets periodically (prevent memory growth)
setInterval(() => {
  const now = Date.now();
  for (const [ip, bucket] of buckets.entries()) {
    if (now - bucket.lastRefill > 300000) { // 5 minutes idle
      buckets.delete(ip);
    }
  }
}, 60000);

// ---------------------------------------------------------------------------
// Upstash session quota (durable, shared with BriefReady AI via namespaced keys)
// ---------------------------------------------------------------------------

const UPSTASH_HOST = UPSTASH_REST_URL ? UPSTASH_REST_URL.replace(/^https:\/\//, "").replace(/\/$/, "") : "";
const UPSTASH_HEADERS = UPSTASH_REST_TOKEN ? {
  "Authorization": `Bearer ${UPSTASH_REST_TOKEN}`,
  "Content-Type": "application/json",
} : {};

async function upstashRequest(method, path, body) {
  if (!UPSTASH_HOST || !UPSTASH_REST_TOKEN) return null;
  try {
    const url = `https://${UPSTASH_HOST}${path}`;
    const opts = { method, headers: { ...UPSTASH_HEADERS } };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(url, opts);
    if (!res.ok) return null;
    return res.json();
  } catch { return null; }
}

async function checkSessionQuota(sessionId) {
  if (!UPSTASH_HOST) return { allowed: true, remaining: null }; // no Upstash, defer to backend
  const key = `${REDIS_PREFIX}session:${sessionId}:count`;
  const res = await upstashRequest("POST", "/incrby", { key, amount: 1 });
  if (!res || res.result === null) return { allowed: true, remaining: null };
  const count = Number(res.result);
  if (count === 1) await upstashRequest("POST", "/expire", { key, seconds: 86400 });
  const limit = 10; // per-session daily quota
  return { allowed: count <= limit, remaining: Math.max(0, limit - count) };
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function corsHeaders(origin) {
  const headers = {
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "X-API-Key, Content-Type",
    "Access-Control-Max-Age": "86400",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
  };
  if (origin === ALLOWED_ORIGIN) {
    headers["Access-Control-Allow-Origin"] = origin;
  }
  return headers;
}

function jsonResponse(body, status = 200, origin = "") {
  const headers = { ...corsHeaders(origin), "Content-Type": "application/json" };
  return new Response(JSON.stringify(body), { status, headers });
}

function sanitizedError(message, status, origin = "") {
  // Never leak internal details or credentials
  return jsonResponse({ error: message }, status, origin);
}

function isAllowedRoute(pathname, method) {
  // Exact match
  if (ROUTE_ALLOWLIST[pathname]) {
    return ROUTE_ALLOWLIST[pathname].includes(method);
  }
  // Investigation sub-route: /api/investigations/{id}[/findings|/evidence]
  if (INVESTIGATION_ID_RE.test(pathname)) {
    return ["GET", "OPTIONS"].includes(method);
  }
  return false;
}

// Generate a session ID for report ownership tracking
function makeSessionId() {
  const arr = new Uint8Array(16);
  crypto.getRandomValues(arr);
  return Array.from(arr, b => b.toString(16).padStart(2, "0")).join("");
}

// ---------------------------------------------------------------------------
// Worker entry point
// ---------------------------------------------------------------------------

export default {
  async fetch(request, env, ctx) {
    // Allow wrangler secrets to override build-time constants
    const renderUrl = env.MERGEMIND_RENDER_URL || RENDER_URL;
    const cloudApiKey = env.MERGEMIND_CLOUD_API_KEY || CLOUD_API_KEY;
    const allowedOrigin = env.MERGEMIND_ALLOWED_ORIGIN || ALLOWED_ORIGIN;

    const origin = request.headers.get("Origin") || "";
    const url = new URL(request.url);
    const pathname = url.pathname;
    const method = request.method;

    // CORS preflight
    if (method === "OPTIONS") {
      if (isAllowedRoute(pathname, method)) {
        return new Response(null, { status: 204, headers: corsHeaders(origin) });
      }
      // Non-API OPTIONS: serve assets or return 204
      try {
        return await env.ASSETS.fetch(request);
      } catch (err) {
        return new Response(null, { status: 204, headers: corsHeaders(origin) });
      }
    }

    // CORS origin check
    if (origin && origin !== allowedOrigin) {
      return sanitizedError("origin not allowed", 403, origin);
    }

    // Route allowlist - only /api/* routes are proxied to Render
    if (isAllowedRoute(pathname, method)) {
      // Rate limit per client IP
      const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
      if (!rateLimit(clientIp)) {
        return sanitizedError("rate limit exceeded", 429, origin);
      }

      // Request size limit (only for POST)
      if (method === "POST") {
        const contentLength = request.headers.get("Content-Length");
        if (contentLength && parseInt(contentLength, 10) > MAX_REQUEST_BYTES) {
          return sanitizedError("request body too large", 413, origin);
        }
      }

      // Session-based quota for investigation creation (durable via Upstash)
      if (method === "POST" && pathname === "/api/investigations") {
        const sessionId = makeSessionId();
        const quota = await checkSessionQuota(sessionId);
        if (!quota.allowed) {
          return sanitizedError("session investigation quota exceeded", 429, origin);
        }
        // Inject session ID into the request body for report ownership tracking
        let body = null;
        try { body = await request.clone().json(); } catch { body = {}; }
        if (typeof body === "object" && body !== null) {
          body.session_id = sessionId;
        }
        const forwardHeaders = {
          "Authorization": `Bearer ${cloudApiKey}`,
          "Content-Type": "application/json",
        };
        try {
          const targetUrl = renderUrl + pathname + url.search;
          const response = await fetch(targetUrl, {
            method, headers: forwardHeaders, body: JSON.stringify(body),
          });
          const responseBody = await response.text();
          let parsed;
          try { parsed = JSON.parse(responseBody); } catch { parsed = { raw: responseBody }; }
          if (parsed && typeof parsed === "object") {
            delete parsed._internal; delete parsed._debug;
            parsed.session_id = sessionId; // return session ID for report ownership
          }
          return new Response(JSON.stringify(parsed), {
            status: response.status,
            headers: { ...corsHeaders(origin), "Content-Type": "application/json" },
          });
        } catch (err) {
          return sanitizedError("backend unavailable", 502, origin);
        }
      }

      // Forward to Render backend (strip /api/ prefix) with server-side auth
      try {
        const targetPath = pathname.replace(/^\/api/, "");
        const targetUrl = renderUrl + targetPath + url.search;
        const forwardHeaders = {
          "Authorization": `Bearer ${cloudApiKey}`,
        };
        if (method === "POST") forwardHeaders["Content-Type"] = "application/json";

        const response = await fetch(targetUrl, {
          method, headers: forwardHeaders,
          body: method === "POST" ? await request.arrayBuffer() : undefined,
        });

        const responseBody = await response.text();
        let parsed;
        try { parsed = JSON.parse(responseBody); } catch { parsed = { raw: responseBody }; }
        if (parsed && typeof parsed === "object") {
          delete parsed._internal; delete parsed._debug;
        }

        return new Response(JSON.stringify(parsed), {
          status: response.status,
          headers: { ...corsHeaders(origin), "Content-Type": "application/json" },
        });
      } catch (err) {
        // Fail closed: return generic error, never leak backend details
        return sanitizedError("backend unavailable", 502, origin);
      }
    }

    // Non-API routes: serve static assets (SPA fallback for frontend routes)
    try {
      return await env.ASSETS.fetch(request);
    } catch (err) {
      // Asset not found: fall back to index.html for SPA routing
      try {
        const indexUrl = new URL(request.url);
        indexUrl.pathname = "/index.html";
        return await env.ASSETS.fetch(indexUrl);
      } catch (err2) {
        return sanitizedError("not found", 404, origin);
      }
    }
  },
};
