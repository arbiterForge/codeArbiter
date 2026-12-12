import { access, mkdtemp, mkdir, writeFile, readFile, rm } from "node:fs/promises";
import * as childProcess from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { afterEach, describe, expect, test, vi } from "vitest";
import * as targets from "../src/delegation-target.ts";
import { createDelegatedExecutor, credentialBlindCommandEnvironment, credentialBlindHostEnvironment, observeTarget } from "../src/delegated-executor.ts";
import { openDelegationJournal, readDelegationRecovery } from "../src/delegation-journal.ts";
import { operationDigest, encodeOperationResponse, decodeOperationResponse } from "../src/delegation-contract.ts";
import { startDelegationChannel } from "../src/delegation-session.ts";
import { createDelegationClient } from "../src/delegation-client.ts";
import type { RunGrant } from "../src/delegation-contract.ts";
import type { DelegationJournal } from "../src/delegation-journal.ts";
import type { ToolDefinitionPort } from "../src/contracts.ts";

vi.mock("node:child_process", { spy: true });

const roots: string[] = [];
afterEach(async () => { await Promise.all(roots.splice(0).map((root) => rm(root, { recursive: true, force: true }))); });
async function fixture() {
  const root = await mkdtemp(join(tmpdir(), "ca-delegated-effect-")); roots.push(root); await mkdir(join(root, ".git"));
  const grant: RunGrant = { runId: "a".repeat(32), role: "backend-author", callerCorrelation: "b".repeat(64),
    worktree: root, tools: ["write", "edit", "bash"], maxOperations: 10, expiresAtMonotonicMs: performance.now() + 60000 };
  const controller = new AbortController(); const params = { path: "result.txt", content: "approved bytes" };
  const request = { grant, requestId: "req-1", tool: "write" as const, params, digest: operationDigest("write", params),
    toolCallId: "test-call", signal: controller.signal };
  let effects = 0;
  const write = () => ({ name: "write", execute: async (_id: string, p: Record<string, unknown>) => {
    effects++; await writeFile(p.path as string, p.content as string); return { content: [{ type: "text", text: "written" }] };
  } }) as ToolDefinitionPort;
  const journal = (await openDelegationJournal(root))!;
  const executor = (store: DelegationJournal = journal) => createDelegatedExecutor({ journal: store, write, edit: write,
    shell: async () => undefined, environment: {} });
  return { root, request, journal, executor, controller, write, effects: () => effects };
}

// Keep the executor, journal, supervisor protocol and Job handshake real. Only
// the two OS processes are replaced. The command is already in argv at START.
function windowsLaunch(onMetadata: () => void, response: string) {
  const pipes = Array.from({ length: 8 }, () => new PassThrough());
  const supervisor = Object.assign(new EventEmitter(), {
    pid: 4242, kill: vi.fn(), exitCode: null, signalCode: null, stdio: pipes,
    stdout: pipes[1], stderr: pipes[2], stdin: pipes[0],
  });
  const helper = Object.assign(new EventEmitter(), {
    stdout: new PassThrough(), stderr: new PassThrough(), stdin: new PassThrough(),
    exitCode: null, signalCode: null, kill: vi.fn(),
  });
  const spawn = vi.spyOn(childProcess, "spawn")
    .mockImplementation(() => { throw new Error("unexpected launch retry"); })
    .mockReturnValueOnce(supervisor as never).mockReturnValueOnce(helper as never);
  helper.stdin.on("data", (chunk: Buffer) => {
    // A received PID followed by a missing WATCHING is a separate failure
    // from losing the supervisor's STARTED message altogether.
    helper.stdout.write(chunk.toString() === "1234\n" ? "NOT_WATCHING\n" : "STARTING\nCOMPILED\nPID_ACCEPTED\nATTACHED\n");
  });
  helper.stdin.on("finish", () => helper.emit("close"));
  const starts: string[] = [];
  pipes[4]!.once("data", onMetadata);
  pipes[5]!.on("data", (chunk: Buffer) => {
    starts.push(chunk.toString());
    if (response === "write-error") pipes[5]!.emit("error", new Error("lost START acknowledgment"));
    else pipes[6]!.end(response);
  });
  return {
    starts, spawn, supervisor, helper,
    dispose() {
      spawn.mockRestore();
      for (const stream of [...pipes, helper.stdin, helper.stdout, helper.stderr]) stream.destroy();
    },
  };
}

describe("parent delegated effect executor", () => {
  test.runIf(process.platform === "win32").each(["cancelled", "disabled", "revoked", "expired"] as const)(
    "Windows withholds START after authority is %s during supervisor setup", async (loss) => {
      const f = await fixture();
      const grant = { ...f.request.grant };
      let metadataSent = false, live = true;
      const windows = windowsLaunch(() => {
        metadataSent = true;
        if (loss === "cancelled") f.controller.abort();
        if (loss === "expired") grant.expiresAtMonotonicMs = 0;
      }, "");
      const executor = createDelegatedExecutor({ journal: f.journal, write: f.write, edit: f.write,
        shell: async () => ({ shellPath: process.execPath }), environment: {} });
      const params = { command: "do not start after retirement" };
      try {
        const result = await executor.execute({ ...f.request, grant, tool: "bash", params, digest: operationDigest("bash", params),
          isCurrent: async () => !(metadataSent && loss === "disabled"),
          authorized: () => {
            // Retire between the async capability probe and the final synchronous check.
            if (metadataSent && loss === "revoked") queueMicrotask(() => { live = false; });
            return live;
          } });
        expect(metadataSent).toBe(true);
        expect(windows.starts).toEqual([]);
        expect(windows.helper.stdin.writableEnded).toBe(true);
        expect(windows.supervisor.kill).toHaveBeenCalledOnce();
        expect(decodeOperationResponse(encodeOperationResponse(result))).toMatchObject({
          admission: loss === "disabled" ? "revoked" : loss, execution: "not-started",
          reason: loss === "expired" ? "grant-expired" : "grant-revoked", containment: "not-applicable" });
        expect(await f.journal.unresolved()).toEqual([]);
      } finally { windows.dispose(); }
    });
  test.runIf(process.platform === "win32").each([
    ["lost STARTED", "", null],
    ["lost write acknowledgment", "write-error", null],
    ["invalid STARTED", "STARTED 4242\n", null],
    ["missing proxy pipes", "REFUSED pipe-unavailable\n", null],
    ["failed exit watch", "STARTED 1234\n", 1234],
  ] as const)("Windows ambiguous START with %s stays uncertain across restart and cannot replay", async (_cause, response, processId) => {
    const f = await fixture();
    const windows = windowsLaunch(() => undefined, response);
    const executor = (journal: DelegationJournal) => createDelegatedExecutor({ journal, write: f.write, edit: f.write,
      shell: async () => ({ shellPath: process.execPath }), environment: {} });
    const params = { command: "fixture command bytes" };
    const request = { ...f.request, tool: "bash" as const, params, digest: operationDigest("bash", params) };
    try {
      const first = executor(f.journal);
      const result = await first.execute(request);
      expect(windows.starts).toEqual(["START\n"]);
      expect(windows.helper.stdin.writableEnded).toBe(true);
      expect(windows.supervisor.kill).toHaveBeenCalledOnce();
      expect(decodeOperationResponse(encodeOperationResponse(result))).toMatchObject({ admission: "admitted", execution: "outcome-unknown",
        containment: "unverified", recovery: "dependent-resource-held", reason: "containment-unverified" });
      const reopened = (await openDelegationJournal(f.root))!;
      const pending = await reopened.unresolved();
      expect(pending).toMatchObject([{ observed: { execution: "outcome-unknown", containment: "unverified", processId } }]);
      expect(JSON.stringify(pending)).not.toContain(params.command);
      expect((await first.execute(request)).recovery).toBe("dependent-resource-held");
      const restarted = executor(reopened);
      expect((await restarted.execute(request)).recovery).toBe("dependent-resource-held");
      expect((await restarted.execute({ ...f.request, requestId: "after-ambiguous-start" })).admission).toBe("unavailable");
      expect(windows.spawn).toHaveBeenCalledTimes(2);
      expect(f.effects()).toBe(0);
    } finally { windows.dispose(); }
  });
  test.runIf(process.platform === "win32")("Windows lost STARTED and lost observation keep the original claim held", async () => {
    const f = await fixture();
    const windows = windowsLaunch(() => undefined, "");
    const executor = createDelegatedExecutor({ journal: { ...f.journal, observe: async () => false },
      write: f.write, edit: f.write, shell: async () => ({ shellPath: process.execPath }), environment: {} });
    const params = { command: "lost observation" };
    try {
      expect(await executor.execute({ ...f.request, tool: "bash", params, digest: operationDigest("bash", params) }))
        .toMatchObject({ execution: "outcome-unknown", containment: "unverified", recovery: "dependent-resource-held",
          reason: "journal-unknown" });
      const reopened = (await openDelegationJournal(f.root))!;
      expect((await reopened.unresolved())[0]?.observed).toBeUndefined();
      expect((await f.executor(reopened).execute({ ...f.request, requestId: "after-lost-observation" })).recovery)
        .toBe("dependent-resource-held");
      expect(windows.starts).toEqual(["START\n"]);
      expect(f.effects()).toBe(0);
    } finally { windows.dispose(); }
  });
  test.runIf(process.platform === "win32")("Windows proven pre-spawn launch refusal leaves no ambiguous process hold", async () => {
    const f = await fixture();
    const windows = windowsLaunch(() => undefined, "REFUSED launch-malformed\n");
    const executor = createDelegatedExecutor({ journal: f.journal, write: f.write, edit: f.write,
      shell: async () => ({ shellPath: process.execPath }), environment: {} });
    const params = { command: "rejected record" };
    try {
      expect(await executor.execute({ ...f.request, tool: "bash", params, digest: operationDigest("bash", params) }))
        .toMatchObject({ execution: "failed", containment: "not-applicable", reason: "executor-unavailable" });
      expect(windows.starts).toEqual(["START\n"]);
      expect(await f.journal.unresolved()).toEqual([]);
    } finally { windows.dispose(); }
  });
  test.runIf(process.platform === "win32").each(["helper close", "helper exit", "supervisor exit"] as const)(
    "Windows withholds START on %s during the final probe", async (event) => {
      const f = await fixture();
      let metadataSent = false;
      const windows = windowsLaunch(() => {
        metadataSent = true;
        if (event === "helper close") windows.helper.emit("close");
        else {
          const lost = event === "helper exit" ? windows.helper : windows.supervisor;
          Object.assign(lost, { exitCode: 70 });
          lost.emit("exit", 70, null);
        }
      }, "");
      const executor = createDelegatedExecutor({ journal: f.journal, write: f.write, edit: f.write,
        shell: async () => ({ shellPath: process.execPath }), environment: {} });
      const params = { command: "holder disappeared" };
      try {
        const outcome = await executor.execute({ ...f.request, tool: "bash", params, digest: operationDigest("bash", params) });
        expect(metadataSent).toBe(true);
        expect(windows.starts).toEqual([]);
        expect(outcome).toMatchObject({ execution: "failed", containment: "not-applicable", reason: "executor-unavailable" });
        expect(await f.journal.unresolved()).toEqual([]);
      } finally { windows.dispose(); }
    });
  test.each(["linux", "win32"] as const)("delegated %s command uses a fresh private home through verified cleanup", async (platform) => {
    const f = await fixture(); const operator = join(f.root, "operator");
    await mkdir(operator); await writeFile(join(operator, ".npmrc"), "dummy operator configuration");
    let env: NodeJS.ProcessEnv = {}; let presentAtCleanup = false;
    const child = Object.assign(new EventEmitter(), { pid: 1234,
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), stdio: [null, null, null, new PassThrough()],
    });
    child.stdin.on("finish", () => child.emit("close", 0));
    const executor = createDelegatedExecutor({ journal: f.journal, platform,
      write: () => ({ name: "write", execute: async () => ({}) }), edit: () => ({ name: "edit", execute: async () => ({}) }),
      shell: async () => ({ shellPath: process.execPath, commandPrefix: "printf prefix" }),
      environment: { HOME: operator, USERPROFILE: operator, APPDATA: operator, LOCALAPPDATA: operator, HOMEPATH: operator,
        XDG_CONFIG_HOME: operator, TMPDIR: operator, TEMP: operator, TMP: operator, PI_CODING_AGENT_DIR: operator },
      openTree: async (_command, args, options) => {
        env = options.env ?? {};
        expect(args).toContain("printf prefix\nprintf fixture");
        return { child, cleanup: { terminate: async () => {
          presentAtCleanup = await access(env.HOME!).then(() => true, () => false);
          return { verified: true };
        } } } as never;
      } });
    const params = { command: "printf fixture" };
    expect((await executor.execute({ ...f.request, tool: "bash", params, digest: operationDigest("bash", params) })).execution).toBe("completed");
    expect(Object.values(env)).not.toContain(operator);
    expect(env.HOME).toBeTruthy();
    expect(presentAtCleanup).toBe(true);
    if (platform === "win32") {
      expect(env.USERPROFILE).toBe(env.HOME); expect(env.APPDATA).toContain(env.HOME); expect(env.LOCALAPPDATA).toContain(env.HOME);
    } else expect(env.XDG_CONFIG_HOME).toContain(env.HOME);
    await expect(access(env.HOME!)).rejects.toThrow();
    expect(await readFile(join(operator, ".npmrc"), "utf8")).toBe("dummy operator configuration");
  });
  test("lost file outcome can be inspected and separately released without replay after restart", async () => {
    const f = await fixture(); const first = f.executor({ ...f.journal, observe: async () => false });
    expect((await first.execute(f.request)).execution).toBe("outcome-unknown");
    const reopened = (await openDelegationJournal(f.root))!;
    const [unknown] = await reopened.unresolved();
    const report = await readDelegationRecovery(f.root);
    const hash = await observeTarget(join(f.root, "result.txt"));
    expect(report).toMatchObject({ state: "pending", files: [{ operationId: unknown!.operationId,
      target: "result.txt", currentHash: hash, observation: "target-state-only", execution: "outcome-unknown" }] });
    expect(await reopened.unresolved()).toHaveLength(1);
    expect(await reopened.read(unknown!.operationId)).not.toHaveProperty("observed");
    expect(f.effects()).toBe(1);
  });
  test.each((["spawn", "started"] as const).flatMap((window) =>
    (["cancelled", "revoked", "expired"] as const).map((loss) => [window, loss] as const)))("authority loss during %s:%s cannot release legacy command stdin", async (window, loss) => {
      const f = await fixture(); let live = true; let released = false; let cleanups = 0;
      const grant = { ...f.request.grant };
      const retire = () => { if (loss === "cancelled") f.controller.abort(); else if (loss === "revoked") live = false; else grant.expiresAtMonotonicMs = 0; };
      const child = Object.assign(new EventEmitter(), { pid: 4321,
        stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), stdio: [null, null, null, new PassThrough()],
      });
      child.stdin.on("data", () => { released = true; });
      const executor = createDelegatedExecutor({ journal: { ...f.journal, started: async (record) => {
        const persisted = await f.journal.started(record); if (window === "started") retire(); return persisted;
      } }, write: () => ({ name: "write", execute: async () => ({}) }), edit: () => ({ name: "edit", execute: async () => ({}) }),
      shell: async () => ({ shellPath: "C:/Windows/System32/bash.exe" }), environment: {}, openTree: async () => {
        if (window === "spawn") retire(); setTimeout(() => child.emit("close", 0), 1);
        return { child, cleanup: { terminate: async () => { cleanups++; return { verified: true }; } } } as never;
      } });
      const params = { command: "must not release this command after retirement" };
      const outcome = await executor.execute({ ...f.request, grant, tool: "bash", params, digest: operationDigest("bash", params), isCurrent: () => live });
      expect(released, `${window}:${loss}`).toBe(false);
      expect(cleanups, `${window}:${loss}`).toBe(1);
      expect(decodeOperationResponse(encodeOperationResponse(outcome))).toMatchObject({ admission: "admitted", execution: "outcome-unknown",
        containment: "verified-stopped", recovery: "read-only-reconciliation", reason: loss === "expired" ? "grant-expired" : "grant-revoked" });
  });
  test.each(["cancelled", "revoked", "expired"] as const)("the full channel preserves post-started %s observations", async (loss) => {
    const f = await fixture(); const grant = { ...f.request.grant }; let live = true; let released = false; let cleanups = 0;
    const child = Object.assign(new EventEmitter(), { pid: 4321,
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), stdio: [null, null, null, new PassThrough()],
    });
    child.stdin.on("data", () => { released = true; }); child.stdin.on("finish", () => child.emit("close", 0));
    const executor = createDelegatedExecutor({ journal: { ...f.journal, started: async (record) => {
      const persisted = await f.journal.started(record);
      if (loss === "cancelled") f.controller.abort(); else if (loss === "revoked") live = false; else grant.expiresAtMonotonicMs = 0;
      return persisted;
    } }, write: () => ({ name: "write", execute: async () => ({}) }), edit: () => ({ name: "edit", execute: async () => ({}) }),
    shell: async () => ({ shellPath: "C:/Windows/System32/bash.exe" }), environment: {}, openTree: async () => ({ child,
      cleanup: { terminate: async () => { cleanups++; child.emit("close", 0); return { verified: true }; } } }) as never });
    const channel = await startDelegationChannel({ grant, isCurrent: () => live, signal: f.controller.signal,
      execute: async (request, signal) => await executor.execute({ grant, requestId: request.requestId, tool: request.tool,
        params: request.params, digest: request.digest, toolCallId: "parent-fixture-call", signal, isCurrent: () => live }) });
    try {
      const result = await createDelegationClient(channel).execute("bash", { command: "withhold this command" });
      expect(released).toBe(false); expect(cleanups).toBe(1);
      expect(result).toMatchObject({ admission: "admitted", execution: "outcome-unknown", containment: "verified-stopped",
        recovery: "read-only-reconciliation", reason: loss === "expired" ? "grant-expired" : "grant-revoked" });
      expect(channel.summary()).toMatchObject({ requested: 1, unknown: 1, refused: 0, containmentUnverified: 0 });
    } finally { await channel.close(); }
  });
  test("Windows target admission refuses ambiguous directory entries before creating any file", async () => {
    const { request: { grant } } = await fixture();
    for (const name of ["parent./file", "file ", "file.", "GIT~1/config", ".git /config", "sub/COM1.txt", "sub/NUL"]) {
      expect(await targets.admitTarget(grant.worktree, name, "win32"), name).toBeUndefined();
    }
    for (const name of ["sub/normal.txt", "sub/COM12.txt", "sub/auxiliary", ".github/workflows/ci.yml", "git~1.md"]) {
      expect(await targets.admitTarget(grant.worktree, name, "win32"), name).toMatchObject({ relative: name });
    }
    if (process.platform !== "win32") {
      expect(await targets.admitTarget(grant.worktree, "file.", "linux")).toMatchObject({ relative: "file." });
    }
  });
  test("bounds existing target observations before admitting mutation", async () => {
    const f = await fixture(); await writeFile(join(f.root, "result.txt"), Buffer.alloc(16 * 1024 * 1024 + 1));
    expect(await observeTarget(join(f.root, "result.txt"))).toBe("unreadable");
    expect((await f.executor().execute(f.request)).admission).toBe("denied"); expect(f.effects()).toBe(0);
  });
  test("performs approved file bytes once and observes exact replay without another effect", async () => {
    const f = await fixture(); const executor = f.executor();
    expect((await executor.execute(f.request)).execution).toBe("completed");
    expect(await readFile(join(f.root, "result.txt"), "utf8")).toBe("approved bytes");
    expect((await executor.execute(f.request)).execution).toBe("completed");
    expect(f.effects()).toBe(1);
  });
  test("retains uncertain effect when outcome persistence fails", async () => {
    const f = await fixture(); const executor = f.executor({ ...f.journal, observe: async () => false });
    expect((await executor.execute(f.request)).execution).toBe("outcome-unknown");
    expect(f.effects()).toBe(1);
    expect((await executor.execute(f.request)).execution).toBe("outcome-unknown");
    expect(f.effects()).toBe(1);
  });
  test("an unresolved file effect holds its target while a disjoint edit can proceed", async () => {
    const f = await fixture();
    await f.executor({ ...f.journal, observe: async () => false }).execute(f.request);
    await writeFile(join(f.root, "result.txt"), "later user bytes");
    const executor = f.executor();
    const dependent = await executor.execute({ ...f.request, requestId: "new-dependent" });
    expect(dependent.admission).toBe("unavailable");
    expect(dependent.recovery).toBe("dependent-resource-held");
    expect(await readFile(join(f.root, "result.txt"), "utf8")).toBe("later user bytes");
    const params = { path: "unrelated.txt", content: "ordinary progress" };
    expect((await executor.execute({ ...f.request, requestId: "disjoint", params,
      digest: operationDigest("write", params) })).execution).toBe("completed");
    expect(f.effects()).toBe(2);
  });
  test("cancellation before execution cannot claim or perform an effect", async () => {
    const f = await fixture(); f.controller.abort();
    expect((await f.executor().execute(f.request)).admission).toBe("cancelled");
    expect(f.effects()).toBe(0); expect(await f.journal.unresolved()).toEqual([]);
  });
  test("cancellation during claim cannot execute after the await", async () => {
    const f = await fixture(); const executor = f.executor({ ...f.journal, claim: async (r) => {
      const result = await f.journal.claim(r); f.controller.abort(); return result;
    } });
    expect((await executor.execute(f.request)).execution).toBe("not-started");
    expect(f.effects()).toBe(0);
  });
  test("a concurrent later target edit after claim is preserved without executing", async () => {
    const f = await fixture(); const executor = f.executor({ ...f.journal, claim: async (r) => {
      const result = await f.journal.claim(r); await writeFile(join(f.root, "result.txt"), "later user bytes"); return result;
    } });
    const outcome = await executor.execute(f.request);
    expect(outcome.execution).toBe("failed"); expect(outcome.observation).toBe("stale");
    expect(await readFile(join(f.root, "result.txt"), "utf8")).toBe("later user bytes"); expect(f.effects()).toBe(0);
  });
  test("authority lost during the final target observation blocks the native effect", async () => {
    const f = await fixture();
    let claimed = false, enabled = true;
    const snapshot = targets.snapshotTarget;
    const probe = vi.spyOn(targets, "snapshotTarget").mockImplementation(async (...args) => {
      const result = await snapshot(...args);
      if (claimed) enabled = false;
      return result;
    });
    try {
      const executor = f.executor({ ...f.journal, claim: async (record) => {
        const result = await f.journal.claim(record); claimed = true; return result;
      } });
      const outcome = await executor.execute({ ...f.request, isCurrent: async () => enabled });
      expect(outcome).toMatchObject({ execution: "not-started", admission: "revoked" });
      expect(f.effects()).toBe(0);
    } finally { probe.mockRestore(); }
  });
  test.each(["target", "name", "execute"] as const)("final %s drift during live revalidation refuses the prepared file effect", async (change) => {
    const f = await fixture();
    const substitute = vi.fn(async () => ({}));
    let claimed = false, changed = false;
    const executor = f.executor({ ...f.journal, claim: async (record) => {
      const result = await f.journal.claim(record); claimed = true; return result;
    } });
    const prepared = (await executor.prepareFile(f.request.grant, "write", f.request.params.path))!;
    const path = prepared.target.absolute;
    const outcome = await executor.execute({ ...f.request, prepared, isCurrent: async () => {
      if (claimed && !changed) {
        changed = true;
        if (change === "target") await writeFile(path, "later user bytes");
        else if (change === "name") prepared.definition.name = "edit";
        else prepared.definition.execute = substitute;
      }
      return true;
    } });
    expect(changed).toBe(true);
    expect(outcome).toMatchObject(change === "target"
      ? { execution: "failed", observation: "stale", reason: "target-invalid" }
      : { execution: "not-started", observation: "unavailable", reason: "executor-unavailable" });
    expect(f.effects()).toBe(0);
    expect(substitute).not.toHaveBeenCalled();
    if (change === "target") expect(await readFile(path, "utf8")).toBe("later user bytes");
    else await expect(access(path)).rejects.toMatchObject({ code: "ENOENT" });
  });
  test("invokes only the checked file executor when a later method lookup would substitute another effect", async () => {
    const f = await fixture();
    const executor = f.executor();
    const prepared = (await executor.prepareFile(f.request.grant, "write", f.request.params.path))!;
    const replacement = vi.fn(async () => ({}));
    let lookups = 0;
    Object.defineProperty(prepared.definition, "execute", {
      get: () => ++lookups === 1 ? prepared.execute : replacement,
    });
    const outcome = await executor.execute({ ...f.request, prepared });
    expect(replacement).not.toHaveBeenCalled();
    expect(outcome.execution).toBe("completed");
    expect(f.effects()).toBe(1);
    expect(await readFile(prepared.target.absolute, "utf8")).toBe(f.request.params.content);
  });
  test("cancellation during final file executor lookup blocks the native call", async () => {
    const f = await fixture();
    const executor = f.executor();
    const prepared = (await executor.prepareFile(f.request.grant, "write", f.request.params.path))!;
    Object.defineProperty(prepared.definition, "execute", {
      get: () => { f.controller.abort(); return prepared.execute; },
    });
    expect(await executor.execute({ ...f.request, prepared })).toMatchObject({ admission: "cancelled", execution: "not-started" });
    expect(f.effects()).toBe(0);
    await expect(access(prepared.target.absolute)).rejects.toMatchObject({ code: "ENOENT" });
  });
  test("different concurrent requests serialize their owned effects", async () => {
    const f = await fixture(); let active = 0; let maximum = 0;
    const write = () => ({ name: "write", execute: async (_id: string, params: Record<string, unknown>) => {
      active++; maximum = Math.max(maximum, active); await new Promise((resolve) => setTimeout(resolve, 5));
      await writeFile(params.path as string, params.content as string); active--; return {};
    } });
    const executor = createDelegatedExecutor({ journal: f.journal, write, edit: write, shell: async () => undefined, environment: {} });
    const secondParams = { path: "second.txt", content: "second" };
    const results = await Promise.all([executor.execute(f.request), executor.execute({ ...f.request, requestId: "second", params: secondParams,
      digest: operationDigest("write", secondParams) })]);
    expect(results.map((r) => r.execution)).toEqual(["completed", "completed"]); expect(maximum).toBe(1);
  });
  test("credential-blind environment retains only host baseline with Windows case folding", () => {
    expect(credentialBlindCommandEnvironment({ Path: "host-path", SYSTEMROOT: "root", EXAMPLE_PROVIDER_VALUE: "dummy" }, "win32"))
      .toEqual({ PATH: "host-path", SystemRoot: "root", CODEARBITER_DELEGATED: "1" });
    expect(credentialBlindHostEnvironment({ PATH: "host-path", OPENAI_API_KEY: "dummy-provider-fixture", CODEARBITER_DELEGATED: "1" }, "win32"))
      .toEqual({ PATH: "host-path" });
  });
  test("raw executor exception text cannot cross into child results", async () => {
    const f = await fixture(); const fail = () => ({ name: "write", execute: async () => {
      throw new Error("private diagnostic fixture; must stay in parent");
    } }) as ToolDefinitionPort;
    const executor = createDelegatedExecutor({ journal: f.journal, write: fail, edit: fail, shell: async () => undefined, environment: {} });
    const outcome = await executor.execute(f.request);
    expect(outcome.execution).toBe("failed"); expect(JSON.stringify(outcome)).not.toContain("private diagnostic fixture");
  });
  test("a successful native return without approved write bytes cannot claim completion", async () => {
    const f = await fixture(); const noEffect = () => ({ name: "write", execute: async () => ({ isError: false }) });
    const executor = createDelegatedExecutor({ journal: f.journal, write: noEffect, edit: noEffect, shell: async () => undefined, environment: {} });
    expect((await executor.execute(f.request)).execution).toBe("outcome-unknown");
  });
  test("a shell exit with unverified tree cleanup holds subsequent delegated effects", async () => {
    const f = await fixture(); const child = Object.assign(new EventEmitter(), {
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), stdio: [null, null, null, new PassThrough()],
    });
    const executor = createDelegatedExecutor({ journal: f.journal,
      write: () => ({ name: "write", execute: async () => { throw new Error("must not execute while held"); } }),
      edit: () => ({ name: "edit", execute: async () => ({}) }), shell: async () => ({ shellPath: process.execPath }), environment: {},
      openTree: async () => { setTimeout(() => child.emit("close", 0), 1); return {
        child, cleanup: { terminate: async () => ({ verified: false }) },
      } as never; } });
    const params = { command: "harmless fixture" };
    const command = await executor.execute({ ...f.request, tool: "bash", params, digest: operationDigest("bash", params) });
    expect(command.containment).toBe("unverified"); expect(command.recovery).toBe("dependent-resource-held");
    expect((await executor.execute({ ...f.request, requestId: "second" })).admission).toBe("unavailable");
    expect((await f.executor().execute({ ...f.request, requestId: "after-restart" })).admission).toBe("unavailable");
  });
  test("a failed command launch observation settles owned cleanup and preserves unknown effects", async () => {
    const f = await fixture(); let cleanups = 0;
    const child = Object.assign(new EventEmitter(), { pid: 4321,
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), stdio: [null, null, null, new PassThrough()],
    });
    const executor = createDelegatedExecutor({ journal: { ...f.journal, started: async () => false },
      write: () => ({ name: "write", execute: async () => ({}) }), edit: () => ({ name: "edit", execute: async () => ({}) }),
      shell: async () => ({ shellPath: process.execPath }), environment: {}, openTree: async () => ({ child,
        cleanup: { terminate: async () => { cleanups++; return { verified: true }; } } }) as never });
    const params = { command: "fixture command" };
    const outcome = await executor.execute({ ...f.request, tool: "bash", params, digest: operationDigest("bash", params) });
    expect(outcome.execution).toBe("outcome-unknown"); expect(outcome.reason).toBe("journal-unknown");
    expect(cleanups).toBe(1); expect((await f.journal.unresolved())[0]?.observed?.processId).toBe(4321);
  });
});
