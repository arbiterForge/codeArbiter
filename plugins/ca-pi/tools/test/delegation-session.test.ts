import { request as httpRequest } from "node:http";
import { describe, expect, test, vi } from "vitest";
import { createDelegationSession, startDelegationChannel } from "../src/delegation-session.ts";
import { createDelegationClient } from "../src/delegation-client.ts";
import { encodeOperationRequest } from "../src/delegation-contract.ts";
import type { OperationRequest, OperationResponse, RunGrant } from "../src/delegation-contract.ts";

const grant: RunGrant = { runId: "a".repeat(32), callerCorrelation: "b".repeat(64), role: "backend-author",
  worktree: "C:/fixture", tools: ["write"], maxOperations: 2, expiresAtMonotonicMs: 500 };
const request = (seq = 1, requestId = "one", content = "approved") => encodeOperationRequest({
  seq, requestId, tool: "write", params: { path: "a.txt", content },
});
const completed = (r: OperationRequest): Omit<OperationResponse, "v"> => ({ requestId: r.requestId, admission: "admitted",
  execution: "completed", containment: "not-applicable", observation: "exact", recovery: "none",
  result: { content: [{ type: "text", text: "written" }], isError: false } });
describe("parent-owned delegation session", () => {
  test("observed trust loss permanently retires the run even between monitor ticks", async () => {
    let current = false;
    const execute = vi.fn(async (r: OperationRequest) => completed(r));
    const session = createDelegationSession({ grant, isCurrent: () => current, now: () => 1, execute });
    try {
      expect((await session.handle(session.token, request())).admission).toBe("revoked");
      current = true;
      expect((await session.handle(session.token, request())).admission).toBe("revoked");
      expect(execute).not.toHaveBeenCalled();
    } finally { await session.settle(); }
  });
  test("only JSON operation requests reach the executor or consume a sequence", async () => {
    const execute = vi.fn(async (r: OperationRequest) => completed(r));
    const channel = await startDelegationChannel({ grant, isCurrent: () => true, now: () => 1, execute });
    try {
      const send = async (media?: string) => {
        const response = await fetch(channel.endpoint, { method: "POST", body: Buffer.from(request()),
          headers: { authorization: `Bearer ${channel.token}`, ...(media ? { "content-type": media } : {}) } });
        await response.arrayBuffer();
        return response.status;
      };
      for (const media of [undefined, "text/plain", "application/jsonp", "application/json; charset=utf-16", "application/json, text/plain"]) {
        expect(await send(media)).toBe(415);
      }
      expect(execute).not.toHaveBeenCalled();
      expect(await send("Application/JSON; charset=UTF-8")).toBe(200);
      expect(execute).toHaveBeenCalledOnce();
    } finally { await channel.close(); }
  });
  test("a header population over the channel bound never admits a request or consumes its sequence", async () => {
    const execute = vi.fn(async (r: OperationRequest) => completed(r));
    const channel = await startDelegationChannel({ grant, isCurrent: () => true, now: () => 1, execute });
    try {
      const body = Buffer.from(request());
      const url = new URL(channel.endpoint);
      const send = (tail: Record<string, string>) => new Promise<number | undefined>((resolve, reject) => {
        // Exactly sixteen fields before the tail, with no client defaults added.
        const metadata = Object.fromEntries(Array.from({ length: 11 }, (_, n) => ["x-fixture-" + n, "ok"]));
        const outgoing = httpRequest(url, { method: "POST", agent: false, headers: {
          host: url.host, connection: "close", "content-length": String(body.length),
          authorization: `Bearer ${channel.token}`, "content-type": "application/json", ...metadata, ...tail,
        } }, (response) => {
          response.on("end", () => resolve(response.statusCode));
          response.on("error", reject);
          response.resume();
        });
        outgoing.on("error", reject);
        outgoing.end(body);
      });
      expect(await send({ origin: "https://example.invalid" })).toBe(431);
      expect(await send({ extra: "a", another: "b" })).toBe(431);
      expect(execute).not.toHaveBeenCalled();
      expect(await send({})).toBe(200);
      expect(execute).toHaveBeenCalledOnce();
    } finally { await channel.close(); }
  });

  test("an old run cannot use a new channel or broaden its permitted tools", async () => {
    const execute = vi.fn(async (r: OperationRequest) => completed(r));
    const old = createDelegationSession({ grant, isCurrent: () => true, now: () => 1, execute });
    const next = createDelegationSession({ grant: { ...grant, runId: "c".repeat(32) },
      requireHandshake: true, isCurrent: () => true, now: () => 1, execute });
    try {
      expect((await next.handle(next.token, request())).admission).toBe("revoked");
      expect(next.activate()).toBe(true);
      expect(next.activate()).toBe(false);
      expect((await next.handle(old.token, request())).reason).toBe("token-invalid");
      const unauthorized = encodeOperationRequest({ seq: 1, requestId: "other", tool: "bash",
        params: { command: "echo fixture" } });
      expect((await next.handle(next.token, unauthorized)).reason).toBe("tool-not-delegated");
      expect(execute).not.toHaveBeenCalled();
      expect((await next.handle(next.token, request())).execution).toBe("completed");
      expect(execute).toHaveBeenCalledOnce();
      old.revoke();
      expect((await old.handle(old.token, request())).admission).toBe("revoked");
      expect(execute).toHaveBeenCalledOnce();
    } finally { await Promise.all([old.settle(), next.settle()]); }
  });

  test("revocation stops the old authority monitor before async settlement", async () => {
    vi.useFakeTimers();
    const owner = new AbortController();
    const current = vi.fn(() => true);
    const session = createDelegationSession({ grant, isCurrent: current, now: () => 1, signal: owner.signal,
      execute: async (r) => completed(r) });
    try {
      await vi.advanceTimersByTimeAsync(50);
      expect(current).toHaveBeenCalledOnce();
      owner.abort();
      await vi.advanceTimersByTimeAsync(150);
      expect(current).toHaveBeenCalledOnce();
      expect((await session.handle(session.token, request())).admission).toBe("revoked");
    } finally { await session.settle(); vi.useRealTimers(); }
  });

  test("lifecycle loss aborts active execution while its owned cleanup can settle", async () => {
    vi.useFakeTimers();
    try {
      let current = true; let signal: AbortSignal | undefined;
      const session = createDelegationSession({ grant, isCurrent: () => current, now: () => 1,
        execute: async (r, activeSignal) => { signal = activeSignal; await new Promise<void>((resolve) => activeSignal.addEventListener("abort", () => resolve(), { once: true }));
          return { requestId: r.requestId, admission: "admitted", execution: "outcome-unknown", containment: "verified-stopped",
            observation: "unavailable", recovery: "read-only-reconciliation" }; } });
      const pending = session.handle(session.token, request()); await Promise.resolve();
      current = false; await vi.advanceTimersByTimeAsync(50);
      expect(signal?.aborted).toBe(true); expect((await pending).execution).toBe("outcome-unknown"); await session.settle();
    } finally { vi.useRealTimers(); }
  });
  test("real loopback client sends only exact tool data, serializes concurrent requests and revokes", async () => {
    const seen: OperationRequest[] = [];
    const channel = await startDelegationChannel({ grant: { ...grant, expiresAtMonotonicMs: performance.now() + 60000 },
      isCurrent: () => true, execute: async (r) => { seen.push(r); return completed(r); } });
    try {
      const client = createDelegationClient(channel);
      const results = await Promise.all([client.execute("write", { path: "one.txt", content: "one" }),
        client.execute("write", { path: "two.txt", content: "two" })]);
      expect(results.map((r) => r.execution)).toEqual(["completed", "completed"]);
      expect(seen.map((r) => r.seq)).toEqual([1, 2]);
      expect(Object.keys(seen[0]!).sort()).toEqual(["digest", "params", "requestId", "seq", "tool", "v"]);
      channel.revoke();
      expect((await client.execute("write", { path: "three.txt", content: "three" })).admission).toBe("revoked");
      expect(seen).toHaveLength(2);
    } finally { await channel.close(); }
  });
  test("authenticates and joins duplicate requests; changed request identity never repeats effects", async ({ onTestFinished }) => {
    let effects = 0;
    const session = createDelegationSession({ grant, isCurrent: () => true, now: () => 1,
      execute: async (r) => { effects++; return completed(r); } });
    onTestFinished(() => session.settle());
    const denied = await session.handle("not-the-parent-token", request()); expect(denied.reason).toBe("token-invalid");
    const [one, replay] = await Promise.all([session.handle(session.token, request()), session.handle(session.token, request())]);
    expect(one).toEqual(replay); expect(effects).toBe(1);
    expect((await session.handle(session.token, request(2, "one", "changed"))).reason).toBe("operation-id-reused");
    expect(effects).toBe(1);
  });
  test("bounds sequence and grant operation population", async ({ onTestFinished }) => {
    const session = createDelegationSession({ grant, isCurrent: () => true, now: () => 1, execute: async (r) => completed(r) });
    onTestFinished(() => session.settle());
    expect((await session.handle(session.token, request())).execution).toBe("completed");
    expect((await session.handle(session.token, request(1, "two"))).reason).toBe("sequence-invalid");
    expect((await session.handle(session.token, request(2, "two"))).execution).toBe("completed");
    expect((await session.handle(session.token, request(3, "three"))).reason).toBe("grant-exhausted");
  });
  test("expiry, lifecycle loss, explicit revoke and forged authority never admit effects", async ({ onTestFinished }) => {
    let current = true; let now = 1; let effects = 0;
    const session = createDelegationSession({ grant, isCurrent: () => current, now: () => now,
      execute: async (r) => { effects++; return completed(r); } });
    onTestFinished(() => session.settle());
    expect((await session.handle(session.token, '{"grant":"all"}')).reason).toBe("protocol-invalid");
    now = 501; expect((await session.handle(session.token, request())).admission).toBe("expired");
    now = 1; current = false; expect((await session.handle(session.token, request())).admission).toBe("revoked");
    current = true; session.revoke(); expect((await session.handle(session.token, request())).admission).toBe("revoked");
    expect(effects).toBe(0);
  });
});
