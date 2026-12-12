/** runner.ts - codeArbiter's bounded fresh-process Pi child runner. */
import { randomBytes, randomUUID } from "node:crypto";
import { readFile, realpath, stat } from "node:fs/promises";
import { dirname, isAbsolute, resolve } from "node:path";
import { StringDecoder } from "node:string_decoder";
import { fileURLToPath } from "node:url";

import {
  ChildBrokerAuthorityError,
  ChildConfigProjectionError,
  PI_PROVIDER_ENV,
  prepareChildEnvironment,
} from "./child-env.ts";
import { InferenceBrokerError, startInferenceBroker } from "./inference-broker.ts";
import {
  CHILD_ATTESTATION_TIMEOUT_MS,
  CHILD_ATTESTATION_TITLE,
  childAttestationDigest,
} from "./attestation.ts";
import { compatibilityDirection } from "./compatibility.ts";
import { ROLE_JUDGMENT_STATES } from "./contracts.ts";
import { encodeBootstrapEnvelope } from "./delegation-contract.ts";
import type { DelegationSummary } from "./delegation-contract.ts";
import { lexicallyInside } from "./path-boundary.ts";
import { safeDiagnostic } from "./redaction.ts";
import { loadRoleCatalog } from "./roles.ts";
import { resolvePiRuntimeIdentity } from "./runtime-resolver.ts";
import {
  WINDOWS_SUPERVISOR_REFUSAL_REASONS,
  createProcessTreeCleanup,
  spawnProcessTree,
  windowsRefusalReasonFromMessage,
  type ProcessTreeCleanupReason,
  type WindowsSupervisorRefusalReason,
} from "./process-tree.ts";

const MAX_TASK_BYTES = 65_536;
const MAX_JSONL_LINE_BYTES = 65_536;
const MAX_STDOUT_BYTES = 1_048_576;
const MAX_STDERR_BYTES = 16_384;
const MAX_OUTPUT_BYTES = 65_536;
const HANDSHAKE_COMMAND = "codearbiter-internal-child-handshake";
const ALLOWED_TOOLS = new Set(["read", "bash", "edit", "write"]);
const MAX_JSON_DEPTH = 8;
const MAX_JSON_NODES = 2_048;
const MAX_JSON_KEYS = 64;
const MAX_JSON_ARRAY = 256;
const MAX_JSON_STRING_BYTES = 65_536;

interface ChildLaunchCommon {
  nodePath: string;
  piCliPath: string;
  provider: string;
  model: string;
  cwd: string;
  childExtensionPath: string;
  charterPath: string;
}

export interface RoleChildLaunchInput extends ChildLaunchCommon {
  launchKind?: "role";
  tools: readonly string[];
  skillPaths: readonly string[];
}

export interface InternalCompactionLaunchInput extends ChildLaunchCommon {
  launchKind: "internal-compaction";
  tools: readonly [];
  skillPaths: readonly [];
}

export type ChildLaunchInput = RoleChildLaunchInput | InternalCompactionLaunchInput;

export type PiChildRequest = ChildLaunchInput & {
  task: string;
  parentEnv?: Readonly<NodeJS.ProcessEnv>;
  platform?: NodeJS.Platform;
  timeoutMs?: number;
  /** Parent-only closure, never serialized in a task or accepted from child input. */
  openDelegation?: (runId: string, signal: AbortSignal) => Promise<ParentDelegationChannel>;
};

export interface ParentDelegationChannel {
  readonly endpoint: string;
  readonly token: string;
  activate(): boolean;
  revoke(): void;
  close(): Promise<void>;
  summary?(): DelegationSummary;
}

export interface ChildResult {
  delegation?: DelegationSummary;
  terminal: "completed" | "degraded";
  pid?: number;
  correlationId?: string;
  output?: string;
  diagnostic?: string;
  /** Best-effort observability metrics for the audit sink; never a substitute for the
   * fail-open/fail-closed protocol decision itself, which is driven by `terminal`. */
  durationMs?: number;
  exitCode?: number;
  stdoutBytes?: number;
  stderrBytes?: number;
}

interface RuntimeIdentityPort {
  cliEntry: string;
  packageRoot: string;
  version: string;
}

interface LaunchValidationDependencies {
  activeNodePath?: string;
  packageRoot?: string;
  resolveRuntimeIdentity?: (candidate: string) => Promise<RuntimeIdentityPort>;
}

interface CapabilityPipe {
  destroyed?: boolean;
  writable?: boolean;
  on(event: "error", handler: () => void): unknown;
  end(chunk: string, encoding: BufferEncoding): unknown;
}

function isCapabilityPipe(value: unknown): value is CapabilityPipe {
  return value !== null && value !== undefined && typeof (value as CapabilityPipe).on === "function"
    && typeof (value as CapabilityPipe).end === "function";
}

function assertLaunchShape(input: ChildLaunchInput): void {
  const compaction = input.launchKind === "internal-compaction";
  for (const [label, path] of [
    ["Node executable", input.nodePath],
    ["Pi CLI", input.piCliPath],
    ["child extension", input.childExtensionPath],
    [compaction ? "compaction charter" : "role charter", input.charterPath],
    ["working directory", input.cwd],
    ...input.skillPaths.map((path) => [compaction ? "compaction skill" : "role skill", path] as const),
  ] as const) {
    if (typeof path !== "string" || !isAbsolute(path)) throw new Error(`${label} path must be absolute for isolated child launch.`);
  }
  if (!(input.provider in PI_PROVIDER_ENV)) throw new Error("Unsupported Pi provider for isolated child launch.");
  if (typeof input.model !== "string" || input.model.trim() === "" || /[\r\n\0]/u.test(input.model)) throw new Error("Pi child model is invalid.");
  if (compaction) {
    if (input.tools.length !== 0) throw new Error("Pi internal compaction launches allow no tools.");
    if (input.skillPaths.length !== 0) throw new Error("Pi internal compaction launches allow no skills.");
    if (!input.charterPath.replace(/\\/gu, "/").endsWith("/includes/compaction-charter.md")) {
      throw new Error("Pi internal compaction charter resource is invalid.");
    }
  } else if (input.tools.length === 0 || new Set(input.tools).size !== input.tools.length || input.tools.some((tool) => !ALLOWED_TOOLS.has(tool))) {
    throw new Error("Pi child tools must be a unique explicit built-in allowlist.");
  }
}

async function canonicalFile(path: string, label: string): Promise<string> {
  const canonical = await realpath(path);
  if (!(await stat(canonical)).isFile()) throw new Error(`${label} must be a real file.`);
  return canonical;
}

async function owningCaPackageRoot(): Promise<string> {
  let cursor = dirname(await realpath(fileURLToPath(import.meta.url)));
  while (true) {
    try {
      const manifest = JSON.parse(await readFile(resolve(cursor, "package.json"), "utf8")) as { name?: unknown };
      if (manifest.name === "@arbiterforge/ca-pi") return await realpath(cursor);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
    const parent = dirname(cursor);
    if (parent === cursor) throw new Error("Pi child package identity is unavailable.");
    cursor = parent;
  }
}

function sameStrings(left: readonly string[], right: readonly string[]): boolean {
  return left.length === right.length && left.every((value, index) => value === right[index]);
}

export async function validateChildLaunch(
  input: ChildLaunchInput,
  dependencies: LaunchValidationDependencies = {},
): Promise<ChildLaunchInput> {
  assertLaunchShape(input);
  const cwd = await realpath(input.cwd);
  if (!(await stat(cwd)).isDirectory()) throw new Error("Pi child working directory must be a real directory.");
  const nodePath = await canonicalFile(input.nodePath, "Node executable");
  const activeNodePath = await canonicalFile(dependencies.activeNodePath ?? process.execPath, "active Node executable");
  if (nodePath !== activeNodePath) throw new Error("Pi child Node executable does not match the active Node identity.");

  const piCliPath = await canonicalFile(input.piCliPath, "Pi CLI");
  const runtimeIdentity = await (dependencies.resolveRuntimeIdentity ?? resolvePiRuntimeIdentity)(piCliPath);
  const runtimeCli = await canonicalFile(runtimeIdentity.cliEntry, "resolved Pi CLI");
  const runtimeRoot = await realpath(runtimeIdentity.packageRoot);
  if (runtimeCli !== piCliPath || !lexicallyInside(piCliPath, runtimeRoot)) throw new Error("Pi child CLI does not match the resolved Pi runtime identity.");
  const incompatibility = compatibilityDirection({ piVersion: runtimeIdentity.version, nodeVersion: process.versions.node, pythonMajor: 3 });
  if (incompatibility !== null) throw new Error(incompatibility);

  const packageRoot = await realpath(dependencies.packageRoot ?? await owningCaPackageRoot());
  const packageManifest = JSON.parse(await readFile(resolve(packageRoot, "package.json"), "utf8")) as { name?: unknown };
  if (packageManifest.name !== "@arbiterforge/ca-pi") throw new Error("Pi child package identity is invalid.");
  const childExtensionPath = await canonicalFile(input.childExtensionPath, "Pi child extension");
  const expectedChildExtension = await canonicalFile(resolve(packageRoot, "extensions", "codearbiter-child.js"), "packaged Pi child extension");
  if (childExtensionPath !== expectedChildExtension || !lexicallyInside(childExtensionPath, packageRoot)) {
    throw new Error("Pi child extension escapes the trusted package resource boundary.");
  }
  const compaction = input.launchKind === "internal-compaction";
  const charterPath = await canonicalFile(input.charterPath, compaction ? "Pi compaction charter" : "Pi role charter");
  const skillPaths = await Promise.all(input.skillPaths.map(async (path) => await canonicalFile(path, "Pi role skill")));
  if (compaction) {
    const expectedCharter = await canonicalFile(resolve(packageRoot, "includes", "compaction-charter.md"), "packaged Pi compaction charter");
    if (charterPath !== expectedCharter || !lexicallyInside(charterPath, packageRoot)) {
      throw new Error("Pi compaction charter resource escapes the trusted package boundary.");
    }
  } else {
    const catalog = await loadRoleCatalog(packageRoot);
    let roleMatched = false;
    for (const role of catalog.values()) {
      const catalogCharter = await canonicalFile(resolve(packageRoot, role.charterPath), "catalog Pi role charter");
      const catalogSkills = await Promise.all(role.skillPaths.map(async (path) => await canonicalFile(resolve(packageRoot, path), "catalog Pi role skill")));
      if (!lexicallyInside(catalogCharter, packageRoot) || catalogSkills.some((path) => !lexicallyInside(path, packageRoot))) {
        throw new Error("Pi role catalog resource escapes the trusted package boundary.");
      }
      if (charterPath === catalogCharter && sameStrings(skillPaths, catalogSkills) && sameStrings(input.tools, role.tools)) {
        roleMatched = true;
      }
    }
    if (!roleMatched) throw new Error("Pi child resources do not match one generated role catalog entry.");
  }
  if ([nodePath, piCliPath, childExtensionPath, charterPath, ...skillPaths].some((path) => lexicallyInside(path, cwd))) {
    throw new Error("Pi child working directory contains a trusted executable or package resource.");
  }
  const common = {
    nodePath,
    piCliPath,
    provider: input.provider,
    model: input.model,
    cwd,
    childExtensionPath,
    charterPath,
  };
  if (compaction) return Object.freeze({
    ...common,
    launchKind: "internal-compaction" as const,
    tools: Object.freeze([]) as readonly [],
    skillPaths: Object.freeze([]) as readonly [],
  });
  return Object.freeze({
    ...common,
    launchKind: "role" as const,
    tools: Object.freeze([...input.tools]),
    skillPaths: Object.freeze(skillPaths),
  });
}

export function buildChildArgv(input: ChildLaunchInput): readonly string[] {
  assertLaunchShape(input);
  const argv = [
    input.piCliPath,
    "--mode", "rpc",
    "--no-approve",
    "--no-extensions",
    "--no-skills",
    "--no-prompt-templates",
    "--no-themes",
    "--no-context-files",
    "--no-session",
    "--offline",
    "--provider", input.provider,
    "--model", input.model,
    ...(input.launchKind === "internal-compaction" ? ["--no-tools"] : ["--tools", input.tools.join(",")]),
    "-e", input.childExtensionPath,
    "--append-system-prompt", input.charterPath,
  ];
  for (const skillPath of input.skillPaths) argv.push("--skill", skillPath);
  return Object.freeze(argv);
}

function rpcRecord(id: string, message: string): string {
  return JSON.stringify({ id, type: "prompt", message }) + "\n";
}

export function encodeChildInput(task: string, correlationId: string, nonce: string, challenge: string): string {
  if (Buffer.byteLength(task, "utf8") > MAX_TASK_BYTES) throw new Error("Pi child task exceeds the stdin limit.");
  if (!/^[0-9a-f]{32}$/u.test(nonce) || !/^[0-9a-f]{32}$/u.test(challenge)) throw new Error("Pi child nonce or challenge is invalid.");
  return rpcRecord(`${correlationId}-handshake`, `/${HANDSHAKE_COMMAND} ${nonce} ${challenge}`)
    + rpcRecord(correlationId, task);
}

function rpcConfirmation(id: string): string {
  return JSON.stringify({ type: "extension_ui_response", id, confirmed: true });
}

type ProtocolRecord = Record<string, unknown> & { type: string };

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value: Record<string, unknown>, allowed: readonly string[], required: readonly string[] = allowed): boolean {
  return Object.keys(value).every((key) => allowed.includes(key))
    && required.every((key) => Object.prototype.hasOwnProperty.call(value, key));
}

function boundedString(value: unknown): value is string {
  return typeof value === "string" && Buffer.byteLength(value, "utf8") <= MAX_JSON_STRING_BYTES;
}

function validOpaqueJson(value: unknown, depth = 0, budget = { nodes: 0 }): boolean {
  budget.nodes += 1;
  if (budget.nodes > MAX_JSON_NODES || depth > MAX_JSON_DEPTH) return false;
  if (value === null || typeof value === "boolean") return true;
  if (typeof value === "string") return boundedString(value);
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) {
    return value.length <= MAX_JSON_ARRAY && value.every((item) => validOpaqueJson(item, depth + 1, budget));
  }
  if (!isRecord(value) || (Object.getPrototypeOf(value) !== Object.prototype && Object.getPrototypeOf(value) !== null)) return false;
  const keys = Object.keys(value);
  return keys.length <= MAX_JSON_KEYS
    && keys.every((key) => boundedString(key) && validOpaqueJson(value[key], depth + 1, budget));
}

type ContentKind = "system" | "user" | "assistant" | "toolResult";

function validContentBlock(value: unknown, kind: ContentKind): boolean {
  if (!isRecord(value) || typeof value.type !== "string") return false;
  switch (value.type) {
    case "text":
      return exactKeys(value, ["type", "text", "textSignature"], ["type", "text"])
        && boundedString(value.text)
        && (value.textSignature === undefined || boundedString(value.textSignature));
    case "image":
      return (kind === "user" || kind === "toolResult")
        && exactKeys(value, ["type", "data", "mimeType"])
        && boundedString(value.data) && boundedString(value.mimeType);
    case "thinking":
      return kind === "assistant"
        && exactKeys(value, ["type", "thinking", "thinkingSignature", "redacted"], ["type", "thinking"])
        && boundedString(value.thinking)
        && (value.thinkingSignature === undefined || boundedString(value.thinkingSignature))
        && (value.redacted === undefined || typeof value.redacted === "boolean");
    case "toolCall":
      return kind === "assistant"
        && exactKeys(value, ["type", "id", "name", "arguments", "argumentsError", "thoughtSignature", "namespace"], ["type", "id", "name", "arguments"])
        && boundedString(value.id) && boundedString(value.name)
        && validOpaqueJson(value.arguments)
        && (value.argumentsError === undefined || boundedString(value.argumentsError))
        && (value.thoughtSignature === undefined || boundedString(value.thoughtSignature))
        && (value.namespace === undefined || boundedString(value.namespace));
    default:
      return false;
  }
}

function validContent(value: unknown, kind: ContentKind): boolean {
  if ((kind === "user" || kind === "system") && typeof value === "string") return boundedString(value);
  return Array.isArray(value)
    && value.length <= MAX_JSON_ARRAY
    && value.every((block) => validContentBlock(block, kind));
}

function validUsage(value: unknown): boolean {
  if (!isRecord(value) || !exactKeys(value,
    ["input", "output", "cacheRead", "cacheWrite", "cacheWrite1h", "reasoning", "totalTokens", "cost"],
    ["input", "output", "cacheRead", "cacheWrite", "totalTokens", "cost"])) return false;
  if (!["input", "output", "cacheRead", "cacheWrite", "totalTokens"].every((key) => typeof value[key] === "number" && Number.isFinite(value[key]))) return false;
  if (value.cacheWrite1h !== undefined && (typeof value.cacheWrite1h !== "number" || !Number.isFinite(value.cacheWrite1h))) return false;
  if (value.reasoning !== undefined && (typeof value.reasoning !== "number" || !Number.isFinite(value.reasoning))) return false;
  const cost = value.cost;
  return isRecord(cost)
    && exactKeys(cost, ["input", "output", "cacheRead", "cacheWrite", "total", "totalFromProvider"],
      ["input", "output", "cacheRead", "cacheWrite", "total"])
    && ["input", "output", "cacheRead", "cacheWrite", "total"].every((key) => typeof cost[key] === "number" && Number.isFinite(cost[key]))
    && (cost.totalFromProvider === undefined || typeof cost.totalFromProvider === "boolean");
}

function validDiagnostic(value: unknown): boolean {
  if (!isRecord(value) || !exactKeys(value, ["type", "timestamp", "error", "details"], ["type", "timestamp"])
    || !boundedString(value.type) || typeof value.timestamp !== "number" || !Number.isFinite(value.timestamp)) return false;
  if (value.error !== undefined) {
    if (!isRecord(value.error) || !exactKeys(value.error, ["name", "message", "stack", "code"], ["message"])
      || !boundedString(value.error.message)
      || (value.error.name !== undefined && !boundedString(value.error.name))
      || (value.error.stack !== undefined && !boundedString(value.error.stack))
      || (value.error.code !== undefined && !boundedString(value.error.code) && (typeof value.error.code !== "number" || !Number.isFinite(value.error.code)))) return false;
  }
  return value.details === undefined || validOpaqueJson(value.details);
}

/** Pi ≥0.84.0 attaches a provider-deferred-response handle to assistant
 * messages. Validated strictly when present; never consumed by the runner. */
function validDeferredHandle(value: unknown): boolean {
  return isRecord(value)
    && exactKeys(value,
      ["provider", "modelId", "api", "id", "expiresAt", "pollAfterMs", "data"],
      ["provider", "modelId", "api", "id"])
    && ["provider", "modelId", "api", "id"].every((key) => boundedString(value[key]))
    && (value.expiresAt === undefined || (typeof value.expiresAt === "number" && Number.isFinite(value.expiresAt)))
    && (value.pollAfterMs === undefined || (typeof value.pollAfterMs === "number" && Number.isFinite(value.pollAfterMs)))
    && (value.data === undefined || validOpaqueJson(value.data));
}

/** Pi 1.0.0 records codemode's nested tool calls on the enclosing tool result. */
function validNestedCalls(value: unknown): boolean {
  return isRecord(value)
    && exactKeys(value, ["calls", "complete"])
    && typeof value.complete === "boolean"
    && Array.isArray(value.calls) && value.calls.length <= MAX_JSON_ARRAY
    && value.calls.every((call) => isRecord(call)
      && exactKeys(call, ["id", "name", "arguments", "argumentsBytes", "status", "durationMs", "error"], ["id", "name", "status"])
      && boundedString(call.id) && boundedString(call.name)
      && (call.status === "ok" || call.status === "error" || call.status === "unfinished")
      && (call.arguments === undefined || (isRecord(call.arguments) && validOpaqueJson(call.arguments)))
      && (call.argumentsBytes === undefined || (typeof call.argumentsBytes === "number" && Number.isFinite(call.argumentsBytes)))
      && (call.durationMs === undefined || (typeof call.durationMs === "number" && Number.isFinite(call.durationMs)))
      && (call.error === undefined || boundedString(call.error)));
}

/** Pi 1.0.0 transcripts carry system messages (base prompt, later section and
 * tool updates). Tool definitions stay opaque JSON; the runner never reads them. */
function validSystemMessage(value: Record<string, unknown>): boolean {
  const sections = value.sections;
  return exactKeys(value, ["role", "content", "sections", "toolsAdded", "toolsRemoved", "timestamp"], ["role", "content", "timestamp"])
    && validContent(value.content, "system")
    && (sections === undefined || (isRecord(sections) && Object.keys(sections).length <= MAX_JSON_KEYS
      && Object.keys(sections).every((key) => boundedString(key) && (sections[key] === null || boundedString(sections[key])))))
    && (value.toolsAdded === undefined || (Array.isArray(value.toolsAdded) && value.toolsAdded.length <= MAX_JSON_ARRAY
      && value.toolsAdded.every((tool) => isRecord(tool) && boundedString(tool.name) && validOpaqueJson(tool))))
    && (value.toolsRemoved === undefined || (Array.isArray(value.toolsRemoved) && value.toolsRemoved.length <= MAX_JSON_ARRAY
      && value.toolsRemoved.every((tool) => isRecord(tool) && exactKeys(tool, ["name"]) && boundedString(tool.name))))
    && typeof value.timestamp === "number" && Number.isFinite(value.timestamp);
}

function validMessage(value: unknown): boolean {
  if (!isRecord(value) || typeof value.role !== "string") return false;
  if (value.role === "system") return validSystemMessage(value);
  if (value.role === "user") {
    return exactKeys(value, ["role", "content", "timestamp"])
      && validContent(value.content, "user")
      && typeof value.timestamp === "number" && Number.isFinite(value.timestamp);
  }
  if (value.role === "assistant") {
    // `rawStopReason` and `deferred` entered the schema in Pi 0.84.x
    // (rawStopReason observed on the live RPC wire; promotion run
    // 31352831520 degraded every 0.84 child dispatch on it).
    // `providerThinkingLevel`, `thinkingLevel` and `endTurn` entered in Pi 1.0.0.
    // Pi 1.1.0 adds monotonic execution timing to final assistant messages.
    return exactKeys(value,
      ["role", "content", "api", "provider", "model", "responseModel", "responseId", "providerThinkingLevel", "thinkingLevel", "diagnostics", "usage", "stopReason", "errorMessage", "rawStopReason", "deferred", "endTurn", "timestamp", "durationMs"],
      ["role", "content", "api", "provider", "model", "usage", "stopReason", "timestamp"])
      && validContent(value.content, "assistant")
      && ["api", "provider", "model", "stopReason"].every((key) => typeof value[key] === "string")
      && (value.responseModel === undefined || boundedString(value.responseModel))
      && (value.responseId === undefined || boundedString(value.responseId))
      && (value.errorMessage === undefined || boundedString(value.errorMessage))
      && (value.rawStopReason === undefined || boundedString(value.rawStopReason))
      && (value.providerThinkingLevel === undefined || boundedString(value.providerThinkingLevel))
      && (value.thinkingLevel === undefined || boundedString(value.thinkingLevel))
      && (value.endTurn === undefined || typeof value.endTurn === "boolean")
      && (value.durationMs === undefined || (typeof value.durationMs === "number" && Number.isFinite(value.durationMs) && value.durationMs >= 0))
      && (value.deferred === undefined || validDeferredHandle(value.deferred))
      && (value.diagnostics === undefined || (Array.isArray(value.diagnostics) && value.diagnostics.length <= MAX_JSON_ARRAY && value.diagnostics.every(validDiagnostic)))
      && validUsage(value.usage)
      && typeof value.timestamp === "number" && Number.isFinite(value.timestamp);
  }
  if (value.role === "toolResult") {
    // `usage` (tool-execution usage) entered the toolResult schema in Pi 0.84.x;
    // `nestedCalls` (codemode's nested tool calls) in Pi 1.0.0; `durationMs` in 1.1.0.
    return exactKeys(value,
      ["role", "toolCallId", "toolName", "content", "details", "isError", "usage", "nestedCalls", "timestamp", "durationMs"],
      ["role", "toolCallId", "toolName", "content", "isError", "timestamp"])
      && typeof value.toolCallId === "string"
      && typeof value.toolName === "string"
      && validContent(value.content, "toolResult")
      && (value.details === undefined || validOpaqueJson(value.details))
      && (value.usage === undefined || validUsage(value.usage))
      && (value.nestedCalls === undefined || validNestedCalls(value.nestedCalls))
      && (value.durationMs === undefined || (typeof value.durationMs === "number" && Number.isFinite(value.durationMs) && value.durationMs >= 0))
      && typeof value.isError === "boolean"
      && typeof value.timestamp === "number" && Number.isFinite(value.timestamp);
  }
  return false;
}

function invalidProtocol(): never {
  throw new Error("Pi child JSONL schema is invalid.");
}

function validPartialAssistantMessage(value: unknown): boolean {
  if (!isRecord(value) || value.role !== "assistant" || !Array.isArray(value.content)
    || value.content.length > MAX_JSON_ARRAY) return false;
  const normalized: unknown[] = [];
  for (const block of value.content) {
    if (isRecord(block) && (block.type === "text" || block.type === "thinking")
      && Object.prototype.hasOwnProperty.call(block, "index")) {
      const allowed = block.type === "text"
        ? ["type", "text", "textSignature", "index"]
        : ["type", "thinking", "thinkingSignature", "redacted", "index"];
      const required = block.type === "text" ? ["type", "text", "index"] : ["type", "thinking", "index"];
      if (!exactKeys(block, allowed, required)
        || !Number.isSafeInteger(block.index) || (block.index as number) < 0) return false;
      const { index: _index, ...withoutIndex } = block;
      if (!validContentBlock(withoutIndex, "assistant")) return false;
      normalized.push(withoutIndex);
      continue;
    }
    if (!isRecord(block) || block.type !== "toolCall"
      || !["partialArgs", "streamIndex", "partialJson", "index"]
        .some((key) => Object.prototype.hasOwnProperty.call(block, key))) {
      if (!validContentBlock(block, "assistant")) return false;
      normalized.push(block);
      continue;
    }
    if (!exactKeys(block, ["type", "id", "name", "arguments", "thoughtSignature", "partialArgs", "streamIndex", "partialJson", "index"],
      ["type", "id", "name", "arguments"])
      || !["partialArgs", "streamIndex", "partialJson", "index"].some((key) => Object.prototype.hasOwnProperty.call(block, key))
      || !boundedString(block.id) || !boundedString(block.name) || !validOpaqueJson(block.arguments)
      || (block.partialArgs !== undefined && !boundedString(block.partialArgs))
      || (block.partialJson !== undefined && !boundedString(block.partialJson))
      || (block.streamIndex !== undefined && (!Number.isSafeInteger(block.streamIndex) || (block.streamIndex as number) < 0))
      || (block.index !== undefined && (!Number.isSafeInteger(block.index) || (block.index as number) < 0))
      || (block.thoughtSignature !== undefined && !boundedString(block.thoughtSignature))) return false;
    normalized.push({
      type: block.type, id: block.id, name: block.name, arguments: block.arguments,
      ...(block.thoughtSignature === undefined ? {} : { thoughtSignature: block.thoughtSignature }),
    });
  }
  return validMessage({ ...value, content: normalized });
}

function validAssistantEvent(value: unknown): boolean {
  if (!isRecord(value) || typeof value.type !== "string") return false;
  // Pi ≤0.80.10 attaches the accumulating `partial` message to every streaming
  // event; Pi ≥0.84.0 strips it on the RPC wire (delta-only, pi#7290). Both
  // window shapes validate strictly: when `partial` is present it must be a
  // valid partial assistant message, and the key set stays exact either way.
  const exactWithOptionalPartial = (base: readonly string[]) => ("partial" in value
    ? exactKeys(value, [...base, "partial"]) && validPartialAssistantMessage(value.partial)
    : exactKeys(value, base));
  const contentIndex = () => Number.isSafeInteger(value.contentIndex) && (value.contentIndex as number) >= 0;
  switch (value.type) {
    case "start":
      return exactWithOptionalPartial(["type"]);
    case "text_start":
    case "thinking_start":
      return exactWithOptionalPartial(["type", "contentIndex"]) && contentIndex();
    case "toolcall_start":
      // Pi 1.0.0's JSON wire names the call (`id` + `toolName`) in place of the partial.
      return ("id" in value || "toolName" in value
        ? exactKeys(value, ["type", "contentIndex", "id", "toolName"])
          && boundedString(value.id) && boundedString(value.toolName)
        : exactWithOptionalPartial(["type", "contentIndex"])) && contentIndex();
    case "text_delta":
    case "thinking_delta":
    case "toolcall_delta":
      return exactWithOptionalPartial(["type", "contentIndex", "delta"])
        && contentIndex() && boundedString(value.delta);
    case "text_end":
    case "thinking_end":
      return exactWithOptionalPartial(["type", "contentIndex", "content"])
        && contentIndex() && boundedString(value.content);
    case "toolcall_end":
      return exactWithOptionalPartial(["type", "contentIndex", "toolCall"])
        && contentIndex() && validContentBlock(value.toolCall, "assistant");
    case "done":
      return exactKeys(value, ["type", "reason", "message"])
        // `deferred` entered the done reasons in Pi 1.0.0.
        && ["stop", "length", "toolUse", "deferred"].includes(value.reason as string)
        && validMessage(value.message) && (value.message as Record<string, unknown>).role === "assistant";
    case "error":
      return exactKeys(value, ["type", "reason", "error"])
        && ["aborted", "error"].includes(value.reason as string)
        && validMessage(value.error) && (value.error as Record<string, unknown>).role === "assistant";
    default:
      return false;
  }
}

export function parseChildJsonLine(line: string): ProtocolRecord {
  if (Buffer.byteLength(line, "utf8") > MAX_JSONL_LINE_BYTES) throw new Error("Pi child JSONL line exceeds protocol limit.");
  let parsed: unknown;
  try { parsed = JSON.parse(line); }
  catch { throw new Error("Pi child JSONL is malformed."); }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Pi child JSONL schema is invalid.");
  const record = parsed as ProtocolRecord;
  if (typeof record.type !== "string") throw new Error("Pi child JSONL schema is invalid.");
  switch (record.type) {
    case "response":
      if (typeof record.id !== "string" || record.command !== "prompt" || typeof record.success !== "boolean") invalidProtocol();
      if (record.success === true) {
        // Pi 1.0.0 reports how the prompt was taken: started, handled, or queued.
        const data = record.data;
        if (!exactKeys(record, ["type", "id", "command", "success", "data"], ["type", "id", "command", "success"])
          || (data !== undefined && !(isRecord(data) && exactKeys(data, ["disposition"])
            && (data.disposition === "started" || data.disposition === "handled" || data.disposition === "queued")))) invalidProtocol();
      } else if (!exactKeys(record, ["type", "id", "command", "success", "error"])
        || typeof record.error !== "string") invalidProtocol();
      break;
    case "agent_start":
    case "turn_start":
      if (!exactKeys(record, ["type"])) invalidProtocol();
      break;
    case "agent_settled":
      // Pi 1.1.0 always reports whether this agent run was aborted.
      if (!exactKeys(record, ["type", "aborted"]) || typeof record.aborted !== "boolean") invalidProtocol();
      break;
    case "agent_end":
      if (!exactKeys(record, ["type", "messages", "willRetry"])
        || !Array.isArray(record.messages) || record.messages.length > MAX_JSON_ARRAY || !record.messages.every(validMessage)
        || typeof record.willRetry !== "boolean") invalidProtocol();
      break;
    case "turn_end":
      if (!exactKeys(record, ["type", "message", "toolResults"])
        || !validMessage(record.message)
        || !Array.isArray(record.toolResults) || record.toolResults.length > MAX_JSON_ARRAY || !record.toolResults.every(validMessage)) invalidProtocol();
      break;
    case "message_start":
    case "message_end":
      // Pi 0.80.10 leaves the streaming partialArgs scratch buffer on assistant
      // toolCall blocks here, not only in message_update; the partial validator
      // normalizes those known streaming keys and re-validates strictly (#337).
      if (!exactKeys(record, ["type", "message"])
        || (!validMessage(record.message) && !validPartialAssistantMessage(record.message))) invalidProtocol();
      break;
    case "message_update":
      // Pi ≤0.80.10 carries the full accumulating `message`; Pi ≥0.84.0 sends
      // the assistant event alone (delta-only RPC, pi#7290); Pi 1.0.0 adds the
      // cumulative `usage` (modes/json-event.ts). Each key set is exact; nothing
      // else passes.
      if ("message" in record
        ? (!exactKeys(record, ["type", "message", "assistantMessageEvent"])
          || !validPartialAssistantMessage(record.message) || !validAssistantEvent(record.assistantMessageEvent))
        : "usage" in record
          ? (!exactKeys(record, ["type", "usage", "assistantMessageEvent"])
            || !validUsage(record.usage) || !validAssistantEvent(record.assistantMessageEvent))
          : (!exactKeys(record, ["type", "assistantMessageEvent"])
            || !validAssistantEvent(record.assistantMessageEvent))) invalidProtocol();
      break;
    case "tool_execution_start":
      // Pi 1.0.0 tags codemode-nested executions with their parent call.
      if (!exactKeys(record, ["type", "toolCallId", "toolName", "args", "parentToolCallId"], ["type", "toolCallId", "toolName", "args"])
        || (record.parentToolCallId !== undefined && !boundedString(record.parentToolCallId))
        || typeof record.toolCallId !== "string" || typeof record.toolName !== "string"
        || !validOpaqueJson(record.args)) invalidProtocol();
      break;
    case "tool_execution_update":
      // Pi 1.0.0 tags codemode-nested executions with their parent call.
      if (!exactKeys(record, ["type", "toolCallId", "toolName", "args", "partialResult", "parentToolCallId"], ["type", "toolCallId", "toolName", "args", "partialResult"])
        || (record.parentToolCallId !== undefined && !boundedString(record.parentToolCallId))
        || typeof record.toolCallId !== "string" || typeof record.toolName !== "string"
        || !validOpaqueJson(record.args) || !validOpaqueJson(record.partialResult)) invalidProtocol();
      break;
    case "tool_execution_end":
      // Pi 1.0.0 tags nested executions; 1.1.0 adds optional execution timing.
      if (!exactKeys(record, ["type", "toolCallId", "toolName", "result", "isError", "parentToolCallId", "durationMs"], ["type", "toolCallId", "toolName", "result", "isError"])
        || (record.parentToolCallId !== undefined && !boundedString(record.parentToolCallId))
        || (record.durationMs !== undefined && (typeof record.durationMs !== "number" || !Number.isFinite(record.durationMs) || record.durationMs < 0))
        || typeof record.toolCallId !== "string" || typeof record.toolName !== "string"
        || !validOpaqueJson(record.result) || typeof record.isError !== "boolean") invalidProtocol();
      break;
    case "extension_error":
      if (!exactKeys(record, ["type", "extensionPath", "event", "error"])
        || typeof record.extensionPath !== "string" || typeof record.event !== "string" || typeof record.error !== "string") invalidProtocol();
      break;
    case "extension_ui_request":
      if (!exactKeys(record, ["type", "id", "method", "title", "message", "timeout"])
        || typeof record.id !== "string" || record.id === "" || Buffer.byteLength(record.id, "utf8") > 256
        || record.method !== "confirm" || typeof record.title !== "string" || typeof record.message !== "string"
        || record.timeout !== CHILD_ATTESTATION_TIMEOUT_MS) invalidProtocol();
      break;
    default:
      invalidProtocol();
  }
  return record;
}

/** Fixed identifiers for the ADR-0016 credential-isolation and ADR-0017 config-projection
 * stages. These name a stage the runner itself chose to enter — they are never derived from
 * child output, error text, a filesystem path, a configuration value, or any credential value,
 * so they satisfy ADR-0016's "fixed, bounded degraded failure" while keeping an isolation
 * failure distinguishable from a child that launched and then misbehaved. */
export const CHILD_ISOLATION_FAILURE_REASONS = Object.freeze([
  "isolation-setup",
  "isolation-cleanup",
  "isolation-config",
  // #455: the loopback inference broker could not be bound, or the parent could not establish a
  // real upstream endpoint + credential to broker to. Fixed identifier, no operator material.
  "isolation-broker",
] as const);
export type ChildIsolationFailureReason = typeof CHILD_ISOLATION_FAILURE_REASONS[number];

/** `detail`, only when it is a recognized WindowsSupervisorRefusalReason or
 * ChildIsolationFailureReason, is appended as a stable short identifier to the diagnostic —
 * anything else (arbitrary error text, provider material, etc.) is silently dropped, never
 * interpolated or leaked. This keeps a containment refusal's or credential-isolation stage's
 * cause observable without widening this channel unsafely. */
export function childFailure(detail?: unknown): ChildResult {
  const allowlisted = typeof detail === "string"
    && ((WINDOWS_SUPERVISOR_REFUSAL_REASONS as readonly string[]).includes(detail)
      || (CHILD_ISOLATION_FAILURE_REASONS as readonly string[]).includes(detail));
  const reason = allowlisted
    ? detail as WindowsSupervisorRefusalReason | ChildIsolationFailureReason
    : undefined;
  return Object.freeze({
    terminal: "degraded",
    diagnostic: reason === undefined
      ? "Pi child isolation failed safely; no inline promotion is available; run /ca-doctor."
      : `Pi child isolation failed safely (${reason}); no inline promotion is available; run /ca-doctor.`,
  });
}

function assistantText(message: unknown, containsSensitiveValue: (text: string) => boolean): string | undefined {
  if (!validMessage(message)) return undefined;
  const record = message as { role: string; content: unknown[] };
  if (record.role !== "assistant") return undefined;
  const text = record.content.flatMap((item) => {
    if (item === null || typeof item !== "object" || Array.isArray(item)) return [];
    const block = item as Record<string, unknown>;
    return block.type === "text" && typeof block.text === "string" ? [block.text] : [];
  }).join("");
  const trimmed = text.trim();
  if (trimmed === "" || Buffer.byteLength(text, "utf8") > MAX_OUTPUT_BYTES) return undefined;
  if (containsSensitiveValue(text)) return undefined;
  let report: unknown;
  try { report = JSON.parse(trimmed); }
  catch { /* Diagnostics outside the role protocol still use ordinary text redaction. */ }
  let safe: string;
  if (report !== null && typeof report === "object" && !Array.isArray(report)
    && Object.keys(report).length === 2 && "state" in report && "summary" in report
    && typeof report.summary === "string" && ROLE_JUDGMENT_STATES.some((state) => state === report.state)) {
    // Compare the decoded field too, since JSON can escape an exact operator value.
    if (containsSensitiveValue(report.summary)) return undefined;
    safe = JSON.stringify({ state: report.state, summary: safeDiagnostic(report.summary, MAX_OUTPUT_BYTES) });
  } else {
    safe = safeDiagnostic(text, MAX_OUTPUT_BYTES);
    // Diagnostic normalization cannot turn a malformed object into a role report.
    if (report === undefined && safe.startsWith("{") && safe !== trimmed) return undefined;
  }
  return safe === "" || Buffer.byteLength(safe, "utf8") > MAX_OUTPUT_BYTES ? undefined : safe;
}

function successfulFinalAssistant(
  message: unknown,
  launch: ChildLaunchInput,
  containsSensitiveValue: (text: string) => boolean,
): string | undefined {
  if (!validMessage(message)) return undefined;
  const assistant = message as Record<string, unknown>;
  if (assistant.role !== "assistant"
    || assistant.provider !== launch.provider
    || assistant.model !== launch.model
    || assistant.stopReason !== "stop"
    || Object.prototype.hasOwnProperty.call(assistant, "errorMessage")) return undefined;
  return assistantText(message, containsSensitiveValue);
}

export async function runPiChild(
  request: PiChildRequest,
  signal: AbortSignal,
): Promise<ChildResult> {
  if (signal.aborted) return childFailure();
  let launch: ChildLaunchInput;
  try {
    launch = await validateChildLaunch(request);
    if (Buffer.byteLength(request.task, "utf8") > MAX_TASK_BYTES) return childFailure();
  } catch {
    return childFailure();
  }
  if (signal.aborted) return childFailure();
  const correlationId = randomUUID();
  const nonce = randomBytes(16).toString("hex");
  const challenge = randomBytes(16).toString("hex");
  let records: string;
  try { records = encodeChildInput(request.task, correlationId, nonce, challenge); }
  catch { return childFailure(); }
  const [handshakeRecord, taskRecord] = records.trimEnd().split("\n");
  if (handshakeRecord === undefined || taskRecord === undefined) return childFailure();
  if (signal.aborted) return childFailure();

  const startedAt = Date.now();
  // #455: the loopback broker binds BEFORE the environment is prepared, because the child's
  // projected provider configuration names its endpoint and carries its token. It refuses
  // until `authorize` attaches the real upstream, so the window between bind and authorize is
  // fail-closed rather than open.
  let broker;
  let delegation: ParentDelegationChannel | undefined;
  try {
    broker = await startInferenceBroker({ nonce });
  } catch {
    return childFailure("isolation-broker");
  }
  let brokerClosed = false;
  const closeBroker = async (): Promise<void> => {
    if (brokerClosed) return;
    brokerClosed = true;
    await broker.close().catch(() => undefined);
  };
  let preparedEnvironment;
  try {
    preparedEnvironment = await prepareChildEnvironment({
      platform: request.platform ?? process.platform,
      parent: request.parentEnv ?? process.env,
      provider: launch.provider,
    }, { baseUrl: broker.baseUrl, token: broker.token });
    const sensitiveEnvironment = preparedEnvironment;
    broker.authorize({
      nonce,
      baseUrl: preparedEnvironment.upstream.baseUrl,
      credential: preparedEnvironment.upstream.credential,
      headers: preparedEnvironment.upstream.headers,
      // The same predicate that suppresses a child echoing operator material through its final
      // assistant message now also guards the broker's response path, so the two halves of the
      // child boundary cannot drift apart.
      containsSensitiveValue: (text) => sensitiveEnvironment.containsSensitiveValue(text)
        || (delegation !== undefined && text.includes(delegation.token)),
    });
  } catch (error) {
    // ADR-0017: a selected-provider record that cannot be projected credential-blind refuses
    // the launch outright. Falling back to Pi's built-in catalog is the defect itself — it
    // sends the operator's key to an endpoint they never configured. #455 adds the broker
    // authority stage: no real upstream, no launch — never a credential back in the child.
    if (preparedEnvironment !== undefined) await preparedEnvironment.cleanup().catch(() => undefined);
    await closeBroker();
    if (error instanceof ChildConfigProjectionError) return childFailure("isolation-config");
    if (error instanceof ChildBrokerAuthorityError || error instanceof InferenceBrokerError) return childFailure("isolation-broker");
    return childFailure("isolation-setup");
  }
  // Cleanup of the private isolation root is idempotent and runs at most once. Every ordinary
  // exit routes through `withEnvironmentCleanup`, so an unprovable cleanup still degrades the
  // RESULT; the `finally` below is the structural backstop for the one case a returning path
  // cannot cover - an unexpected throw between a successful prepare and the final return.
  let environmentCleanupStarted = false;
  const cleanupEnvironment = async (): Promise<boolean> => {
    if (environmentCleanupStarted) return true;
    environmentCleanupStarted = true;
    try {
      await preparedEnvironment.cleanup();
      return true;
    } catch {
      return false;
    }
  };
  let delegationCleanup: Promise<boolean> | undefined;
  let retired = false;
  const retireDelegation = (): void => {
    if (retired) return;
    retired = true;
    delegation?.revoke();
  };
  const closeDelegation = (): Promise<boolean> => delegationCleanup ??= (async () => {
    try { retireDelegation(); await delegation?.close(); return true; } catch { return false; }
  })();
  const withEnvironmentCleanup = async (result: ChildResult): Promise<ChildResult> => {
    const delegationClosed = await closeDelegation();
    const environmentClosed = await cleanupEnvironment();
    // A cleanup failure cannot retract a report already observed after the
    // complete protocol. Keep only its bounded, secret-checked text; the run
    // remains degraded and this creates no workflow registration or authority.
    const observedResult = !delegationClosed || !environmentClosed
      ? { ...childFailure("isolation-cleanup"), ...(result.terminal === "completed" && result.output !== undefined ? { output: result.output } : {}) }
      : result;
    const summary = delegation?.summary?.();
    return summary === undefined ? observedResult : { ...observedResult, delegation: summary };
  };
  try {
    if (signal.aborted) return await withEnvironmentCleanup(childFailure());
    if (request.openDelegation !== undefined) {
      if (launch.launchKind === "internal-compaction") return await withEnvironmentCleanup(childFailure());
      try { delegation = await request.openDelegation(nonce, signal); }
      catch { return await withEnvironmentCleanup(childFailure()); }
      if (signal.aborted) return await withEnvironmentCleanup(childFailure());
    }
    const bootstrap = encodeBootstrapEnvelope({ nonce, ...(delegation === undefined ? {} : {
      delegation: { endpoint: delegation.endpoint, token: delegation.token },
    }) });
    let child;
    try {
      child = await spawnProcessTree(launch.nodePath, buildChildArgv(launch), {
        cwd: launch.cwd,
        env: preparedEnvironment.env,
        stdio: ["pipe", "pipe", "pipe", "pipe"],
      });
    } catch (error) {
      return await withEnvironmentCleanup(childFailure(error instanceof Error ? windowsRefusalReasonFromMessage(error.message) : undefined));
    }
    const cleanup = createProcessTreeCleanup(child);
    // Process exit can precede pipe closure and cleanup by an arbitrary interval.
    child.once("exit", retireDelegation);
    child.once("close", retireDelegation);
    let abortedDuringReadiness: boolean = signal.aborted;
    let cancellationCleanup: Promise<unknown> | undefined;
    const readinessAbort = () => {
      abortedDuringReadiness = true;
      retireDelegation();
      cancellationCleanup ??= cleanup.terminate("cancelled");
    };
    if (!abortedDuringReadiness) signal.addEventListener("abort", readinessAbort, { once: true });
    const containmentReady = await cleanup.ready();
    signal.removeEventListener("abort", readinessAbort);
    if (abortedDuringReadiness || signal.aborted) {
      retireDelegation();
      cancellationCleanup ??= cleanup.terminate("cancelled");
      await cancellationCleanup;
      return await withEnvironmentCleanup(childFailure());
    }
    if (!containmentReady) {
      retireDelegation();
      await cleanup.terminate("startup_failure");
      return await withEnvironmentCleanup(childFailure());
    }

    const result = await new Promise<ChildResult>((resolveResult) => {
      let phase: "await-attestation" | "await-handshake" | "await-task-ack" | "await-agent-start" | "in-task" | "await-settled" | "complete" = "await-attestation";
      let failed = false;
      let stdoutBytes = 0;
      let stderrBytes = 0;
      let lastExitCode: number | undefined;
      let pending = "";
      let output: string | undefined;
      // Best-effort observability metrics attached only to a successful completion. A degraded
      // result carries no metrics or stderr head at all — it stays a fixed diagnostic-only shape
      // (see "returns the same fixed degraded result for every isolated-runner failure branch"),
      // varying only in its diagnostic string, and only by an allowlisted refusal reason code
      // (childFailure's WINDOWS_SUPERVISOR_REFUSAL_REASONS check), never by raw error content or
      // byte counts. The dispatch-layer audit measures its own duration around the runChild call
      // for degraded outcomes instead.
      const metrics = () => ({
        durationMs: Date.now() - startedAt,
        stdoutBytes,
        stderrBytes,
        ...(lastExitCode === undefined ? {} : { exitCode: lastExitCode }),
      });
      const stdoutDecoder = new StringDecoder("utf8");
      let stdoutDecoderEnded = false;
      const expectedAttestation = childAttestationDigest({
        nonce,
        challenge,
        cwd: launch.cwd,
        provider: launch.provider,
        model: launch.model,
        tools: launch.tools,
        projectTrusted: false,
        mode: "rpc",
      });
      let settled = false;
      let timer: NodeJS.Timeout | undefined;
      const settle = (value: ChildResult) => {
        if (settled) return;
        settled = true;
        if (timer !== undefined) clearTimeout(timer);
        signal.removeEventListener("abort", abort);
        resolveResult(value);
      };
      const finishFailure = (reason: ProcessTreeCleanupReason = "protocol_error") => {
        if (failed || settled) return;
        failed = true;
        retireDelegation();
        try { child.stdin.end(); } catch { /* process already closed */ }
        void cleanup.terminate(reason).then(
          () => settle(childFailure()),
          () => settle(childFailure()),
        );
      };
      const abort = () => finishFailure("cancelled");
      signal.addEventListener("abort", abort, { once: true });
      if (signal.aborted) {
        finishFailure("cancelled");
        return;
      }
      child.stdin.on("error", () => finishFailure("protocol_error"));
      const capability = child.stdio[3];
      if (!isCapabilityPipe(capability)) {
        finishFailure("startup_failure");
      } else {
        capability.on("error", () => finishFailure("startup_failure"));
        if (capability.destroyed === true || capability.writable === false) finishFailure("startup_failure");
        else {
          try { capability.end(bootstrap, "utf8"); }
          catch { finishFailure("startup_failure"); }
        }
      }
      const writeInput = (record: string) => {
        if (failed || child.stdin.destroyed || !child.stdin.writable) { finishFailure("protocol_error"); return; }
        try { child.stdin.write(record + "\n", "utf8", (error) => { if (error !== null && error !== undefined) finishFailure("protocol_error"); }); }
        catch { finishFailure("protocol_error"); }
      };
      const endInput = () => {
        if (child.stdin.destroyed) return;
        try { child.stdin.end(); }
        catch { finishFailure("protocol_error"); }
      };
      const processLine = (line: string) => {
        if (line === "" || failed) return;
        let record: ProtocolRecord;
        try { record = parseChildJsonLine(line); }
        catch { finishFailure("protocol_error"); return; }
        if (record.type === "extension_ui_request") {
          if (phase !== "await-attestation"
            || record.title !== CHILD_ATTESTATION_TITLE
            || record.message !== expectedAttestation
            || record.timeout !== CHILD_ATTESTATION_TIMEOUT_MS) { finishFailure("protocol_error"); return; }
          phase = "await-handshake";
          writeInput(rpcConfirmation(record.id as string));
        } else if (record.type === "response" && record.command === "prompt") {
          if (phase === "await-handshake") {
            if (record.id !== `${correlationId}-handshake` || record.success !== true) { finishFailure("protocol_error"); return; }
            if (delegation !== undefined) {
              try {
                if (retired || !delegation.activate()) { finishFailure("protocol_error"); return; }
              } catch { finishFailure("protocol_error"); return; }
            }
            phase = "await-task-ack";
            writeInput(taskRecord);
          } else if (phase === "await-task-ack") {
            if (record.id !== correlationId || record.success !== true) { finishFailure("protocol_error"); return; }
            phase = "await-agent-start";
          } else {
            finishFailure("protocol_error");
          }
        } else if (record.type === "extension_error") {
          finishFailure("protocol_error");
        } else if (phase === "await-agent-start") {
          if (record.type !== "agent_start") { finishFailure("protocol_error"); return; }
          phase = "in-task";
        } else if (phase === "in-task") {
          if (record.type === "agent_end") {
            const messages = record.messages as unknown[];
            const finalAssistant = [...messages].reverse().find((message) => isRecord(message) && message.role === "assistant");
            const finalOutput = successfulFinalAssistant(finalAssistant, launch, (text) => preparedEnvironment.containsSensitiveValue(text)
              || (delegation !== undefined && text.includes(delegation.token)));
            if (record.willRetry !== false || finalOutput === undefined) { finishFailure("protocol_error"); return; }
            output = finalOutput;
            phase = "await-settled";
          } else if (["agent_start", "agent_settled", "response"].includes(record.type)) {
            finishFailure("protocol_error");
          }
        } else if (record.type === "agent_settled") {
          if (phase !== "await-settled") { finishFailure("protocol_error"); return; }
          if (record.aborted === true) { finishFailure("cancelled"); return; }
          phase = "complete";
          retireDelegation();
          endInput();
        } else {
          finishFailure("protocol_error");
        }
      };
      child.stdout.on("data", (chunk: Buffer | string) => {
        const raw = typeof chunk === "string" ? Buffer.from(chunk, "utf8") : chunk;
        stdoutBytes += raw.byteLength;
        if (stdoutBytes > MAX_STDOUT_BYTES) { finishFailure("protocol_overflow"); return; }
        const value = stdoutDecoder.write(raw);
        pending += value;
        let newline = pending.indexOf("\n");
        while (newline >= 0) {
          processLine(pending.slice(0, newline));
          pending = pending.slice(newline + 1);
          newline = pending.indexOf("\n");
        }
        if (Buffer.byteLength(pending, "utf8") > MAX_JSONL_LINE_BYTES) finishFailure("protocol_overflow");
      });
      child.stderr.on("data", (chunk: Buffer | string) => {
        const raw = typeof chunk === "string" ? Buffer.from(chunk, "utf8") : chunk;
        stderrBytes += raw.byteLength;
        if (stderrBytes > MAX_STDERR_BYTES) finishFailure("protocol_overflow");
      });
      child.on("error", () => finishFailure("startup_failure"));
      timer = setTimeout(() => finishFailure("timeout"), Math.max(1, request.timeoutMs ?? 120_000));
      const handleClose = (code: number | null) => {
        retireDelegation();
        if (code !== null) lastExitCode = code;
        if (!stdoutDecoderEnded) {
          stdoutDecoderEnded = true;
          pending += stdoutDecoder.end();
        }
        if (pending !== "") processLine(pending);
        if (settled) return;
        if (failed || phase !== "complete" || code !== 0) {
          finishFailure("protocol_error");
          return;
        }
        void cleanup.terminate("parent_shutdown").then((cleanupResult) => {
          if (!cleanupResult.verified) settle(childFailure());
          else settle(Object.freeze({ terminal: "completed", pid: child.pid, correlationId, ...metrics(), ...(output === undefined ? {} : { output }) }));
        }, () => settle(childFailure()));
      };
      // The token dies with the child, not merely with the parent's `finally`: the instant the
      // process is gone the broker refuses it, so a token captured from this child is useless
      // even in the window before the listener is torn down.
      child.on("close", () => broker.revoke());
      child.on("close", handleClose);
      if ((child.exitCode !== undefined && child.exitCode !== null)
        || (child.signalCode !== undefined && child.signalCode !== null)) {
        queueMicrotask(() => handleClose(child.exitCode));
      }
      if (!failed) writeInput(handshakeRecord);
    });
    return await withEnvironmentCleanup(result);
  } finally {
    // Unreachable by construction rather than by audit of every return path: a throw anywhere
    // after a successful prepare (inside the Promise executor, the attestation digest, listener
    // installation, stdin writes) must never leave the private isolation root - which holds the
    // child's live broker token - on disk, and must never leave the loopback listener bound
    // after its child is gone. Both cleanups are idempotent, so neither double-runs behind an
    // ordinary return.
    try {
      await closeDelegation();
    } finally {
      await cleanupEnvironment();
      await closeBroker();
    }
  }
}
