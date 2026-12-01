import test from "node:test";
import assert from "node:assert/strict";
import worker, { dispatchWorkflow } from "../src/index.js";

const baseEnv = {
  GITHUB_TOKEN: "github_pat_test_token",
  GITHUB_OWNER: "uuiii221",
  GITHUB_REPO: "Arxiv-tracker",
  GITHUB_WORKFLOW: "digest.yml",
  GITHUB_REF: "main",
  SEND_EMAIL: "true",
  TRIGGER_SOURCE: "cloudflare-cron",
};

test("dispatchWorkflow sends expected GitHub workflow_dispatch request", async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    return new Response(null, { status: 204 });
  };

  const result = await dispatchWorkflow(baseEnv, { fetchImpl });

  assert.equal(result.ok, true);
  assert.equal(result.status, 204);
  assert.equal(result.attempt, 1);
  assert.equal(calls.length, 1);
  assert.equal(
    calls[0].url,
    "https://api.github.com/repos/uuiii221/Arxiv-tracker/actions/workflows/digest.yml/dispatches"
  );
  assert.equal(calls[0].init.method, "POST");
  assert.equal(calls[0].init.headers.Authorization, "Bearer github_pat_test_token");
  assert.equal(calls[0].init.headers["X-GitHub-Api-Version"], "2022-11-28");
  assert.deepEqual(JSON.parse(calls[0].init.body), {
    ref: "main",
    inputs: {
      send_email: "true",
      trigger_source: "cloudflare-cron",
    },
  });
});

test("dispatchWorkflow fails fast when GITHUB_TOKEN is missing", async () => {
  let called = false;
  await assert.rejects(
    () =>
      dispatchWorkflow(
        { ...baseEnv, GITHUB_TOKEN: "" },
        {
          fetchImpl: async () => {
            called = true;
            return new Response(null, { status: 204 });
          },
        }
      ),
    /Missing GITHUB_TOKEN/
  );
  assert.equal(called, false);
});

test("dispatchWorkflow retries on 5xx and succeeds on subsequent 204", async () => {
  let attempts = 0;
  const sleeps = [];
  const fetchImpl = async () => {
    attempts += 1;
    if (attempts < 3) {
      return new Response("upstream error", { status: 502 });
    }
    return new Response(null, { status: 204 });
  };

  const result = await dispatchWorkflow(baseEnv, {
    fetchImpl,
    sleepImpl: async (ms) => sleeps.push(ms),
  });

  assert.equal(result.ok, true);
  assert.equal(result.attempt, 3);
  assert.deepEqual(sleeps, [2000, 5000]);
});

test("dispatchWorkflow does not retry non-retryable 4xx errors", async () => {
  let attempts = 0;
  await assert.rejects(
    () =>
      dispatchWorkflow(baseEnv, {
        fetchImpl: async () => {
          attempts += 1;
          return new Response('{"message":"Bad credentials"}', { status: 401 });
        },
        sleepImpl: async () => {
          throw new Error("sleep should not be called for 401");
        },
      }),
    /HTTP 401/
  );
  assert.equal(attempts, 1);
});

test("fetch handler exposes /health and blocks /trigger without TRIGGER_SECRET", async () => {
  const healthRes = await worker.fetch(new Request("https://example.workers.dev/health"), baseEnv);
  assert.equal(healthRes.status, 200);
  const healthBody = await healthRes.json();
  assert.equal(healthBody.status, "ok");
  assert.equal(healthBody.cron, "17 19 * * *");

  const triggerNoSecret = await worker.fetch(
    new Request("https://example.workers.dev/trigger", { method: "POST" }),
    baseEnv
  );
  assert.equal(triggerNoSecret.status, 404);

  const triggerBadAuth = await worker.fetch(
    new Request("https://example.workers.dev/trigger", {
      method: "POST",
      headers: { Authorization: "Bearer wrong" },
    }),
    { ...baseEnv, TRIGGER_SECRET: "expected-secret" }
  );
  assert.equal(triggerBadAuth.status, 401);
});
