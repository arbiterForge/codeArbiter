import type {
  BridgePort,
  BuiltinToolFactories,
  ToolCategory,
  ToolDefinitionPort,
  ToolExecutionContextPort,
  ToolGuardPiPort,
  ToolResultPiPort,
} from "./contracts.ts";
import { createHash, randomUUID } from "node:crypto";
import { realpathSync } from "node:fs";
import { types as utilTypes } from "node:util";
import { NODE_AUDIT_SINK_IO, appendAuditLine, appendAuditLineWithIo } from "./audit-sink.ts";
import type { AuditSinkIoPort } from "./audit-sink.ts";
import { safeDiagnostic, safeDiagnosticLine } from "./redaction.ts";
import type { FileHoldObservation } from "./delegation-journal.ts";
import { applyToolResultNotice } from "./notices.ts";
import {
  POLICY_ACTION_CLASSES,
  compilePermissionPolicyDescriptor,
  evaluatePolicy,
} from "./policy.ts";
import type {
  CompiledPermissionPolicyDescriptor,
  PolicyActionClass,
  PolicyMode,
} from "./policy.ts";

type LifecycleGeneration = object;
const STANDALONE_GENERATION: LifecycleGeneration = Object.freeze({});

/**
 * Live project-trust source for the final pre-execution gate.
 *
 * A function is the session-scoped probe: it is consulted whenever an execution
 * carries no Pi tool context of its own (the doctor wrapper self-test), while a
 * context that does carry `isProjectTrusted` always wins.
 *
 * `"not-required"` is an explicit waiver for the isolated child adapter, whose
 * authority is the consumed handshake nonce and its operator attestation, and
 * which deliberately runs with Pi project trust false. It is required rather
 * than optional so no call site can drop the gate by omission.
 */
export type ProjectTrustSource = (() => boolean) | "not-required";

export interface WrapBuiltinsOptions {
  cwd: string;
  descriptor: Readonly<Record<string, ToolCategory>>;
  factories: BuiltinToolFactories;
  nativeFactories?: BuiltinToolFactories;
  wrapperSourcePath: string;
  permissionPolicy?: CompiledPermissionPolicyDescriptor;
  getMode?: () => PolicyMode;
  permissionAudit?: PermissionAuditPort;
  /** Live project-trust source for the final pre-execution gate; see ProjectTrustSource. */
  projectTrust: ProjectTrustSource;
}

export interface WrapCustomToolOptions {
  cwd: string;
  name: string;
  bridgeToolName?: string;
  descriptor: Readonly<Record<string, ToolCategory>>;
  factory: (cwd: string) => ToolDefinitionPort;
  wrapperSourcePath: string;
  permissionPolicy?: CompiledPermissionPolicyDescriptor;
  getMode?: () => PolicyMode;
  permissionAudit?: PermissionAuditPort;
  /** Live project-trust source for the final pre-execution gate; see ProjectTrustSource. */
  projectTrust: ProjectTrustSource;
}

export type PermissionAuditDecision = "allow" | "approved" | "cancelled" | "denied";
export type PermissionAuditCode = "PI_PERMISSION_UNCLASSIFIED" | "PI_PERMISSION_INVALID_MODE";

interface PermissionAuditBase {
  readonly timestamp: string;
  readonly correlation: string;
  readonly toolClass: ToolCategory;
}

export type PermissionAuditRow = Readonly<PermissionAuditBase & (
  | { readonly actionClasses: readonly PolicyActionClass[]; readonly decision: PermissionAuditDecision; readonly auditCode?: never }
  | { readonly auditCode: PermissionAuditCode; readonly actionClasses?: never; readonly decision?: never }
)>;

export type PermissionAuditPort = (cwd: string, row: PermissionAuditRow) => Promise<boolean>;

export interface BackgroundJobAuditRow {
  readonly timestamp: string;
  readonly lifecycleId: string;
  readonly correlation: string;
  readonly event: "launch" | "terminal" | "cancel";
  readonly id: number;
  readonly state?: "queued" | "active" | "completed" | "failed" | "cancelled" | "timed-out";
  readonly timeoutMs?: number | null;
  readonly outputBytes?: number;
  readonly accepted?: boolean;
  readonly durationMs?: number;
  readonly exitClass?: "success" | "failure" | "cancelled" | "timeout";
}

/** The permission audit's view of the shared hardened sink seam; see `audit-sink.ts`. */
export type PermissionAuditIoPort = AuditSinkIoPort;

const CONFIRMATION_TITLE = "Allow governed operation?";
const CONFIRMATION_TIMEOUT_MS = 60_000;
const COMMAND_LIMIT = 8_192;
const SHELL_CONTROL = /[\r\n\u0000;&|<>`(){}]|\$\(/u;
const DANGEROUS_INSPECTION_OPTION = /(?:^|\s)(?:--ext-diff|--textconv|--config-env|--output|--pre|--hostname-bin|--search-zip)(?:[=\s]|$)/iu;
const CONFIG_PATH = /(?:^|\/)(?:\.codearbiter|\.github)(?:\/|$)|(?:^|\/)(?:package(?:-lock)?\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|tsconfig(?:\.[^/]*)?\.json|pyproject\.toml|cargo\.toml|cargo\.lock|go\.mod|go\.sum|dockerfile|makefile|\.env(?:\.[^/]*)?|[^/]+\.(?:json|ya?ml|toml|ini|cfg|conf|lock))(?:$)/iu;
const INSPECTION_COMMANDS = Object.freeze([
  /^(?:pwd|cd|ls|dir|Get-ChildItem|Get-Location)(?:\s+[^;&|<>`]*)?$/iu,
  /^(?:cat|type|Get-Content|head|tail|wc|where|where\.exe|Get-Command)(?:\s+[^;&|<>`]*)?$/iu,
  /^(?:rg|grep|findstr)(?![^\r\n]*(?:--pre|--hostname-bin|--search-zip))(?:\s+[^;&|<>`]*)?$/iu,
  /^git\s+(?:status(?:\s+[^;&|<>`]*)?|log(?=[^;&|<>`]*--no-ext-diff(?:\s|$))(?=[^;&|<>`]*--no-textconv(?:\s|$))(?:\s+[^;&|<>`]*)?|show(?=[^;&|<>`]*--no-ext-diff(?:\s|$))(?=[^;&|<>`]*--no-textconv(?:\s|$))(?:\s+[^;&|<>`]*)?|branch\s+--show-current|rev-parse(?:\s+[^;&|<>`]*)?|diff(?=[^;&|<>`]*--no-ext-diff(?:\s|$))(?=[^;&|<>`]*--no-textconv(?:\s|$))(?:\s+[^;&|<>`]*)?|add\s+[^;&|<>`]*--dry-run[^;&|<>`]*)$/iu,
]);
const DEPENDENCY_COMMAND = /(?:^|\s)(?:npm\s+(?:i|install|ci|uninstall|update)|pnpm\s+(?:add|install|remove|update)|yarn\s+(?:add|install|remove|upgrade)|bun\s+(?:add|install|remove|update)|pip(?:3)?\s+(?:install|uninstall)|python(?:3)?\s+-m\s+pip\s+(?:install|uninstall)|cargo\s+(?:add|remove|update)|dotnet\s+(?:add|remove)\s+package)(?:\s|$)/iu;
const NETWORK_COMMAND = /(?:^|\s)(?:curl|wget|Invoke-WebRequest|iwr|git\s+(?:push|pull|fetch)|gh\s+|npm\s+(?:i|install|ci|publish)|pnpm\s+(?:add|install)|yarn\s+(?:add|install)|bun\s+(?:add|install)|pip(?:3)?\s+install|python(?:3)?\s+-m\s+pip\s+install|cargo\s+(?:add|publish)|twine\s+upload)(?:\s|$)/iu;
const EXTERNAL_COMMAND = /(?:^|\s)(?:curl|wget|Invoke-WebRequest|iwr|gh\s+|git\s+push|npm\s+(?:i|install|ci|publish)|pnpm\s+(?:add|install)|yarn\s+(?:add|install)|bun\s+(?:add|install)|pip(?:3)?\s+install|python(?:3)?\s+-m\s+pip\s+install|cargo\s+(?:add|publish)|twine\s+upload)(?:\s|$)/iu;
const PUSH_COMMAND = /(?:^|\s)git\s+push(?:\s|$)/iu;
const RELEASE_COMMAND = /(?:^|\s)(?:gh\s+release|npm\s+publish|cargo\s+publish|twine\s+upload|dotnet\s+nuget\s+push|git\s+tag)(?:\s|$)/iu;

function hasOwn(value: object, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(value, key);
}

export function compileBuiltinPermissionPolicy(
  toolClasses: Readonly<Record<string, ToolCategory>>,
  actionClasses: Readonly<Record<string, string>>,
): CompiledPermissionPolicyDescriptor | undefined {
  return compilePermissionPolicyDescriptor({ toolClasses: { ...toolClasses }, actionClasses: { ...actionClasses } });
}

function orderedActions(values: ReadonlySet<PolicyActionClass>): readonly PolicyActionClass[] {
  return Object.freeze(POLICY_ACTION_CLASSES.filter((value) => values.has(value)));
}

function normalizedPath(params: Readonly<Record<string, unknown>>): string | undefined {
  const value = hasOwn(params, "path") ? params.path : hasOwn(params, "file_path") ? params.file_path : undefined;
  if (typeof value !== "string" || value.length === 0 || value.length > 4_096 || /[\u0000-\u001f\u007f]/u.test(value)) return undefined;
  return value.replace(/\\/gu, "/");
}

/** Derives closed policy labels from canonical request facts only. */
export function classifyPermissionActions(
  descriptor: CompiledPermissionPolicyDescriptor,
  tool: string,
  params: Readonly<Record<string, unknown>>,
): readonly PolicyActionClass[] | undefined {
  try {
    if (!hasOwn(descriptor.toolClasses, tool)) return undefined;
    const category = descriptor.toolClasses[tool];
    if (category === "OTHER" || category === undefined) return undefined;
    const exact = hasOwn(descriptor.actionClasses, tool) ? descriptor.actionClasses[tool] : undefined;
    const background = exact === "background-launch";
    if (exact !== undefined && !background) return orderedActions(new Set<PolicyActionClass>([exact]));
    if (category === "READ") return Object.freeze(["read"]);
    if (category === "WRITE" || category === "EDIT") {
      const path = normalizedPath(params);
      if (path === undefined) return undefined;
      const config = CONFIG_PATH.test(path);
      return Object.freeze([category === "WRITE"
        ? (config ? "config-write" : "source-write")
        : (config ? "config-edit" : "source-edit")]);
    }
    if (category !== "EXEC") return undefined;
    const command = hasOwn(params, "command") ? params.command : undefined;
    if (typeof command !== "string" || command.length === 0 || command.length > COMMAND_LIMIT) return undefined;
    const normalized = command.trim().replace(/\s+/gu, " ");
    const labels = new Set<PolicyActionClass>(["shell-mutation"]);
    if (background) labels.add("background-launch");
    if (normalized === "" || SHELL_CONTROL.test(command) || DANGEROUS_INSPECTION_OPTION.test(normalized)) {
      return orderedActions(labels);
    }
    if (!background && INSPECTION_COMMANDS.some((pattern) => pattern.test(normalized))) return Object.freeze(["inspection"]);
    if (DEPENDENCY_COMMAND.test(normalized)) labels.add("dependency-change");
    if (NETWORK_COMMAND.test(normalized)) labels.add("network-side-effect");
    if (EXTERNAL_COMMAND.test(normalized)) labels.add("external-side-effect");
    if (PUSH_COMMAND.test(normalized)) labels.add("push");
    if (RELEASE_COMMAND.test(normalized)) labels.add("release");
    return orderedActions(labels);
  } catch {
    return undefined;
  }
}

/** One-way digest of the host tool-call id: the shared join key for audit and bridge rows. */
function auditCorrelation(toolCallId: string): string {
  return createHash("sha256").update(toolCallId, "utf8").digest("hex");
}

const TRUST_WITHDRAWN_MESSAGE =
  "codeArbiter project trust is not affirmative; mutation blocked; run /trust in Pi, approve this project, then start a new session.";
const LIFECYCLE_STALE_MESSAGE =
  "codeArbiter lifecycle changed while approval was pending; mutation blocked; run /ca-doctor.";

/**
 * Live project trust for one governed execution. `isProjectTrusted` is optional on
 * the host context, so absent, false, and throwing are all read as untrusted; only
 * a live affirmative `true` keeps mutator authority. The session-scoped probe is
 * consulted only when the execution context supplies no probe of its own (Pi omits
 * the context for the doctor wrapper self-test).
 */
function liveProjectTrust(
  context: ToolExecutionContextPort | undefined,
  source: ProjectTrustSource,
): boolean {
  if (source === "not-required") return true;
  try {
    const probe = context?.isProjectTrusted;
    if (typeof probe === "function") return probe.call(context) === true;
  } catch {
    return false;
  }
  try {
    return source() === true;
  } catch {
    return false;
  }
}

function permissionAuditRow(
  toolCallId: string,
  toolClass: ToolCategory,
  actionClasses: readonly PolicyActionClass[],
  decision: PermissionAuditDecision,
): PermissionAuditRow {
  return Object.freeze({
    timestamp: new Date().toISOString(),
    correlation: auditCorrelation(toolCallId),
    toolClass,
    actionClasses: Object.freeze([...actionClasses]),
    decision,
  });
}

function permissionAuditCodeRow(
  toolCallId: string,
  toolClass: ToolCategory,
  auditCode: PermissionAuditCode,
): PermissionAuditRow {
  return Object.freeze({
    timestamp: new Date().toISOString(),
    correlation: auditCorrelation(toolCallId),
    toolClass,
    auditCode,
  });
}

/** Appends one closed, command-free permission row. Approved mutation audit is fail-closed. */
export async function appendPermissionAuditWithIo(
  cwd: string,
  row: PermissionAuditRow,
  io: PermissionAuditIoPort,
): Promise<boolean> {
  try {
    const timestamp = row.timestamp;
    const correlation = row.correlation;
    const toolClass = row.toolClass;
    const actionClasses = row.actionClasses;
    const decision = row.decision;
    const auditCode = row.auditCode;
    const codeRow = auditCode !== undefined;
    if (typeof timestamp !== "string" || timestamp.length !== 24
      || new Date(timestamp).toISOString() !== timestamp
      || typeof correlation !== "string" || !/^[a-f0-9]{64}$/u.test(correlation)
      || !(["EXEC", "WRITE", "EDIT", "READ", "OTHER"] as const).includes(toolClass)
      || (codeRow
        ? actionClasses !== undefined || decision !== undefined
          || !(["PI_PERMISSION_UNCLASSIFIED", "PI_PERMISSION_INVALID_MODE"] as const).includes(auditCode)
        : !Array.isArray(actionClasses) || actionClasses.length < 1 || actionClasses.length > POLICY_ACTION_CLASSES.length
          || actionClasses.some((action, index) => !POLICY_ACTION_CLASSES.includes(action)
            || POLICY_ACTION_CLASSES.indexOf(action) <= (index === 0 ? -1 : POLICY_ACTION_CLASSES.indexOf(actionClasses[index - 1]!)))
          || !(["allow", "approved", "cancelled", "denied"] as const).includes(decision!))) return false;
    return await appendAuditLineWithIo(cwd, [
      `[${timestamp}]`, "HOST: pi", "RULE: PI-PERMISSION", `CORRELATION: ${correlation}`,
      `TOOL_CLASS: ${toolClass}`,
      ...(codeRow ? [`AUDIT: ${auditCode}`] : [`ACTION_CLASSES: ${actionClasses!.join(",")}`, `DECISION: ${decision}`]),
    ].join(" | ") + "\n", io);
  } catch { return false; }
}

export async function appendBackgroundJobAudit(cwd: string, row: BackgroundJobAuditRow): Promise<boolean> {
  try {
    const keys = Object.keys(row).sort().join(",");
    const expectedKeys = row.event === "launch" ? "correlation,event,id,lifecycleId,state,timeoutMs,timestamp"
      : row.event === "terminal" ? "correlation,durationMs,event,exitClass,id,lifecycleId,outputBytes,state,timestamp"
        : row.event === "cancel" ? "accepted,correlation,event,id,lifecycleId,timestamp" : "";
    if (keys !== expectedKeys || row.timestamp.length !== 24 || new Date(row.timestamp).toISOString() !== row.timestamp
      || !/^[a-f0-9]{64}$/u.test(row.lifecycleId) || !/^[a-f0-9]{64}$/u.test(row.correlation)
      || !Number.isSafeInteger(row.id) || row.id < 1
      || (row.event === "launch" && (!(["queued", "active", "completed", "failed", "cancelled", "timed-out"] as const).includes(row.state as never)
        || row.timeoutMs !== null && (!Number.isSafeInteger(row.timeoutMs) || row.timeoutMs! < 1_000 || row.timeoutMs! > 604_800_000)))
      || (row.event === "terminal" && (!(["completed", "failed", "cancelled", "timed-out"] as const).includes(row.state as never)
        || !(["success", "failure", "cancelled", "timeout"] as const).includes(row.exitClass as never)
        || row.exitClass !== (row.state === "completed" ? "success" : row.state === "failed" ? "failure"
          : row.state === "cancelled" ? "cancelled" : "timeout")
        || !Number.isSafeInteger(row.durationMs) || row.durationMs! < 0
        || !Number.isSafeInteger(row.outputBytes) || row.outputBytes! < 0 || row.outputBytes! > 65_536))
      || (row.event === "cancel" && typeof row.accepted !== "boolean")) return false;
    return await appendAuditLine(cwd, [
      `[${row.timestamp}]`, "HOST: pi", "RULE: PI-BACKGROUND-JOB", `CORRELATION: ${row.correlation}`,
      `LIFECYCLE: ${row.lifecycleId}`, `EVENT: ${row.event}`, `JOB_ID: ${row.id}`,
      ...(row.state === undefined ? [] : [`STATE: ${row.state}`]),
      ...(row.timeoutMs === undefined ? [] : [`TIMEOUT_MS: ${row.timeoutMs === null ? "none" : row.timeoutMs}`]),
      ...(row.outputBytes === undefined ? [] : [`OUTPUT_BYTES: ${row.outputBytes}`]),
      ...(row.durationMs === undefined ? [] : [`DURATION_MS: ${row.durationMs}`]),
      ...(row.exitClass === undefined ? [] : [`EXIT_CLASS: ${row.exitClass}`]),
      ...(row.accepted === undefined ? [] : [`ACCEPTED: ${row.accepted}`]),
    ].join(" | ") + "\n");
  } catch { return false; }
}

export async function appendPermissionAudit(cwd: string, row: PermissionAuditRow): Promise<boolean> {
  return await appendPermissionAuditWithIo(cwd, row, NODE_AUDIT_SINK_IO);
}

export interface EnforcementReadinessPort {
  beginActivation(): void;
  beginBootstrap(): void;
  markReady(): void;
  deactivate(): void;
}

function failTool(message: string): never {
  throw new Error(safeDiagnostic(message));
}

function appendWarning(result: Record<string, unknown>, warning: string): Record<string, unknown> {
  const content = Array.isArray(result.content) ? [...result.content] : [];
  if (!JSON.stringify(content).includes(warning)) content.push({ type: "text", text: warning });
  return { ...result, content };
}

function canonicalSnapshot(value: unknown, seen = new Set<object>(), depth = 0): unknown {
  if (depth > 32) throw new TypeError("parameters exceed nesting limit");
  if (value === null || typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new TypeError("parameters contain a non-finite number");
    return value;
  }
  if (typeof value !== "object" || seen.has(value) || utilTypes.isProxy(value)) throw new TypeError("parameters are not acyclic JSON");
  seen.add(value);
  try {
    if (Array.isArray(value)) {
      const descriptors = Object.getOwnPropertyDescriptors(value) as Record<string, PropertyDescriptor>;
      const length = descriptors.length?.value;
      if (!Number.isSafeInteger(length) || length < 0 || Reflect.ownKeys(value).length !== length + 1) {
        throw new TypeError("parameters contain a sparse or decorated array");
      }
      const output: unknown[] = [];
      for (let index = 0; index < length; index += 1) {
        const descriptor = descriptors[String(index)];
        if (descriptor === undefined || !("value" in descriptor) || descriptor.enumerable !== true) {
          throw new TypeError("parameters contain an accessor");
        }
        output.push(canonicalSnapshot(descriptor.value, seen, depth + 1));
      }
      return Object.freeze(output);
    }
    const prototype = Object.getPrototypeOf(value);
    if (prototype !== Object.prototype && prototype !== null) throw new TypeError("parameters contain a non-plain object");
    const output: Record<string, unknown> = {};
    const descriptors = Object.getOwnPropertyDescriptors(value);
    for (const key of Reflect.ownKeys(value)) {
      if (typeof key !== "string") throw new TypeError("parameters contain a symbol key");
      if (key === "__proto__" || key === "constructor" || key === "prototype") throw new TypeError("parameters contain an unsafe key");
      const descriptor = descriptors[key];
      if (descriptor === undefined || !("value" in descriptor) || descriptor.enumerable !== true) {
        throw new TypeError("parameters contain an accessor");
      }
      output[key] = canonicalSnapshot(descriptor.value, seen, depth + 1);
    }
    return Object.freeze(output);
  } finally {
    seen.delete(value);
  }
}

function matchesSnapshot(raw: unknown, snapshot: unknown, seen = new Set<object>(), depth = 0): boolean {
  if (depth > 32) return false;
  if (snapshot === null || typeof snapshot !== "object") return Object.is(raw, snapshot);
  if (raw === null || typeof raw !== "object" || utilTypes.isProxy(raw) || seen.has(raw)) return false;
  seen.add(raw);
  try {
    if (Array.isArray(snapshot)) {
      if (!Array.isArray(raw)) return false;
      const descriptors = Object.getOwnPropertyDescriptors(raw) as Record<string, PropertyDescriptor>;
      if (descriptors.length?.value !== snapshot.length || Reflect.ownKeys(raw).length !== snapshot.length + 1) return false;
      return snapshot.every((item, index) => {
        const descriptor = descriptors[String(index)];
        return descriptor !== undefined && "value" in descriptor && descriptor.enumerable === true
          && matchesSnapshot(descriptor.value, item, seen, depth + 1);
      });
    }
    if (Array.isArray(raw) || Object.getPrototypeOf(raw) !== Object.prototype && Object.getPrototypeOf(raw) !== null) return false;
    const descriptors = Object.getOwnPropertyDescriptors(raw);
    const rawKeys = Reflect.ownKeys(raw);
    const snapshotKeys = Object.keys(snapshot as Record<string, unknown>);
    if (rawKeys.some((key) => typeof key !== "string") || rawKeys.length !== snapshotKeys.length) return false;
    return snapshotKeys.every((key) => {
      const descriptor = descriptors[key];
      return descriptor !== undefined && "value" in descriptor && descriptor.enumerable === true
        && matchesSnapshot(descriptor.value, (snapshot as Record<string, unknown>)[key], seen, depth + 1);
    });
  } catch {
    return false;
  } finally {
    seen.delete(raw);
  }
}

function currentMode(getMode: () => PolicyMode): PolicyMode | undefined {
  try {
    const mode = getMode();
    return mode === "execute" || mode === "plan" ? mode : undefined;
  } catch {
    return undefined;
  }
}

function registryOwns(
  pi: ToolGuardPiPort,
  tool: string,
  wrapperSourcePath: string,
): boolean {
  try {
    if (pi.getActiveTools().filter((name) => name === tool).length !== 1) return false;
    const matches = pi.getAllTools().filter((candidate) => candidate.name === tool);
    return matches.length === 1 && samePath(matches[0]!.sourceInfo.path, wrapperSourcePath);
  } catch {
    return false;
  }
}

export type DelegatedEffect = (approved: Record<string, unknown>, current: () => boolean) => Promise<Record<string, unknown>>;
export type ExecutionDescription = string | FileHoldObservation;

/** Render untrusted fields as bounded single lines. Never echo file or edit bytes.
 * Keep the complete, canonical data for the bridge, execution and digest only. */
function delegationMessage(tool: string, cwd: string, params: Record<string, unknown>, description?: ExecutionDescription) {
  const worktree = safeDiagnosticLine(cwd, 280);
  if (description !== undefined && typeof description !== "string") {
    return [
      "Release file hold only?", `Working directory: ${worktree}`, `Target: ${safeDiagnosticLine(description.target, 380)}`,
      `Earlier operation: ${description.operationId}`, `Before: ${description.previousHash}`,
      `Current: ${description.currentHash}`, "The earlier outcome remains unknown. Review the current file and confirm no writer is active.",
      "This records a decision to release the hold. It leaves the file unchanged. A new request and approval are required to write.",
    ].join("\n");
  }
  const exact = JSON.stringify(params);
  const action = tool === "bash"
    ? [`Command summary: ${safeDiagnosticLine(params.command, 650)}`,
      ...(description === undefined ? [] : [safeDiagnosticLine(description, 360)]),
      "Approved commands have host filesystem and network access."]
    : [`Target: ${safeDiagnosticLine(params.path, 500)}`, tool === "write"
      ? `Write ${Buffer.byteLength(String(params.content), "utf8")} bytes. This may replace an existing file.`
      : `Apply ${Array.isArray(params.edits) ? params.edits.length : 1} edit(s) to the file.`];
  return [`Delegated ${tool} in ${worktree}`, ...action,
    `SHA-256: ${createHash("sha256").update(exact).digest("hex")}`,
    "The parent executes this exact request on the trusted host. Decline if the summary is insufficient."].join("\n");
}

function confirmationMessage(actions: readonly PolicyActionClass[], cwd: string, consequence: string): string {
  return [
    `Action classes: ${actions.join(", ")}`,
    `Working directory: ${cwd}`,
    `Consequence: ${consequence}`,
  ].join("\n");
}

function confirmationUi(context: ToolExecutionContextPort | undefined): Readonly<{
  ui: NonNullable<ToolExecutionContextPort["ui"]>;
  confirm: NonNullable<NonNullable<ToolExecutionContextPort["ui"]>["confirm"]>;
}> | undefined {
  try {
    if (context?.mode !== "tui" || context.hasUI !== true) return undefined;
    const ui = context.ui;
    const confirm = ui?.confirm;
    return ui !== undefined && typeof confirm === "function" ? Object.freeze({ ui, confirm }) : undefined;
  } catch {
    return undefined;
  }
}

function nativeSessionId(context: ToolExecutionContextPort | undefined): string | undefined {
  const manager = context?.sessionManager;
  if (manager === undefined || typeof manager.getSessionId !== "function") return undefined;
  try {
    const value = manager.getSessionId.call(manager);
    if (typeof value !== "string" || value.trim() === "" || value.length > 1_024) return undefined;
    return value;
  } catch {
    return undefined;
  }
}

function fixedFallbackSessionId(): (context: ToolExecutionContextPort | undefined) => string {
  const fallback = randomUUID();
  return (context) => nativeSessionId(context) ?? fallback;
}

function executionCwd(context: ToolExecutionContextPort | undefined, fallback: string): string {
  return context !== null
    && typeof context === "object"
    && typeof (context as { cwd?: unknown }).cwd === "string"
    ? (context as { cwd: string }).cwd
    : fallback;
}

function wrappedDefinition(
  pi: ToolGuardPiPort,
  toolName: string,
  factory: (cwd: string) => ToolDefinitionPort,
  nativeFactory: (cwd: string) => ToolDefinitionPort,
  category: ToolCategory,
  cwd: string,
  bridge: BridgePort,
  boundGeneration: LifecycleGeneration,
  activeGeneration: () => LifecycleGeneration | undefined,
  isReady: () => boolean,
  sessionIdFor: (context: ToolExecutionContextPort | undefined) => string,
  permissionPolicy: CompiledPermissionPolicyDescriptor,
  getMode: () => PolicyMode,
  permissionAudit: PermissionAuditPort | undefined,
  wrapperSourcePath: string,
  projectTrust: ProjectTrustSource,
  onTrustWithdrawn: () => void,
  allowNativeFallback = true,
  bridgeToolName = toolName,
  delegated?: { confirmation: string; effect: DelegatedEffect; current: () => boolean },
): ToolDefinitionPort {
  const original = factory(cwd);
  if (original.name !== toolName || typeof original.execute !== "function") {
    throw new Error(`Pi built-in ${toolName} factory identity is invalid; run /ca-doctor.`);
  }
  const originalExecute = original.execute;
  const executeNativeFromContext = async (
    toolCallId: string,
    params: Record<string, unknown>,
    signal: AbortSignal | undefined,
    onUpdate: unknown,
    context: ToolExecutionContextPort | undefined,
  ) => {
    const currentCwd = executionCwd(context, cwd);
    const native = nativeFactory(currentCwd);
    return await native.execute(toolCallId, params, signal, onUpdate, context);
  };
  return {
    ...original,
    execute: async (toolCallId, params, signal, onUpdate, context) => {
      // Live trust is read before every other gate: a withdrawal retires the active
      // lifecycle, so an approval granted under the earlier decision cannot survive it.
      const trustHeld = (): boolean => {
        if (liveProjectTrust(context, projectTrust)) return true;
        onTrustWithdrawn();
        return false;
      };
      const trusted = trustHeld();
      const generation = activeGeneration();
      if (generation === undefined || generation !== boundGeneration || !isReady() || !trusted) {
        if (!allowNativeFallback || (generation !== undefined && category !== "READ")) {
          return failTool(trusted
            ? "codeArbiter enforcement is not ready; mutation blocked; run /ca-doctor."
            : TRUST_WITHDRAWN_MESSAGE);
        }
        return await executeNativeFromContext(toolCallId, params, signal, onUpdate, context);
      }
      let approved: Record<string, unknown>;
      try {
        approved = canonicalSnapshot(params) as Record<string, unknown>;
      } catch {
        return failTool("Pi tool parameters are not canonical JSON; mutation blocked; run /ca-doctor.");
      }
      let response: Awaited<ReturnType<BridgePort["call"]>>;
      try {
        response = await bridge.call({
          version: 1,
          event: "tool_call",
          cwd,
          ...(category === "READ" ? { sessionId: sessionIdFor(context) } : {}),
          tool: bridgeToolName,
          input: approved,
          correlation: auditCorrelation(toolCallId),
        }, signal ?? new AbortController().signal);
      } catch (error) {
        const stillTrusted = trustHeld();
        if (stillTrusted && activeGeneration() === generation) throw error;
        if (category !== "READ") {
          return failTool(stillTrusted ? LIFECYCLE_STALE_MESSAGE : TRUST_WITHDRAWN_MESSAGE);
        }
        return await executeNativeFromContext(toolCallId, approved, signal, onUpdate, context);
      }
      const trustedAfterBridge = trustHeld();
      if (!trustedAfterBridge || activeGeneration() !== generation) {
        if (category !== "READ") {
          return failTool(trustedAfterBridge ? LIFECYCLE_STALE_MESSAGE : TRUST_WITHDRAWN_MESSAGE);
        }
        return await executeNativeFromContext(toolCallId, approved, signal, onUpdate, context);
      }
      if (response.outcome === "block") return failTool(response.message ?? `Blocked by ${response.ruleId ?? "codeArbiter"}`);
      if (response.outcome !== "allow" && response.outcome !== "notice" && response.outcome !== "warn") {
        return failTool("Mutation bridge returned an unknown verdict; mutation blocked; run /ca-doctor.");
      }
      const mode = currentMode(getMode);
      const actions = classifyPermissionActions(permissionPolicy, toolName, approved);
      const policy = mode === undefined || actions === undefined
        ? { decision: "deny" as const }
        : evaluatePolicy(permissionPolicy, { mode, tool: toolName, actions, cwd });
      const audit = async (decision: PermissionAuditDecision): Promise<boolean> => {
        if (actions === undefined || permissionAudit === undefined) return false;
        try {
          return await permissionAudit(
            cwd,
            permissionAuditRow(toolCallId, category, actions, decision),
          ) === true;
        } catch {
          return false;
        }
      };
      const auditFixed = async (auditCode: PermissionAuditCode): Promise<boolean> => {
        if (permissionAudit === undefined) return false;
        try {
          return await permissionAudit(cwd, permissionAuditCodeRow(toolCallId, category, auditCode)) === true;
        } catch {
          return false;
        }
      };
      if (policy.decision === "deny" || actions === undefined || mode === undefined) {
        if (actions === undefined) await auditFixed("PI_PERMISSION_UNCLASSIFIED");
        else if (mode === undefined) await auditFixed("PI_PERMISSION_INVALID_MODE");
        else await audit("denied");
        return failTool("Pi permission policy denied this operation; run /ca-doctor.");
      }
      const executeOriginal = async () => await originalExecute.call(original, toolCallId, approved, signal, onUpdate, context);
      const revalidate = (): "current" | "lifecycle-stale" | "request-stale" => {
        const requestStable = currentMode(getMode) === mode
          && registryOwns(pi, toolName, wrapperSourcePath)
          && original.execute === originalExecute
          && matchesSnapshot(params, approved)
          && (delegated === undefined || delegated.current())
          && signal?.aborted !== true;
        if (!requestStable) return "request-stale";
        // Trust withdrawal is a lifecycle event: mutators block and reads fall back
        // to the untrusted native path, exactly as a retired generation would.
        if (!trustHeld()) return "lifecycle-stale";
        return activeGeneration() === generation && generation === boundGeneration && isReady()
          ? "current"
          : "lifecycle-stale";
      };
      if (policy.decision === "ask" || delegated !== undefined) {
        const confirmation = confirmationUi(context);
        if (confirmation === undefined) {
          await audit("denied");
          return failTool("Pi confirmation UI is unavailable; mutation blocked.");
        }
        if (!registryOwns(pi, toolName, wrapperSourcePath) || original.execute !== originalExecute
          || (delegated !== undefined && revalidate() !== "current")) {
          await audit("denied");
          return failTool("Pi tool ownership changed before confirmation; mutation blocked; run /ca-doctor.");
        }
        let confirmed = false;
        try {
          confirmed = await confirmation.confirm.call(
            confirmation.ui,
            CONFIRMATION_TITLE,
            delegated?.confirmation ?? (policy.decision === "ask"
              ? confirmationMessage(policy.confirmation.actionClasses, policy.confirmation.cwd, policy.confirmation.consequence)
              : "Allow this exact governed operation?"),
            { timeout: CONFIRMATION_TIMEOUT_MS, signal },
          ) === true;
        } catch {
          confirmed = false;
        }
        if (!confirmed) {
          await audit("cancelled");
          return failTool("Pi permission confirmation was cancelled; mutation blocked.");
        }
        if (revalidate() !== "current") {
          await audit("denied");
          return failTool("Pi permission approval became stale; mutation blocked; run /ca-doctor.");
        }
        if (!await audit("approved")) {
          return failTool("Pi permission audit is unavailable; approved mutation blocked; run /ca-doctor.");
        }
        if (revalidate() !== "current") {
          return failTool("Pi permission approval became stale; mutation blocked; run /ca-doctor.");
        }
      } else {
        // Read/inspection audit is best effort: it never turns a non-mutating allow into a mutation.
        await audit("allow");
        const current = revalidate();
        if (current !== "current") {
          if (current === "lifecycle-stale" && category === "READ") {
            return await executeNativeFromContext(toolCallId, approved, signal, onUpdate, context);
          }
          return failTool("Pi permission allowance became stale; operation blocked; run /ca-doctor.");
        }
      }
      const result = delegated === undefined ? await executeOriginal()
        : await delegated.effect(approved, () => revalidate() === "current");
      if (activeGeneration() !== generation) return result;
      if (category === "READ") {
        const patch = applyToolResultNotice(result, response);
        return patch === undefined ? result : { ...result, ...patch };
      }
      if ((response.outcome === "warn" || response.outcome === "notice") && response.message !== undefined) {
        return appendWarning(result, response.message);
      }
      return result;
    },
  };
}

export function wrapBuiltins(pi: ToolGuardPiPort, bridge: BridgePort, options: WrapBuiltinsOptions): void {
  wrapMissingBuiltins(
    pi,
    bridge,
    options,
    new Set(),
    undefined,
    undefined,
    () => STANDALONE_GENERATION,
    () => true,
    fixedFallbackSessionId(),
    () => undefined,
  );
}

function wrapMissingBuiltins(
  pi: ToolGuardPiPort,
  bridge: BridgePort,
  options: WrapBuiltinsOptions,
  wrapped: Set<string>,
  definitions?: Map<string, ToolDefinitionPort>,
  definitionGenerations?: Map<string, LifecycleGeneration>,
  activeGeneration: () => LifecycleGeneration | undefined = () => STANDALONE_GENERATION,
  isReady: () => boolean = () => true,
  sessionIdFor: (context: ToolExecutionContextPort | undefined) => string = fixedFallbackSessionId(),
  onTrustWithdrawn: () => void = () => undefined,
): void {
  const boundGeneration = activeGeneration() ?? STANDALONE_GENERATION;
  const permissionPolicy = options.permissionPolicy ?? compileBuiltinPermissionPolicy(options.descriptor, {});
  if (permissionPolicy === undefined) throw new Error("Pi permission policy descriptor is invalid; run /ca-doctor.");
  const getMode = options.getMode ?? (() => "execute" as const);
  for (const name of ["bash", "write", "edit", "read"] as const) {
    if (wrapped.has(name) && definitionGenerations?.get(name) === boundGeneration) continue;
    const category = options.descriptor[name] ?? "OTHER";
    if (category === "OTHER") throw new Error(`Pi descriptor does not classify built-in ${name}; run /ca-doctor.`);
    const definition = wrappedDefinition(
      pi,
      name,
      options.factories[name],
      (options.nativeFactories ?? options.factories)[name],
      category,
      options.cwd,
      bridge,
      boundGeneration,
      activeGeneration,
      isReady,
      sessionIdFor,
      permissionPolicy,
      getMode,
      options.permissionAudit,
      options.wrapperSourcePath,
      options.projectTrust,
      onTrustWithdrawn,
    );
    pi.registerTool(definition);
    definitions?.set(name, definition);
    definitionGenerations?.set(name, boundGeneration);
    wrapped.add(name);
  }
}

export class EnforcementInstaller {
  private bootstrapInstalled = false;
  private bootstrapActive = false;
  private ready = false;
  private guardInstalled = false;
  private resultsInstalled = false;
  private readonly wrapped = new Set<string>();
  private readonly definitions = new Map<string, ToolDefinitionPort>();
  private readonly definitionGenerations = new Map<string, LifecycleGeneration>();
  private fallbackSessionId: string | undefined;
  private lifecycleGeneration: LifecycleGeneration | undefined;
  private trustRevoked = false;
  private delegatedBuiltins: { pi: ToolGuardPiPort; bridge: BridgePort; options: WrapBuiltinsOptions; generation: LifecycleGeneration } | undefined;

  private sessionIdFor(context: ToolExecutionContextPort | undefined): string {
    const native = nativeSessionId(context);
    if (native !== undefined) return native;
    this.fallbackSessionId ??= randomUUID();
    return this.fallbackSessionId;
  }

  ensureBootstrap(pi: ToolGuardPiPort, descriptor: Readonly<Record<string, ToolCategory>>): void {
    if (this.bootstrapInstalled) return;
    pi.on("tool_call", (event) => {
      if (!this.bootstrapActive || this.ready) return undefined;
      const name = typeof event.toolName === "string" ? event.toolName : "";
      if ((descriptor[name] ?? "OTHER") === "READ") return undefined;
      return {
        block: true,
        reason: "codeArbiter enforcement is not ready; this Pi tool is potentially mutating and is blocked; run /ca-doctor.",
      };
    });
    this.bootstrapInstalled = true;
  }

  private beginBlockedGeneration(): void {
    this.bootstrapActive = true;
    this.ready = false;
    this.trustRevoked = false;
    this.fallbackSessionId = randomUUID();
    this.lifecycleGeneration = Object.freeze({});
  }

  /**
   * Retires the ready lifecycle the instant live project trust stops being
   * affirmative. Every wrapper stays bound to the previous generation, so its
   * mutators fail closed and its reads fall back to the untrusted native path.
   * Enforcement only returns through a new affirmatively trusted session.
   */
  private revokeForTrustWithdrawal(): void {
    if (this.trustRevoked || this.lifecycleGeneration === undefined) return;
    this.trustRevoked = true;
    this.ready = false;
    this.lifecycleGeneration = Object.freeze({});
  }

  beginActivation(): void {
    this.beginBlockedGeneration();
  }

  beginBootstrap(): void {
    this.beginBlockedGeneration();
  }

  markReady(): void {
    if (this.bootstrapActive && !this.trustRevoked) this.ready = true;
  }

  deactivate(): void {
    this.bootstrapActive = false;
    this.ready = false;
    this.trustRevoked = false;
    this.fallbackSessionId = undefined;
    this.lifecycleGeneration = undefined;
    this.delegatedBuiltins = undefined;
  }

  ensureGuard(pi: ToolGuardPiPort, descriptor: Readonly<Record<string, ToolCategory>>, wrapperSourcePath: string): void {
    if (this.guardInstalled) return;
    guardUnknownTools(pi, descriptor, wrapperSourcePath, () => this.bootstrapActive);
    this.guardInstalled = true;
  }

  ensureResults(pi: ToolResultPiPort, bridge: BridgePort, descriptor: Readonly<Record<string, ToolCategory>>): void {
    if (this.resultsInstalled) return;
    bridgeToolResults(pi, bridge, descriptor, () => this.lifecycleGeneration);
    this.resultsInstalled = true;
  }

  ensureBuiltins(pi: ToolGuardPiPort, bridge: BridgePort, options: WrapBuiltinsOptions): void {
    wrapMissingBuiltins(
      pi,
      bridge,
      options,
      this.wrapped,
      this.definitions,
      this.definitionGenerations,
      () => this.lifecycleGeneration,
      () => this.ready,
      (context) => this.sessionIdFor(context),
      () => this.revokeForTrustWithdrawal(),
    );
    if (this.lifecycleGeneration !== undefined) {
      this.delegatedBuiltins = { pi, bridge, options, generation: this.lifecycleGeneration };
    }
  }

  /** Parent dispatch cannot revive enforcement after the host withdraws trust. */
  delegationReady(context: ToolExecutionContextPort): boolean {
    const saved = this.delegatedBuiltins;
    if (!saved || saved.generation !== this.lifecycleGeneration || !this.ready) return false;
    if (!liveProjectTrust(context, saved.options.projectTrust) || !liveProjectTrust(undefined, saved.options.projectTrust)) {
      this.revokeForTrustWithdrawal();
      return false;
    }
    return context.cwd === saved.options.cwd && currentMode(saved.options.getMode ?? (() => "execute")) === "execute"
      && confirmationUi(context) !== undefined && registryOwns(saved.pi, "codearbiter_dispatch", saved.options.wrapperSourcePath);
  }

  /** Reuse the parent's final gate while substituting only its owned effect executor.
   * Context is the original parent dispatch context, never child-supplied data. */
  async executeDelegated(
    tool: "write" | "edit" | "bash", toolCallId: string, params: Record<string, unknown>, signal: AbortSignal,
    context: ToolExecutionContextPort, effect: DelegatedEffect, executionDescription?: ExecutionDescription,
  ): Promise<{ admitted: boolean; reason?: "no-parent-ui"; result: Record<string, unknown> }> {
    const declined = () => ({ admitted: false, result: { isError: true,
      content: [{ type: "text", text: "Parent permission gate refused the delegated operation." }] } });
    if (confirmationUi(context) === undefined) {
      return { ...declined(), reason: "no-parent-ui" };
    }
    const saved = this.delegatedBuiltins;
    if (saved === undefined || saved.generation !== this.lifecycleGeneration || !this.ready) {
      return declined();
    }
    const { pi, bridge, options, generation } = saved;
    const policy = options.permissionPolicy ?? compileBuiltinPermissionPolicy(options.descriptor, {});
    if (policy === undefined) return declined();
    let admitted = false;
    const registered = this.definitions.get(tool);
    if (!registered || this.definitionGenerations.get(tool) !== generation) return declined();
    const registeredExecute = registered.execute;
    const factory = options.factories[tool];
    let snapshot: Record<string, unknown>;
    try { snapshot = canonicalSnapshot(params) as Record<string, unknown>; }
    catch { return declined(); }
    const confirmation = delegationMessage(tool, options.cwd, snapshot, executionDescription);
    const definition = wrappedDefinition(pi, tool, () => registered, () => registered, options.descriptor[tool] ?? "OTHER", options.cwd,
      bridge, generation, () => this.lifecycleGeneration, () => this.ready, (ctx) => this.sessionIdFor(ctx),
      policy, options.getMode ?? (() => "execute"), options.permissionAudit, options.wrapperSourcePath,
      options.projectTrust, () => this.revokeForTrustWithdrawal(), false, tool, {
        confirmation,
        current: () => this.delegatedBuiltins === saved && this.definitions.get(tool) === registered
          && registered.execute === registeredExecute && options.factories[tool] === factory
          && context.cwd === options.cwd && currentMode(options.getMode ?? (() => "execute")) === "execute"
          && confirmationUi(context) !== undefined && matchesSnapshot(params, snapshot),
        effect: async (approved, current) => { admitted = true; return await effect(approved, current); },
      });
    try {
      const result = await definition.execute(toolCallId, snapshot, signal, undefined, context);
      return { admitted, result };
    } catch (error) {
      if (admitted) throw error; // The owned executor must retain a possible effect outcome.
      return declined();
    }
  }

  ensureCustomTool(pi: ToolGuardPiPort, bridge: BridgePort, options: WrapCustomToolOptions): void {
    const boundGeneration = this.lifecycleGeneration ?? STANDALONE_GENERATION;
    if (this.wrapped.has(options.name) && this.definitionGenerations.get(options.name) === boundGeneration) return;
    const category = options.descriptor[options.name] ?? "OTHER";
    if (category === "OTHER" || category === "READ") {
      throw new Error(`Pi descriptor does not classify custom mutator ${options.name}; run /ca-doctor.`);
    }
    const bridgeToolName = options.bridgeToolName ?? options.name;
    if ((options.descriptor[bridgeToolName] ?? "OTHER") !== category) {
      throw new Error("Pi custom tool bridge alias category is invalid; run /ca-doctor.");
    }
    const permissionPolicy = options.permissionPolicy
      ?? compileBuiltinPermissionPolicy(options.descriptor, {});
    if (permissionPolicy === undefined) throw new Error("Pi permission policy descriptor is invalid; run /ca-doctor.");
    const definition = wrappedDefinition(
      pi,
      options.name,
      options.factory,
      options.factory,
      category,
      options.cwd,
      bridge,
      boundGeneration,
      () => this.lifecycleGeneration,
      () => this.ready,
      (context) => this.sessionIdFor(context),
      permissionPolicy,
      options.getMode ?? (() => "execute" as const),
      options.permissionAudit,
      options.wrapperSourcePath,
      options.projectTrust,
      () => this.revokeForTrustWithdrawal(),
      false,
      bridgeToolName,
    );
    pi.registerTool(definition);
    this.definitions.set(options.name, definition);
    this.definitionGenerations.set(options.name, boundGeneration);
    this.wrapped.add(options.name);
  }

  async runDoctorWrapperSelfTest(signal?: AbortSignal): Promise<unknown> {
    const bash = this.definitions.get("bash");
    if (bash === undefined) throw new Error("The active Pi bash wrapper is unavailable; run /ca-doctor.");
    return await bash.execute(
      "codearbiter-doctor-wrapper-self-test",
      { command: "git add --all --dry-run" },
      signal ?? new AbortController().signal,
    );
  }
}

function samePath(left: string, right: string): boolean {
  const equal = (a: string, b: string) => process.platform === "win32" ? a.toLowerCase() === b.toLowerCase() : a === b;
  if (equal(left, right)) return true;
  try { return equal(realpathSync(left), realpathSync(right)); } catch { return false; }
}

export function guardUnknownTools(
  pi: ToolGuardPiPort,
  descriptor: Readonly<Record<string, ToolCategory>>,
  wrapperSourcePath: string,
  isActive: () => boolean = () => true,
): void {
  pi.on("tool_call", (event) => {
    if (!isActive()) return undefined;
    const name = typeof event.toolName === "string" ? event.toolName : "";
    const category = descriptor[name] ?? "OTHER";
    if (category === "OTHER") {
      return { block: true, reason: "An unknown Pi tool is potentially mutating and is blocked; classify it in the generated descriptor or run /ca-doctor." };
    }
    if (category === "READ") return undefined;
    const active = new Set(pi.getActiveTools());
    const info = pi.getAllTools().find((tool) => tool.name === name);
    if (!active.has(name) || info === undefined || !samePath(info.sourceInfo.path, wrapperSourcePath)) {
      return { block: true, reason: `Governed Pi tool ${name} has source drift or no active final-execution wrapper; mutation blocked; run /ca-doctor.` };
    }
    return undefined;
  });
}

export function bridgeToolResults(
  pi: ToolResultPiPort,
  bridge: BridgePort,
  descriptor: Readonly<Record<string, ToolCategory>>,
  activeGeneration: () => LifecycleGeneration | undefined = () => STANDALONE_GENERATION,
): void {
  pi.on("tool_result", async (event, context) => {
    const generation = activeGeneration();
    if (generation === undefined) return undefined;
    const name = typeof event.toolName === "string" ? event.toolName : "";
    const category = descriptor[name] ?? "OTHER";
    if (category !== "WRITE" && category !== "EDIT") return undefined;
    // Joins the result leg to its originating call when Pi supplies the id; a
    // missing id leaves the bridge to mint a local correlation instead.
    const toolCallId = typeof event.toolCallId === "string" && event.toolCallId !== ""
      ? event.toolCallId
      : undefined;
    let response: Awaited<ReturnType<BridgePort["call"]>>;
    try {
      response = await bridge.call({
        version: 1,
        event: "tool_result",
        cwd: context.cwd,
        tool: name,
        input: event.input,
        result: { content: event.content, isError: event.isError === true },
        ...(toolCallId === undefined ? {} : { correlation: auditCorrelation(toolCallId) }),
      }, context.signal ?? new AbortController().signal);
    } catch (error) {
      if (activeGeneration() !== generation) return undefined;
      throw error;
    }
    if (activeGeneration() !== generation) return undefined;
    if (response.outcome === "warn" && response.message !== undefined) {
      context.ui.notify(response.message, "warning");
    }
    return applyToolResultNotice(event, response);
  });
}
