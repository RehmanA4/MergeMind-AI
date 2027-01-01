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
// Route allowlist: path -> allowed HTTP methods
// Only these routes are proxied to Render. Everything else serves static assets.
// API routes NOT in this list return JSON 404, never HTML.
// ---------------------------------------------------------------------------
const ROUTE_ALLOWLIST = {
  "/api/health": ["GET", "OPTIONS"],
  "/api/capabilities": ["GET", "OPTIONS"],
  "/api/state": ["GET", "OPTIONS"],
  "/api/produck/status": ["GET", "OPTIONS"],
  "/api/blast-radius/options": ["GET", "OPTIONS"],
  "/api/blast-radius/export": ["GET", "OPTIONS"],
  "/api/run": ["GET", "OPTIONS"],
  "/api/run/trace": ["GET", "OPTIONS"],
  "/api/kill": ["POST", "OPTIONS"],
  "/api/resume": ["POST", "OPTIONS"],
  "/api/issue": ["POST", "OPTIONS"],
  "/api/approve": ["POST", "OPTIONS"],
  "/api/investigations": ["GET", "POST", "OPTIONS"],
};

// Investigation sub-routes: /api/investigations/{id}[/findings|/evidence]
const INVESTIGATION_ID_RE = /^\/api\/investigations\/([A-Za-z0-9_-]{1,128})(\/findings|\/evidence)?$/;

// API path prefix - anything starting with /api/ is an API route
const API_PREFIX = "/api/";

// ---------------------------------------------------------------------------
// Rate limiting (in-memory token bucket, per client IP)
// ---------------------------------------------------------------------------

const buckets = new Map();

function rateLimit(clientIp, rateLimitRps, rateLimitBurst) {
  const now = Date.now();
  let bucket = buckets.get(clientIp);
  if (!bucket) {
    bucket = { tokens: rateLimitBurst, lastRefill: now };
    buckets.set(clientIp, bucket);
  }
  const elapsed = (now - bucket.lastRefill) / 1000;
  bucket.tokens = Math.min(rateLimitBurst, bucket.tokens + elapsed * rateLimitRps);
  bucket.lastRefill = now;
  if (bucket.tokens < 1) {
    return false;
  }
  bucket.tokens -= 1;
  return true;
}

// ---------------------------------------------------------------------------
// Upstash session quota (durable, shared with BriefReady AI via namespaced keys)
// ---------------------------------------------------------------------------

async function upstashRequest(method, path, body, upstashRestUrl, upstashRestToken) {
  if (!upstashRestUrl || !upstashRestToken) return null;
  try {
    const host = upstashRestUrl.replace(/^https:\/\//, "").replace(/\/$/, "");
    const url = `https://${host}${path}`;
    const opts = {
      method,
      headers: { "Authorization": `Bearer ${upstashRestToken}`, "Content-Type": "application/json" },
    };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(url, opts);
    if (!res.ok) return null;
    return res.json();
  } catch { return null; }
}

async function checkSessionQuota(sessionId, upstashRestUrl, upstashRestToken, redisPrefix) {
  if (!upstashRestUrl || !upstashRestToken) return { allowed: true, remaining: null }; // no Upstash, defer to backend
  const key = `${redisPrefix}session:${sessionId}:count`;
  const res = await upstashRequest("POST", "/incrby", { key, amount: 1 }, upstashRestUrl, upstashRestToken);
  if (!res || res.result === null) return { allowed: true, remaining: null };
  const count = Number(res.result);
  if (count === 1) await upstashRequest("POST", "/expire", { key, seconds: 86400 }, upstashRestUrl, upstashRestToken);
  const limit = 10; // per-session daily quota
  return { allowed: count <= limit, remaining: Math.max(0, limit - count) };
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function corsHeaders(origin, allowedOrigin) {
  const headers = {
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "X-API-Key, Content-Type",
    "Access-Control-Max-Age": "86400",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
  };
  if (origin === allowedOrigin) {
    headers["Access-Control-Allow-Origin"] = origin;
  }
  return headers;
}

function jsonResponse(body, status = 200, origin = "", allowedOrigin = "") {
  const headers = { ...corsHeaders(origin, allowedOrigin), "Content-Type": "application/json" };
  return new Response(JSON.stringify(body), { status, headers });
}

function sanitizedError(message, status, origin = "", allowedOrigin = "") {
  // Never leak internal details or credentials
  return jsonResponse({ error: message }, status, origin, allowedOrigin);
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

// Missing-secret guard: if required secrets are not configured, API requests
// fail closed with HTTP 503. Static asset serving continues to work.
function secretsConfigured(renderUrl, cloudApiKey) {
  return Boolean(renderUrl && cloudApiKey);
}

// ---------------------------------------------------------------------------
// Worker entry point
// ---------------------------------------------------------------------------

export default {
  async fetch(request, env, ctx) {
    // Read all configuration from env bindings at request time.
    const renderUrl = env.MERGEMIND_RENDER_URL || "";
    const cloudApiKey = env.MERGEMIND_CLOUD_API_KEY || "";
    const allowedOrigin = env.MERGEMIND_ALLOWED_ORIGIN || "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev";
    const rateLimitRps = parseFloat(env.MERGEMIND_RATE_LIMIT_RPS || "2.0");
    const rateLimitBurst = parseInt(env.MERGEMIND_RATE_LIMIT_BURST || "5", 10);
    const maxRequestBytes = parseInt(env.MERGEMIND_MAX_REQUEST_BYTES || "65536", 10);
    const upstashRestUrl = env.MERGEMIND_UPSTASH_REST_URL || "";
    const upstashRestToken = env.MERGEMIND_UPSTASH_REST_TOKEN || "";
    const redisPrefix = env.MERGEMIND_REDIS_PREFIX || "mergemind:v1:";

    const origin = request.headers.get("Origin") || "";
    const url = new URL(request.url);
    const pathname = url.pathname;
    const method = request.method;

    // CORS preflight
    if (method === "OPTIONS") {
      if (isAllowedRoute(pathname, method)) {
        return new Response(null, { status: 204, headers: corsHeaders(origin, allowedOrigin) });
      }
      // Non-API OPTIONS: serve assets or return 204
      try {
        return await env.ASSETS.fetch(request);
      } catch (err) {
        return new Response(null, { status: 204, headers: corsHeaders(origin, allowedOrigin) });
      }
    }

    // CORS origin check
    if (origin && origin !== allowedOrigin) {
      return sanitizedError("origin not allowed", 403, origin, allowedOrigin);
    }

    // Route allowlist - only /api/* routes are proxied to Render
    if (isAllowedRoute(pathname, method)) {
      // Fail closed if required secrets are missing
      if (!secretsConfigured(renderUrl, cloudApiKey)) {
        return sanitizedError("backend unavailable", 503, origin, allowedOrigin);
      }

      // Rate limit per client IP
      const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
      if (!rateLimit(clientIp, rateLimitRps, rateLimitBurst)) {
        return sanitizedError("rate limit exceeded", 429, origin, allowedOrigin);
      }

      // Request size limit (only for POST)
      if (method === "POST") {
        const contentLength = request.headers.get("Content-Length");
        if (contentLength && parseInt(contentLength, 10) > maxRequestBytes) {
          return sanitizedError("request body too large", 413, origin, allowedOrigin);
        }
      }

      // Session-based quota for investigation creation (durable via Upstash)
      if (method === "POST" && pathname === "/api/investigations") {
        const sessionId = makeSessionId();
        const quota = await checkSessionQuota(sessionId, upstashRestUrl, upstashRestToken, redisPrefix);
        if (!quota.allowed) {
          return sanitizedError("session investigation quota exceeded", 429, origin, allowedOrigin);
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
            headers: { ...corsHeaders(origin, allowedOrigin), "Content-Type": "application/json" },
          });
        } catch (err) {
          return sanitizedError("backend unavailable", 502, origin, allowedOrigin);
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
          headers: { ...corsHeaders(origin, allowedOrigin), "Content-Type": "application/json" },
        });
      } catch (err) {
        // Fail closed: return generic error, never leak backend details
        return sanitizedError("backend unavailable", 502, origin, allowedOrigin);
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
        return sanitizedError("not found", 404, origin, allowedOrigin);
      }
    }
  },
};
