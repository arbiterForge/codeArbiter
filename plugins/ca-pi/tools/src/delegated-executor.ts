/**
 * delegated-executor.ts - the parent-owned effect executor for delegated child operations
 * (PI-D03/PI-D04).
 *
 * Runs only AFTER the parent's final gate approved the exact frozen operation. It owns:
 * - target admission for write/edit: the request path must resolve inside the strictly observed
 *   canonical worktree, through no linked component, to a regular single-linked file (or an
 *   absent one), and never inside `.git`. These are admitted request targets, not a sandbox:
 *   they are observations, not an atomic guarantee against a concurrent external path swap;
 * - the durable exclusive claim before the effect and the observed outcome before the reply;
 * - command execution through `piShellLaunch` + a managed process tree with a credential-blind
 *   environment (never the parent's `process.env`, see DEF-PI-ENV-01), bounded output, a
 *   deadline, and verified tree cleanup whose result is reported as containment;
 * - honest observations: file hashes before/after; desired bytes after a crash are reported as
 *   observed state, never as proof that this operation ran exactly once.
 * Nothing here replays an uncertain effect or restores a before-image over later edits.
 */
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { PI_PROVIDER_ENV } from "./child-env.ts";
import { piShellLaunch } from "./background-jobs.ts";
import { openProcessTree, UncertainProcessTreeLaunch } from "./process-tree.ts";
import type { ManagedProcessTree, ProcessTreeSpawnInput } from "./process-tree.ts";
import { admitTarget, observeTarget, snapshotTarget, targetStillCurrent } from "./delegation-target.ts";
import type { TargetSnapshot } from "./delegation-target.ts";
export { admitTarget, observeTarget } from "./delegation-target.ts";
export type { AdmittedTarget } from "./delegation-target.ts";
import { redactSecrets } from "./redaction.ts";
import { DELEGATION_PROFILE, MAX_OPERATION_RESULT_TEXT_BYTES, operationId } from "./delegation-contract.ts";
import type {
  ContainmentState,
  DelegatedTool,
  DelegationReason,
  ExecutionState,
  JournalRecord,
  ObservationState,
  OperationResponse,
  OperationResult,
  RecoveryState,
  RunGrant,
} from "./delegation-contract.ts";
import type { DelegationJournal, FileHoldObservation } from "./delegation-journal.ts";
import type { ToolDefinitionPort } from "./contracts.ts";

const DEFAULT_BASH_TIMEOUT_SECONDS = 120;
const MAX_BASH_TIMEOUT_SECONDS = 600;
const OUTPUT_TRUNCATED = "\n[codeArbiter: output truncated]";

const WINDOWS_COMMAND_BASELINE = [
  "SystemRoot", "WINDIR", "ComSpec", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
  "APPDATA", "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "ProgramW6432",
  "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "SystemDrive", "USERNAME",
] as const;
const POSIX_COMMAND_BASELINE = ["HOME", "USER", "LOGNAME", "SHELL", "PATH", "TMPDIR", "LANG", "LC_ALL", "TERM"] as const;

/**
 * DEF-PI-ENV-01: delegated commands get an allowlisted host baseline only. Provider credential
 * variables, the inference broker token, the delegation token and every other parent variable
 * are absent. A credential stored in a FILE under the operator's home is still readable by an
 * approved command: the trusted-host profile promises no filesystem confinement.
 */
export function credentialBlindHostEnvironment(
  parent: Readonly<NodeJS.ProcessEnv>,
  platform: NodeJS.Platform = process.platform,
): NodeJS.ProcessEnv {
  const names: readonly string[] = platform === "win32" ? WINDOWS_COMMAND_BASELINE : POSIX_COMMAND_BASELINE;
  const env: NodeJS.ProcessEnv = {};
  const lookup = new Map(Object.keys(parent).map((key) => [platform === "win32" ? key.toLowerCase() : key, key]));
  for (const name of names) {
    const actual = lookup.get(platform === "win32" ? name.toLowerCase() : name);
    const value = actual === undefined ? undefined : parent[actual];
    if (typeof value === "string" && value.length > 0 && value.length <= 32_768 && !value.includes("\0")) env[name] = value;
  }
  for (const providerNames of Object.values(PI_PROVIDER_ENV)) for (const name of providerNames) delete env[name];
  return env;
}

export function credentialBlindCommandEnvironment(parent: Readonly<NodeJS.ProcessEnv>, platform: NodeJS.Platform = process.platform): NodeJS.ProcessEnv {
  const env = credentialBlindHostEnvironment(parent, platform);
  for (const name of ["HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "TMPDIR", "TMP", "TEMP"]) delete env[name];
  return { ...env, CODEARBITER_DELEGATED: "1" };
}

/** Prevent ambient Git, package manager and provider configuration discovery. The
 * approved command still has host filesystem access, including by absolute path. */
async function commandEnvironment(home: string, parent: Readonly<NodeJS.ProcessEnv>, platform: NodeJS.Platform) {
  const env = credentialBlindCommandEnvironment(parent, platform);
  const directories = platform === "win32"
    ? { APPDATA: join(home, "AppData", "Roaming"), LOCALAPPDATA: join(home, "AppData", "Local") }
    : { XDG_CONFIG_HOME: join(home, ".config"), XDG_CACHE_HOME: join(home, ".cache"), XDG_DATA_HOME: join(home, ".local", "share") };
  const temp = join(home, "tmp");
  for (const path of [...Object.values(directories), temp]) await mkdir(path, { recursive: true, mode: 0o700 });
  return { ...env, ...directories, HOME: home, ...(platform === "win32" ? { USERPROFILE: home } : {}),
    TEMP: temp, TMP: temp, TMPDIR: temp };
}

export function sha256(bytes: string | Buffer): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function boundedText(text: string): string {
  text = redactSecrets(text);
  if (Buffer.byteLength(text, "utf8") <= MAX_OPERATION_RESULT_TEXT_BYTES) return text;
  const budget = MAX_OPERATION_RESULT_TEXT_BYTES - Buffer.byteLength(OUTPUT_TRUNCATED, "utf8");
  let cut = Buffer.from(text, "utf8").subarray(0, budget).toString("utf8");
  if (cut.endsWith("\ufffd")) cut = cut.slice(0, -1);
  return cut + OUTPUT_TRUNCATED;
}

function resultFromNative(value: unknown): OperationResult {
  const record = value as { content?: unknown; isError?: unknown } | undefined;
  const blocks = Array.isArray(record?.content) ? record!.content as unknown[] : [];
  const text = blocks.flatMap((block) => {
    const item = block as { type?: unknown; text?: unknown };
    return item?.type === "text" && typeof item.text === "string" ? [item.text] : [];
  }).join("\n");
  return Object.freeze({
    content: Object.freeze([Object.freeze({ type: "text" as const, text: boundedText(text === "" ? "Done." : text) })]),
    isError: record?.isError === true,
  });
}

export interface ExecutorPorts {
  readonly journal: DelegationJournal;
  readonly write: (cwd: string) => ToolDefinitionPort;
  readonly edit: (cwd: string) => ToolDefinitionPort;
  readonly shell: () => Promise<Readonly<{ shellPath: string; commandPrefix?: string }> | undefined>;
  readonly environment: Readonly<NodeJS.ProcessEnv>;
  readonly platform?: NodeJS.Platform;
  readonly openTree?: (command: string, args: readonly string[], options: ProcessTreeSpawnInput) => Promise<ManagedProcessTree>;
  readonly now?: () => Date;
}

export interface ExecutionRequest {
  readonly grant: RunGrant;
  readonly requestId: string;
  readonly tool: DelegatedTool;
  readonly params: Readonly<Record<string, unknown>>;
  readonly digest: string;
  readonly toolCallId: string;
  readonly signal: AbortSignal;
  /** Parent-only final enablement/lifecycle probe; never received over the child protocol. */
  readonly isCurrent?: () => boolean | Promise<boolean>;
  /** Synchronous last check after target, consent, settings and journal awaits. */
  readonly authorized?: () => boolean;
  readonly prepared?: PreparedFile;
  readonly shellBinding?: Readonly<{ shellPath: string; commandPrefix?: string }> | null;
  readonly permissionCorrelation?: string;
}

interface PreparedFile {
  readonly target: TargetSnapshot;
  readonly definition: ToolDefinitionPort;
  readonly execute: ToolDefinitionPort["execute"];
  readonly release?: FileHoldObservation;
}

type Axes = Omit<OperationResponse, "v">;

function axes(
  requestId: string,
  execution: ExecutionState,
  containment: ContainmentState,
  observation: ObservationState,
  recovery: RecoveryState,
  extra: { reason?: DelegationReason; result?: OperationResult } = {},
): Axes {
  return Object.freeze({ requestId, admission: "admitted" as const, execution, containment, observation, recovery, ...extra });
}

export function createDelegatedExecutor(ports: ExecutorPorts) {
  const platform = ports.platform ?? process.platform;
  const now = ports.now ?? (() => new Date());
  let tail: Promise<unknown> = Promise.resolve();
  let containmentHeld = false;
  const stopped = (request: ExecutionRequest): Axes | undefined => {
    if (request.authorized !== undefined && !request.authorized()) {
      return Object.freeze({ requestId: request.requestId, admission: "revoked", execution: "not-started",
        containment: "not-applicable", observation: "unavailable", recovery: "new-operation-required", reason: "grant-revoked" });
    }
    const cancelled = request.signal.aborted;
    if (!cancelled && performance.now() < request.grant.expiresAtMonotonicMs) return undefined;
    return Object.freeze({ requestId: request.requestId, admission: cancelled ? "cancelled" : "expired",
      execution: "not-started", containment: "not-applicable", observation: "unavailable",
      recovery: "new-operation-required", reason: cancelled ? "grant-revoked" : "grant-expired" });
  };
  const revalidate = async (request: ExecutionRequest): Promise<Axes | undefined> => {
    let live = true;
    try { live = request.isCurrent === undefined || await request.isCurrent() === true; } catch { live = false; }
    if (!live) return Object.freeze({ requestId: request.requestId, admission: "revoked", execution: "not-started",
      containment: "not-applicable", observation: "unavailable", recovery: "new-operation-required", reason: "grant-revoked" });
    return stopped(request);
  };
  const record = (
    request: ExecutionRequest,
    phase: "claimed" | "started" | "observed",
    extra: Partial<Pick<JournalRecord, "target" | "targetHash" | "execution" | "containment" | "processId">>,
  ): JournalRecord => Object.freeze({
    v: 1 as const,
    phase,
    operationId: operationId(request.grant.runId, request.requestId),
    runId: request.grant.runId,
    callerCorrelation: request.grant.callerCorrelation,
    role: request.grant.role,
    tool: request.tool,
    digest: request.digest,
    profile: DELEGATION_PROFILE,
    recordedAt: now().toISOString(),
    requestId: request.requestId,
    ...(request.permissionCorrelation === undefined ? {} : {
      consentSource: "parent-human-confirmation" as const, permissionCorrelation: request.permissionCorrelation,
    }),
    ...extra,
  });

  /** Claim first. Returns an axes reply when execution must not start. */
  const claim = async (request: ExecutionRequest, extra: Partial<JournalRecord>): Promise<Axes | undefined> => {
    const claimed = await ports.journal.claim(record(request, "claimed", extra));
    if (claimed.state === "claimed") return undefined;
    if (claimed.state === "unavailable") {
      // A failed/uncertain claim write is never permission to execute.
      return axes(request.requestId, "not-started", "not-applicable", "unavailable", "read-only-reconciliation", { reason: "journal-unavailable" });
    }
    if (claimed.claim !== undefined && claimed.claim.digest !== request.digest) {
      return axes(request.requestId, "not-started", "not-applicable", "unavailable", "new-operation-required", { reason: "operation-id-reused" });
    }
    const observed = claimed.observed;
    if (observed?.execution === "completed" || observed?.execution === "failed") {
      // Durable outcome exists but its response body was not retained: report the outcome
      // honestly without re-executing. The child sees the fact, not a fabricated result.
      return observed.execution === "completed"
        ? axes(request.requestId, "completed", observed.containment ?? "not-applicable", "target-state-only", "none",
          { result: { content: [{ type: "text", text: "Already applied by an earlier identical request; not re-executed." }], isError: false } })
        : axes(request.requestId, "failed", observed.containment ?? "not-applicable", "target-state-only", "new-operation-required", { reason: "executor-failed" });
    }
    return axes(request.requestId, "outcome-unknown", "unverified", "unavailable", "read-only-reconciliation", { reason: "journal-unknown" });
  };

  const finish = async (request: ExecutionRequest, reply: Axes, extra: Partial<JournalRecord>): Promise<Axes> => {
    const execution = reply.execution === "completed" || reply.execution === "failed" ? reply.execution
      : reply.execution === "not-started" ? "failed" : "outcome-unknown";
    const persisted = await ports.journal.observe(record(request, "observed", {
      ...extra, execution, containment: reply.containment,
    }));
    if (persisted) return reply;
    // The effect happened (or may have) but its outcome is not durable: never acknowledge it as
    // completed; recovery must re-observe.
    const containment = reply.containment === "running" ? "unverified" : reply.containment;
    return axes(request.requestId, "outcome-unknown", containment, "unavailable",
      containment === "unverified" ? "dependent-resource-held" : "read-only-reconciliation", { reason: "journal-unknown" });
  };

  const fileOperation = async (request: ExecutionRequest): Promise<Axes> => {
    const target = await snapshotTarget(request.grant.worktree, request.params.path as string, platform);
    const prepared = request.prepared;
    if (target === undefined || (prepared !== undefined && (prepared.target.hash !== target.hash
      || prepared.target.identity !== target.identity || prepared.target.absolute !== target.absolute))) {
      return Object.freeze({ requestId: request.requestId, admission: "denied" as const, execution: "not-started" as const,
        containment: "not-applicable" as const, observation: "stale" as const, recovery: "new-operation-required" as const,
        reason: "target-invalid" as const });
    }
    const before = target.hash;
    const stale = await revalidate(request);
    if (stale !== undefined) return stale;
    const stop = await claim(request, { target: target.relative, targetHash: before });
    if (stop !== undefined) return stop;
    const cancelled = stopped(request);
    if (cancelled !== undefined) return await finish(request, cancelled, { target: target.relative, targetHash: before });
    // Refuse a known stale precondition between the claim and the effect.
    const recheck = await snapshotTarget(request.grant.worktree, request.params.path as string, platform);
    if (recheck?.absolute !== target.absolute || recheck.identity !== target.identity || recheck.hash !== before) {
      return await finish(request, axes(request.requestId, "failed", "not-applicable", "stale", "new-operation-required",
        { reason: "target-invalid" }), { target: target.relative, targetHash: before });
    }
    let native: unknown;
    try {
      const definition = prepared?.definition ?? (request.tool === "write" ? ports.write : ports.edit)(request.grant.worktree);
      const revoked = await revalidate(request);
      if (revoked !== undefined) return await finish(request, revoked, { target: target.relative, targetHash: before });
      // A second method lookup could return a different implementation. Invoke
      // the exact checked function with its original receiver.
      const execute = definition.execute;
      if (prepared && (definition.name !== request.tool || execute !== prepared.execute)) {
        return await finish(request, axes(request.requestId, "not-started", "not-applicable", "unavailable",
          "new-operation-required", { reason: "executor-unavailable" }), { target: target.relative, targetHash: before });
      }
      const retired = stopped(request);
      if (retired !== undefined) return await finish(request, retired, { target: target.relative, targetHash: before });
      if (!targetStillCurrent(recheck)) {
        return await finish(request, axes(request.requestId, "failed", "not-applicable", "stale", "new-operation-required",
          { reason: "target-invalid" }), { target: target.relative, targetHash: before });
      }
      native = await Reflect.apply(execute, definition, [request.toolCallId, { ...request.params, path: target.absolute }, request.signal]);
    } catch {
      const after = await observeTarget(target.absolute);
      const changed = after !== before;
      // A throw after a possible write is uncertain unless the target is observed unchanged.
      const reply = changed
        ? axes(request.requestId, "outcome-unknown", "not-applicable", "target-state-only", "read-only-reconciliation")
        : axes(request.requestId, "failed", "not-applicable", "target-state-only", "new-operation-required", {
          reason: "executor-failed",
          result: { content: [{ type: "text", text: "Parent executor failed; inspect the target before a new attempt." }], isError: true },
        });
      return await finish(request, reply, { target: target.relative, targetHash: after });
    }
    const after = await observeTarget(target.absolute);
    const result = resultFromNative(native);
    const exact = request.tool === "write" && after === sha256(Buffer.from(request.params.content as string, "utf8"));
    if (!result.isError && request.tool === "write" && !exact) {
      return await finish(request, axes(request.requestId, "outcome-unknown", "not-applicable", "target-state-only",
        "read-only-reconciliation", { reason: "executor-failed" }), { target: target.relative, targetHash: after });
    }
    const reply = result.isError
      ? axes(request.requestId, "failed", "not-applicable", "target-state-only", "new-operation-required", { reason: "executor-failed", result })
      : axes(request.requestId, "completed", "not-applicable", exact ? "exact" : "target-state-only", "none", { result });
    return await finish(request, reply, { target: target.relative, targetHash: after });
  };

  const commandOperation = async (request: ExecutionRequest): Promise<Axes> => {
    const shell = request.shellBinding === undefined ? await ports.shell() : request.shellBinding ?? undefined;
    const launch = shell === undefined ? undefined : piShellLaunch({
      shellPath: shell.shellPath,
      command: request.params.command as string,
      ...(shell.commandPrefix === undefined ? {} : { commandPrefix: shell.commandPrefix }),
    });
    if (launch === undefined) {
      return Object.freeze({ requestId: request.requestId, admission: "unavailable" as const, execution: "not-started" as const,
        containment: "not-applicable" as const, observation: "unavailable" as const, recovery: "new-operation-required" as const,
        reason: "executor-unavailable" as const });
    }
    const stop = await claim(request, {});
    if (stop !== undefined) return stop;
    let home: string | undefined;
    try {
      let env: NodeJS.ProcessEnv;
      try {
        home = await mkdtemp(join(tmpdir(), "codearbiter-pi-command-"));
        env = await commandEnvironment(home, ports.environment, platform);
      } catch {
        return await finish(request, axes(request.requestId, "not-started", "not-applicable", "unavailable",
          "new-operation-required", { reason: "executor-unavailable" }), {});
      }
      return await runCommand(request, launch, env);
    } finally {
      if (home !== undefined) await rm(home, { recursive: true, force: true, maxRetries: 2 });
    }
  };

  const runCommand = async (request: ExecutionRequest, launch: NonNullable<ReturnType<typeof piShellLaunch>>,
    env: NodeJS.ProcessEnv): Promise<Axes> => {
    const cancelled = await revalidate(request);
    if (cancelled !== undefined) return await finish(request, cancelled, {});
    const timeoutSeconds = Math.min(MAX_BASH_TIMEOUT_SECONDS, (request.params.timeout as number | undefined) ?? DEFAULT_BASH_TIMEOUT_SECONDS);
    let tree: ManagedProcessTree;
    let retired: Axes | undefined;
    try {
      tree = await (ports.openTree ?? openProcessTree)(launch.command, launch.args, {
        cwd: request.grant.worktree,
        env,
        stdio: ["pipe", "pipe", "pipe", "pipe"],
        startAuthority: {
          revalidate: async () => { retired = await revalidate(request); return retired === undefined; },
          current: () => { retired ??= stopped(request); return retired === undefined; },
        },
      });
    } catch (error) {
      if (error instanceof UncertainProcessTreeLaunch) {
        // No managed handle was delivered to verify termination. Hold across
        // restarts even if only the claim survives an observation-write failure.
        containmentHeld = true;
        return await finish(request, axes(request.requestId, "outcome-unknown", "unverified", "unavailable",
          "dependent-resource-held", { reason: "containment-unverified" }), { processId: error.processId });
      }
      if (retired !== undefined) return await finish(request, retired, {});
      // Spawn refused: nothing started, and the claim records that durably.
      return await finish(request, axes(request.requestId, "failed", "not-applicable", "unavailable", "new-operation-required",
        { reason: "executor-unavailable" }), {});
    }
    const chunks: Buffer[] = [];
    let captured = 0;
    let truncated = false;
    const capture = (chunk: Buffer | string) => {
      const bytes = typeof chunk === "string" ? Buffer.from(chunk, "utf8") : chunk;
      if (captured >= MAX_OPERATION_RESULT_TEXT_BYTES) { truncated = true; return; }
      const slice = bytes.subarray(0, MAX_OPERATION_RESULT_TEXT_BYTES - captured);
      if (slice.length < bytes.length) truncated = true;
      captured += slice.length;
      chunks.push(slice);
    };
    const { child, cleanup } = tree;
    let ended: "exited" | "timeout" | "cancelled" | undefined;
    const exit = new Promise<number | null>((resolveExit) => {
      child.stdout.on("data", capture);
      child.stderr.on("data", capture);
      child.once("error", () => resolveExit(null));
      child.once("close", (code: number | null) => resolveExit(code));
    });
    const processId = Number.isSafeInteger(child.pid) && child.pid! > 0 ? child.pid! : null;
    const retireSpawned = async (retired: Axes): Promise<Axes> => {
      const termination = await cleanup.terminate(retired.admission === "expired" ? "timeout" : "cancelled").catch(() => undefined);
      const containment = termination?.verified === true ? "verified-stopped" : "unverified";
      containmentHeld ||= containment === "unverified";
      // A managed process already exists; startup code may have run even when
      // legacy shell command bytes were withheld. Preserve that uncertainty.
      // Admission already happened before spawn. Retirement is a later fact,
      // carried by its fixed reason; it cannot rewrite history to "never ran".
      return await finish(request, axes(request.requestId, "outcome-unknown", containment, "unavailable",
        containmentHeld ? "dependent-resource-held" : "read-only-reconciliation", { reason: retired.reason }), { processId });
    };
    const afterSpawn = await revalidate(request);
    if (afterSpawn !== undefined) return await retireSpawned(afterSpawn);
    // Keep the launch observation separate from direct-file state. This PID is a
    // historical reference only: recovery never signals it or assumes it has not
    // been reused. A crash between spawn and this write remains an unknown claim.
    if (!await ports.journal.started(record(request, "started", { processId }))) {
      const stopped = await cleanup.terminate("cancelled").catch(() => undefined);
      const containment = stopped?.verified === true ? "verified-stopped" : "unverified";
      containmentHeld ||= containment === "unverified";
      return await finish(request, axes(request.requestId, "outcome-unknown", containment, "unavailable",
        containmentHeld ? "dependent-resource-held" : "read-only-reconciliation", { reason: "journal-unknown" }), { processId });
    }
    const beforeRelease = await revalidate(request) ?? stopped(request);
    if (beforeRelease !== undefined) return await retireSpawned(beforeRelease);
    try {
      const capability = child.stdio[3] as { end?: () => void } | undefined;
      capability?.end?.();
      if (launch.stdin !== undefined) child.stdin.end(launch.stdin, "utf8");
      else child.stdin.end();
    } catch { /* The exit path below observes the failure. */ }
    let timer: NodeJS.Timeout | undefined;
    const aborted = new Promise<"cancelled">((resolveAbort) => {
      if (request.signal.aborted) resolveAbort("cancelled");
      else request.signal.addEventListener("abort", () => resolveAbort("cancelled"), { once: true });
    });
    const timedOut = new Promise<"timeout">((resolveTimeout) => {
      timer = setTimeout(() => resolveTimeout("timeout"), timeoutSeconds * 1_000);
    });
    let code: number | null = null;
    const first = await Promise.race([exit.then((value) => ({ value })), aborted, timedOut]);
    if (timer !== undefined) clearTimeout(timer);
    if (typeof first === "object") { ended = "exited"; code = first.value; } else ended = first;
    // Verify the whole tree is gone even after a normal exit: descendants may survive the shell.
    const termination = await cleanup.terminate(ended === "exited" ? "completed" : ended).catch(() => undefined);
    const containment: ContainmentState = termination?.verified === true ? "verified-stopped" : "unverified";
    if (containment === "unverified") containmentHeld = true;
    if (ended !== "exited") await Promise.race([exit, new Promise((r) => setTimeout(r, 2_000))]);
    let output = Buffer.concat(chunks).toString("utf8");
    if (truncated) output = boundedText(output + OUTPUT_TRUNCATED);
    if (ended !== "exited") {
      // A command stopped mid-run has an uncertain effect; it is not "failed and harmless".
      return await finish(request, axes(request.requestId, "outcome-unknown", containment, "unavailable",
        containment === "verified-stopped" ? "read-only-reconciliation" : "dependent-resource-held",
        { reason: containment === "unverified" ? "containment-unverified" : "executor-failed" }), { processId });
    }
    const text = boundedText(`${output}${output.endsWith("\n") || output === "" ? "" : "\n"}[exit code ${code ?? "unknown"}]`);
    const result: OperationResult = Object.freeze({ content: Object.freeze([Object.freeze({ type: "text" as const, text })]), isError: code !== 0 });
    const reply = code === 0
      ? axes(request.requestId, "completed", containment, "exact", containmentHeld ? "dependent-resource-held" : "none", { result })
      : axes(request.requestId, "failed", containment, "exact", containmentHeld ? "dependent-resource-held" : "new-operation-required", { result });
    return await finish(request, reply, { processId });
  };

  return {
    async prepareFile(grant: RunGrant, tool: "write" | "edit", path: string): Promise<PreparedFile | undefined> {
      const target = await snapshotTarget(grant.worktree, path, platform);
      if (!target) return undefined;
      const definition = (tool === "write" ? ports.write : ports.edit)(grant.worktree);
      if (definition.name !== tool || typeof definition.execute !== "function") return undefined;
      const release = await ports.journal.inspectFile(target);
      return Object.freeze({ target, definition, execute: definition.execute, release });
    },
    async execute(request: ExecutionRequest): Promise<Axes> {
      const execution = tail.then(async () => {
        const stop = await revalidate(request);
        if (stop !== undefined) return stop;
        // A hold release is the sole possible consequence of this confirmation.
        // Never fall through to a write, even if a concurrent operator settled it.
        const release = request.prepared?.release;
        if (release !== undefined) {
          const released = request.permissionCorrelation !== undefined && await ports.journal.releaseFile(
            release, request.permissionCorrelation, async () => await revalidate(request) === undefined && stopped(request) === undefined);
          return { ...axes(request.requestId, "not-started", "not-applicable", released ? "target-state-only" : "unavailable",
            released ? "new-operation-required" : "dependent-resource-held", { reason: "journal-unknown" }),
            admission: "unavailable" as const };
        }
        try {
          const pending = await ports.journal.unresolved();
          containmentHeld ||= pending.some((operation) => operation.claim === undefined
            || operation.observed?.containment === "unverified"
            || (operation.claim.tool === "bash" && operation.observed === undefined));
          // An uncertain file effect is scoped to its direct target. A fresh operation
          // must not silently overwrite later edits while that target is unresolved.
          // Bash has unbounded host effects, so it depends on every unresolved target.
          const currentId = operationId(request.grant.runId, request.requestId);
          const target = request.tool === "bash" ? undefined
            : await admitTarget(request.grant.worktree, request.params.path as string, platform);
          const samePath = (a: string, b: string) => platform === "win32" ? a.toLowerCase() === b.toLowerCase() : a === b;
          const dependent = pending.some((operation) => operation.operationId !== currentId
            && operation.claim?.tool !== "bash" && (request.tool === "bash"
              || (target !== undefined && operation.claim?.target !== undefined
                && samePath(target.relative, operation.claim.target))));
          if (dependent) return { ...axes(request.requestId, "not-started", "not-applicable", "unavailable", "dependent-resource-held",
            { reason: "journal-unknown" }), admission: "unavailable" as const };
        } catch {
          return { ...axes(request.requestId, "not-started", "not-applicable", "unavailable", "dependent-resource-held",
            { reason: "journal-unavailable" }), admission: "unavailable" as const };
        }
        if (containmentHeld) return { ...axes(request.requestId, "not-started", "not-applicable", "unavailable", "dependent-resource-held",
          { reason: "containment-unverified" }), admission: "unavailable" as const };
        if (request.tool === "bash") return await commandOperation(request);
        return await fileOperation(request);
      });
      tail = execution.catch(() => undefined);
      return await execution;
    },
  };
}
