#!/usr/bin/env node
/**
 * MergeMind Cloudflare Worker API Gateway
 *
 * Sits in front of the Render-hosted CLOUD_LITE backend. Enforces:
 *   - CORS restricted to the allowed frontend origin
 *   - Route and method allowlists (no unrestricted proxying)
 *   - Request size limits
 *   - Authentication header forwarding (X-API-Key)
 *   - Simple rate limiting per client IP
 *   - Sanitized error responses (no credential leakage)
 *   - No backend credentials exposed in browser JavaScript
 *
 * Configured via wrangler.toml secrets:
 *   MERGEMIND_RENDER_URL   - Render backend URL (e.g. https://mergemind-ai-backend.onrender.com)
 *   MERGEMIND_ALLOWED_ORIGIN - Allowed CORS origin (Cloudflare Workers URL)
 *   MERGEMIND_RATE_LIMIT_RPS - Requests per second per client
 *   MERGEMIND_RATE_LIMIT_BURST - Burst capacity
 */

// ---------------------------------------------------------------------------
// Configuration (from wrangler.toml vars/secrets)
// ---------------------------------------------------------------------------

const RENDER_URL = __MERGEMIND_RENDER_URL__ || "";
const ALLOWED_ORIGIN = __MERGEMIND_ALLOWED_ORIGIN__ || "https://calm-mode-99b7.mohammadabdulrehman717.workers.dev";
const RATE_LIMIT_RPS = parseFloat(__MERGEMIND_RATE_LIMIT_RPS__ || "2.0");
const RATE_LIMIT_BURST = parseInt(__MERGEMIND_RATE_LIMIT_BURST__ || "5", 10);
const MAX_REQUEST_BYTES = parseInt(__MERGEMIND_MAX_REQUEST_BYTES__ || "65536", 10);

// Route allowlist: path -> allowed HTTP methods
// Only these routes are proxied to Render. Everything else returns 404.
// All paths are under /api/ to avoid conflicting with static asset routes.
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

// ---------------------------------------------------------------------------
// Worker entry point
// ---------------------------------------------------------------------------

export default {
  async fetch(request, env, ctx) {
    // Allow wrangler secrets to override build-time constants
    const renderUrl = env.MERGEMIND_RENDER_URL || RENDER_URL;
    const allowedOrigin = env.MERGEMIND_ALLOWED_ORIGIN || ALLOWED_ORIGIN;

    const origin = request.headers.get("Origin") || "";
    const url = new URL(request.url);
    const pathname = url.pathname;
    const method = request.method;

    // CORS preflight
    if (method === "OPTIONS") {
      if (isAllowedRoute(pathname, method)) {
        return new Response(null, {
          status: 204,
          headers: corsHeaders(origin),
        });
      }
      return sanitizedError("route not allowed", 404, origin);
    }

    // CORS origin check
    if (origin && origin !== allowedOrigin) {
      return sanitizedError("origin not allowed", 403, origin);
    }

    // Route allowlist - only /api/* routes are proxied
    if (!isAllowedRoute(pathname, method)) {
      return sanitizedError("route not allowed", 404, origin);
    }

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

    // Forward to Render backend (strip /api/ prefix)
    try {
      const targetPath = pathname.replace(/^\/api/, "");
      const targetUrl = renderUrl + targetPath + url.search;
      const forwardHeaders = {};
      const apiKey = request.headers.get("X-API-Key");
      if (apiKey) {
        forwardHeaders["X-API-Key"] = apiKey;
      }
      if (method === "POST") {
        forwardHeaders["Content-Type"] = "application/json";
      }

      const response = await fetch(targetUrl, {
        method,
        headers: forwardHeaders,
        body: method === "POST" ? await request.arrayBuffer() : undefined,
      });

      const responseBody = await response.text();
      let parsed;
      try {
        parsed = JSON.parse(responseBody);
      } catch {
        parsed = { raw: responseBody };
      }

      // Sanitize: strip any internal fields that might leak credentials
      if (parsed && typeof parsed === "object") {
        delete parsed._internal;
        delete parsed._debug;
      }

      return new Response(JSON.stringify(parsed), {
        status: response.status,
        headers: {
          ...corsHeaders(origin),
          "Content-Type": "application/json",
        },
      });
    } catch (err) {
      // Fail closed: return generic error, never leak backend details
      return sanitizedError("backend unavailable", 502, origin);
    }
  },
};
