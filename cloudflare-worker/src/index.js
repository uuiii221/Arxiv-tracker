const GITHUB_API_BASE = "https://api.github.com";
const GITHUB_API_VERSION = "2022-11-28";
const DEFAULT_MAX_ATTEMPTS = 3;
const RETRY_DELAYS_MS = [2000, 5000];

function defaultSleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function timingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") {
    return false;
  }
  const encoder = new TextEncoder();
  const aBytes = encoder.encode(a);
  const bBytes = encoder.encode(b);
  if (aBytes.length !== bBytes.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < aBytes.length; i += 1) {
    diff |= aBytes[i] ^ bBytes[i];
  }
  return diff === 0;
}

function normalizeBooleanString(value, fallback) {
  const raw = value === undefined || value === null || value === "" ? fallback : String(value);
  const normalized = raw.trim().toLowerCase();
  if (normalized === "true" || normalized === "false") {
    return normalized;
  }
  throw new Error(`Invalid boolean string "${raw}"; expected "true" or "false".`);
}

function isRetryableStatus(status) {
  return status === 429 || (status >= 500 && status <= 599);
}

export async function dispatchWorkflow(env, options = {}) {
  const {
    fetchImpl = fetch,
    sleepImpl = defaultSleep,
    maxAttempts = DEFAULT_MAX_ATTEMPTS,
    sendEmailOverride,
    triggerSourceOverride,
  } = options;

  const token = (env.GITHUB_TOKEN || "").trim();
  const owner = (env.GITHUB_OWNER || "").trim();
  const repo = (env.GITHUB_REPO || "").trim();
  const workflow = (env.GITHUB_WORKFLOW || "digest.yml").trim();
  const ref = (env.GITHUB_REF || "main").trim();
  const sendEmail = normalizeBooleanString(sendEmailOverride ?? env.SEND_EMAIL, "true");
  const triggerSource = String(triggerSourceOverride ?? env.TRIGGER_SOURCE ?? "cloudflare-cron").trim() || "cloudflare-cron";

  if (!token) {
    throw new Error("Missing GITHUB_TOKEN secret. Run `wrangler secret put GITHUB_TOKEN`.");
  }
  if (!owner || !repo) {
    throw new Error("Missing GITHUB_OWNER or GITHUB_REPO variable in wrangler.toml.");
  }

  const url =
    `${GITHUB_API_BASE}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}` +
    `/actions/workflows/${encodeURIComponent(workflow)}/dispatches`;

  const payload = {
    ref,
    inputs: {
      send_email: sendEmail,
      trigger_source: triggerSource,
    },
  };

  let lastError;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      const response = await fetchImpl(url, {
        method: "POST",
        headers: {
          Accept: "application/vnd.github+json",
          Authorization: `Bearer ${token}`,
          "X-GitHub-Api-Version": GITHUB_API_VERSION,
          "Content-Type": "application/json",
          "User-Agent": "arxiv-tracker-cloudflare-cron",
        },
        body: JSON.stringify(payload),
      });

      if (response.status === 204 || (response.status >= 200 && response.status < 300)) {
        console.log(
          `[arxiv-tracker-cron] Dispatched ${owner}/${repo}/${workflow}@${ref} ` +
            `(send_email=${sendEmail}, trigger_source=${triggerSource}, attempt=${attempt}, status=${response.status})`
        );
        return {
          ok: true,
          status: response.status,
          attempt,
          url,
          payload,
        };
      }

      const bodyText = await response.text();
      const message =
        `GitHub workflow_dispatch failed with HTTP ${response.status} on attempt ${attempt}/${maxAttempts}: ` +
        bodyText.slice(0, 500);

      if (!isRetryableStatus(response.status) || attempt === maxAttempts) {
        throw new Error(message);
      }

      console.warn(`[arxiv-tracker-cron] ${message}; retrying...`);
      lastError = new Error(message);
    } catch (error) {
      lastError = error;
      const isNonRetryable = error instanceof Error && /HTTP 4(?!29)\d\d/.test(error.message);
      if (isNonRetryable || attempt === maxAttempts) {
        throw error;
      }
      console.warn(`[arxiv-tracker-cron] Attempt ${attempt}/${maxAttempts} threw: ${error.message}; retrying...`);
    }

    const delayMs = RETRY_DELAYS_MS[Math.min(attempt - 1, RETRY_DELAYS_MS.length - 1)];
    await sleepImpl(delayMs);
  }

  throw lastError || new Error("Unexpected retry loop termination.");
}

export default {
  async scheduled(controller, env, ctx) {
    console.log(
      `[arxiv-tracker-cron] Cron fired: pattern="${controller.cron}" scheduledTime=${new Date(controller.scheduledTime).toISOString()}`
    );
    await dispatchWorkflow(env);
  },

  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return Response.json({
        status: "ok",
        target: `${env.GITHUB_OWNER || ""}/${env.GITHUB_REPO || ""}/${env.GITHUB_WORKFLOW || "digest.yml"}`,
        cron: "17 19 * * *",
      });
    }

    if (request.method === "POST" && url.pathname === "/trigger") {
      const secret = (env.TRIGGER_SECRET || "").trim();
      if (!secret) {
        return new Response("Not Found", { status: 404 });
      }
      const authHeader = request.headers.get("Authorization") || "";
      const expected = `Bearer ${secret}`;
      if (!timingSafeEqual(authHeader, expected)) {
        return new Response("Unauthorized", { status: 401 });
      }
      const sendEmailParam = url.searchParams.get("send_email");
      const result = await dispatchWorkflow(env, {
        sendEmailOverride: sendEmailParam ?? undefined,
        triggerSourceOverride: "cloudflare-manual-http",
      });
      return Response.json(result, { status: 202 });
    }

    return new Response("Not Found", { status: 404 });
  },
};
