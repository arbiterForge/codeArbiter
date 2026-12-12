/** process-tree.ts - bounded cross-platform launch and child-tree cleanup. */

import { EventEmitter } from "node:events";
import { spawn, spawnSync } from "node:child_process";
import type { ChildProcess, ChildProcessWithoutNullStreams, SpawnOptions } from "node:child_process";
import { readFileSync, realpathSync, statSync } from "node:fs";
import { dirname, isAbsolute, relative, resolve, win32 } from "node:path";
import { fileURLToPath } from "node:url";
import { types as utilTypes } from "node:util";

import { lexicallyInside } from "./path-boundary.ts";

const DEFAULT_GRACE_MS = 500;
const DEFAULT_VERIFY_MS = 2_000;
const DEFAULT_POLL_MS = 25;
const MAX_STEP_MS = 30_000;
const MAX_POLL_MS = 1_000;
// Cold Windows admission pays two INDEPENDENT costs before the Job holder can
// report containment: starting the PowerShell host, then the one-time Add-Type
// C# compilation of the constant helper below. Issue #428: covering both with a
// single flat 15s window made a loaded hosted runner indistinguishable from a
// hung helper - it refused containment twice in one day on windows-latest.
//
// The budget is therefore a NO-PROGRESS budget per observable phase, not a total.
// Only STARTING and ATTACHED refresh it; diagnostic milestones do not. A slow-but-advancing
// helper is admitted while a silent one still fails closed inside the absolute
// ceiling with the stalled phase named. Measured phase cost on an idle Windows 11
// dev box over 6 runs: host start 107-127ms, Add-Type compile 101-158ms; 15s per
// phase is ~100x the slower of the two and 30s bounds the whole handshake, which
// stays well inside MAX_STEP_MS. This is independent of cleanup verification.
const WINDOWS_JOB_READY_IDLE_MS = 15_000;
const WINDOWS_JOB_READY_CEILING_MS = 30_000;
const WINDOWS_HELPER_CLEANUP_MS = 1_000;
const WINDOWS_NATIVE_EXIT_PRIORITY_MS = 50;
const WINDOWS_JOB_STARTING = "STARTING";
const WINDOWS_JOB_READY = "ATTACHED";
const WINDOWS_JOB_READY_TOKENS = Object.freeze([WINDOWS_JOB_STARTING, WINDOWS_JOB_READY] as const);
const WINDOWS_SUPERVISOR_START = "START\n";
const MAX_JOB_PROTOCOL_BYTES = 64;
const MAX_LAUNCH_PROTOCOL_BYTES = 3_145_728;
const MAX_LAUNCH_ENV_ENTRIES = 256;
const MAX_LAUNCH_ENV_BYTES = 262_144;

const WINDOWS_JOB_HELPER_SOURCE = String.raw`$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::Out.WriteLine('STARTING')
[Console]::Out.Flush()
$source = @'
using System;
using System.Runtime.InteropServices;
using System.Threading;

public static class CodeArbiterJob {
  public const UInt32 JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000;
  private const UInt32 PROCESS_TERMINATE = 0x0001;
  private const UInt32 PROCESS_SET_QUOTA = 0x0100;
  private const UInt32 PROCESS_QUERY_LIMITED_INFORMATION = 0x1000;
  private const UInt32 SYNCHRONIZE = 0x00100000;
  private const UInt32 INFINITE = 0xffffffff;
  private const UInt32 WAIT_OBJECT_0 = 0;

  [StructLayout(LayoutKind.Sequential)]
  private struct IO_COUNTERS {
    public UInt64 ReadOperationCount, WriteOperationCount, OtherOperationCount;
    public UInt64 ReadTransferCount, WriteTransferCount, OtherTransferCount;
  }
  [StructLayout(LayoutKind.Sequential)]
  private struct JOBOBJECT_BASIC_LIMIT_INFORMATION {
    public Int64 PerProcessUserTimeLimit, PerJobUserTimeLimit;
    public UInt32 LimitFlags;
    public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
    public UInt32 ActiveProcessLimit;
    public Int64 Affinity;
    public UInt32 PriorityClass, SchedulingClass;
  }
  [StructLayout(LayoutKind.Sequential)]
  private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION {
    public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
    public IO_COUNTERS IoInfo;
    public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
  }
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern bool SetInformationJobObject(IntPtr job, int infoClass, IntPtr info, UInt32 length);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern IntPtr OpenProcess(UInt32 access, bool inherit, UInt32 pid);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern UInt32 WaitForMultipleObjects(UInt32 count, IntPtr[] handles, bool waitAll, UInt32 milliseconds);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern bool GetExitCodeProcess(IntPtr process, out UInt32 exitCode);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  private static extern IntPtr CreateEvent(IntPtr attributes, bool manualReset, bool initialState, string name);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern bool SetEvent(IntPtr handle);
  [DllImport("kernel32.dll", SetLastError = true)]
  private static extern UInt32 WaitForSingleObject(IntPtr handle, UInt32 milliseconds);
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern bool CloseHandle(IntPtr handle);

  public static IntPtr CreateAndAssign(UInt32 pid) {
    IntPtr job = CreateJobObject(IntPtr.Zero, null);
    if (job == IntPtr.Zero) return IntPtr.Zero;
    var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    int size = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
    IntPtr memory = Marshal.AllocHGlobal(size);
    try {
      Marshal.StructureToPtr(info, memory, false);
      if (!SetInformationJobObject(job, 9, memory, (UInt32)size)) {
        CloseHandle(job); return IntPtr.Zero;
      }
    } finally { Marshal.FreeHGlobal(memory); }
    IntPtr process = OpenProcess(PROCESS_TERMINATE | PROCESS_SET_QUOTA, false, pid);
    if (process == IntPtr.Zero) { CloseHandle(job); return IntPtr.Zero; }
    try {
      if (!AssignProcessToJobObject(job, process)) { CloseHandle(job); return IntPtr.Zero; }
    } finally { CloseHandle(process); }
    return job;
  }

  public static IntPtr OpenWatch(UInt32 pid) {
    return OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, false, pid);
  }

  public static IntPtr StartStopReader() {
    IntPtr stop = CreateEvent(IntPtr.Zero, true, false, null);
    if (stop == IntPtr.Zero) return IntPtr.Zero;
    var reader = new Thread(() => {
      try { Console.In.ReadLine(); }
      finally { SetEvent(stop); }
    });
    reader.IsBackground = true;
    reader.Start();
    return stop;
  }

  public static Int32 WaitForRootOrParent(IntPtr root, IntPtr parent, IntPtr stop, out UInt32 exitCode) {
    exitCode = 0;
    UInt32 result = WaitForMultipleObjects(3, new [] { root, parent, stop }, false, INFINITE);
    if (result == WAIT_OBJECT_0) return GetExitCodeProcess(root, out exitCode) ? 0 : -1;
    if (result == WAIT_OBJECT_0 + 1) return 1;
    if (result == WAIT_OBJECT_0 + 2) return 2;
    return -1;
  }

  public static bool WaitForStop(IntPtr stop) { return WaitForSingleObject(stop, INFINITE) == WAIT_OBJECT_0; }
}
'@
try {
  Add-Type -TypeDefinition $source -Language CSharp | Out-Null
  [Console]::Out.WriteLine('COMPILED')
  [Console]::Out.Flush()
  $line = [Console]::In.ReadLine()
  if ($null -eq $line -or $line -notmatch '^([1-9][0-9]*) ([1-9][0-9]*)$') { exit 40 }
  [UInt32]$target = $Matches[1]
  [UInt32]$parent = $Matches[2]
  [Console]::Out.WriteLine('PID_ACCEPTED')
  [Console]::Out.Flush()
  $job = [CodeArbiterJob]::CreateAndAssign($target)
  if ($job -eq [IntPtr]::Zero) { exit 41 }
  try {
    [Console]::Out.WriteLine('ATTACHED')
    [Console]::Out.Flush()
    $rootLine = [Console]::In.ReadLine()
    [UInt32]$root = 0
    if ($null -eq $rootLine -or -not [UInt32]::TryParse($rootLine, [ref]$root) -or $root -eq 0) { exit 43 }
    $rootHandle = [CodeArbiterJob]::OpenWatch($root)
    $parentHandle = [CodeArbiterJob]::OpenWatch($parent)
    $stopHandle = [CodeArbiterJob]::StartStopReader()
    if ($rootHandle -eq [IntPtr]::Zero -or $parentHandle -eq [IntPtr]::Zero -or $stopHandle -eq [IntPtr]::Zero) { exit 44 }
    try {
      [Console]::Out.WriteLine('WATCHING')
      [Console]::Out.Flush()
      [UInt32]$exitCode = 0
      $which = [CodeArbiterJob]::WaitForRootOrParent($rootHandle, $parentHandle, $stopHandle, [ref]$exitCode)
      if ($which -eq 0) {
        [Console]::Out.WriteLine("EXIT $exitCode")
        [Console]::Out.Flush()
        if (-not [CodeArbiterJob]::WaitForStop($stopHandle)) { exit 46 }
      } elseif ($which -ne 1 -and $which -ne 2) { exit 45 }
    } finally {
      if ($rootHandle -ne [IntPtr]::Zero) { [CodeArbiterJob]::CloseHandle($rootHandle) | Out-Null }
      if ($parentHandle -ne [IntPtr]::Zero) { [CodeArbiterJob]::CloseHandle($parentHandle) | Out-Null }
      if ($stopHandle -ne [IntPtr]::Zero) { [CodeArbiterJob]::CloseHandle($stopHandle) | Out-Null }
    }
  } finally { [CodeArbiterJob]::CloseHandle($job) | Out-Null }
} catch { exit 42 }
`;

const WINDOWS_JOB_HELPER_ENCODED = Buffer.from(WINDOWS_JOB_HELPER_SOURCE, "utf16le").toString("base64");

export const PROCESS_TREE_CLEANUP_REASONS = Object.freeze([
  "timeout", "cancelled", "protocol_error", "protocol_overflow", "startup_failure", "parent_shutdown",
  "completed", "session_switch", "shutdown", "unload", "fatal_error",
] as const);
export type ProcessTreeCleanupReason = typeof PROCESS_TREE_CLEANUP_REASONS[number];

// Stable short reason codes for a Windows inert-supervisor refusal. Carried on the existing
// bare "REFUSED\n" protocol token as an optional trailing token ("REFUSED <reason>\n") so an
// older supervisor build (bare "REFUSED\n") remains a valid, fully-supported refusal.
export const WINDOWS_SUPERVISOR_REFUSAL_REASONS = Object.freeze([
  "launch-malformed",
  "spawn-error",
  "pipe-unavailable",
  "pid-invalid",
  "ready-timeout",
  "proto-overflow",
] as const);
export type WindowsSupervisorRefusalReason = typeof WINDOWS_SUPERVISOR_REFUSAL_REASONS[number];
export interface WindowsSupervisorStatus {
  readonly outcome: "started" | "refused";
  readonly pid?: number;
  readonly reason?: WindowsSupervisorRefusalReason;
}

/** Parses one line of the supervisor's bounded status protocol. Accepts both the legacy bare
 * "REFUSED" form and the reasoned "REFUSED <reason>" form; returns undefined for anything else. */
export function parseWindowsSupervisorStatusLine(line: string): WindowsSupervisorStatus | undefined {
  const started = /^STARTED ([1-9][0-9]*)$/u.exec(line);
  if (started !== null) {
    const pid = Number(started[1]);
    return positivePid(pid) ? Object.freeze({ outcome: "started" as const, pid }) : undefined;
  }
  if (line === "REFUSED") return Object.freeze({ outcome: "refused" as const });
  const refused = /^REFUSED ([a-z][a-z0-9-]{0,63})$/u.exec(line);
  if (refused !== null && (WINDOWS_SUPERVISOR_REFUSAL_REASONS as readonly string[]).includes(refused[1]!)) {
    return Object.freeze({ outcome: "refused" as const, reason: refused[1] as WindowsSupervisorRefusalReason });
  }
  return undefined;
}

/** Extracts a trailing ": <reason-code>" token from a process-tree diagnostic Error message,
 * if present and a recognized Windows refusal reason. Used to thread a stable reason code onto
 * runner.ts's existing childFailure() diagnostic channel without widening it unsafely. */
export function windowsRefusalReasonFromMessage(message: string): WindowsSupervisorRefusalReason | undefined {
  const match = /: ([a-z][a-z0-9-]{0,63})$/u.exec(message);
  const candidate = match?.[1];
  return candidate !== undefined && (WINDOWS_SUPERVISOR_REFUSAL_REASONS as readonly string[]).includes(candidate)
    ? candidate as WindowsSupervisorRefusalReason
    : undefined;
}
export type ProcessTreeCleanupState = "terminated" | "already_exited" | "refused" | "failed";

export interface ProcessTreeTarget { readonly pid?: number }
export interface ProcessTreeCleanupOptions { readonly graceMs?: number; readonly verifyMs?: number; readonly pollMs?: number }
export interface ProcessTreePlanOptions extends ProcessTreeCleanupOptions { readonly taskkillExecutable?: string }
export interface ProcessTreeCleanupResult {
  readonly reason: ProcessTreeCleanupReason;
  readonly state: ProcessTreeCleanupState;
  readonly escalated: boolean;
  readonly verified: boolean;
}
export interface ProcessTreeCleanup {
  ready(): Promise<boolean>;
  terminate(reason: ProcessTreeCleanupReason): Promise<ProcessTreeCleanupResult>;
}
export interface WindowsJobHelperArgv {
  readonly command: string;
  readonly args: readonly string[];
  readonly options: Readonly<{ shell: false; windowsHide: true }>;
}
export interface WindowsSupervisorLaunchPlan {
  readonly command: string;
  readonly args: readonly string[];
  readonly control: "START\n";
  readonly options: Readonly<Omit<SpawnOptions, "stdio"> & { readonly stdio: readonly string[] }>;
}
interface WindowsSupervisorLaunchRecord {
  readonly command: string;
  readonly args: readonly string[];
  readonly cwd: string;
  readonly env: readonly (readonly [string, string])[];
}
export interface ProcessTreeSpawnInput {
  readonly cwd: string;
  readonly env: NodeJS.ProcessEnv;
  readonly stdio: readonly ["pipe", "pipe", "pipe", "pipe"];
  /** Parent-only callbacks. Refresh after Windows setup, then check synchronously
   * in the same turn as the irreversible START write or direct spawn. */
  readonly startAuthority?: { revalidate(): Promise<boolean>; current(): boolean };
}
/** START may have reached the supervisor. Closing its Job is mandatory but
 * cannot prove that the command never ran or verify an unobserved process. */
export class UncertainProcessTreeLaunch extends Error {
  readonly processId: number | null;
  constructor(message: string, processId: number | null) {
    super(message);
    this.processId = processId;
  }
}
export type ManagedChildProcess = ChildProcessWithoutNullStreams;
export interface ManagedProcessTree {
  readonly child: ManagedChildProcess;
  readonly cleanup: ProcessTreeCleanup;
}
export interface OpenProcessTreeDependencies {
  readonly spawnTree?: typeof spawnProcessTree;
  readonly createCleanup?: typeof createProcessTreeCleanup;
}
export type ProcessTreeTerminationStep =
  | Readonly<{ kind: "signal-group"; pid: number; signal: "SIGTERM" | "SIGKILL" }>
  | Readonly<{ kind: "taskkill"; command: string; args: readonly string[]; options: Readonly<{ shell: false; windowsHide: true }>; timeoutMs: number }>
  | Readonly<{ kind: "close-job"; timeoutMs: number }>
  | Readonly<{ kind: "wait-until-exited" | "verify-exited"; timeoutMs: number }>;

type WindowsJobStartupStage = "WAITING" | "STARTING" | "COMPILED" | "PID_ACCEPTED";
export type ProgressWaitOutcome =
  | Readonly<{ state: "ready" }>
  | Readonly<{ state: "stalled"; phase: string; waitedMs: number; lastStage?: WindowsJobStartupStage }>;
export interface ProgressWaitOptions {
  /** No-progress budget refreshed only by admission tokens, never diagnostic milestones. */
  readonly idleMs: number;
  /** Hard absolute bound on the whole sequence, however much progress arrives. */
  readonly ceilingMs: number;
  readonly now?: () => number;
  /** Fixed Windows diagnostics are ordered but never refresh admission deadlines. */
  readonly windowsJobStages?: boolean;
}

interface NormalizedTiming { graceMs: number; verifyMs: number; pollMs: number }
type TaskkillOutcome = Readonly<{ state: "completed"; code: number | null }> | Readonly<{ state: "refused" | "timed_out" }>;
interface WindowsJobGuard {
  readonly ready: Promise<boolean>;
  readonly exitCode: Promise<number | undefined>;
  active(): boolean;
  arm(pid: number): Promise<boolean>;
  close(timeoutMs: number): Promise<boolean>;
  /** Which admission phase stalled, once `ready` has resolved false because of one. */
  stall(): string | undefined;
}
interface WindowsProcessMetadata {
  readonly rootPid: number;
  readonly guard: WindowsJobGuard;
  readonly ready: Promise<boolean>;
}
const windowsMetadata = new WeakMap<object, WindowsProcessMetadata>();

function positivePid(pid: number | undefined): pid is number { return Number.isSafeInteger(pid) && (pid ?? 0) > 0; }
function boundedDuration(value: number | undefined, fallback: number, label: string): number {
  const duration = value ?? fallback;
  if (!Number.isSafeInteger(duration) || duration < 1 || duration > MAX_STEP_MS) throw new Error(`${label} must be a bounded positive integer`);
  return duration;
}
function normalizedTiming(options: ProcessTreeCleanupOptions): NormalizedTiming {
  const graceMs = boundedDuration(options.graceMs, DEFAULT_GRACE_MS, "graceMs");
  const verifyMs = boundedDuration(options.verifyMs, DEFAULT_VERIFY_MS, "verifyMs");
  const pollMs = boundedDuration(options.pollMs, DEFAULT_POLL_MS, "pollMs");
  if (pollMs > MAX_POLL_MS || pollMs > Math.max(graceMs, verifyMs)) throw new Error("pollMs must be bounded by the cleanup windows");
  return { graceMs, verifyMs, pollMs };
}

/**
 * Awaits an ordered sequence of observable progress tokens under a NO-PROGRESS
 * (idle) budget per token plus one hard absolute ceiling. Every token that
 * arrives refreshes the idle budget, so a producer that is merely slow but still
 * advancing is admitted, while a silent or wrong-token producer still fails
 * closed inside `ceilingMs` and reports which phase it stalled in.
 *
 * Issue #428: this is the difference between "the runner was busy" and "the
 * helper is hung", which a single flat wall-clock window cannot tell apart.
 */
export async function awaitProgressTokens(
  readLine: (timeoutMs: number) => Promise<string | undefined>,
  expected: readonly string[],
  options: ProgressWaitOptions,
): Promise<ProgressWaitOutcome> {
  const idleMs = boundedDuration(options.idleMs, options.idleMs, "progress idleMs");
  const ceilingMs = boundedDuration(options.ceilingMs, options.ceilingMs, "progress ceilingMs");
  if (idleMs > ceilingMs) throw new Error("progress idleMs must be bounded by the progress ceiling");
  const now = options.now ?? Date.now;
  const deadline = now() + ceilingMs;
  if (options.windowsJobStages && (expected.length !== 2 || expected[0] !== WINDOWS_JOB_STARTING || expected[1] !== WINDOWS_JOB_READY)) {
    throw new Error("Windows startup diagnostics require the bounded admission sequence");
  }
  let lastStage: WindowsJobStartupStage = "WAITING";
  for (const token of expected) {
    const started = now();
    const phaseDeadline = Math.min(deadline, started + idleMs);
    const stalled = (): ProgressWaitOutcome => Object.freeze({
      state: "stalled" as const, phase: token, waitedMs: now() - started,
      ...(options.windowsJobStages ? { lastStage } : {}),
    });
    // The fixed two-element diagnostic list bounds reads even if a producer
    // floods valid-looking tokens without advancing the clock.
    const diagnostics = options.windowsJobStages && token === WINDOWS_JOB_READY
      ? ["COMPILED", "PID_ACCEPTED"] as const : [];
    for (const diagnostic of diagnostics) {
      const remaining = phaseDeadline - now();
      if (remaining <= 0) return stalled();
      if (await readLine(remaining) !== diagnostic) return stalled();
      lastStage = diagnostic;
    }
    const remaining = phaseDeadline - now();
    if (remaining <= 0) return stalled();
    const line = await readLine(remaining);
    if (line !== token) return stalled();
    if (options.windowsJobStages && token === WINDOWS_JOB_STARTING) lastStage = "STARTING";
  }
  return Object.freeze({ state: "ready" as const });
}

export function processTreeSpawnOptions(platform: NodeJS.Platform = process.platform): Readonly<Pick<SpawnOptions, "detached" | "shell" | "windowsHide">> {
  return Object.freeze({ detached: platform !== "win32", shell: false, windowsHide: true });
}

export function processTreeTerminationPlan(platform: NodeJS.Platform, pid: number, options: ProcessTreePlanOptions = {}): readonly ProcessTreeTerminationStep[] {
  if (!positivePid(pid)) throw new Error("process-tree pid must be a positive integer");
  const timing = normalizedTiming(options);
  if (platform !== "win32") return Object.freeze([
    Object.freeze({ kind: "signal-group", pid: -pid, signal: "SIGTERM" as const }),
    Object.freeze({ kind: "wait-until-exited", timeoutMs: timing.graceMs }),
    Object.freeze({ kind: "signal-group", pid: -pid, signal: "SIGKILL" as const }),
    Object.freeze({ kind: "verify-exited", timeoutMs: timing.verifyMs }),
  ]);
  const taskkill = options.taskkillExecutable;
  if (taskkill === undefined || !win32.isAbsolute(taskkill)) throw new Error("Windows process-tree cleanup requires an absolute taskkill executable");
  return Object.freeze([
    Object.freeze({ kind: "taskkill", command: taskkill, args: Object.freeze(["/PID", String(pid), "/T"]), options: Object.freeze({ shell: false as const, windowsHide: true as const }), timeoutMs: timing.graceMs }),
    Object.freeze({ kind: "wait-until-exited", timeoutMs: timing.graceMs }),
    Object.freeze({ kind: "close-job", timeoutMs: timing.verifyMs }),
    Object.freeze({ kind: "verify-exited", timeoutMs: timing.verifyMs }),
  ]);
}

function canonicalWindowsSystemFile(parts: readonly string[], basename: string): string | undefined {
  if (process.platform !== "win32") return undefined;
  const configuredRoot = process.env.SystemRoot ?? process.env.WINDIR;
  if (configuredRoot === undefined || !win32.isAbsolute(configuredRoot)) return undefined;
  try {
    const root = realpathSync(configuredRoot);
    const system32 = realpathSync(win32.join(root, "System32"));
    const parent = realpathSync(win32.join(system32, ...parts.slice(0, -1)));
    const candidate = realpathSync(win32.join(system32, ...parts));
    if (!statSync(candidate).isFile() || !lexicallyInside(system32, root, "win32") || !lexicallyInside(parent, system32, "win32")
      || !lexicallyInside(candidate, parent, "win32") || win32.basename(candidate).toLowerCase() !== basename) return undefined;
    return candidate;
  } catch { return undefined; }
}
export function resolveWindowsTaskkillExecutable(): string | undefined { return canonicalWindowsSystemFile(["taskkill.exe"], "taskkill.exe"); }
export function windowsPowerShellCandidatePaths(systemRoot: string): readonly string[] {
  if (!win32.isAbsolute(systemRoot)) throw new Error("Windows PowerShell candidates require an absolute system root");
  return Object.freeze([
    win32.join(win32.parse(systemRoot).root, "Program Files", "PowerShell", "7", "pwsh.exe"),
    win32.join(systemRoot, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
  ]);
}
function canonicalWindowsFileWithin(candidatePath: string, rootPath: string, basename: string): string | undefined {
  try {
    const root = realpathSync(rootPath);
    const parent = realpathSync(dirname(candidatePath));
    const candidate = realpathSync(candidatePath);
    if (!statSync(candidate).isFile() || !lexicallyInside(parent, root, "win32") || !lexicallyInside(candidate, parent, "win32")
      || win32.basename(candidate).toLowerCase() !== basename) return undefined;
    return candidate;
  } catch { return undefined; }
}
export function resolveWindowsPowerShellExecutable(): string | undefined {
  if (process.platform !== "win32") return undefined;
  const configuredRoot = process.env.SystemRoot ?? process.env.WINDIR;
  if (configuredRoot === undefined || !win32.isAbsolute(configuredRoot)) return undefined;
  try {
    const root = realpathSync(configuredRoot);
    const [modern] = windowsPowerShellCandidatePaths(root);
    const programFiles = win32.join(win32.parse(root).root, "Program Files");
    const resolvedModern = canonicalWindowsFileWithin(modern, programFiles, "pwsh.exe");
    if (resolvedModern !== undefined) return resolvedModern;
  } catch { /* The stock Windows host remains the compatibility fallback. */ }
  return canonicalWindowsSystemFile(["WindowsPowerShell", "v1.0", "powershell.exe"], "powershell.exe");
}
export function windowsJobHelperArgv(powershellExecutable: string): WindowsJobHelperArgv {
  if (!win32.isAbsolute(powershellExecutable)) throw new Error("Windows Job Object helper requires an absolute PowerShell executable");
  return Object.freeze({
    command: powershellExecutable,
    args: Object.freeze(["-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", WINDOWS_JOB_HELPER_ENCODED]),
    options: Object.freeze({ shell: false as const, windowsHide: true as const }),
  });
}
export function windowsSupervisorLaunchPlan(nodePath: string, supervisorPath: string): WindowsSupervisorLaunchPlan {
  if (!win32.isAbsolute(nodePath) || !win32.isAbsolute(supervisorPath) || win32.basename(supervisorPath).toLowerCase() !== "windows-supervisor.js") {
    throw new Error("Windows supervisor launch requires canonical absolute artifacts");
  }
  return Object.freeze({
    command: nodePath,
    args: Object.freeze([supervisorPath]),
    control: WINDOWS_SUPERVISOR_START,
    options: Object.freeze({
      cwd: win32.dirname(supervisorPath),
      env: Object.freeze(helperEnvironment(nodePath)),
      detached: false,
      shell: false,
      stdio: Object.freeze(["pipe", "pipe", "pipe", "pipe", "pipe", "pipe", "pipe", "pipe"]),
      windowsHide: true,
    }),
  });
}

function windowsSupervisorChildEnvironment(environment: NodeJS.ProcessEnv): readonly (readonly [string, string])[] {
  if (environment === null || typeof environment !== "object" || utilTypes.isProxy(environment)) {
    throw new Error("Windows supervisor child environment is invalid");
  }
  const prototype = Object.getPrototypeOf(environment);
  if (prototype !== Object.prototype && prototype !== null) throw new Error("Windows supervisor child environment is invalid");
  const keys = Reflect.ownKeys(environment);
  if (keys.length > MAX_LAUNCH_ENV_ENTRIES || keys.some((key) => typeof key !== "string")) {
    throw new Error("Windows supervisor child environment exceeds entry limit");
  }
  let totalBytes = 0;
  const entries: Array<readonly [string, string]> = [];
  for (const key of keys as string[]) {
    const descriptor = Object.getOwnPropertyDescriptor(environment, key);
    if (descriptor === undefined || !descriptor.enumerable || !("value" in descriptor)) {
      throw new Error("Windows supervisor child environment is invalid");
    }
    const value = descriptor.value as unknown;
    if (key.length === 0 || key.length > 256 || key.includes("\0") || Buffer.byteLength(key, "utf8") > 512
      || (value !== undefined && (typeof value !== "string" || value.length > 32_768 || value.includes("\0")
        || Buffer.byteLength(value, "utf8") > 65_536))) {
      throw new Error("Windows supervisor child environment is invalid");
    }
    if (value === undefined) continue;
    totalBytes += Buffer.byteLength(key, "utf8") + Buffer.byteLength(value, "utf8");
    if (totalBytes > MAX_LAUNCH_ENV_BYTES) throw new Error("Windows supervisor child environment exceeds byte limit");
    entries.push(Object.freeze([key, value] as const));
  }
  return Object.freeze(entries);
}

function windowsSupervisorLaunchRecord(
  command: string,
  args: readonly string[],
  cwd: string,
  environment: NodeJS.ProcessEnv,
): string {
  const record: WindowsSupervisorLaunchRecord = Object.freeze({
    args: Object.freeze([...args]),
    command,
    cwd,
    env: windowsSupervisorChildEnvironment(environment),
  });
  const serialized = JSON.stringify(record);
  if (Buffer.byteLength(serialized, "utf8") > MAX_LAUNCH_PROTOCOL_BYTES) {
    throw new Error("Windows supervisor launch record exceeds protocol limit: proto-overflow");
  }
  return serialized;
}

function helperEnvironment(command: string): NodeJS.ProcessEnv {
  const environment: NodeJS.ProcessEnv = { PATH: dirname(command) };
  for (const key of ["SystemRoot", "WINDIR", "TEMP", "TMP"] as const) if (process.env[key] !== undefined) environment[key] = process.env[key];
  return environment;
}
export function windowsHelperNeedsTermination(
  helper: Pick<ChildProcess, "pid" | "exitCode" | "signalCode">,
  alreadyClosed = false,
): boolean {
  return !alreadyClosed && positivePid(helper.pid) && helper.exitCode === null && helper.signalCode === null;
}
function terminateWindowsHelperTree(helper: ChildProcess, alreadyClosed: boolean): void {
  if (!windowsHelperNeedsTermination(helper, alreadyClosed)) return;
  const taskkill = resolveWindowsTaskkillExecutable();
  if (taskkill !== undefined) {
    const result = spawnSync(taskkill, ["/PID", String(helper.pid), "/T", "/F"], {
      cwd: dirname(taskkill),
      env: helperEnvironment(taskkill),
      shell: false,
      stdio: "ignore",
      timeout: WINDOWS_HELPER_CLEANUP_MS,
      windowsHide: true,
    });
    if (result.error === undefined && result.status === 0) return;
  }
  if (windowsHelperNeedsTermination(helper)) try { helper.kill("SIGKILL"); } catch {}
}
function startWindowsJobGuard(pid: number, timing: NormalizedTiming): WindowsJobGuard | undefined {
  const powershell = resolveWindowsPowerShellExecutable();
  if (powershell === undefined) return undefined;
  const launch = windowsJobHelperArgv(powershell);
  let helper: ChildProcessWithoutNullStreams;
  try {
    helper = spawn(launch.command, [...launch.args], { cwd: dirname(launch.command), env: helperEnvironment(launch.command), shell: false, stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
  } catch { return undefined; }
  let closed = false;
  let intentional = false;
  let closePending: Promise<boolean> | undefined;
  let armed = false;
  let outputEnded = false;
  let protocolFailed = false;
  let outputBuffer = "";
  let queuedOutputBytes = 0;
  const outputLines: Array<{ line: string; bytes: number }> = [];
  const outputWaiters: Array<(line?: string) => void> = [];
  let resolveExitCode!: (code?: number) => void;
  let exitCodeSettled = false;
  const exitCode = new Promise<number | undefined>((resolveExit) => { resolveExitCode = resolveExit; });
  const settleExitCode = (code?: number) => {
    if (exitCodeSettled) return;
    exitCodeSettled = true;
    resolveExitCode(code);
  };
  const finishOutput = () => {
    if (outputEnded) return;
    outputEnded = true;
    while (outputWaiters.length > 0) outputWaiters.shift()!(undefined);
    settleExitCode();
  };
  const readOutputLine = (timeoutMs?: number): Promise<string | undefined> => {
    if (outputLines.length > 0) {
      const { line, bytes } = outputLines.shift()!;
      queuedOutputBytes -= bytes;
      return Promise.resolve(line);
    }
    if (outputEnded) return Promise.resolve(undefined);
    return new Promise((resolveLine) => {
      let timer: NodeJS.Timeout | undefined;
      const finish = (line?: string) => {
        if (timer !== undefined) clearTimeout(timer);
        resolveLine(line);
      };
      outputWaiters.push(finish);
      if (timeoutMs !== undefined) timer = setTimeout(() => {
        const index = outputWaiters.indexOf(finish);
        if (index >= 0) outputWaiters.splice(index, 1);
        finish();
      }, timeoutMs);
    });
  };
  helper.stdout.setEncoding("utf8");
  helper.stdout.on("data", (chunk: string) => {
    if (outputEnded) return;
    if (queuedOutputBytes + Buffer.byteLength(outputBuffer, "utf8") + Buffer.byteLength(chunk, "utf8") > MAX_JOB_PROTOCOL_BYTES) {
      // A line waiter may already hold ATTACHED while its continuation has not
      // run. Latch refusal synchronously so buffered success cannot admit launch.
      protocolFailed = true;
      outputLines.length = 0;
      queuedOutputBytes = 0;
      outputBuffer = "";
      finishOutput();
      try { helper.stdin.end(); } catch {}
      return;
    }
    outputBuffer += chunk;
    let newline = outputBuffer.indexOf("\n");
    while (newline >= 0) {
      const bytes = Buffer.byteLength(outputBuffer.slice(0, newline + 1), "utf8");
      const line = outputBuffer.slice(0, newline).replace(/\r$/u, "");
      outputBuffer = outputBuffer.slice(newline + 1);
      const waiter = outputWaiters.shift();
      if (waiter === undefined) {
        outputLines.push({ line, bytes });
        queuedOutputBytes += bytes;
      }
      else waiter(line);
      newline = outputBuffer.indexOf("\n");
    }
  });
  helper.stdout.once("end", finishOutput);
  helper.stdout.once("error", finishOutput);
  const helperClosed = new Promise<boolean>((resolveClosed) => {
    const finish = () => { if (!closed) { closed = true; finishOutput(); resolveClosed(true); } };
    helper.once("close", finish); helper.once("error", finish);
  });
  helper.stdin.on("error", () => undefined);
  const idleMs = Math.min(WINDOWS_JOB_READY_IDLE_MS, timing.verifyMs);
  const ceilingMs = Math.min(WINDOWS_JOB_READY_CEILING_MS, idleMs * WINDOWS_JOB_READY_TOKENS.length);
  let stallDiagnostic: string | undefined;
  const ready = new Promise<boolean>((resolveReady) => {
    let settled = false;
    let stderrBytes = 0;
    const finish = (accepted: boolean): boolean => {
      if (settled) return false;
      settled = true;
      const admitted = accepted && !protocolFailed;
      resolveReady(admitted);
      if (!admitted) { try { helper.stdin.end(); } catch {} terminateWindowsHelperTree(helper, closed); }
      return true;
    };
    helper.stderr.on("data", (chunk: Buffer | string) => { stderrBytes += Buffer.byteLength(chunk); if (stderrBytes > MAX_JOB_PROTOCOL_BYTES) finish(false); });
    helper.once("close", () => { if (!intentional) finish(false); });
    helper.once("error", () => finish(false));
    void awaitProgressTokens(readOutputLine, WINDOWS_JOB_READY_TOKENS, { ceilingMs, idleMs, windowsJobStages: true }).then((outcome) => {
      // Attribute the stall ONLY when the progress wait is what refused. A helper
      // that crashed or flooded stderr has already settled `ready`, and reporting
      // "stalled at ..." for it would be a lie.
      const refused = finish(outcome.state === "ready");
      if (refused && outcome.state === "stalled") stallDiagnostic = `stalled at ${outcome.phase} after ${outcome.waitedMs}ms; last startup stage ${outcome.lastStage}`;
    }, () => finish(false));
    try { helper.stdin.write(`${pid} ${process.pid}\n`, "utf8", (error) => { if (error) finish(false); }); } catch { finish(false); }
  });
  return Object.freeze({
    ready,
    exitCode,
    active: () => !closed && !intentional && !protocolFailed && !outputEnded
      && helper.exitCode === null && helper.signalCode === null,
    stall(): string | undefined { return stallDiagnostic; },
    async arm(rootPid: number): Promise<boolean> {
      if (armed || !positivePid(rootPid) || !await ready || closed || protocolFailed) return false;
      armed = true;
      const watched = readOutputLine(idleMs);
      const written = await new Promise<boolean>((resolveWrite) => {
        try { helper.stdin.write(`${rootPid}\n`, "utf8", (error) => resolveWrite(error === null || error === undefined)); }
        catch { resolveWrite(false); }
      });
      if (!written || await watched !== "WATCHING") return false;
      void readOutputLine().then((line) => {
        const match = line === undefined ? null : /^EXIT ([0-9]+)$/u.exec(line);
        const code = match === null ? undefined : Number(match[1]);
        settleExitCode(Number.isSafeInteger(code) && (code ?? -1) >= 0 && (code ?? 0) <= 0xffffffff ? code : undefined);
      });
      return true;
    },
    close(timeoutMs: number): Promise<boolean> {
      closePending ??= (async () => {
        intentional = true;
        if (!await ready) return false;
        if (closed) return true;
        try { helper.stdin.end(); } catch {}
        const graceful = await Promise.race([helperClosed, new Promise<boolean>((resolveTimeout) => setTimeout(() => resolveTimeout(false), timeoutMs))]);
        if (graceful) return true;
        try { helper.kill("SIGKILL"); } catch {}
        return await Promise.race([helperClosed, new Promise<boolean>((resolveTimeout) => setTimeout(() => resolveTimeout(false), Math.min(250, timeoutMs)))]);
      })();
      return closePending;
    },
  });
}

function waitSpawn(child: ChildProcess, timeoutMs: number): Promise<boolean> {
  if (child.pid !== undefined) return Promise.resolve(true);
  return new Promise((resolveWait) => {
    const timer = setTimeout(() => resolveWait(false), timeoutMs);
    child.once("spawn", () => { clearTimeout(timer); resolveWait(true); });
    child.once("error", () => { clearTimeout(timer); resolveWait(false); });
  });
}
export function writeBoundedControl(stream: NodeJS.WritableStream | null, value: string, timeoutMs: number): Promise<boolean> {
  if (stream === null || typeof stream.write !== "function" || typeof stream.end !== "function") return Promise.resolve(false);
  const boundedTimeoutMs = boundedDuration(timeoutMs, timeoutMs, "control write timeout");
  return new Promise((resolveWrite) => {
    let settled = false;
    const finish = (accepted: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolveWrite(accepted);
    };
    const timer = setTimeout(() => {
      try { (stream as { destroy?(): void }).destroy?.(); } catch {}
      finish(false);
    }, boundedTimeoutMs);
    stream.once?.("error", () => finish(false));
    try { stream.end(value, "utf8", () => finish(true)); } catch { finish(false); }
  });
}
function readStarted(stream: NodeJS.ReadableStream | null, timeoutMs: number): Promise<WindowsSupervisorStatus | undefined> {
  if (stream === null) return Promise.resolve(undefined);
  return new Promise((resolveStarted) => {
    let settled = false;
    let text = "";
    const finish = (status?: WindowsSupervisorStatus) => { if (!settled) { settled = true; clearTimeout(timer); resolveStarted(status); } };
    const timer = setTimeout(() => finish(), timeoutMs);
    stream.setEncoding?.("utf8");
    stream.on("data", (chunk: string | Buffer) => {
      text += typeof chunk === "string" ? chunk : chunk.toString("utf8");
      if (Buffer.byteLength(text, "utf8") > MAX_JOB_PROTOCOL_BYTES) return finish();
      const newline = text.indexOf("\n");
      if (newline < 0) return;
      const line = text.slice(0, newline).replace(/\r$/u, "");
      finish(text.slice(newline + 1) === "" ? parseWindowsSupervisorStatusLine(line) : undefined);
    });
    stream.once("end", () => finish());
    stream.once("error", () => finish());
  });
}
function canonicalSupervisorPath(): string {
  let cursor = dirname(realpathSync(fileURLToPath(import.meta.url)));
  while (true) {
    try {
      const manifest = JSON.parse(readFileSync(resolve(cursor, "package.json"), "utf8")) as { name?: unknown };
      if (manifest.name === "@arbiterforge/ca-pi") {
        const packageRoot = realpathSync(cursor);
        const candidate = realpathSync(resolve(cursor, "helpers", "windows-supervisor.js"));
        const suffix = relative(packageRoot, candidate);
        if (!statSync(candidate).isFile() || suffix.startsWith("..") || isAbsolute(suffix)
          || win32.basename(candidate).toLowerCase() !== "windows-supervisor.js") throw new Error("invalid supervisor artifact");
        return candidate;
      }
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
    const parent = dirname(cursor);
    if (parent === cursor) throw new Error("canonical Windows supervisor artifact unavailable");
    cursor = parent;
  }
}

class WindowsContainedProcess extends EventEmitter {
  readonly stdin;
  readonly stdout;
  readonly stderr;
  readonly stdio;
  readonly pid: number;
  exitCode: number | null = null;
  signalCode: NodeJS.Signals | null = null;
  private readonly supervisor: ChildProcessWithoutNullStreams;
  constructor(supervisor: ChildProcessWithoutNullStreams, pid: number, guard: WindowsJobGuard, rootPid: number) {
    super();
    this.supervisor = supervisor;
    this.pid = pid;
    this.stdin = supervisor.stdin;
    this.stdout = supervisor.stdout;
    this.stderr = supervisor.stderr;
    this.stdio = [supervisor.stdin, supervisor.stdout, supervisor.stderr, supervisor.stdio[3]];
    windowsMetadata.set(this, { guard, ready: Promise.resolve(true), rootPid });
    supervisor.once("error", (error) => this.emit("error", error));
    let exitForwarded = false;
    let closeForwarded = false;
    const forwardExit = (code: number | null, signal: NodeJS.Signals | null) => {
      if (exitForwarded) return;
      exitForwarded = true;
      this.exitCode = code;
      this.signalCode = signal;
      this.emit("exit", code, signal);
    };
    const waitReadableDrain = (stream: NodeJS.ReadableStream): Promise<void> => {
      if ((stream as { readableEnded?: boolean }).readableEnded === true) return Promise.resolve();
      return new Promise((resolveDrain) => {
        let settled = false;
        const finish = () => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolveDrain();
        };
        const timer = setTimeout(finish, 500);
        stream.once("end", finish);
        stream.once("close", finish);
        stream.once("error", finish);
      });
    };
    const closeSupervisorPipe = (index: number) => {
      const stream = (supervisor.stdio as unknown as Array<NodeJS.ReadableStream | NodeJS.WritableStream | null>)[index];
      try { (stream as NodeJS.WritableStream | null)?.end?.(); } catch {}
      try { (stream as { destroy?(): void } | null)?.destroy?.(); } catch {}
    };
    const drainFacadeOutput = async () => await Promise.all([
      waitReadableDrain(supervisor.stdout),
      waitReadableDrain(supervisor.stderr),
    ]);
    const handleSupervisorClose = (code: number | null, signal: NodeJS.Signals | null, drainBeforeJob = false) => {
      if (closeForwarded) return;
      closeForwarded = true;
      forwardExit(code, signal);
      for (const index of [3, 4, 5, 6]) closeSupervisorPipe(index);
      const finalize = async () => {
        if (drainBeforeJob) await drainFacadeOutput();
        await guard.close(DEFAULT_VERIFY_MS);
        closeSupervisorPipe(7);
        await drainFacadeOutput();
      };
      void finalize()
        .finally(() => {
          this.exitCode = code;
          this.signalCode = signal;
          this.emit("close", code, signal);
        });
    };
    const handleSupervisorExit = (code: number | null, signal: NodeJS.Signals | null) => {
      if (closeForwarded) return;
      // Losing the proxy retires authority immediately. Only the final close
      // waits for a racing native exit code and the buffered output.
      forwardExit(null, signal);
      setTimeout(() => {
        if (!closeForwarded) handleSupervisorClose(code === null || code === 0 ? 72 : code, signal);
      }, WINDOWS_NATIVE_EXIT_PRIORITY_MS);
    };
    void guard.exitCode.then((code) => {
      if (code !== undefined) handleSupervisorClose(code, null, true);
      else handleSupervisorExit(null, null);
    });
    supervisor.once("exit", handleSupervisorExit);
    if (supervisor.exitCode !== null || supervisor.signalCode !== null) {
      queueMicrotask(() => handleSupervisorExit(supervisor.exitCode, supervisor.signalCode));
    }
  }
  kill(signal?: NodeJS.Signals | number): boolean { return this.supervisor.kill(signal); }
}

export async function spawnProcessTree(command: string, args: readonly string[], options: ProcessTreeSpawnInput): Promise<ManagedChildProcess> {
  const canonicalCommand = realpathSync(command);
  const canonicalCwd = realpathSync(options.cwd);
  if (!statSync(canonicalCommand).isFile() || !statSync(canonicalCwd).isDirectory()) {
    throw new Error("process-tree launch identities are invalid");
  }
  if (process.platform !== "win32") {
    if (options.startAuthority && !options.startAuthority.current()) throw new Error("Process launch authority retired");
    return spawn(canonicalCommand, [...args], { ...processTreeSpawnOptions(process.platform), cwd: canonicalCwd, env: options.env, stdio: [...options.stdio] }) as ChildProcessWithoutNullStreams;
  }
  const timing = normalizedTiming({ verifyMs: WINDOWS_JOB_READY_IDLE_MS });
  const supervisorPath = canonicalSupervisorPath();
  const plan = windowsSupervisorLaunchPlan(realpathSync(process.execPath), supervisorPath);
  const launchRecord = windowsSupervisorLaunchRecord(canonicalCommand, args, canonicalCwd, options.env);
  const supervisor = spawn(plan.command, [...plan.args], {
    ...plan.options,
    stdio: [...plan.options.stdio] as SpawnOptions["stdio"],
  }) as ChildProcessWithoutNullStreams;
  if (!await waitSpawn(supervisor, timing.verifyMs) || !positivePid(supervisor.pid)) { try { supervisor.kill("SIGKILL"); } catch {} throw new Error("Windows inert supervisor failed to start: pid-invalid"); }
  const rootPid = supervisor.pid;
  const guard = startWindowsJobGuard(rootPid, timing);
  if (guard === undefined || !await guard.ready) {
    try { supervisor.kill("SIGKILL"); } catch {}
    // #428: name the phase that stalled. The trailing ": ready-timeout" token stays
    // exactly where windowsRefusalReasonFromMessage() reads it.
    const stall = guard?.stall();
    throw new Error(`Windows Job Object holder refused containment${stall === undefined ? "" : ` (${stall})`}: ready-timeout`);
  }
  const supervisorStdio = supervisor.stdio as unknown as Array<NodeJS.ReadableStream | NodeJS.WritableStream | null>;
  const launchPipe = supervisorStdio[4] as NodeJS.WritableStream | null;
  const controlPipe = supervisorStdio[5] as NodeJS.WritableStream | null;
  const statusPipe = supervisorStdio[6] as NodeJS.ReadableStream | null;
  const leashPipe = supervisorStdio[7] as NodeJS.WritableStream | null;
  if (leashPipe === null) { await guard.close(timing.verifyMs); throw new Error("Windows parent-death leash unavailable: pipe-unavailable"); }
  leashPipe.on?.("error", () => undefined);
  let mayHaveStarted = false;
  let observedPid: number | null = null;
  let diagnostic = "Windows contained Pi launch was refused";
  try {
    if (!await writeBoundedControl(launchPipe, launchRecord, timing.verifyMs) || !controlPipe || !statusPipe) {
      throw new Error(diagnostic + ": pipe-unavailable");
    }
    const authority = options.startAuthority;
    if (authority && (!await authority.revalidate() || !authority.current())) throw new Error("Process launch authority retired");
    if (!guard.active() || supervisor.exitCode !== null || supervisor.signalCode !== null) {
      throw new Error(diagnostic + ": ready-timeout");
    }
    // START releases argv, even if the write callback or STARTED response is
    // lost. Only the supervisor's pre-spawn validation failures prove refusal.
    mayHaveStarted = true;
    const controlWritten = await writeBoundedControl(controlPipe, plan.control, timing.verifyMs);
    const status = controlWritten ? await readStarted(statusPipe, timing.verifyMs) : undefined;
    const actualPid = status?.outcome === "started" ? status.pid : undefined;
    if (!positivePid(actualPid) || actualPid === rootPid) {
      if (status?.reason !== undefined) diagnostic += ": " + status.reason;
      if (status?.reason === "proto-overflow" || status?.reason === "launch-malformed") mayHaveStarted = false;
      throw new Error(diagnostic);
    }
    observedPid = actualPid;
    diagnostic = "Windows contained Pi exit watch was refused: ready-timeout";
    if (!await guard.arm(actualPid) || !guard.active()) throw new Error(diagnostic);
    return new WindowsContainedProcess(supervisor, actualPid, guard, rootPid) as unknown as ManagedChildProcess;
  } catch (error) {
    try { leashPipe.end(); } catch {}
    await guard.close(timing.verifyMs).catch(() => false);
    try { supervisor.kill("SIGKILL"); } catch {}
    if (mayHaveStarted) throw new UncertainProcessTreeLaunch(diagnostic, observedPid);
    throw error;
  }
}

/** The smallest reusable ownership handle: the spawned child and its mandatory tree cleanup. */
export async function openProcessTree(
  command: string,
  args: readonly string[],
  options: ProcessTreeSpawnInput,
  dependencies: OpenProcessTreeDependencies = {},
): Promise<ManagedProcessTree> {
  const child = await (dependencies.spawnTree ?? spawnProcessTree)(command, args, options);
  const cleanup = (dependencies.createCleanup ?? createProcessTreeCleanup)(child);
  return Object.freeze({ child, cleanup });
}

function processTreeIsAlive(platform: NodeJS.Platform, pid: number): boolean {
  try { process.kill(platform === "win32" ? pid : -pid, 0); return true; }
  catch (error) { const code = (error as NodeJS.ErrnoException).code; if (code === "ESRCH") return false; if (code === "EPERM") return true; throw error; }
}
async function waitUntilTreeExits(platform: NodeJS.Platform, pid: number, timeoutMs: number, pollMs: number): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (processTreeIsAlive(platform, pid)) {
    const remaining = deadline - Date.now();
    if (remaining <= 0) return false;
    await new Promise<void>((resolveWait) => setTimeout(resolveWait, Math.min(pollMs, remaining)));
  }
  return true;
}
function result(reason: ProcessTreeCleanupReason, state: ProcessTreeCleanupState, escalated: boolean, verified: boolean): ProcessTreeCleanupResult {
  return Object.freeze({ escalated, reason, state, verified });
}
function runTaskkill(step: Extract<ProcessTreeTerminationStep, { kind: "taskkill" }>): Promise<TaskkillOutcome> {
  return new Promise((resolveRun) => {
    let settled = false;
    let helper: ChildProcess;
    const finish = (outcome: TaskkillOutcome) => { if (!settled) { settled = true; clearTimeout(timer); resolveRun(outcome); } };
    try { helper = spawn(step.command, [...step.args], { cwd: dirname(step.command), env: helperEnvironment(step.command), shell: false, stdio: "ignore", windowsHide: true }); }
    catch { resolveRun(Object.freeze({ state: "refused" })); return; }
    const timer = setTimeout(() => { try { helper.kill("SIGKILL"); } catch {} finish(Object.freeze({ state: "timed_out" })); }, step.timeoutMs);
    helper.once("error", () => finish(Object.freeze({ state: "refused" })));
    helper.once("close", (code) => finish(Object.freeze({ code, state: "completed" })));
  });
}
async function terminatePosix(pid: number, reason: ProcessTreeCleanupReason, timing: NormalizedTiming): Promise<ProcessTreeCleanupResult> {
  if (!processTreeIsAlive(process.platform, pid)) return result(reason, "already_exited", false, true);
  try { process.kill(-pid, "SIGTERM"); } catch { return result(reason, processTreeIsAlive(process.platform, pid) ? "refused" : "terminated", false, !processTreeIsAlive(process.platform, pid)); }
  if (await waitUntilTreeExits(process.platform, pid, timing.graceMs, timing.pollMs)) return result(reason, "terminated", false, true);
  try { process.kill(-pid, "SIGKILL"); } catch { if (processTreeIsAlive(process.platform, pid)) return result(reason, "refused", true, false); }
  const verified = await waitUntilTreeExits(process.platform, pid, timing.verifyMs, timing.pollMs);
  return result(reason, verified ? "terminated" : "failed", true, verified);
}
async function terminateWindows(target: ProcessTreeTarget, pid: number, reason: ProcessTreeCleanupReason, timing: NormalizedTiming): Promise<ProcessTreeCleanupResult> {
  const metadata = windowsMetadata.get(target as object);
  if (metadata === undefined || !await metadata.ready) return result(reason, "refused", false, false);
  const rootWasAlive = processTreeIsAlive("win32", pid);
  let graceful: TaskkillOutcome = Object.freeze({ state: "completed", code: 0 });
  if (rootWasAlive) {
    const taskkill = resolveWindowsTaskkillExecutable();
    if (taskkill === undefined) graceful = Object.freeze({ state: "refused" });
    else graceful = await runTaskkill(processTreeTerminationPlan("win32", pid, { ...timing, taskkillExecutable: taskkill })[0] as Extract<ProcessTreeTerminationStep, { kind: "taskkill" }>);
    await waitUntilTreeExits("win32", pid, timing.graceMs, timing.pollMs);
  }
  const stillAlive = processTreeIsAlive("win32", pid) || processTreeIsAlive("win32", metadata.rootPid);
  const jobClosed = await metadata.guard.close(timing.verifyMs);
  const actualGone = await waitUntilTreeExits("win32", pid, timing.verifyMs, timing.pollMs);
  const supervisorGone = await waitUntilTreeExits("win32", metadata.rootPid, timing.verifyMs, timing.pollMs);
  const verified = jobClosed && actualGone && supervisorGone;
  if (verified) return result(reason, rootWasAlive ? "terminated" : "already_exited", stillAlive, true);
  return result(reason, graceful.state === "refused" || !jobClosed ? "refused" : "failed", stillAlive, false);
}

async function terminate(target: ProcessTreeTarget, reason: ProcessTreeCleanupReason, options: ProcessTreeCleanupOptions): Promise<ProcessTreeCleanupResult> {
  if (!positivePid(target.pid)) return result(reason, "refused", false, false);
  try {
    const timing = normalizedTiming(options);
    return process.platform === "win32" ? await terminateWindows(target, target.pid, reason, timing) : await terminatePosix(target.pid, reason, timing);
  } catch { return result(reason, "failed", false, false); }
}
export function createProcessTreeCleanup(target: ProcessTreeTarget, options: ProcessTreeCleanupOptions = {}): ProcessTreeCleanup {
  let pending: Promise<ProcessTreeCleanupResult> | undefined;
  const ready = async () => {
    if (!positivePid(target.pid)) return false;
    if (process.platform !== "win32") return true;
    const metadata = windowsMetadata.get(target as object);
    return metadata !== undefined && await metadata.ready;
  };
  return Object.freeze({
    ready,
    terminate(reason: ProcessTreeCleanupReason): Promise<ProcessTreeCleanupResult> {
      pending ??= terminate(target, reason, options);
      return pending;
    },
  });
}
