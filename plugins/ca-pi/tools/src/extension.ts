/** extension.ts - codeArbiter's dormant Pi parent entrypoint and compatibility guard. */
import { lstat, readFile, realpath } from "node:fs/promises";
import { realpathSync } from "node:fs";
import { createRequire } from "node:module";
import { delimiter, dirname, isAbsolute, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { types as utilTypes } from "node:util";

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { compatibilityDirection, privateApprovalCapability, PRIVATE_APPROVAL_LEGACY_PI_VERSION } from "./compatibility.ts";
import type { HostCompatibility } from "./compatibility.ts";
import { BridgeClient, readWorkflowRecoverySnapshot, shouldAuditBridgeFailure, resolveGitExecutable, resolvePythonCommand } from "./bridge.ts";
import type {
  BridgePort,
  PiWorkflowRecoverySnapshot,
  BuiltinToolFactories,
  CommandCatalogEntry,
  ExtensionContextPort,
  LifecycleLease,
  ParentPiPort,
  ToolCategory,
  ToolDefinitionPort,
  ToolExecutionContextPort,
  ToolGuardPiPort,
  ToolResultPiPort,
} from "./contracts.ts";
import { isEnabled, readCachedUpdateVersion } from "./activation.ts";
import {
  assertCommandOwnership,
  assertNativeJobsCommandOwnership,
  assertNativePlanCommandOwnership,
  createNativeBackgroundController,
  createNativePlanController,
  registerAliases,
} from "./commands.ts";
import type { NativeBackgroundController } from "./commands.ts";
import { createBackgroundJobRuntime, MAX_JOB_ENV_ENTRIES } from "./background-jobs.ts";
import { createSessionActivityRegistry } from "./activity.ts";
import type { ActivityPublisher, SessionActivityRegistry } from "./activity.ts";
import { loadPiRuntime, resolvePiRuntimeIdentity } from "./runtime-resolver.ts";
import type { ResolvedPiRuntime } from "./runtime-resolver.ts";
import { collectGitFacts } from "./git-facts.ts";
import { PiFooterLifecycle, setArbiterStatus } from "./status.ts";
import { createSidebarManager } from "./sidebar-manager.ts";
import { sidebarInputFromFooter, sidebarTodosFromPlan } from "./sidebar-data.ts";
import type { FooterTextMetrics } from "./footer.ts";
import type { PolicyMode } from "./policy.ts";
import {
  EnforcementInstaller,
  appendBackgroundJobAudit,
  appendPermissionAudit,
  compileBuiltinPermissionPolicy,
} from "./tool-guard.ts";
import type { EnforcementReadinessPort } from "./tool-guard.ts";
import { collectPiDoctorInput, diagnosePi, formatPiDoctorReport, runPiWrapperSelfTest } from "./doctor.ts";
import { lexicallyInside } from "./path-boundary.ts";
import { safeDiagnostic, safeDiagnosticLine } from "./redaction.ts";
import { createDispatchTool } from "./dispatch.ts";
import type { DispatchRequest, DispatchResult } from "./dispatch.ts";
import type { PiRole } from "./roles.ts";
import type { ParentDelegationChannel } from "./runner.ts";
import { openParentDelegation } from "./parent-delegation.ts";
import { openDelegationJournal, readDelegationRecovery } from "./delegation-journal.ts";
import type { DelegationRecoverySummary } from "./delegation-journal.ts";
import { createDelegatedExecutor, credentialBlindHostEnvironment } from "./delegated-executor.ts";
import { createFarmPreviewTool } from "./farm.ts";
import type { FarmPreviewInput, FarmResult } from "./farm.ts";
import {
  appendPiCompactionAudit,
  createPiCompactionRunner,
  installPiCompaction,
} from "./compaction.ts";

declare const __CODEARBITER_PI_TOOL_CLASSES__: unknown;
declare const __CODEARBITER_PI_PERMISSION_POLICY_SURFACES__: unknown;
declare const __CODEARBITER_PI_SKILL_EXPANSION_FINGERPRINTS__: unknown;
declare const __CODEARBITER_PI_CHILD_SHA256__: string;

export { compatibilityDirection } from "./compatibility.ts";
export { diagnosePi, formatPiDoctorReport, runPiWrapperSelfTest } from "./doctor.ts";
export { PI_RUNTIME_DIAGNOSIS, resolvePiRuntime } from "./runtime-resolver.ts";

const COMMAND_VISIBILITY_ORDER = ["core", "advanced", "alias", "internal", "deprecated"] as const;
const COMMAND_WORKFLOW_ORDER = [
  "evaluate", "initialize", "change", "review", "decide", "ship", "operate", "extend", "help",
] as const;

type CommandVisibility = typeof COMMAND_VISIBILITY_ORDER[number];
type CommandWorkflow = typeof COMMAND_WORKFLOW_ORDER[number];

export interface GeneratedCommandCatalogEntry extends CommandCatalogEntry {
  visibility: CommandVisibility;
  workflow: CommandWorkflow;
  canonical?: string;
  replacement?: string;
  legacyRoutes?: string[];
}

function plainRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.getPrototypeOf(value) === Object.prototype;
}

function sameStrings(actual: readonly string[], expected: readonly string[]): boolean {
  return actual.length === expected.length && actual.every((item, index) => item === expected[index]);
}

function validLegacyRoutes(value: unknown): value is string[] {
  return Array.isArray(value)
    && value.every((item) => typeof item === "string" && /^[a-z][a-z0-9-]*$/u.test(item))
    && new Set(value).size === value.length
    && sameStrings(value, [...value].sort());
}

/** Convert the generated registry envelope into the unchanged runtime entry array. */
export function commandCatalogEntries(value: unknown): GeneratedCommandCatalogEntry[] {
  const envelopeKeys = ["commands", "compatibility", "schemaVersion", "visibilityOrder", "workflowOrder"];
  if (!plainRecord(value)
    || !sameStrings(Object.keys(value).sort(), envelopeKeys)
    || value.schemaVersion !== 1
    || !Array.isArray(value.visibilityOrder)
    || !sameStrings(value.visibilityOrder as string[], COMMAND_VISIBILITY_ORDER)
    || !Array.isArray(value.workflowOrder)
    || !sameStrings(value.workflowOrder as string[], COMMAND_WORKFLOW_ORDER)
    || !plainRecord(value.compatibility)
    || !plainRecord(value.commands)) {
    throw new Error("codeArbiter Pi command catalog envelope is invalid; run /ca-doctor.");
  }

  const commands = value.commands;
  const names = Object.keys(commands);
  if (!sameStrings(names, [...names].sort()) || names.length === 0) {
    throw new Error("codeArbiter Pi command catalog envelope has no sorted commands; run /ca-doctor.");
  }
  const entries: GeneratedCommandCatalogEntry[] = [];
  for (const name of names) {
    const fail = (): never => {
      throw new Error(`codeArbiter Pi command catalog entry ${name} is invalid; run /ca-doctor.`);
    };
    const value = commands[name];
    if (!plainRecord(value)) {
      throw new Error(`codeArbiter Pi command catalog entry ${name} is invalid; run /ca-doctor.`);
    }
    const raw: Record<string, unknown> = value;
    if (raw.name !== name
      || typeof raw.description !== "string" || raw.description === ""
      || raw.skillPath !== `skills/ca-${name}/SKILL.md`
      || !COMMAND_VISIBILITY_ORDER.includes(raw.visibility as CommandVisibility)
      || !COMMAND_WORKFLOW_ORDER.includes(raw.workflow as CommandWorkflow)) {
      fail();
    }
    const visibility = raw.visibility as CommandVisibility;
    const commonKeys = ["description", "name", "skillPath", "visibility", "workflow"];
    let expectedKeys: string[];
    if (visibility === "core" || visibility === "advanced" || visibility === "internal") {
      expectedKeys = [...commonKeys, "canonical", "legacyRoutes"].sort();
      if (raw.canonical !== name || !validLegacyRoutes(raw.legacyRoutes)) fail();
    } else if (visibility === "alias") {
      expectedKeys = [...commonKeys, "canonical", "replacement"].sort();
      if (typeof raw.canonical !== "string"
        || !/^[a-z][a-z0-9-]*$/u.test(raw.canonical)
        || typeof raw.replacement !== "string"
        || !raw.replacement.startsWith(`${raw.canonical} `)) fail();
    } else {
      expectedKeys = [...commonKeys, "replacement"].sort();
      if (typeof raw.replacement !== "string" || raw.replacement === "") fail();
    }
    if (!sameStrings(Object.keys(raw).sort(), expectedKeys)) fail();
    entries.push(Object.freeze({ ...raw }) as unknown as GeneratedCommandCatalogEntry);
  }

  const entriesByName = new Map(entries.map((entry) => [entry.name, entry]));
  const expectedLegacyRoutes = new Map<string, string[]>();
  for (const entry of entries) {
    if (entry.visibility === "alias") {
      const target = entriesByName.get(entry.canonical!);
      if (target === undefined || target.visibility === "alias" || target.visibility === "deprecated") {
        throw new Error(`codeArbiter Pi command catalog entry ${entry.name} has an invalid alias target; run /ca-doctor.`);
      }
      const routes = expectedLegacyRoutes.get(entry.canonical!) ?? [];
      routes.push(entry.name);
      expectedLegacyRoutes.set(entry.canonical!, routes);
    }
  }
  for (const entry of entries) {
    if (entry.visibility === "alias" || entry.visibility === "deprecated") continue;
    const expected = (expectedLegacyRoutes.get(entry.name) ?? []).sort();
    if (!sameStrings(entry.legacyRoutes ?? [], expected)) {
      throw new Error(`codeArbiter Pi command catalog entry ${entry.name} has broken legacy-route closure; run /ca-doctor.`);
    }
  }
  return Object.freeze(entries) as unknown as GeneratedCommandCatalogEntry[];
}

export interface ParentDependencies {
  bridge: BridgePort;
  catalog: readonly CommandCatalogEntry[];
  packageRoot: string;
  loadPersona: () => Promise<string>;
  readWorkflowRecovery?: (context: ExtensionContextPort) => Promise<PiWorkflowRecoverySnapshot | undefined>;
  readDelegationRecovery?: (cwd: string) => Promise<DelegationRecoverySummary>;
  readActivation?: (cwd: string) => Promise<boolean>;
  resetBridge?: () => void;
  prepareFooterBridge?: (cwd: string, context: ExtensionContextPort) => Promise<void> | void;
  prepareBridge?: (cwd: string, context: ExtensionContextPort) => Promise<void> | void;
  readFooterUpdateVersion?: () => Promise<string | undefined>;
  collectGitFacts?: (cwd: string) => Promise<{ repository?: string; dirty?: boolean } | undefined>;
  loadFooterMetrics?: () => Promise<FooterTextMetrics>;
  footerMetrics?: FooterTextMetrics;
  installEnforcement?: (
    cwd: string,
    context: ExtensionContextPort,
    getMode: () => PolicyMode,
    backgroundToolFactory?: (cwd: string) => ToolDefinitionPort,
  ) => Promise<void> | void;
  enforcementReadiness?: EnforcementReadinessPort;
  doctorReport?: (
    context: ExtensionContextPort,
    health: Readonly<{
      footer: Readonly<{ expected: boolean; initialized: boolean }>;
      sidebar: Readonly<{ expected: boolean; installed: boolean; degraded: boolean; reason?: string }>;
      background: Readonly<{ expected: boolean; initialized: boolean; healthy: boolean }>;
    }>,
  ) => Promise<string>;
  installDispatch?: (
    currentLifecycle: () => LifecycleLease | undefined,
    currentActivity: () => ActivityPublisher | undefined,
  ) => void;
  installCompaction?: (currentLifecycle: () => LifecycleLease | undefined) => void;
  installFarmPreview?: (currentLifecycle: () => LifecycleLease | undefined) => void;
  planCommandDescriptor?: Readonly<Record<string, unknown>>;
  appendPlanEntry?: (customType: string, data: unknown) => void;
  installBackground?: (
    currentLifecycle: () => LifecycleLease | undefined,
    currentActivity: () => ActivityPublisher | undefined,
  ) => NativeBackgroundController;
}

const PI_TRUST_REQUIRED_STATUS = "codeArbiter host: pi waiting for project trust - run /trust in Pi, approve this project, then start a new session";
const PI_PERSONA_UNAVAILABLE_STATUS = "codeArbiter host: pi degraded - persona unavailable; run /ca-doctor";
/** Injected instead of the persona while it is unavailable, so the model is told
 * honestly that it is running without its governing instructions. */
const PI_PERSONA_UNAVAILABLE_PROMPT = "codeArbiter persona unavailable; governance instructions are not loaded. Run /ca-doctor.";

function hasAffirmativeProjectTrust(context: { isProjectTrusted?: () => boolean }): boolean {
  try {
    return context.isProjectTrusted?.() === true;
  } catch {
    return false;
  }
}

interface PiDispatchTarget {
  registerTool(tool: ToolDefinitionPort): void;
}

type DispatchLease = LifecycleLease & { readonly mode?: PolicyMode; readonly signal?: AbortSignal };

interface PiDispatchInstallOptions {
  packageRoot: string;
  piCliPath: string;
  currentLifecycle?: () => LifecycleLease | undefined;
  isLifecycleReady?: () => boolean;
  dispatch?: (request: DispatchRequest, signal: AbortSignal) => Promise<DispatchResult>;
  currentActivity?: () => ActivityPublisher | undefined;
  openDelegation?: (context: ToolExecutionContextPort, parentToolCallId: string, role: PiRole, runId: string,
    signal: AbortSignal, isCurrent: () => boolean) => Promise<ParentDelegationChannel>;
}

export function installPiDispatch(pi: PiDispatchTarget, options: PiDispatchInstallOptions): void {
  const legacyLease = Object.freeze({});
  const currentLifecycle = (): DispatchLease | undefined => options.currentLifecycle?.()
    ?? (options.isLifecycleReady?.() === true ? legacyLease : undefined);
  pi.registerTool(createDispatchTool({
    authorize: async (context) => {
      const lease = currentLifecycle();
      if (lease === undefined || !hasAffirmativeProjectTrust(context) || typeof context.cwd !== "string") return undefined;
      try {
        if (!await isEnabled(context.cwd) || currentLifecycle() !== lease || !hasAffirmativeProjectTrust(context)) return undefined;
        return { lease, isCurrent: (candidate) => currentLifecycle() === candidate };
      } catch { return undefined; }
    },
    resolveRuntime: (context: ToolExecutionContextPort, parentToolCallId?: string) => {
      if (typeof context.cwd !== "string"
        || typeof context.model?.provider !== "string" || context.model.provider.trim() === ""
        || typeof context.model.id !== "string" || context.model.id.trim() === "") {
        throw new Error("Pi dispatch runtime context is unavailable.");
      }
      const lease = currentLifecycle();
      return {
        nodePath: process.execPath,
        piCliPath: options.piCliPath,
        provider: context.model.provider,
        model: context.model.id,
        cwd: context.cwd,
        packageRoot: options.packageRoot,
        childExtensionPath: resolve(options.packageRoot, "extensions", "codearbiter-child.js"),
        parentEnv: process.env,
        platform: process.platform,
        ...(options.openDelegation === undefined || parentToolCallId === undefined || lease === undefined ? {} : {
          openDelegation: async (role: PiRole, runId: string, signal: AbortSignal) => {
            const current = () => currentLifecycle() === lease && lease.mode === "execute" && !lease.signal?.aborted
              && hasAffirmativeProjectTrust(context);
            if (!current() || lease.signal === undefined) throw new Error("Parent delegation authority is unavailable.");
            return await options.openDelegation!(context, parentToolCallId, role, runId,
              AbortSignal.any([signal, lease.signal]), current);
          },
        }),
      };
    },
    ...(options.currentActivity === undefined ? {} : { activity: options.currentActivity }),
    ...(options.dispatch === undefined ? {} : { dispatch: options.dispatch }),
  }));
}

interface PiFarmPreviewInstallOptions {
  packageRoot: string;
  nodePath: string;
  environment: Readonly<NodeJS.ProcessEnv>;
  currentLifecycle?: () => LifecycleLease | undefined;
  isLifecycleReady?: () => boolean;
  run?: (input: FarmPreviewInput, signal: AbortSignal) => Promise<FarmResult>;
}

export function installPiFarmPreview(pi: PiDispatchTarget, options: PiFarmPreviewInstallOptions): void {
  const legacyLease = Object.freeze({});
  const currentLifecycle = () => options.currentLifecycle?.()
    ?? (options.isLifecycleReady?.() === true ? legacyLease : undefined);
  pi.registerTool(createFarmPreviewTool({
    packageRoot: options.packageRoot,
    nodePath: options.nodePath,
    environment: options.environment,
    authorize: async (context) => {
      const lease = currentLifecycle();
      if (lease === undefined || !hasAffirmativeProjectTrust(context) || typeof context.cwd !== "string") return undefined;
      try {
        if (!await isEnabled(context.cwd) || currentLifecycle() !== lease) return undefined;
        return { lease, isCurrent: (candidate) => currentLifecycle() === candidate };
      } catch { return undefined; }
    },
    ...(options.run === undefined ? {} : { run: options.run }),
  }));
}

const neverAborted = new AbortController().signal;

function appendPrompt(current: string, persona: string, state: string): string {
  return [current, persona, state].filter((part) => part.length > 0).join("\n\n");
}

const MAX_OS_ENV_VALUE_BYTES = 32_768;

export function boundedPiEnvironment(
  environment: Readonly<NodeJS.ProcessEnv>,
): readonly (readonly [string, string | undefined])[] | undefined {
  try {
    if (environment === null || typeof environment !== "object" || utilTypes.isProxy(environment)) return undefined;
    const names = Object.keys(environment);
    if (names.length > MAX_JOB_ENV_ENTRIES) return undefined;
    const entries: Array<readonly [string, string | undefined]> = [];
    for (const name of names) {
      const value = environment[name];
      if (name.length === 0 || name.length > 256 || /[=\u0000]/u.test(name)
        || (value !== undefined && (typeof value !== "string"
          || Buffer.byteLength(value, "utf8") > MAX_OS_ENV_VALUE_BYTES || value.includes("\0")))) return undefined;
      entries.push(Object.freeze([name, value] as const));
    }
    return Object.freeze(entries);
  } catch { return undefined; }
}

async function canonicalExecutable(candidate: string): Promise<string | undefined> {
  try {
    const canonical = await realpath(candidate);
    const stats = await lstat(canonical);
    return isAbsolute(canonical) && stats.isFile() && !stats.isSymbolicLink() ? canonical : undefined;
  } catch { return undefined; }
}

/** Resolves Pi's configured/default bash selection to the absolute identity T12 requires. */
export async function resolvePiBackgroundShell(
  configured: string | undefined,
  environment: Readonly<NodeJS.ProcessEnv> = process.env,
  platform: NodeJS.Platform = process.platform,
): Promise<string | undefined> {
  if (configured !== undefined) {
    if (typeof configured !== "string" || configured.length === 0 || configured.length > 4_096 || configured.includes("\0")) return undefined;
    return await canonicalExecutable(isAbsolute(configured) ? configured : resolve(configured));
  }
  const candidates: string[] = [];
  const pathDirectories: string[] = [];
  if (platform === "win32") {
    for (const key of ["ProgramFiles", "ProgramFiles(x86)"] as const) {
      const root = environment[key];
      if (typeof root === "string" && root.length <= 4_096) candidates.push(resolve(root, "Git", "bin", "bash.exe"));
    }
  } else {
    candidates.push("/bin/bash");
  }
  const pathValue = environment[Object.keys(environment).find((key) => key.toLowerCase() === "path") ?? "PATH"];
  if (typeof pathValue === "string" && pathValue.length <= 32_768) {
    const executable = platform === "win32" ? "bash.exe" : "bash";
    for (const directory of pathValue.split(delimiter).slice(0, 512)) {
      if (directory.length > 0 && directory.length <= 4_096) {
        pathDirectories.push(directory);
        candidates.push(resolve(directory, executable));
      }
    }
  }
  for (const candidate of candidates) {
    const canonical = await canonicalExecutable(candidate);
    if (canonical !== undefined) return canonical;
  }
  if (platform !== "win32") {
    for (const directory of pathDirectories) {
      const canonical = await canonicalExecutable(resolve(directory, "sh"));
      if (canonical !== undefined) return canonical;
    }
    return await canonicalExecutable("/bin/sh");
  }
  return undefined;
}

function ownershipStatus(
  pi: ParentPiPort,
  dependencies: ParentDependencies,
  nativePlanRegistered = false,
  nativeJobsRegistered = false,
): string | undefined {
  const collisions = assertCommandOwnership(pi, dependencies.packageRoot, dependencies.catalog);
  if (collisions.length > 0) {
    return `codeArbiter host: pi degraded - ${collisions.length} command ownership conflict(s); run /ca-doctor`;
  }
  const native = nativePlanRegistered ? assertNativePlanCommandOwnership(pi, dependencies.packageRoot) : [];
  const jobs = nativeJobsRegistered ? assertNativeJobsCommandOwnership(pi, dependencies.packageRoot) : [];
  if (native.length === 0 && jobs.length === 0) return undefined;
  if (jobs.length === 0) {
    return `codeArbiter host: pi degraded - ${native.length} native plan command ownership conflict(s); operations blocked`;
  }
  return `codeArbiter host: pi degraded - ${native.length + jobs.length} native command ownership conflict(s); operations blocked`;
}

/**
 * The always-on safety floor, then the mode body — the same composition the
 * Python injector performs for Claude and Codex (`prompt-submit.py`), so all
 * three hosts present one shape rather than each host's own arrangement of the
 * same files. Reads the RUNNING plugin's own generated surface, which is plain
 * text; `core/surface/` still carries unresolved `{{...}}` template tokens.
 *
 * Exported so the default dependency has a seam a test can reach. It had none,
 * which is how it came to name a file that no longer exists: every activation
 * test injects its own `loadPersona`, so the real one was never executed.
 *
 * Deliberately NOT caught here. A missing persona file must surface as a
 * rejection, because the alternative — resolving to an empty string — leaves
 * the model ungoverned while every status line reports a healthy session.
 */
export const PERSONA_SENTINEL = "<!-- codearbiter:persona-sentinel -->";

export async function loadPersonaFrom(packageRoot: string): Promise<string> {
  const [safetyCore, body] = await Promise.all([
    readFile(resolve(packageRoot, "includes", "safety-core.md"), "utf8"),
    readFile(resolve(packageRoot, "arbiter.md"), "utf8"),
  ]);
  return `${safetyCore.replace(/\n+$/, "")}\n\n${body.replace(/\n+$/, "")}\n\n${PERSONA_SENTINEL}\n`;
}

export function installParent(pi: ParentPiPort, dependencies: ParentDependencies): void {
  let enabled = false;
  let persona = "";
  // PI-L01: persona readiness is an independent prerequisite. It is never
  // stored as, or cleared by, bridge health.
  let personaReady = false;
  // Set only once a load attempt for this lifecycle failed or returned empty, so
  // an in-flight first load still reports "starting", not "unavailable".
  let personaFailed = false;
  let personaLoad: { lifecycle: LifecycleLease; promise: Promise<boolean> } | undefined;
  let state = "";
  let workflowRecovery: PiWorkflowRecoverySnapshot | undefined;
  let workflowPresentation: { notice: string; key: string } | undefined;
  let workflowRead: { lifecycle: LifecycleLease; promise: Promise<void> } | undefined;
  const workflowUiDelivered = new Set<string>();
  const workflowPromptDelivered = new Set<string>();
  let ownershipDegraded: string | undefined;
  let bridgeDegraded: string | undefined;
  let commandInvocationDegraded: string | undefined;
  let statusPublished = false;
  let footerActivationEnabled = false;
  let lifecycleSequence = 0;
  let activeLifecycle: LifecycleLease | undefined;
  let readyLifecycle: LifecycleLease | undefined;
  // A mode round trip must never revive a pending confirmation or an old grant.
  // Reviewers keep their independent read path, including during plan mode.
  let dispatchAbort = new AbortController();
  let dispatchLease: DispatchLease = Object.freeze({ mode: "execute", signal: dispatchAbort.signal });
  const retireDispatch = (mode: PolicyMode = "execute") => {
    const previous = dispatchAbort;
    dispatchAbort = new AbortController();
    dispatchLease = Object.freeze({ mode, signal: dispatchAbort.signal });
    previous.abort();
  };
  let nativePlanRegistered = false;
  let nativeJobsRegistered = false;
  let activity: SessionActivityRegistry | undefined;
  const plan = dependencies.planCommandDescriptor === undefined || dependencies.appendPlanEntry === undefined
    ? undefined
    : createNativePlanController(pi, {
      descriptor: dependencies.planCommandDescriptor,
      packageRoot: dependencies.packageRoot,
      bridge: dependencies.bridge,
      currentLifecycle: () => readyLifecycle,
      appendEntry: dependencies.appendPlanEntry,
      onModeChange: retireDispatch,
    });
  const currentActivity = () => activity;
  const background = dependencies.installBackground?.(() => readyLifecycle, currentActivity);
  const loadFooterMetrics = dependencies.loadFooterMetrics
    ?? (dependencies.footerMetrics === undefined ? undefined : async () => dependencies.footerMetrics!);
  const footer = new PiFooterLifecycle(
    pi,
    dependencies.bridge,
    loadFooterMetrics,
    currentActivity,
    dependencies.collectGitFacts ?? collectGitFacts,
  );
  const sidebar = createSidebarManager({
    pi,
    currentTui: () => footer.currentTui(),
    terminal: () => process.stdout,
    ...(loadFooterMetrics === undefined ? {} : { loadMetrics: loadFooterMetrics }),
    dataSource: () => {
      const input = sidebarInputFromFooter(footer.lastRenderedInput());
      const todos = sidebarTodosFromPlan(plan?.status());
      return todos === undefined ? input : { ...input, todos };
    },
    writeOut: (text) => { process.stdout.write(text); },
    noColor: () => Object.prototype.hasOwnProperty.call(process.env, "NO_COLOR"),
  });
  const readActivation = dependencies.readActivation ?? isEnabled;
  // Dispatch admission shares the prerequisite vector used for the prompt and
  // the governed status: no author/reviewer run starts without the persona.
  dependencies.installDispatch?.(() => (personaReady && readyLifecycle !== undefined ? dispatchLease : undefined), currentActivity);
  dependencies.installCompaction?.(() => readyLifecycle);
  dependencies.installFarmPreview?.(() => readyLifecycle);
  const publishStatus = (context: ExtensionContextPort, text: string | undefined) => {
    setArbiterStatus(context, text);
    statusPublished = text !== undefined;
  };
  const resetSessionState = () => {
    plan?.clear();
    readyLifecycle = undefined;
    enabled = false;
    persona = "";
    personaReady = false;
    personaFailed = false;
    personaLoad = undefined;
    state = "";
    workflowRecovery = undefined;
    workflowPresentation = undefined;
    workflowRead = undefined;
    workflowUiDelivered.clear();
    workflowPromptDelivered.clear();
    ownershipDegraded = undefined;
    bridgeDegraded = undefined;
    commandInvocationDegraded = undefined;
    footerActivationEnabled = false;
  };
  const observeWorkflowRecovery = (lifecycle: LifecycleLease, context: ExtensionContextPort): Promise<void> => {
    if (dependencies.readWorkflowRecovery === undefined || !enabled || readyLifecycle !== lifecycle
      || !hasAffirmativeProjectTrust(context) || context.signal?.aborted) return Promise.resolve();
    if (workflowRead?.lifecycle === lifecycle) return workflowRead.promise;
    const entry = { lifecycle, promise: Promise.resolve() };
    workflowRead = entry;
    entry.promise = (async () => {
      let observed: PiWorkflowRecoverySnapshot | undefined;
      try { observed = await dependencies.readWorkflowRecovery!(context); } catch { /* unknown stays unavailable */ }
      if (!enabled || readyLifecycle !== lifecycle || !hasAffirmativeProjectTrust(context) || context.signal?.aborted) return;
      // A missing observation cannot erase a previously observed unresolved page.
      if (observed !== undefined) workflowRecovery = observed;
      const notice = observed?.notice ?? "codeArbiter: workflow recovery observation unavailable. Inspect with the installed workflow-recovery.py scan; independent authorized work continues.";
      const key = observed?.fingerprint ?? `unavailable:${workflowRecovery?.fingerprint ?? "unknown"}`;
      workflowPresentation = { notice: observed === undefined && workflowRecovery?.notice
        ? `${workflowRecovery.notice} ${notice}` : notice, key };
      // Pi's supported no-UI context implements notify as a no-op. Do not
      // record UI delivery there; the returned prompt remains its own sink.
      if (context.hasUI === true && notice !== "" && !workflowUiDelivered.has(key)) {
        try { context.ui.notify(notice, "warning"); workflowUiDelivered.add(key); } catch { /* retry presentation later */ }
      }
    })().finally(() => { if (workflowRead === entry) workflowRead = undefined; });
    return entry.promise;
  };
  const personaDegraded = () => (enabled && personaFailed && !personaReady ? PI_PERSONA_UNAVAILABLE_STATUS : undefined);
  const degradedStatus = () => ownershipDegraded ?? commandInvocationDegraded ?? personaDegraded() ?? bridgeDegraded;
  /** Load (or retry) the persona for one lifecycle. Concurrent callers share one
   * read; a result that lands after the lifecycle retired is discarded. */
  const ensurePersona = (lifecycle: LifecycleLease): Promise<boolean> => {
    if (personaReady) return Promise.resolve(true);
    if (personaLoad?.lifecycle === lifecycle) return personaLoad.promise;
    const entry: { lifecycle: LifecycleLease; promise: Promise<boolean> } = { lifecycle, promise: Promise.resolve(false) };
    personaLoad = entry;
    entry.promise = (async () => {
      let loaded: unknown;
      try {
        loaded = await dependencies.loadPersona();
      } catch {
        if (activeLifecycle === lifecycle) personaFailed = true;
        return false;
      } finally {
        if (personaLoad === entry) personaLoad = undefined;
      }
      if (activeLifecycle !== lifecycle) return false;
      if (typeof loaded !== "string" || loaded.trim() === "") {
        personaFailed = true;
        return false;
      }
      persona = loaded;
      personaReady = true;
      personaFailed = false;
      return true;
    })();
    return entry.promise;
  };
  const doctorHealth = (context: ExtensionContextPort) => {
    const footerHealth = footer.health();
    // `enabled` records the authority under which this session initialized.
    // Live trust still gates operations, but withdrawal must not rewrite the
    // historical expectation for an already-owned session manager.
    const backgroundExpected = footerHealth.expected && enabled;
    const backgroundInitialized = background !== undefined
      && nativeJobsRegistered && readyLifecycle !== undefined;
    let backgroundHealthy = false;
    if (backgroundInitialized) {
      try { backgroundHealthy = background.healthy() === true; } catch { backgroundHealthy = false; }
    }
    return Object.freeze({
      footer: footerHealth,
      sidebar: sidebar.health(),
      background: Object.freeze({
        expected: backgroundExpected,
        initialized: backgroundInitialized,
        healthy: backgroundHealthy,
      }),
    });
  };
  registerAliases(pi, dependencies.catalog, dependencies.packageRoot, (status) => {
    commandInvocationDegraded = status;
    statusPublished = true;
  }, async (entry, _args, context) => {
    if (entry.name !== "doctor" || dependencies.doctorReport === undefined) return undefined;
    const report = await dependencies.doctorReport(context, doctorHealth(context));
    // #449: the two roots this process knows for certain. Naming them keeps a
    // trigger-word-shaped directory name from redacting the report's own
    // structural fields.
    const benignPaths = [dependencies.packageRoot, typeof context.cwd === "string" ? context.cwd : ""]
      .filter((path) => path.length > 0);
    return renderPiDoctorReportBlock(report, benignPaths);
  });

  pi.on("session_start", async (_event, context) => {
    activeLifecycle = undefined;
    readyLifecycle = undefined;
    retireDispatch();
    if (background !== undefined) await background.stop("session-switch");
    sidebar.dispose();
    activity?.dispose();
    activity = undefined;
    dependencies.enforcementReadiness?.deactivate();
    dependencies.enforcementReadiness?.beginActivation();
    dependencies.resetBridge?.();
    if (statusPublished) publishStatus(context, undefined);
    resetSessionState();
    activity = createSessionActivityRegistry({ onChange: () => footer.requestActivityRender() });
    const lifecycle = Object.freeze({ sequence: ++lifecycleSequence });
    activeLifecycle = lifecycle;
    const isCurrent = () => activeLifecycle === lifecycle;
    await footer.start(context);
    if (!isCurrent()) return;
    const markerEnabled = await readActivation(context.cwd);
    if (!isCurrent()) return;
    footerActivationEnabled = markerEnabled;
    await footer.refresh(context, {
      activation: { enabled: markerEnabled },
      prepareBridge: dependencies.prepareFooterBridge,
      readUpdateVersion: dependencies.readFooterUpdateVersion,
    });
    if (!isCurrent()) return;
    // The sidebar serves any trusted interactive parent, dormant repos
    // included, so it registers before the activation-marker early return.
    sidebar.register(context);
    await sidebar.autoInstall(context);
    if (!isCurrent()) return;
    if (!markerEnabled) {
      activeLifecycle = undefined;
      dependencies.enforcementReadiness?.deactivate();
      return;
    }
    if (!hasAffirmativeProjectTrust(context)) {
      publishStatus(context, PI_TRUST_REQUIRED_STATUS);
      context.ui.notify(PI_TRUST_REQUIRED_STATUS, "warning");
      return;
    }
    enabled = true;
    nativePlanRegistered = plan?.register(context) === true;
    nativeJobsRegistered = background?.register(context) === true;
    dependencies.enforcementReadiness?.beginBootstrap();
    ownershipDegraded = ownershipStatus(pi, dependencies, nativePlanRegistered, nativeJobsRegistered);
    publishStatus(context, degradedStatus() ?? "codeArbiter host: pi starting");
    await dependencies.prepareBridge?.(context.cwd, context);
    if (!isCurrent()) return;
    try {
      await dependencies.installEnforcement?.(
        context.cwd,
        context,
        () => plan?.mode() ?? "execute",
        background === undefined || !nativeJobsRegistered ? undefined : (cwd) => background.toolFactory(cwd),
      );
      if (!isCurrent()) return;
      readyLifecycle = lifecycle;
      dependencies.enforcementReadiness?.markReady();
      if (background !== undefined && nativeJobsRegistered && !background.activate(context)) {
        throw new Error("codeArbiter background runtime could not activate; run /ca-doctor.");
      }
      await plan?.restore(context);
      if (!isCurrent()) return;
    } catch (error) {
      if (!isCurrent()) return;
      readyLifecycle = undefined;
      activeLifecycle = undefined;
      await background?.stop("fatal");
      enabled = false;
      bridgeDegraded = "codeArbiter host: pi unhealthy - enforcement installation failed; run /ca-doctor";
      publishStatus(context, bridgeDegraded);
      context.ui.notify(bridgeDegraded, "error");
      throw new Error(bridgeDegraded, { cause: error });
    }
    void observeWorkflowRecovery(lifecycle, context);
    if (!await ensurePersona(lifecycle)) {
      if (!isCurrent()) return;
      context.ui.notify(PI_PERSONA_UNAVAILABLE_STATUS, "error");
    }
    if (!isCurrent()) return;
    if (dependencies.readDelegationRecovery !== undefined) {
      // Recovery observation does not delay ordinary ready work and cannot restore authority.
      void dependencies.readDelegationRecovery(context.cwd).then((recovery) => {
        if (!isCurrent() || !hasAffirmativeProjectTrust(context)) return;
        if (recovery.state === "pending") context.ui.notify(
          `Pi delegation has ${recovery.count} unresolved operation(s). Run /ca-doctor to inspect current file state before retrying.`, "warning");
        else if (recovery.state === "unavailable") context.ui.notify(
          "Pi delegation recovery observation is unavailable. Run /ca-doctor before retrying an uncertain effect.", "warning");
      }).catch(() => {
        if (isCurrent() && hasAffirmativeProjectTrust(context)) context.ui.notify(
          "Pi delegation recovery observation is unavailable. Run /ca-doctor before retrying an uncertain effect.", "warning");
      });
    }
    try {
      const response = await dependencies.bridge.call({ version: 1, event: "session_start", cwd: context.cwd }, context.signal ?? neverAborted);
      if (!isCurrent()) return;
      state = response.context ?? "host: pi";
      if (response.outcome === "warn") {
        bridgeDegraded = "codeArbiter host: pi degraded - bridge unavailable; run /ca-doctor";
        if (response.message !== undefined) context.ui.notify(response.message, "warning");
      } else {
        bridgeDegraded = undefined;
      }
      publishStatus(context, degradedStatus() ?? "codeArbiter host: pi governed");
    } catch {
      if (!isCurrent()) return;
      state = "host: pi\nbridge unavailable; run /ca-doctor";
      bridgeDegraded = "codeArbiter host: pi degraded - bridge unavailable; run /ca-doctor";
      publishStatus(context, degradedStatus());
    }
  });

  pi.on("before_agent_start", async (event, context) => {
    const lifecycle = readyLifecycle;
    if (!enabled || lifecycle === undefined) return;
    ownershipDegraded = ownershipStatus(pi, dependencies, nativePlanRegistered, nativeJobsRegistered);
    await observeWorkflowRecovery(lifecycle, context);
    if (readyLifecycle !== lifecycle || !hasAffirmativeProjectTrust(context) || context.signal?.aborted) return;
    // The retry edge for a failed persona read: only a persona read clears it.
    const personaWasReady = personaReady;
    await ensurePersona(lifecycle);
    if (readyLifecycle !== lifecycle) return;
    if (degradedStatus() !== undefined || personaWasReady !== personaReady) {
      publishStatus(context, degradedStatus() ?? "codeArbiter host: pi governed");
    }
    try {
      const response = await dependencies.bridge.call({
        version: 1,
        event: "before_agent_start",
        cwd: context.cwd,
      }, context.signal ?? neverAborted);
      if (readyLifecycle !== lifecycle) return;
      if (response.context !== undefined) state = response.context;
      if (response.outcome === "warn") {
        bridgeDegraded = "codeArbiter host: pi degraded - bridge unavailable; run /ca-doctor";
        if (response.message !== undefined) context.ui.notify(response.message, "warning");
      } else {
        bridgeDegraded = undefined;
      }
    } catch {
      if (readyLifecycle !== lifecycle) return;
      bridgeDegraded = "codeArbiter host: pi degraded - bridge unavailable; run /ca-doctor";
      publishStatus(context, degradedStatus());
    }
    const systemPrompt = typeof event.systemPrompt === "string" ? event.systemPrompt : "";
    if (readyLifecycle !== lifecycle || !hasAffirmativeProjectTrust(context) || context.signal?.aborted) return;
    const recoveryText = workflowPresentation !== undefined && !workflowPromptDelivered.has(workflowPresentation.key)
      ? workflowPresentation.notice : "";
    const result = { systemPrompt: appendPrompt(systemPrompt, personaReady ? persona : PI_PERSONA_UNAVAILABLE_PROMPT,
      recoveryText === "" ? state : `${state}\n${recoveryText}`) };
    // Returning the prompt is this sink's delivery boundary; UI delivery has its own key.
    if (workflowPresentation !== undefined && recoveryText !== "") workflowPromptDelivered.add(workflowPresentation.key);
    return result;
  });

  pi.on("agent_start", (_event, context) => {
    if (enabled) publishStatus(context, degradedStatus() ?? "codeArbiter host: pi governed");
  });
  pi.on("agent_settled", async (_event, context) => {
    const sequence = lifecycleSequence;
    await footer.refresh(context, { activation: { enabled: footerActivationEnabled } });
    // Retry the auto-on default here: the tui handle only exists after Pi has
    // invoked the footer factory, which may postdate session_start. The
    // sequence check keeps a stale continuation from re-installing against a
    // session that switched away while the refresh was pending.
    if (sequence === lifecycleSequence) await sidebar.autoInstall(context);
    if (enabled) publishStatus(context, degradedStatus());
  });
  const stopSession = async (reason: "session-switch" | "shutdown" | "unload" | "fatal", context: ExtensionContextPort) => {
    readyLifecycle = undefined;
    activeLifecycle = undefined;
    retireDispatch();
    await background?.stop(reason);
    sidebar.dispose();
    activity?.dispose();
    activity = undefined;
    footer.dispose();
    if (statusPublished) publishStatus(context, undefined);
    resetSessionState();
    dependencies.enforcementReadiness?.deactivate();
  };
  pi.on("session_shutdown", async (event, context) => {
    const reason = typeof event.reason === "string" ? event.reason : "";
    await stopSession(["new", "resume", "fork"].includes(reason)
      ? "session-switch"
      : reason === "reload" ? "unload" : "shutdown", context);
  });
}

const PI_DOCTOR_REPORT_MAX_BYTES = 16_000;
const PI_DOCTOR_TRUNCATION_MARKER = "\n[codeArbiter doctor report truncated]";

function encodePiDoctorReport(report: string): string {
  return JSON.stringify({ format: "codearbiter-doctor-v1", report })
    .replace(/[<>&\u007f-\u009f]/gu, (character) => `\\u${character.charCodeAt(0).toString(16).padStart(4, "0")}`);
}

function wrapPiDoctorPayload(payload: string): string {
  return `<codearbiter-doctor-report>\n${payload}\n</codearbiter-doctor-report>`;
}

// #449: `benignPaths` are the roots this process ALREADY KNOWS — the project
// cwd and the ca-pi package root. Nearly every line of a doctor report embeds
// one, and the outbound redactor matches trigger words by shape, so a repository
// or worktree named `…-secret-…` had its own `package`, `core` and `child` lines
// replaced by a redaction notice. /ca-doctor is the diagnostic of last resort;
// it must not fail hardest exactly where it is needed. The exemption is
// exact-literal, so a real credential on the same line still redacts it whole.
export function renderPiDoctorReportBlock(report: string, benignPaths: readonly string[] = []): string {
  const normalizedReport = safeDiagnostic(report, Number.MAX_SAFE_INTEGER, benignPaths);
  const complete = wrapPiDoctorPayload(encodePiDoctorReport(normalizedReport));
  if (Buffer.byteLength(complete, "utf8") <= PI_DOCTOR_REPORT_MAX_BYTES) return complete;

  let low = 0;
  let high = normalizedReport.length;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    const candidate = wrapPiDoctorPayload(encodePiDoctorReport(
      normalizedReport.slice(0, middle) + PI_DOCTOR_TRUNCATION_MARKER,
    ));
    if (Buffer.byteLength(candidate, "utf8") <= PI_DOCTOR_REPORT_MAX_BYTES) low = middle;
    else high = middle - 1;
  }
  if (low > 0 && /[\ud800-\udbff]/u.test(normalizedReport[low - 1]!)) low -= 1;
  return wrapPiDoctorPayload(encodePiDoctorReport(
    normalizedReport.slice(0, low) + PI_DOCTOR_TRUNCATION_MARKER,
  ));
}

function loadPiToolClasses(value: unknown): Readonly<Record<string, ToolCategory>> {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("codeArbiter Pi tool descriptor is missing; run /ca-doctor.");
  }
  const categories = new Set<ToolCategory>(["EXEC", "WRITE", "EDIT", "READ", "OTHER"]);
  const classes: Record<string, ToolCategory> = {};
  for (const [name, category] of Object.entries(value as Record<string, unknown>)) {
    if (name === "" || typeof category !== "string" || !categories.has(category as ToolCategory)) {
      throw new Error("codeArbiter Pi tool descriptor is invalid; run /ca-doctor.");
    }
    classes[name] = category as ToolCategory;
  }
  return Object.freeze(classes);
}

export function createCodeArbiterPi(input: HostCompatibility) {
  return function codeArbiterPiForRuntime(_pi: ExtensionAPI): void {
    const direction = compatibilityDirection(input);
    if (direction !== null) throw new Error(direction);
  };
}

const PI_TUI_DIAGNOSIS = "codeArbiter could not load Pi terminal width support; run /ca-doctor.";

export function createPiFooterMetricsLoader(
  runtime: Pick<ResolvedPiRuntime, "moduleEntry" | "packageRoot">,
): () => Promise<FooterTextMetrics> {
  let loaded: FooterTextMetrics | undefined;
  let pending: Promise<FooterTextMetrics> | undefined;
  return async () => {
    if (loaded !== undefined) return loaded;
    pending ??= (async () => {
      try {
        const runtimeRoot = await realpath(runtime.packageRoot);
        const moduleEntry = await realpath(runtime.moduleEntry);
        if (!lexicallyInside(moduleEntry, runtimeRoot)) throw new Error("runtime entry outside package");
        const runtimeRequire = createRequire(moduleEntry);
        const resolvedEntry = runtimeRequire.resolve("@earendil-works/pi-tui");
        const unresolvedRoot = resolve(runtimeRoot, "node_modules", "@earendil-works", "pi-tui");
        const rootInfo = await lstat(unresolvedRoot);
        if (!rootInfo.isDirectory() || rootInfo.isSymbolicLink()) {
          throw new Error("TUI package root is linked or non-directory");
        }
        const expectedRoot = await realpath(unresolvedRoot);
        if (!lexicallyInside(expectedRoot, runtimeRoot)) throw new Error("TUI package root outside runtime");
        const [entryInfo, manifestInfo] = await Promise.all([
          lstat(resolvedEntry),
          lstat(resolve(expectedRoot, "package.json")),
        ]);
        if (!entryInfo.isFile() || entryInfo.isSymbolicLink()
          || !manifestInfo.isFile() || manifestInfo.isSymbolicLink() || manifestInfo.size > 4_096) {
          throw new Error("runtime-owned TUI files are invalid");
        }
        const canonicalEntry = await realpath(resolvedEntry);
        if (!lexicallyInside(canonicalEntry, expectedRoot)) throw new Error("TUI entry outside owner package");
        const manifest = JSON.parse(await readFile(resolve(expectedRoot, "package.json"), "utf8")) as { name?: unknown };
        if (manifest.name !== "@earendil-works/pi-tui") throw new Error("TUI package owner mismatch");
        const tuiModule = await import(pathToFileURL(canonicalEntry).href) as {
          visibleWidth?: unknown;
          truncateToWidth?: unknown;
        };
        if (typeof tuiModule.visibleWidth !== "function" || typeof tuiModule.truncateToWidth !== "function") {
          throw new Error("TUI export shape mismatch");
        }
        const [rootAfter, entryAfter, manifestAfter, canonicalRootAfter, canonicalEntryAfter] = await Promise.all([
          lstat(unresolvedRoot),
          lstat(resolvedEntry),
          lstat(resolve(expectedRoot, "package.json")),
          realpath(unresolvedRoot),
          realpath(resolvedEntry),
        ]);
        if (!rootAfter.isDirectory() || rootAfter.isSymbolicLink()
          || rootAfter.dev !== rootInfo.dev || rootAfter.ino !== rootInfo.ino
          || !entryAfter.isFile() || entryAfter.isSymbolicLink()
          || entryAfter.dev !== entryInfo.dev || entryAfter.ino !== entryInfo.ino
          || !manifestAfter.isFile() || manifestAfter.isSymbolicLink()
          || manifestAfter.dev !== manifestInfo.dev || manifestAfter.ino !== manifestInfo.ino
          || canonicalRootAfter !== expectedRoot || canonicalEntryAfter !== canonicalEntry) {
          throw new Error("TUI package identity changed during load");
        }
        loaded = Object.freeze({
          visibleWidth: tuiModule.visibleWidth as FooterTextMetrics["visibleWidth"],
          truncateToWidth: tuiModule.truncateToWidth as FooterTextMetrics["truncateToWidth"],
        });
        return loaded;
      } catch (error) {
        throw new Error(PI_TUI_DIAGNOSIS, { cause: error });
      }
    })();
    try {
      return await pending;
    } catch (error) {
      pending = undefined;
      throw error;
    }
  };
}

export default async function codeArbiterPi(pi: ExtensionAPI): Promise<void> {
  const runtimeIdentity = await resolvePiRuntimeIdentity();
  const direction = compatibilityDirection({
    piVersion: runtimeIdentity.version,
    nodeVersion: process.versions.node,
    // Python is resolved only after enabled activation reaches Pi's established trust context.
    pythonMajor: 3,
  });
  if (direction !== null) throw new Error(direction);
  const runtime = await loadPiRuntime(runtimeIdentity);
  const loadFooterMetrics = createPiFooterMetricsLoader(runtime);
  const modulePath = await realpath(fileURLToPath(import.meta.url));
  let packageRoot = dirname(modulePath);
  while (true) {
    try {
      const manifest = JSON.parse(await readFile(resolve(packageRoot, "package.json"), "utf8")) as { name?: unknown };
      if (manifest.name === "@arbiterforge/ca-pi") break;
    } catch {
      // Keep walking to the ca-pi distribution manifest.
    }
    const parent = dirname(packageRoot);
    if (parent === packageRoot) throw new Error("codeArbiter could not locate the ca-pi package; run /ca-doctor.");
    packageRoot = parent;
  }
  const catalog = commandCatalogEntries(
    JSON.parse(await readFile(resolve(packageRoot, "generated", "command-catalog.json"), "utf8")) as unknown,
  );
  const toolClasses = loadPiToolClasses(__CODEARBITER_PI_TOOL_CLASSES__);
  const rawPermissionSurfaces = __CODEARBITER_PI_PERMISSION_POLICY_SURFACES__;
  if (rawPermissionSurfaces === null || typeof rawPermissionSurfaces !== "object" || Array.isArray(rawPermissionSurfaces)) {
    throw new Error("codeArbiter could not load the Pi permission policy descriptor; run /ca-doctor.");
  }
  const permissionPolicy = compileBuiltinPermissionPolicy(
    toolClasses,
    rawPermissionSurfaces as Readonly<Record<string, string>>,
  );
  if (permissionPolicy === undefined) {
    throw new Error("codeArbiter could not compile the Pi permission policy descriptor; run /ca-doctor.");
  }
  const planCommandDescriptor = Object.freeze({ ...permissionPolicy.actionClasses });
  const expansionFingerprints = __CODEARBITER_PI_SKILL_EXPANSION_FINGERPRINTS__ as Readonly<Record<string, string>>;
  let pythonCommand: ReturnType<typeof resolvePythonCommand> | undefined;
  let gitExecutable: string | undefined;
  let pythonResolutionAttempted = false;
  let concreteBridge: BridgeClient | undefined;
  let unavailableBridge: BridgeClient | undefined;
  const bridge: BridgePort = {
    call: async (request, signal) => {
      const selectedPython = pythonCommand;
      const selectedGit = gitExecutable;
      if (selectedPython === undefined || selectedGit === undefined) {
        unavailableBridge ??= new BridgeClient({
          bridgeScript: resolve(packageRoot, "hooks", "pi-bridge.py"),
          packageRoot,
          pythonExecutable: undefined,
          gitExecutable: undefined,
          toolClasses,
          shouldAuditFailure: shouldAuditBridgeFailure,
        });
        return await unavailableBridge.call(request, signal);
      }
      concreteBridge ??= new BridgeClient({
        bridgeScript: resolve(packageRoot, "hooks", "pi-bridge.py"),
        packageRoot,
        pythonExecutable: selectedPython?.executable,
        pythonPrefixArgs: selectedPython?.prefixArgs,
        gitExecutable: selectedGit,
        toolClasses,
        shouldAuditFailure: shouldAuditBridgeFailure,
      });
      return await concreteBridge.call(request, signal);
    },
  };
  const resetBridge = () => {
    pythonCommand = undefined;
    gitExecutable = undefined;
    pythonResolutionAttempted = false;
    concreteBridge = undefined;
    unavailableBridge = undefined;
  };
  const prepareBridgeIdentity = (cwd: string) => {
    pythonResolutionAttempted = true;
    concreteBridge = undefined;
    unavailableBridge = undefined;
    try {
      pythonCommand = resolvePythonCommand(process.platform, undefined, packageRoot, cwd);
      gitExecutable = resolveGitExecutable(cwd);
    } catch {
      pythonCommand = undefined;
      gitExecutable = undefined;
    }
  };
  const enforcement = new EnforcementInstaller();
  const delegatedExecutors = new Map<string, Promise<ReturnType<typeof createDelegatedExecutor>>>();
  enforcement.ensureBootstrap(pi, toolClasses);
  installParent(pi, {
    bridge,
    catalog,
    packageRoot,
    planCommandDescriptor,
    appendPlanEntry: (customType, data) => {
      (pi as ExtensionAPI & { appendEntry(customType: string, data: unknown): void }).appendEntry(customType, data);
    },
    enforcementReadiness: enforcement,
    loadPersona: async () => await loadPersonaFrom(packageRoot),
    readWorkflowRecovery: (context) => readWorkflowRecoverySnapshot(bridge, context, { enabled: true }),
    readDelegationRecovery,
    resetBridge,
    prepareFooterBridge: (cwd) => { prepareBridgeIdentity(cwd); },
    readFooterUpdateVersion: async () => await readCachedUpdateVersion(packageRoot),
    loadFooterMetrics,
    installDispatch: (currentLifecycle, currentActivity) => installPiDispatch(pi, {
      packageRoot,
      piCliPath: runtime.cliEntry,
      currentLifecycle,
      currentActivity,
      openDelegation: async (context, parentToolCallId, role, runId, signal, isCurrent) => {
        if (context.mode !== "tui" || context.hasUI !== true || typeof context.ui?.confirm !== "function") {
          throw new Error("Parent delegation unavailable (no-parent-ui).");
        }
        if (typeof context.cwd !== "string" || !isCurrent()) throw new Error("Parent delegation context is unavailable.");
        const cwd = context.cwd;
        const worktree = await realpath(cwd);
        const worktreeIdentity = await lstat(worktree, { bigint: true });
        const live = () => isCurrent() && !signal.aborted && context.cwd === cwd && enforcement.delegationReady(context);
        if (!live()) throw new Error("Parent delegation context is unavailable.");
        const observeCommandBinding = async () => {
          const settings = runtime.SettingsManager.create(worktree, runtime.getAgentDir(), { projectTrusted: true });
          const shellPath = await resolvePiBackgroundShell(settings.getShellPath(), process.env, process.platform);
          if (shellPath === undefined) return null;
          const stat = await lstat(shellPath, { bigint: true });
          if (!stat.isFile() || stat.isSymbolicLink()) return null;
          return Object.freeze({ shellPath, commandPrefix: settings.getShellCommandPrefix(),
            executable: [stat.dev, stat.ino, stat.size, stat.mtimeNs, stat.ctimeNs].join("/") });
        };
        const commandBinding = await observeCommandBinding();
        const commandIdentity = JSON.stringify(commandBinding);
        if (!live()) throw new Error("Parent delegation context is unavailable.");
        let executor = delegatedExecutors.get(worktree);
        if (executor === undefined) {
          executor = (async () => {
            const journal = await openDelegationJournal(worktree);
            if (journal === undefined) throw new Error("Parent delegation journal is unavailable.");
            return createDelegatedExecutor({ journal,
              write: (root) => runtime.createWriteToolDefinition(root), edit: (root) => runtime.createEditToolDefinition(root),
              shell: async () => {
                const settings = runtime.SettingsManager.create(worktree, runtime.getAgentDir(), { projectTrusted: true });
                const shellPath = await resolvePiBackgroundShell(settings.getShellPath(), process.env, process.platform);
                return shellPath === undefined ? undefined : { shellPath, commandPrefix: settings.getShellCommandPrefix() };
              }, environment: process.env });
          })();
          delegatedExecutors.set(worktree, executor);
          executor.catch(() => { delegatedExecutors.delete(worktree); });
        }
        return await openParentDelegation({ runId, role, parentToolCallId, worktree, signal, isCurrent: live, commandBinding,
          enabled: async () => {
            if (!live() || await realpath(cwd) !== worktree || !await isEnabled(worktree) || !live()) return false;
            const current = await lstat(worktree, { bigint: true });
            return current.isDirectory() && current.dev === worktreeIdentity.dev && current.ino === worktreeIdentity.ino
              && live() && JSON.stringify(await observeCommandBinding()) === commandIdentity;
          }, executor: await executor,
          gate: async (request, operationSignal, effect, description) => await enforcement.executeDelegated(request.tool,
            `${parentToolCallId}:${request.requestId}`, request.params as Record<string, unknown>, operationSignal, context, effect, description) });
      },
    }),
    installCompaction: (currentLifecycle) => installPiCompaction(pi, {
      packageRoot,
      currentLifecycle,
      runner: createPiCompactionRunner({
        bridge,
        runtime: {
          nodePath: process.execPath,
          piCliPath: runtime.cliEntry,
          packageRoot,
          childExtensionPath: resolve(packageRoot, "extensions", "codearbiter-child.js"),
          parentEnv: process.env,
          platform: process.platform,
        },
      }),
      audit: appendPiCompactionAudit,
    }),
    installFarmPreview: (currentLifecycle) => installPiFarmPreview(pi, {
      packageRoot,
      nodePath: process.execPath,
      environment: process.env,
      currentLifecycle,
    }),
    installBackground: (currentLifecycle, currentActivity) => createNativeBackgroundController(pi, {
      packageRoot,
      currentLifecycle,
      toolOwnershipValid: () => {
        try {
          if (!pi.getActiveTools().includes("codearbiter_background_bash")) return false;
          const matches = pi.getAllTools().filter((tool) => tool.name === "codearbiter_background_bash");
          if (matches.length !== 1) return false;
          const source = realpathSync(matches[0]!.sourceInfo.path);
          return process.platform === "win32"
            ? source.toLowerCase() === modulePath.toLowerCase()
            : source === modulePath;
        } catch { return false; }
      },
      createRuntime: () => createBackgroundJobRuntime({ activity: currentActivity() }),
      resolveLaunch: async (cwd) => {
        const settings = runtime.SettingsManager.create(cwd, runtime.getAgentDir(), { projectTrusted: true });
        const shellPath = await resolvePiBackgroundShell(settings.getShellPath(), process.env, process.platform);
        const env = boundedPiEnvironment(credentialBlindHostEnvironment(process.env, process.platform));
        if (shellPath === undefined || env === undefined) return undefined;
        const commandPrefix = settings.getShellCommandPrefix();
        return Object.freeze({
          shellPath,
          env,
          ...(commandPrefix === undefined ? {} : { commandPrefix }),
        });
      },
      audit: async (cwd, facts) => {
        const base = {
          timestamp: new Date().toISOString(), lifecycleId: facts.lifecycleId as string,
          correlation: facts.correlation as string, id: facts.id as number,
        };
        if (facts.event === "launch") return await appendBackgroundJobAudit(cwd, {
          ...base, event: "launch", state: facts.state as "queued" | "active" | "completed" | "failed" | "cancelled" | "timed-out",
          timeoutMs: facts.timeoutMs as number | null,
        });
        if (facts.event === "terminal") return await appendBackgroundJobAudit(cwd, {
          ...base, event: "terminal", state: facts.state as "completed" | "failed" | "cancelled" | "timed-out",
          exitClass: facts.exitClass as "success" | "failure" | "cancelled" | "timeout",
          durationMs: facts.durationMs as number, outputBytes: facts.outputBytes as number,
        });
        if (facts.event === "cancel") return await appendBackgroundJobAudit(cwd, {
          ...base, event: "cancel", accepted: facts.accepted as boolean,
        });
        return false;
      },
    }),
    prepareBridge: (cwd) => { prepareBridgeIdentity(cwd); },
    doctorReport: async (context, health) => {
      const enabledForDoctor = await isEnabled(context.cwd);
      const trustedForDoctor = hasAffirmativeProjectTrust(context);
      const commands = pi.getCommands();
      const doctorAlias = commands.find((command) => command.name === "ca-doctor");
      const packageScope = doctorAlias?.sourceInfo.scope ?? "temporary";
      const input = await collectPiDoctorInput({
        packageRoot,
        packageScope,
        extensionPath: modulePath,
        runtime: {
          piVersion: runtime.version,
          nodeVersion: process.versions.node,
          pythonMajor: trustedForDoctor && pythonCommand !== undefined ? 3 : null,
          cliEntry: runtime.cliEntry,
          moduleEntry: runtime.moduleEntry,
          packageRoot: runtime.packageRoot,
        },
        context,
        commands,
        catalog,
        bridge,
        bridgePrepared: enabledForDoctor && trustedForDoctor && pythonResolutionAttempted,
        footerExpected: health.footer.expected,
        footerInitialized: health.footer.initialized,
        sidebarExpected: health.sidebar.expected,
        sidebarInstalled: health.sidebar.installed,
        sidebarDegraded: health.sidebar.degraded,
        ...(health.sidebar.reason === undefined ? {} : { sidebarReason: health.sidebar.reason }),
        backgroundExpected: health.background.expected,
        backgroundInitialized: health.background.initialized,
        backgroundHealthy: health.background.healthy,
        projectTrustRequired: enabledForDoctor,
        childPath: resolve(packageRoot, "extensions", "codearbiter-child.js"),
        wrapperSourcePath: modulePath,
        activeTools: pi.getActiveTools(),
        allTools: pi.getAllTools(),
        expansionFingerprints,
        childFingerprint: __CODEARBITER_PI_CHILD_SHA256__,
      });
      const wrapperSelfTest = await runPiWrapperSelfTest({
        enabled: enabledForDoctor,
        projectTrusted: trustedForDoctor,
        executeBash: async () => await enforcement.runDoctorWrapperSelfTest(context.signal),
      });
      const recovery = enabledForDoctor && trustedForDoctor ? await readDelegationRecovery(context.cwd) : undefined;
      const recoveryText = recovery === undefined ? "not inspected (project trust or activation unavailable)"
        : recovery.state === "clear" ? "no unresolved retained operations observed"
          : recovery.state === "unavailable" ? "observation unavailable; unknown outcomes remain unknown"
            : `${recovery.count} unresolved operation(s). This inspection does not replay effects.\n`
              + recovery.operationIds.map((id) => {
                const file = recovery.files?.find((row) => row.operationId === id);
                if (file === undefined) return `${id} — no safe file observation available`;
                const target = safeDiagnosticLine(file.target, 280);
                return `${id} — ${target} — outcome unknown\nBefore: ${file.previousHash}\nCurrent: ${file.currentHash}`;
              }).join("\n");
      const parentUI = context.mode === "tui" && context.hasUI === true && typeof context.ui?.confirm === "function";
      return formatPiDoctorReport([...diagnosePi(input), wrapperSelfTest, {
        id: "author-delegation", state: parentUI ? "healthy" : "degraded",
        message: `${parentUI
          ? "per-operation parent confirmation available; executor and journal checked for each live author run"
          : "unavailable (no-parent-ui); read-only reviewer capability remains separate"}. `
          + "Execution uses trusted-host-exact-operation-v1 with host filesystem/network access. Source capability is not packaged-author qualification.",
        remediation: "Use a trusted parent TUI for concrete operation confirmation; require exact supported-host author qualification before promotion.",
      }, {
        id: "delegation-recovery", state: recovery?.state === "pending" || recovery?.state === "unavailable" ? "degraded" : "healthy",
        message: recoveryText, remediation: recovery?.files?.length
          ? "Review the current file. A fresh delegated request for it offers Release file hold. A separate request and approval are needed to write."
          : "Inspect retained observations before retrying dependent effects. Never replay uncertain operations automatically.",
      }, {
        id: "private-artifact-approval", state: "healthy",
        message: `${privateApprovalCapability(runtimeIdentity.version).state} on Pi ${runtimeIdentity.version}; `
          + `legacy private entry is runtime-gated to ${PRIVATE_APPROVAL_LEGACY_PI_VERSION}. This does not qualify host-observed approval or grant delegation authority.`,
        remediation: "Treat this optional legacy capability separately from ordinary author delegation.",
      }]);
    },
    installEnforcement: (cwd, context, getMode, backgroundToolFactory) => {
      const guardPi = pi;
      enforcement.ensureGuard(guardPi, toolClasses, modulePath);
      const factoriesFor = (projectTrusted: boolean): BuiltinToolFactories => ({
        bash: (root) => {
          const settings = runtime.SettingsManager.create(root, runtime.getAgentDir(), { projectTrusted });
          return runtime.createBashToolDefinition(root, {
            commandPrefix: settings.getShellCommandPrefix(),
            shellPath: settings.getShellPath(),
          });
        },
        read: (root) => {
          const settings = runtime.SettingsManager.create(root, runtime.getAgentDir(), { projectTrusted });
          return runtime.createReadToolDefinition(root, {
            autoResizeImages: settings.getImageAutoResize(),
          });
        },
        edit: (root) => runtime.createEditToolDefinition(root),
        write: (root) => runtime.createWriteToolDefinition(root),
      });
      // session_start already required an affirmative trust decision before this
      // installer can run. Do not re-read a mutable host signal mid-bootstrap.
      const factories = factoriesFor(true);
      const nativeFactories = factoriesFor(false);
      // The final pre-execution gate re-reads trust live. Executions that carry a
      // Pi tool context use that context's probe; the doctor wrapper self-test and
      // any other context-free execution fall back to this session's probe.
      const projectTrust = () => hasAffirmativeProjectTrust(context);
      enforcement.ensureResults(pi, bridge, toolClasses);
      enforcement.ensureBuiltins(guardPi, bridge, {
        cwd,
        descriptor: toolClasses,
        factories,
        nativeFactories,
        wrapperSourcePath: modulePath,
        permissionPolicy,
        getMode,
        permissionAudit: appendPermissionAudit,
        projectTrust,
      });
      if (backgroundToolFactory !== undefined) {
        enforcement.ensureCustomTool(guardPi, bridge, {
          cwd,
          name: "codearbiter_background_bash",
          bridgeToolName: "bash",
          descriptor: toolClasses,
          factory: backgroundToolFactory,
          wrapperSourcePath: modulePath,
          permissionPolicy,
          getMode,
          permissionAudit: appendPermissionAudit,
          projectTrust,
        });
      }
    },
  });
}
