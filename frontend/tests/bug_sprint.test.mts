import assert from "node:assert/strict";
import test from "node:test";

// Minimal browser globals expected by api.ts
const storage = new Map<string, string>();
Object.defineProperty(globalThis, "localStorage", {
  value: {
    getItem: (k: string) => storage.get(k) ?? null,
    setItem: (k: string, v: string) => storage.set(k, v),
    removeItem: (k: string) => storage.delete(k),
  },
  configurable: true,
});

import {
  ConnectivityPollError,
  pollConnectivityJob,
  pollExistingConnectivityJob,
  type ConnectivityJob,
} from "../src/services/api.ts";
import { runConfirmedDelete } from "../src/remote/deleteDialog.ts";

function makeJob(id: number, status: string, error_message: string | null = null): ConnectivityJob {
  return {
    id,
    host_id: 7,
    status,
    error_message,
    check_id: null,
    created_at: "2026-12-20T00:00:00Z",
    started_at: null,
    completed_at: null,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

test("pollConnectivityJob polls same job ID until successful terminal state", async () => {
  const calls: string[] = [];
  const updates: string[] = [];
  const queue = [
    makeJob(42, "running"),
    makeJob(42, "successful", "SSH reachable"),
  ];

  globalThis.fetch = async (input: URL | RequestInfo, init?: RequestInit) => {
    const url = String(input);
    calls.push(`${init?.method ?? "GET"} ${url}`);
    if (url.endsWith("/test-connectivity-async")) {
      return jsonResponse(makeJob(42, "queued"), 202);
    }
    const next = queue.shift();
    assert.ok(next, "Unexpected extra poll request");
    return jsonResponse(next);
  };

  const result = await pollConnectivityJob(7, {
    intervalMs: 5,
    timeoutMs: 1000,
    onUpdate: (job) => updates.push(`${job.id}:${job.status}`),
  });

  assert.equal(result.id, 42);
  assert.equal(result.status, "successful");
  assert.deepEqual(calls, [
    "POST /api/inventory/hosts/7/test-connectivity-async",
    "GET /api/inventory/connectivity-jobs/42",
    "GET /api/inventory/connectivity-jobs/42",
  ]);
  assert.deepEqual(updates, ["42:queued", "42:running", "42:successful"]);
});

test("pollConnectivityJob stops immediately on failed and cancelled states", async () => {
  for (const terminal of ["failed", "cancelled"] as const) {
    let fetchCount = 0;
    globalThis.fetch = async (input: URL | RequestInfo) => {
      fetchCount += 1;
      const url = String(input);
      if (url.endsWith("/test-connectivity-async")) {
        return jsonResponse(makeJob(55, "queued"));
      }
      return jsonResponse(makeJob(55, terminal, `Ended as ${terminal}`));
    };

    const result = await pollConnectivityJob(7, { intervalMs: 5, timeoutMs: 1000 });
    assert.equal(result.status, terminal);
    assert.equal(fetchCount, 2);
  }
});

test("pollExistingConnectivityJob resumes existing job ID without starting another job", async () => {
  const calls: string[] = [];
  globalThis.fetch = async (input: URL | RequestInfo, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${String(input)}`);
    return jsonResponse(makeJob(99, "successful"));
  };

  const result = await pollExistingConnectivityJob(99, { intervalMs: 5, timeoutMs: 500 });
  assert.equal(result.id, 99);
  assert.equal(result.status, "successful");
  assert.deepEqual(calls, ["GET /api/inventory/connectivity-jobs/99"]);
});

test("pollConnectivityJob throws timeout error preserving job ID", async () => {
  globalThis.fetch = async (input: URL | RequestInfo) => {
    const url = String(input);
    if (url.endsWith("/test-connectivity-async")) {
      return jsonResponse(makeJob(71, "queued"));
    }
    return jsonResponse(makeJob(71, "running"));
  };

  await assert.rejects(
    () => pollConnectivityJob(7, { intervalMs: 10, timeoutMs: 35 }),
    (err: unknown) => {
      assert.ok(err instanceof ConnectivityPollError);
      assert.equal(err.code, "timeout");
      assert.equal(err.job?.id, 71);
      assert.equal(err.job?.status, "running");
      return true;
    }
  );
});

test("pollConnectivityJob throws network error preserving job ID", async () => {
  globalThis.fetch = async (input: URL | RequestInfo) => {
    const url = String(input);
    if (url.endsWith("/test-connectivity-async")) {
      return jsonResponse(makeJob(83, "running"));
    }
    throw new TypeError("Failed to fetch");
  };

  await assert.rejects(
    () => pollConnectivityJob(7, { intervalMs: 5, timeoutMs: 500 }),
    (err: unknown) => {
      assert.ok(err instanceof ConnectivityPollError);
      assert.equal(err.code, "network");
      assert.equal(err.job?.id, 83);
      assert.match(err.message, /Failed to fetch/);
      return true;
    }
  );
});

test("pollConnectivityJob cleans up on AbortSignal", async () => {
  const ac = new AbortController();
  globalThis.fetch = async (input: URL | RequestInfo) => {
    const url = String(input);
    if (url.endsWith("/test-connectivity-async")) {
      setTimeout(() => ac.abort(), 5);
      return jsonResponse(makeJob(91, "running"));
    }
    return jsonResponse(makeJob(91, "running"));
  };

  await assert.rejects(
    () => pollConnectivityJob(7, { intervalMs: 200, timeoutMs: 2000, signal: ac.signal }),
    (err: unknown) => {
      assert.ok(err instanceof ConnectivityPollError);
      assert.equal(err.code, "aborted");
      assert.equal(err.job?.id, 91);
      return true;
    }
  );
});

test("tunnel delete failure keeps dialog open, shows error, and allows retry to close", async () => {
  let target: { id: number; name: string } | null = { id: 12, name: "Internal DB Tunnel" };
  let deleting = false;
  let error: string | null = null;
  let refreshed = 0;
  let attempts = 0;

  const callbacks = {
    setDeleting: (v: boolean) => {
      deleting = v;
    },
    setError: (m: string | null) => {
      error = m;
    },
    setTarget: (t: { id: number; name: string } | null) => {
      target = t;
    },
  };

  const failOk = await runConfirmedDelete(
    target,
    deleting,
    async () => {
      attempts += 1;
      throw new Error("Tunnel is still active on worker");
    },
    async () => {
      refreshed += 1;
    },
    callbacks,
    "Failed to delete tunnel profile"
  );

  assert.equal(failOk, false);
  assert.equal(attempts, 1);
  assert.deepEqual(target, { id: 12, name: "Internal DB Tunnel" });
  assert.equal(error, "Tunnel is still active on worker");
  assert.equal(deleting, false);
  assert.equal(refreshed, 0);

  // Duplicate click while deletion is in progress is ignored
  const dupOk = await runConfirmedDelete(
    target,
    true,
    async () => {
      attempts += 1;
    },
    async () => {
      refreshed += 1;
    },
    callbacks,
    "Failed to delete tunnel profile"
  );
  assert.equal(dupOk, false);
  assert.equal(attempts, 1);

  // Retry succeeds and closes dialog
  const retryOk = await runConfirmedDelete(
    target,
    deleting,
    async () => {
      attempts += 1;
    },
    async () => {
      refreshed += 1;
    },
    callbacks,
    "Failed to delete tunnel profile"
  );
  assert.equal(retryOk, true);
  assert.equal(attempts, 2);
  assert.equal(target, null);
  assert.equal(error, null);
  assert.equal(deleting, false);
  assert.equal(refreshed, 1);
});

test("RDP profile delete failure keeps dialog open and success closes it", async () => {
  let target: { id: number; name: string } | null = { id: 5, name: "Win11 Admin RDP" };
  let deleting = false;
  let error: string | null = null;
  let refreshed = 0;

  const callbacks = {
    setDeleting: (v: boolean) => {
      deleting = v;
    },
    setError: (m: string | null) => {
      error = m;
    },
    setTarget: (t: { id: number; name: string } | null) => {
      target = t;
    },
  };

  const failRes = await runConfirmedDelete(
    target,
    deleting,
    async () => {
      throw new Error("HTTP 500 deleting RDP profile");
    },
    async () => {
      refreshed += 1;
    },
    callbacks,
    "Failed to delete RDP profile"
  );

  assert.equal(failRes, false);
  assert.deepEqual(target, { id: 5, name: "Win11 Admin RDP" });
  assert.equal(error, "HTTP 500 deleting RDP profile");
  assert.equal(deleting, false);
  assert.equal(refreshed, 0);

  const okRes = await runConfirmedDelete(
    target,
    deleting,
    async () => {},
    async () => {
      refreshed += 1;
    },
    callbacks,
    "Failed to delete RDP profile"
  );

  assert.equal(okRes, true);
  assert.equal(target, null);
  assert.equal(error, null);
  assert.equal(deleting, false);
  assert.equal(refreshed, 1);
});
