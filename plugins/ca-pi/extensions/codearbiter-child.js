// <define:__CODEARBITER_PI_TOOL_CLASSES__>
var define_CODEARBITER_PI_TOOL_CLASSES_default = { bash: "EXEC", write: "WRITE", edit: "EDIT", read: "READ" };

// src/child-extension.ts
import { createReadStream } from "node:fs";
import { readFile as readFile2, realpath as realpath4 } from "node:fs/promises";
import { dirname as dirname3, resolve as resolve5 } from "node:path";
import { fileURLToPath as fileURLToPath2 } from "node:url";

// src/attestation.ts
import { createHash } from "node:crypto";
var CHILD_ATTESTATION_DOMAIN = "ca-pi-child-attestation-v1";
var CHILD_ATTESTATION_TITLE = "codeArbiter isolated child readiness";
var CHILD_ATTESTATION_TIMEOUT_MS = 5e3;
function childAttestationDigest(input) {
  return createHash("sha256").update(JSON.stringify([
    CHILD_ATTESTATION_DOMAIN,
    input.nonce,
    input.challenge,
    input.cwd,
    input.provider,
    input.model,
    [...input.tools].sort(),
    input.projectTrusted,
    input.mode
  ]), "utf8").digest("hex");
}

// src/bridge.ts
import { spawn, spawnSync } from "node:child_process";
import { createHash as createHash2, randomUUID } from "node:crypto";
import { accessSync, constants, realpathSync, statSync } from "node:fs";
import { realpath as realpath2 } from "node:fs/promises";
import { isAbsolute, posix as posix2, win32 as win322 } from "node:path";

// src/audit-sink.ts
import { constants as fsConstants } from "node:fs";
import { lstat, open, realpath } from "node:fs/promises";
import { relative, resolve as resolve2 } from "node:path";

// src/path-boundary.ts
import { posix, resolve, win32 } from "node:path";
function flavorForPlatform(platform) {
  return platform === "win32" ? "win32" : "posix";
}
function pathApiFor(flavor) {
  return flavor === "win32" ? win32 : posix;
}
function lexicallyInside(path, root, flavor = flavorForPlatform(process.platform)) {
  const pathApi = pathApiFor(flavor);
  const suffix = pathApi.relative(root, path);
  return suffix === "" || !suffix.startsWith("..") && !pathApi.isAbsolute(suffix);
}

// src/audit-sink.ts
var AUDIT_LOG_NAME = "gate-events.log";
var AUDIT_STATE_DIRECTORY = ".codearbiter";
var MAX_AUDIT_LINE_BYTES = 2048;
function exactAuditStats(value) {
  const size = Number(value.size);
  const nlink = Number(value.nlink);
  if (!Number.isSafeInteger(size) || !Number.isSafeInteger(nlink)) throw new Error("unsafe audit metadata");
  return {
    dev: value.dev,
    ino: value.ino,
    size,
    nlink,
    isDirectory: () => value.isDirectory(),
    isFile: () => value.isFile(),
    isSymbolicLink: () => value.isSymbolicLink()
  };
}
var NODE_AUDIT_SINK_IO = Object.freeze({
  realpath,
  lstat: async (path) => exactAuditStats(await lstat(path, { bigint: true })),
  open: async (path, flags, mode) => {
    const handle = await open(path, flags, mode);
    return {
      stat: async () => exactAuditStats(await handle.stat({ bigint: true })),
      appendFile: async (data, options) => await handle.appendFile(data, options),
      sync: async () => await handle.sync(),
      close: async () => await handle.close()
    };
  }
});
function sameIdentity(left, right) {
  const exact = (value) => typeof value === "bigint" ? value >= 0n : Number.isSafeInteger(value) && value >= 0;
  return exact(left) && exact(right) && BigInt(left) === BigInt(right);
}
function sameAuditFile(left, right) {
  return left.isFile() && right.isFile() && !left.isSymbolicLink() && !right.isSymbolicLink() && left.nlink === 1 && right.nlink === 1 && sameIdentity(left.dev, right.dev) && sameIdentity(left.ino, right.ino);
}
function sameAuditDirectory(left, right) {
  return left.isDirectory() && right.isDirectory() && !left.isSymbolicLink() && !right.isSymbolicLink() && sameIdentity(left.dev, right.dev) && sameIdentity(left.ino, right.ino);
}
async function openedAuditTarget(target, io) {
  const noFollow = typeof fsConstants.O_NOFOLLOW === "number" ? fsConstants.O_NOFOLLOW : 0;
  const existingFlags = fsConstants.O_WRONLY | fsConstants.O_APPEND | noFollow;
  const createFlags = existingFlags | fsConstants.O_CREAT | fsConstants.O_EXCL;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    let expected;
    try {
      expected = await io.lstat(target);
      if (!expected.isFile() || expected.isSymbolicLink() || expected.nlink !== 1) return void 0;
    } catch (error) {
      if (error.code !== "ENOENT") return void 0;
    }
    let handle;
    try {
      handle = await io.open(target, expected === void 0 ? createFlags : existingFlags, 384);
    } catch (error) {
      if (expected === void 0 && error.code === "EEXIST" && attempt === 0) continue;
      return void 0;
    }
    try {
      const opened = await handle.stat();
      const pathname = await io.lstat(target);
      if (!sameAuditFile(opened, pathname) || expected !== void 0 && !sameAuditFile(opened, expected)) {
        await handle.close();
        return void 0;
      }
      return Object.freeze({ handle, identity: opened });
    } catch {
      try {
        await handle.close();
      } catch {
      }
      return void 0;
    }
  }
  return void 0;
}
async function appendAuditLineWithIo(cwd, line, io) {
  try {
    if (Buffer.byteLength(line, "utf8") > MAX_AUDIT_LINE_BYTES || !line.endsWith("\n") || line.slice(0, -1).includes("\n")) return false;
    const root = await io.realpath(cwd);
    const statePath = resolve2(root, AUDIT_STATE_DIRECTORY);
    const stateInfo = await io.lstat(statePath);
    if (!stateInfo.isDirectory() || stateInfo.isSymbolicLink()) return false;
    const state = await io.realpath(statePath);
    const stateRelative = relative(root, state);
    if (stateRelative === "" || !lexicallyInside(state, root) || resolve2(root, stateRelative) !== state) return false;
    const stateIdentity = await io.lstat(state);
    if (!sameAuditDirectory(stateInfo, stateIdentity)) return false;
    const stateIsCurrent = async () => {
      try {
        return await io.realpath(statePath) === state && sameAuditDirectory(stateIdentity, await io.lstat(statePath));
      } catch {
        return false;
      }
    };
    if (!await stateIsCurrent()) return false;
    const target = resolve2(state, AUDIT_LOG_NAME);
    const opened = await openedAuditTarget(target, io);
    if (opened === void 0) return false;
    const { handle, identity: identity2 } = opened;
    try {
      const before = await handle.stat();
      const beforePath = await io.lstat(target);
      if (!sameAuditFile(identity2, before) || !sameAuditFile(before, beforePath) || !await stateIsCurrent()) return false;
      await handle.appendFile(line, { encoding: "utf8" });
      await handle.sync();
      const after = await handle.stat();
      const afterPath = await io.lstat(target);
      if (!sameAuditFile(before, after) || !sameAuditFile(after, afterPath) || after.size < before.size + Buffer.byteLength(line, "utf8") || !await stateIsCurrent()) return false;
    } finally {
      await handle.close();
    }
    return true;
  } catch {
    return false;
  }
}
async function appendAuditLine(cwd, line) {
  return await appendAuditLineWithIo(cwd, line, NODE_AUDIT_SINK_IO);
}

// src/redaction.ts
import { randomBytes } from "node:crypto";

// ../../ca/tools/redactor.ts
var SECRET_LINE = new RegExp(
  [
    "api[_-]?key",
    "token",
    "secret",
    "password",
    "BEGIN.*PRIVATE",
    "sk-ant",
    "sk-proj-[A-Za-z0-9_-]{8}",
    "AKIA[0-9A-Z]{16}",
    "ghp_[A-Za-z0-9]{36}",
    "glpat-[A-Za-z0-9_-]{8}",
    // basic auth in a URL: scheme://user:secret@host - the colon-and-at shape,
    // not any "@", so `https://example.com/@scope/pkg` is untouched.
    // NOTE the doubled backslashes: these are JS STRING literals, and "\\s" in
    // a string is a literal "s". The first cut of this shipped `[^/\s:@]`,
    // which silently became `[^/s:@]` and only matched by luck.
    "https?://[^/\\s:@]+:[^/\\s@]+@",
    // a bearer credential, which is dot-segmented base64url in practice
    "Bearer\\s+[A-Za-z0-9_-]{10,}"
    // DELIBERATELY NOT ADDED: a `-u user:pass` rule for curl. `-u 1000:1000`
    // is an everyday docker/podman uid:gid pair, so the shape collides with
    // benign input. Broad is the safe direction for this redactor, but not at
    // the cost of firing on ordinary container arguments.
  ].join("|"),
  "i"
);
var PEM_BEGIN = /^-----BEGIN .*-----\s*$/;
var PEM_END = /^-----END .*-----\s*$/;
var REDACTION_MARKER = "[REDACTED \u2014 secret-pattern match removed before transmission]";
function redactSecrets(contents) {
  const lines = contents.split("\n");
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (PEM_BEGIN.test(line.trim())) {
      out.push(REDACTION_MARKER);
      i++;
      while (i < lines.length && !PEM_END.test(lines[i].trim())) i++;
      continue;
    }
    out.push(SECRET_LINE.test(line) ? REDACTION_MARKER : line);
  }
  return out.join("\n");
}

// src/redaction.ts
function redactSecrets2(value) {
  return redactSecrets(value);
}
var MIN_BENIGN_LITERAL_LENGTH = 8;
function maskBenign(value, benign) {
  const literals = [...new Set(benign)].filter((literal) => literal.length >= MIN_BENIGN_LITERAL_LENGTH).sort((a, b) => b.length - a.length);
  const identity2 = { masked: value, restore: (text) => text };
  if (literals.length === 0) return identity2;
  const nonce = randomBytes(8).toString("hex");
  const captured = [];
  let masked = value;
  for (const literal of literals) {
    const pattern = new RegExp(literal.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&"), "gu");
    masked = masked.replace(pattern, (match) => `${nonce}-${captured.push(match) - 1}`);
  }
  if (captured.length === 0) return identity2;
  const placeholder = new RegExp(`${nonce}-(\\d+)`, "gu");
  return {
    masked,
    restore: (text) => text.replace(placeholder, (whole, index) => captured[Number(index)] ?? whole)
  };
}
function safeDiagnostic(value, maxChars = 2e3, benignPaths = []) {
  const { masked, restore } = maskBenign(value, benignPaths);
  const normalized2 = restore(redactSecrets2(masked)).replace(/\r\n?/gu, "\n").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/gu, "\uFFFD").trim();
  return normalized2.length <= maxChars ? normalized2 : `${normalized2.slice(0, maxChars)}\u2026`;
}
function safeDiagnosticLine(value, limit) {
  if (limit < 1) return "";
  const text = redactSecrets2(String(value));
  let result = "";
  let offset = 0;
  for (const character of text) {
    let part = character;
    if (character === "\\") part = "\\\\";
    else if (character === "\n") part = "\\n";
    else if (character === "\r") part = "\\r";
    else if (character === "	") part = "\\t";
    else if (character === " ") {
      if (offset === 0 || offset === text.length - 1 || text[offset - 1] === " " || text[offset + 1] === " ") {
        part = "\\u0020";
      }
    } else if (/[\p{Cc}\p{Cf}\p{Cs}\p{Z}]/u.test(character)) {
      const hex = character.codePointAt(0).toString(16);
      part = "\\u" + (hex.length > 4 ? "{" + hex + "}" : hex.padStart(4, "0"));
    }
    offset += character.length;
    if (result.length + part.length > limit - Number(offset < text.length)) return result + "\u2026";
    result += part;
  }
  return result;
}
function redactJson(value, depth = 0) {
  if (depth > 32) return "[REDACTED OVERSIZE VALUE]";
  if (typeof value === "string") return safeDiagnostic(value, 16e3);
  if (Array.isArray(value)) return value.map((item) => redactJson(item, depth + 1));
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, redactJson(item, depth + 1)]));
  }
  return value;
}

// src/bridge.ts
var RESPONSE_KEYS = /* @__PURE__ */ new Set(["version", "outcome", "ruleId", "message", "context", "resultPatch", "auditCode"]);
var OUTCOMES = /* @__PURE__ */ new Set(["allow", "block", "warn", "notice"]);
var PI_MAX_HOME_CHARS = 32768;
var CONTROL_RE = /[\u0000-\u001f\u007f-\u009f]/u;
function minimalEnvironment(identities, userHome) {
  const allowed = ["SystemRoot", "WINDIR", "TEMP", "TMP"];
  const env = { PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" };
  for (const key of allowed) if (process.env[key] !== void 0) env[key] = process.env[key];
  if (identities !== void 0) {
    const pathApi = process.platform === "win32" ? win322 : posix2;
    const searchDirectories = /* @__PURE__ */ new Set([
      pathApi.dirname(identities.git),
      pathApi.dirname(identities.python)
    ]);
    const systemRoot = process.env.SystemRoot ?? process.env.WINDIR;
    if (process.platform === "win32" && systemRoot !== void 0 && win322.isAbsolute(systemRoot)) {
      searchDirectories.add(win322.join(systemRoot, "System32"));
    }
    env.PATH = [...searchDirectories].join(process.platform === "win32" ? ";" : ":");
    env.CODEARBITER_GIT_EXECUTABLE = identities.git;
    env.CODEARBITER_PYTHON_EXECUTABLE = identities.python;
  }
  if (userHome !== void 0) {
    if (process.platform === "win32") env.USERPROFILE = userHome;
    else env.HOME = userHome;
  }
  return env;
}
function canonicalExecutable(candidate, platform) {
  const pathApi = platform === "win32" ? win322 : posix2;
  if (!pathApi.isAbsolute(candidate)) return void 0;
  try {
    const canonical = realpathSync(candidate);
    if (!statSync(canonical).isFile()) return void 0;
    if (platform !== "win32") accessSync(canonical, constants.X_OK);
    return canonical;
  } catch {
    return void 0;
  }
}
async function canonicalUserHome(projectRoot, packageRoot, platform = process.platform) {
  const pathApi = platform === "win32" ? win322 : posix2;
  const candidate = platform === "win32" ? process.env.USERPROFILE : process.env.HOME;
  if (typeof candidate !== "string" || candidate.length < 1 || candidate.length > PI_MAX_HOME_CHARS || candidate !== candidate.trim() || CONTROL_RE.test(candidate) || !pathApi.isAbsolute(candidate)) return void 0;
  try {
    const canonical = await realpath2(candidate);
    if (!statSync(canonical).isDirectory() || lexicallyInside(canonical, projectRoot, flavorForPlatform(platform)) || lexicallyInside(canonical, packageRoot, flavorForPlatform(platform))) return void 0;
    return canonical;
  } catch {
    return void 0;
  }
}
function trustedPathCandidate(basename, projectCwd, platform, pathValue) {
  const pathApi = platform === "win32" ? win322 : posix2;
  const separator = platform === "win32" ? ";" : ":";
  const canonicalProject = canonicalExecutable(projectCwd, platform) ?? (() => {
    try {
      return realpathSync(projectCwd);
    } catch {
      return pathApi.resolve(projectCwd);
    }
  })();
  for (const rawEntry of pathValue.split(separator)) {
    const entry = rawEntry.trim();
    if (entry === "" || !pathApi.isAbsolute(entry)) continue;
    let directory;
    try {
      directory = realpathSync(entry);
    } catch {
      continue;
    }
    const candidate = canonicalExecutable(pathApi.join(directory, basename), platform);
    if (candidate !== void 0 && !lexicallyInside(candidate, canonicalProject, flavorForPlatform(platform))) return candidate;
  }
  return void 0;
}
function resolveGitExecutable(projectCwd, platform = process.platform, pathValue = process.env.PATH ?? "") {
  const name = platform === "win32" ? "git.exe" : "git";
  const executable = trustedPathCandidate(name, projectCwd, platform, pathValue);
  if (executable === void 0) {
    throw new Error("codeArbiter could not resolve an absolute trusted Git executable; run /ca-doctor.");
  }
  return executable;
}
function validResponse(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const record = value;
  if (Object.keys(record).some((key) => !RESPONSE_KEYS.has(key))) return false;
  if (record.version !== 1 || typeof record.outcome !== "string" || !OUTCOMES.has(record.outcome)) return false;
  for (const key of ["ruleId", "message", "context", "auditCode"]) {
    if (record[key] !== void 0 && typeof record[key] !== "string") return false;
  }
  return true;
}
var WINDOWS_BRIDGE_JOB = `
import ctypes as c
from ctypes import wintypes as w
import runpy, sys

class BasicLimits(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_longlong), ("PerJobUserTimeLimit", c.c_longlong),
        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", c.c_size_t),
        ("MaximumWorkingSetSize", c.c_size_t), ("ActiveProcessLimit", w.DWORD),
        ("Affinity", c.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD),
    ]

class ExtendedLimits(c.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits), ("IoInfo", c.c_ulonglong * 6),
        ("ProcessMemoryLimit", c.c_size_t), ("JobMemoryLimit", c.c_size_t),
        ("PeakProcessMemoryUsed", c.c_size_t), ("PeakJobMemoryUsed", c.c_size_t),
    ]

kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
kernel.CreateJobObjectW.restype = w.HANDLE
kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
kernel.SetInformationJobObject.restype = w.BOOL
kernel.GetCurrentProcess.restype = w.HANDLE
kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
kernel.AssignProcessToJobObject.restype = w.BOOL

job = kernel.CreateJobObjectW(None, None)
limits = ExtendedLimits()
limits.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
if not job or not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)):
    raise SystemExit(1)
if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
    raise SystemExit(1)
# The kernel closes the sole Job handle on interpreter exit, including abrupt termination.
del sys.argv[0]
runpy.run_path(sys.argv[0], run_name="__main__")
`;
var KILL_SETTLE_DEADLINE_MS = 2e3;
function killTree(child) {
  if (child.pid === void 0) return;
  if (process.platform === "win32") {
    child.kill("SIGKILL");
    return;
  }
  try {
    process.kill(-child.pid, "SIGKILL");
  } catch {
    child.kill("SIGKILL");
  }
}
var BRIDGE_CORRELATION_RE = /^[a-f0-9]{64}$/u;
function normalizedRequest(request) {
  const { correlation, ...rest } = request;
  return typeof correlation === "string" && BRIDGE_CORRELATION_RE.test(correlation) ? { ...rest, correlation } : rest;
}
function sanitizedResponse(response, request) {
  return {
    ...response,
    ...response.ruleId === void 0 ? {} : { ruleId: safeDiagnostic(response.ruleId, 100) },
    ...response.message === void 0 ? {} : { message: safeDiagnostic(response.message) },
    ...response.context === void 0 ? {} : { context: safeDiagnostic(response.context, 16e3) },
    ...response.auditCode === void 0 ? {} : { auditCode: safeDiagnostic(response.auditCode, 100) },
    ...response.resultPatch === void 0 ? {} : {
      resultPatch: request.event === "plan_file" ? response.resultPatch : redactJson(response.resultPatch)
    }
  };
}
var spawnImpl = spawn;
var BridgeClient = class {
  constructor(options) {
    this.options = options;
    this.timeoutMs = options.timeoutMs ?? 1e4;
    this.maxRequestBytes = options.maxRequestBytes ?? 262144;
    this.maxStreamBytes = options.maxStreamBytes ?? 1048576;
    this.ready = this.validatePaths();
    this.ready.catch(() => void 0);
  }
  options;
  ready;
  timeoutMs;
  maxRequestBytes;
  maxStreamBytes;
  async validatePaths() {
    if (this.options.pythonExecutable === void 0 || this.options.gitExecutable === void 0) {
      throw new Error("Python 3 or Git is unavailable");
    }
    if (!isAbsolute(this.options.pythonExecutable) || !isAbsolute(this.options.gitExecutable) || !isAbsolute(this.options.bridgeScript) || !isAbsolute(this.options.packageRoot)) {
      throw new Error("bridge paths must be absolute");
    }
    const [git, python, script, root] = await Promise.all([
      realpath2(this.options.gitExecutable),
      realpath2(this.options.pythonExecutable),
      realpath2(this.options.bridgeScript),
      realpath2(this.options.packageRoot)
    ]);
    if (canonicalExecutable(git, process.platform) === void 0 || canonicalExecutable(python, process.platform) === void 0) {
      throw new Error("bridge executable identity is invalid");
    }
    if (!lexicallyInside(script, root)) throw new Error("bridge script is outside the installed package");
    return { git, python, root, script };
  }
  failure(request, detail) {
    const category = this.options.toolClasses[request.tool ?? ""] ?? "OTHER";
    const advisory = request.event !== "tool_call" || category === "READ";
    return {
      version: 1,
      outcome: advisory ? "warn" : "block",
      ruleId: "PI-BRIDGE",
      message: `codeArbiter Pi bridge ${safeDiagnostic(detail)}; ${advisory ? "continuing advisory operation; " : "mutation blocked; "}run /ca-doctor.`,
      auditCode: advisory ? "PI_BRIDGE_WARN" : "PI_BRIDGE_BLOCK"
    };
  }
  async auditFailure(request, response, counts) {
    try {
      if (this.options.shouldAuditFailure?.(request) === false) return;
    } catch {
    }
    const line = [
      `[${(/* @__PURE__ */ new Date()).toISOString()}]`,
      "HOST: pi",
      `RULE: ${response.ruleId ?? "PI-BRIDGE"}`,
      `AUDIT: ${response.auditCode ?? "PI_BRIDGE_FAILURE"}`,
      `CORRELATION: ${request.correlation ?? randomUUID()}`,
      `REQUEST_BYTES: ${counts.request}`,
      `STDOUT_BYTES: ${counts.stdout}`,
      `STDERR_BYTES: ${counts.stderr}`
    ].join(" | ") + "\n";
    await appendAuditLine(request.cwd, line);
  }
  async failed(request, detail, counts = { request: 0, stdout: 0, stderr: 0 }) {
    const response = this.failure(request, detail);
    await this.auditFailure(request, response, counts);
    return response;
  }
  async call(rawRequest, signal) {
    const request = normalizedRequest(rawRequest);
    let paths;
    let userHome;
    try {
      paths = await this.ready;
    } catch {
      return await this.failed(request, "path validation failed");
    }
    try {
      const project = await realpath2(request.cwd);
      if (lexicallyInside(paths.git, project) || lexicallyInside(paths.python, project)) {
        return await this.failed(request, "path validation failed");
      }
      const canonicalHome = await canonicalUserHome(project, paths.root);
      if (canonicalHome === void 0) return await this.failed(request, "path validation failed");
      userHome = canonicalHome;
    } catch {
      return await this.failed(request, "path validation failed");
    }
    let body;
    try {
      body = Buffer.from(JSON.stringify(request), "utf8");
    } catch {
      return await this.failed(request, "request serialization failed");
    }
    if (body.byteLength > this.maxRequestBytes) return await this.failed(request, "request overflow", { request: body.byteLength, stdout: 0, stderr: 0 });
    if (signal.aborted) return await this.failed(request, "cancelled", { request: body.byteLength, stdout: 0, stderr: 0 });
    return await new Promise((resolveResponse) => {
      let child;
      try {
        const bootstrap = process.platform === "win32" ? ["-I", "-S", "-X", "utf8", "-c", WINDOWS_BRIDGE_JOB] : [];
        child = spawnImpl(paths.python, [...this.options.pythonPrefixArgs ?? [], "-B", ...bootstrap, paths.script], {
          cwd: paths.root,
          detached: process.platform !== "win32",
          env: minimalEnvironment({ git: paths.git, python: paths.python }, userHome),
          shell: false,
          stdio: ["pipe", "pipe", "pipe"],
          windowsHide: true
        });
      } catch {
        void this.failed(
          request,
          "bridge launch failed",
          { request: body.byteLength, stdout: 0, stderr: 0 }
        ).then(resolveResponse, () => resolveResponse(this.failure(request, "bridge launch failed")));
        return;
      }
      const stdout = [];
      const stderr = [];
      let stdoutBytes = 0;
      let stderrBytes = 0;
      let reason;
      let settled = false;
      let finishing = false;
      let settleDeadline;
      const finish = (response) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (settleDeadline !== void 0) clearTimeout(settleDeadline);
        signal.removeEventListener("abort", abort);
        resolveResponse(response);
      };
      const failAndKill = (value) => {
        if (reason !== void 0) return;
        reason = value;
        killTree(child);
        settleDeadline = setTimeout(() => finishFailure(value), KILL_SETTLE_DEADLINE_MS);
        settleDeadline.unref?.();
      };
      const finishFailure = (detail) => {
        if (settled || finishing) return;
        finishing = true;
        void this.failed(request, detail, { request: body.byteLength, stdout: stdoutBytes, stderr: stderrBytes }).then(finish, () => finish(this.failure(request, detail)));
      };
      const collect = (target, chunk, stream) => {
        const count = stream === "stdout" ? stdoutBytes : stderrBytes;
        const remaining = Math.max(0, this.maxStreamBytes - count);
        if (remaining > 0) target.push(chunk.subarray(0, remaining));
        if (stream === "stdout") stdoutBytes += chunk.byteLength;
        else stderrBytes += chunk.byteLength;
        if (count + chunk.byteLength > this.maxStreamBytes) failAndKill("protocol overflow");
      };
      const abort = () => failAndKill("cancelled");
      const timer = setTimeout(() => failAndKill("timed out"), this.timeoutMs);
      signal.addEventListener("abort", abort, { once: true });
      child.stdout.on("data", (chunk) => collect(stdout, chunk, "stdout"));
      child.stderr.on("data", (chunk) => collect(stderr, chunk, "stderr"));
      child.on("error", () => finishFailure("bridge launch failed"));
      child.on("close", (code) => {
        if (reason !== void 0) return finishFailure(reason);
        if (code !== 0) return finishFailure("bridge process failed");
        const stdoutText = Buffer.concat(stdout).toString("utf8");
        let parsed;
        try {
          parsed = JSON.parse(stdoutText);
        } catch {
          return finishFailure("returned malformed protocol");
        }
        if (!validResponse(parsed)) return finishFailure("returned malformed protocol");
        finish(sanitizedResponse(parsed, request));
      });
      child.stdin.on("error", () => void 0);
      child.stdin.end(body);
    });
  }
};
function systemPythonProbe(executable, prefixArgs, cwd) {
  const probe = spawnSync(executable, [...prefixArgs, "-c", "import sys; print(sys.version_info[0]); print(sys.executable)"], {
    cwd,
    encoding: "utf8",
    env: minimalEnvironment(),
    shell: false,
    timeout: 2e3,
    windowsHide: true
  });
  return { status: probe.status, stdout: probe.stdout ?? "", stderr: probe.stderr ?? "" };
}
function resolvePythonCommand(platform = process.platform, probe = systemPythonProbe, searchCwd, excludedProjectCwd, pathValue = process.env.PATH ?? "") {
  const pathApi = platform === "win32" ? win322 : posix2;
  const safeCwd = searchCwd ?? (platform === "win32" ? win322.parse(process.execPath).root : "/");
  if (!pathApi.isAbsolute(safeCwd)) {
    throw new Error("codeArbiter Python search cwd must be absolute; run /ca-doctor.");
  }
  const candidates = platform === "win32" ? [["py.exe", ["-3"]], ["python.exe", []], ["python3.exe", []]] : [["python3", []], ["python", []]];
  for (const [candidate, prefixArgs] of candidates) {
    const probedCandidate = probe === systemPythonProbe ? trustedPathCandidate(candidate, excludedProjectCwd ?? safeCwd, platform, pathValue) : candidate.replace(/\.exe$/u, "");
    if (probedCandidate === void 0) continue;
    const result = probe(probedCandidate, prefixArgs, safeCwd);
    const lines = result.stdout.trim().split(/\r?\n/u);
    const executable = lines[1] ?? "";
    const absolute = platform === "win32" ? win322.isAbsolute(executable) : posix2.isAbsolute(executable);
    const canonical = absolute ? probe === systemPythonProbe ? canonicalExecutable(executable, platform) : executable : void 0;
    if (result.status === 0 && lines[0] === "3" && canonical !== void 0 && (probe !== systemPythonProbe || !lexicallyInside(canonical, excludedProjectCwd ?? safeCwd, flavorForPlatform(platform)))) {
      return { executable: canonical, prefixArgs: [] };
    }
  }
  throw new Error("codeArbiter could not resolve an absolute Python interpreter; run /ca-doctor.");
}

// src/compatibility.ts
var SUPPORTED_PI_VERSIONS = /* @__PURE__ */ new Set(["1.5.0"]);
var MINIMUM_NODE = [22, 19, 0];
var SEMVER_PREFIX = /^(\d+)\.(\d+)\.(\d+)(?:$|[-+])/u;
function atLeast(version, minimum) {
  const match = SEMVER_PREFIX.exec(version.replace(/^v/u, ""));
  if (match === null) return false;
  const actual = match.slice(1).map(Number);
  for (let index = 0; index < minimum.length; index += 1) {
    if (actual[index] > minimum[index]) return true;
    if (actual[index] < minimum[index]) return false;
  }
  return true;
}
function compatibilityDirection(input) {
  if (!SUPPORTED_PI_VERSIONS.has(input.piVersion)) {
    return "codeArbiter requires Pi 1.5.0; install a supported Pi version and run /ca-doctor.";
  }
  if (!atLeast(input.nodeVersion, MINIMUM_NODE)) {
    return "codeArbiter requires Node >=22.19.0 for Pi; upgrade Node and run /ca-doctor.";
  }
  if (input.pythonMajor !== 3) {
    return "codeArbiter requires Python 3; install Python 3 and run /ca-doctor.";
  }
  return null;
}

// src/runtime-resolver.ts
import { lstat as lstat2, readFile, realpath as realpath3 } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname as dirname2, isAbsolute as isAbsolute2, resolve as resolve4 } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
var PI_RUNTIME_DIAGNOSIS = "codeArbiter could not validate the active Pi CLI runtime; start from the Pi CLI and run /ca-doctor.";
var trustedIdentities = /* @__PURE__ */ new WeakSet();
function fail(cause) {
  throw new Error(PI_RUNTIME_DIAGNOSIS, cause === void 0 ? void 0 : { cause });
}
async function owningPackageRoot(file, expectedName) {
  let cursor = dirname2(file);
  while (true) {
    const candidate = resolve4(cursor, "package.json");
    try {
      const manifest = JSON.parse(await readFile(candidate, "utf8"));
      if (manifest.name !== expectedName) return fail();
      const canonicalRoot = await realpath3(cursor);
      if (!lexicallyInside(file, canonicalRoot) || !lexicallyInside(await realpath3(candidate), canonicalRoot)) return fail();
      return canonicalRoot;
    } catch (error) {
      if (error.code !== "ENOENT") return fail(error);
    }
    const parent = dirname2(cursor);
    if (parent === cursor) return fail();
    cursor = parent;
  }
}
function binTarget(manifest) {
  if (typeof manifest.bin === "string") return manifest.bin;
  if (manifest.bin !== null && typeof manifest.bin === "object") {
    const value = manifest.bin.pi;
    if (typeof value === "string") return value;
  }
  return fail();
}
function importTarget(manifest) {
  if (manifest.exports === null || typeof manifest.exports !== "object") return fail();
  const rootExport = manifest.exports["."];
  if (typeof rootExport === "string") return rootExport;
  if (rootExport !== null && typeof rootExport === "object") {
    const value = rootExport.import;
    if (typeof value === "string") return value;
  }
  return fail();
}
function identitiesMatch(left, right) {
  return left.cliEntry === right.cliEntry && left.manifestPath === right.manifestPath && left.moduleEntry === right.moduleEntry && left.packageRoot === right.packageRoot && left.version === right.version;
}
async function resolvePiRuntimeIdentity(cliCandidate) {
  try {
    const activeAnchor = process.argv[1];
    if (typeof activeAnchor !== "string" || activeAnchor.length === 0 || !isAbsolute2(activeAnchor)) return fail();
    const canonicalAnchor = await realpath3(activeAnchor);
    if (cliCandidate !== void 0) {
      if (!isAbsolute2(cliCandidate) || await realpath3(cliCandidate) !== canonicalAnchor) return fail();
    }
    const shippedModule = await realpath3(fileURLToPath(import.meta.url));
    const extensionPackageRoot = await owningPackageRoot(shippedModule, "@arbiterforge/ca-pi");
    let cursor = dirname2(canonicalAnchor);
    let manifest;
    let manifestPath = "";
    while (true) {
      const candidate = resolve4(cursor, "package.json");
      try {
        manifest = JSON.parse(await readFile(candidate, "utf8"));
        manifestPath = candidate;
        break;
      } catch (error) {
        if (error.code !== "ENOENT") return fail(error);
      }
      const parent = dirname2(cursor);
      if (parent === cursor) return fail();
      cursor = parent;
    }
    if (manifest.name !== "@earendil-works/pi-coding-agent" || typeof manifest.version !== "string") return fail();
    const packageRoot = await realpath3(cursor);
    const canonicalManifest = await realpath3(manifestPath);
    if (!lexicallyInside(canonicalAnchor, packageRoot) || !lexicallyInside(canonicalManifest, packageRoot)) return fail();
    if (lexicallyInside(packageRoot, extensionPackageRoot)) return fail();
    const declaredBin = resolve4(packageRoot, binTarget(manifest));
    if (!lexicallyInside(declaredBin, packageRoot) || await realpath3(declaredBin) !== canonicalAnchor) return fail();
    if (!(await lstat2(canonicalAnchor)).isFile()) return fail();
    const declaredExport = importTarget(manifest);
    if (!declaredExport.startsWith("./")) return fail();
    const requireFromPi = createRequire(resolve4(packageRoot, "package.json"));
    const moduleEntry = await realpath3(requireFromPi.resolve(declaredExport));
    if (!lexicallyInside(moduleEntry, packageRoot)) return fail();
    if (!(await lstat2(moduleEntry)).isFile()) return fail();
    const identity2 = Object.freeze({
      cliEntry: canonicalAnchor,
      manifestPath: canonicalManifest,
      moduleEntry,
      packageRoot,
      version: manifest.version
    });
    trustedIdentities.add(identity2);
    return identity2;
  } catch (error) {
    if (error instanceof Error && error.message === PI_RUNTIME_DIAGNOSIS) throw error;
    return fail(error);
  }
}
async function loadPiRuntime(identity2) {
  try {
    if (!trustedIdentities.has(identity2)) return fail();
    const beforeImport = await resolvePiRuntimeIdentity(identity2.cliEntry);
    if (!identitiesMatch(identity2, beforeImport)) return fail();
    const runtime = await import(pathToFileURL(identity2.moduleEntry).href);
    const requiredFunctions = [
      "getAgentDir",
      "createBashToolDefinition",
      "createWriteToolDefinition",
      "createEditToolDefinition",
      "createReadToolDefinition"
    ];
    if (runtime.VERSION !== identity2.version || typeof runtime.ModelRegistry !== "function" || typeof runtime.SettingsManager !== "function" || requiredFunctions.some((name) => typeof runtime[name] !== "function")) return fail();
    const afterImport = await resolvePiRuntimeIdentity(identity2.cliEntry);
    if (!identitiesMatch(identity2, afterImport)) return fail();
    return {
      cliEntry: identity2.cliEntry,
      moduleEntry: identity2.moduleEntry,
      packageRoot: identity2.packageRoot,
      version: identity2.version,
      ModelRegistry: runtime.ModelRegistry,
      SettingsManager: runtime.SettingsManager,
      getAgentDir: runtime.getAgentDir,
      createBashToolDefinition: runtime.createBashToolDefinition,
      createWriteToolDefinition: runtime.createWriteToolDefinition,
      createEditToolDefinition: runtime.createEditToolDefinition,
      createReadToolDefinition: runtime.createReadToolDefinition
    };
  } catch (error) {
    if (error instanceof Error && error.message === PI_RUNTIME_DIAGNOSIS) throw error;
    return fail(error);
  }
}

// src/tool-guard.ts
import { createHash as createHash4, randomUUID as randomUUID2 } from "node:crypto";
import { realpathSync as realpathSync2 } from "node:fs";
import { types as utilTypes2 } from "node:util";

// src/notices.ts
import { createHash as createHash3 } from "node:crypto";
var MAX_NOTICE_BYTES = 16e3;
var TRUNCATED = "\n[codeArbiter notice truncated]";
function normalized(value) {
  return redactSecrets2(value).replace(/\r\n?/gu, "\n").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/gu, "\uFFFD").trim();
}
function identity(ruleId, value) {
  const normalizedRule = normalized(ruleId ?? "context");
  return createHash3("sha256").update(`${normalizedRule}\0${value}`, "utf8").digest("hex");
}
function owned(block, id) {
  if (block === null || typeof block !== "object" || Array.isArray(block)) return false;
  const value = block;
  return value.type === "text" && value.codearbiter?.kind === "codearbiter-notice" && value.codearbiter.version === 1 && value.codearbiter.id === id && typeof value.text === "string" && value.text.includes(`:${id} -->`);
}
function truncateBody(prefix, body) {
  if (Buffer.byteLength(prefix + body, "utf8") <= MAX_NOTICE_BYTES) return prefix + body;
  const budget = MAX_NOTICE_BYTES - Buffer.byteLength(prefix + TRUNCATED, "utf8");
  let kept = "";
  let used = 0;
  for (const character of body) {
    const size = Buffer.byteLength(character, "utf8");
    if (used + size > budget) break;
    kept += character;
    used += size;
  }
  return prefix + kept + TRUNCATED;
}
function applyToolResultNotice(event, response) {
  if (response.outcome !== "notice" && response.outcome !== "warn") return void 0;
  const raw = response.message ?? response.context;
  if (typeof raw !== "string" || raw.length === 0) return void 0;
  const body = normalized(raw);
  if (body.length === 0) return void 0;
  const id = identity(response.ruleId, body);
  const original = Array.isArray(event.content) ? event.content : [];
  if (original.some((block2) => owned(block2, id))) return void 0;
  const prefix = `<!-- codearbiter:pi-tool-result:${id} -->
`;
  const block = {
    type: "text",
    text: truncateBody(prefix, body),
    codearbiter: { kind: "codearbiter-notice", version: 1, id }
  };
  return { content: [...original, block] };
}

// src/policy.ts
import { types as utilTypes } from "node:util";
var POLICY_MODES = Object.freeze(["plan", "execute"]);
var POLICY_DECISIONS = Object.freeze(["allow", "ask", "deny"]);
var POLICY_ACTION_CLASSES = Object.freeze([
  "read",
  "inspection",
  "source-write",
  "source-edit",
  "config-write",
  "config-edit",
  "planning-write",
  "shell-mutation",
  "dependency-change",
  "network-side-effect",
  "external-side-effect",
  "background-launch",
  "push",
  "release"
]);
var POLICY_TABLE = Object.freeze({
  plan: Object.freeze({
    read: "allow",
    inspection: "allow",
    "source-write": "deny",
    "source-edit": "deny",
    "config-write": "deny",
    "config-edit": "deny",
    "planning-write": "allow",
    "shell-mutation": "deny",
    "dependency-change": "deny",
    "network-side-effect": "deny",
    "external-side-effect": "deny",
    "background-launch": "deny",
    push: "deny",
    release: "deny"
  }),
  execute: Object.freeze({
    read: "allow",
    inspection: "allow",
    "source-write": "ask",
    "source-edit": "ask",
    "config-write": "ask",
    "config-edit": "ask",
    "planning-write": "ask",
    "shell-mutation": "ask",
    "dependency-change": "ask",
    "network-side-effect": "ask",
    "external-side-effect": "ask",
    "background-launch": "ask",
    push: "ask",
    release: "ask"
  })
});
var POLICY_CONSEQUENCES = Object.freeze({
  read: "Read project or session data.",
  inspection: "Inspect operational state without mutation.",
  "source-write": "Write source files.",
  "source-edit": "Edit source files.",
  "config-write": "Write configuration files.",
  "config-edit": "Edit configuration files.",
  "planning-write": "Write the active plan's governed planning files.",
  "shell-mutation": "Run a mutating shell operation.",
  "dependency-change": "Change project dependencies.",
  "network-side-effect": "Perform a network side effect.",
  "external-side-effect": "Perform an external side effect.",
  "background-launch": "Launch a session-scoped background process.",
  push: "Push repository state.",
  release: "Create or publish a release."
});
var MODES = new Set(POLICY_MODES);
var ACTIONS = new Set(POLICY_ACTION_CLASSES);
var CATEGORIES = /* @__PURE__ */ new Set(["EXEC", "WRITE", "EDIT", "READ", "OTHER"]);
var SURFACE_NAME = /^[a-z][a-z0-9_-]{0,127}$/u;
var CONTROL = /[\u0000-\u001f\u007f-\u009f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/gu;
var DESCRIPTOR_ENTRY_LIMIT = 128;
var REQUEST_ACTION_LIMIT = 32;
var CWD_CODE_POINT_LIMIT = 256;
var CWD_BYTE_LIMIT = 512;
var actions = (...values) => Object.freeze(values);
var TOOL_ACTIONS = Object.freeze({
  READ: actions("read"),
  WRITE: actions("source-write", "config-write"),
  EDIT: actions("source-edit", "config-edit"),
  EXEC: actions(
    "inspection",
    "shell-mutation",
    "dependency-change",
    "network-side-effect",
    "external-side-effect",
    "background-launch",
    "push",
    "release"
  ),
  OTHER: actions()
});
var ALLOW = Object.freeze({ decision: "allow" });
var DENY = Object.freeze({ decision: "deny" });
var COMPILED = /* @__PURE__ */ new WeakSet();
function plainDataRecord(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value) || utilTypes.isProxy(value)) return void 0;
  if (Object.getPrototypeOf(value) !== Object.prototype) return void 0;
  const keys = Reflect.ownKeys(value);
  if (keys.some((key) => typeof key !== "string")) return void 0;
  const descriptors = Object.getOwnPropertyDescriptors(value);
  for (const key of keys) {
    const descriptor = descriptors[key];
    if (descriptor === void 0 || !("value" in descriptor) || descriptor.enumerable !== true) return void 0;
  }
  return Object.freeze({ descriptors, keys: Object.freeze(keys) });
}
function exactKeys(record, expected) {
  return record.keys.length === expected.length && expected.every((key) => record.keys.includes(key));
}
function compileMapping(value, validValue) {
  const record = plainDataRecord(value);
  if (record === void 0 || record.keys.length > DESCRIPTOR_ENTRY_LIMIT) return void 0;
  const output = /* @__PURE__ */ Object.create(null);
  for (const name of record.keys) {
    const item = record.descriptors[name].value;
    if (!SURFACE_NAME.test(name) || !validValue(item)) return void 0;
    output[name] = item;
  }
  return Object.freeze(output);
}
function compilePermissionPolicyDescriptor(raw) {
  try {
    const record = plainDataRecord(raw);
    if (record === void 0 || !exactKeys(record, ["toolClasses", "actionClasses"])) return void 0;
    const toolClasses = compileMapping(
      record.descriptors.toolClasses.value,
      (candidate) => CATEGORIES.has(candidate)
    );
    const actionClasses = compileMapping(
      record.descriptors.actionClasses.value,
      (candidate) => ACTIONS.has(candidate)
    );
    if (toolClasses === void 0 || actionClasses === void 0) return void 0;
    for (const [tool, exactAction] of Object.entries(actionClasses)) {
      if (!hasOwn(toolClasses, tool)) continue;
      const category = toolClasses[tool];
      if (category === void 0 || !TOOL_ACTIONS[category].includes(exactAction)) return void 0;
    }
    const compiled = Object.freeze({ toolClasses, actionClasses });
    COMPILED.add(compiled);
    return compiled;
  } catch {
    return void 0;
  }
}
function hasOwn(value, key) {
  return Object.prototype.hasOwnProperty.call(value, key);
}
function boundedCwd(value) {
  const normalized2 = value.replace(CONTROL, " ").replace(/\s+/gu, " ").trim();
  const source = normalized2 === "" ? "(unknown working directory)" : normalized2;
  const points = Array.from(source);
  if (points.length <= CWD_CODE_POINT_LIMIT && Buffer.byteLength(source, "utf8") <= CWD_BYTE_LIMIT) return source;
  const kept = [];
  let bytes = 0;
  const ellipsisBytes = Buffer.byteLength("\u2026", "utf8");
  for (const point of points) {
    const pointBytes = Buffer.byteLength(point, "utf8");
    if (kept.length >= CWD_CODE_POINT_LIMIT - 1 || bytes + pointBytes + ellipsisBytes > CWD_BYTE_LIMIT) break;
    kept.push(point);
    bytes += pointBytes;
  }
  return `${kept.join("")}\u2026`;
}
function normalizeActions(value) {
  if (!Array.isArray(value) || utilTypes.isProxy(value)) return void 0;
  const descriptors = Object.getOwnPropertyDescriptors(value);
  const lengthDescriptor = descriptors.length;
  const rawLength = lengthDescriptor !== void 0 && "value" in lengthDescriptor ? lengthDescriptor.value : void 0;
  if (lengthDescriptor === void 0 || !("value" in lengthDescriptor) || typeof rawLength !== "number" || !Number.isInteger(rawLength) || rawLength < 1 || rawLength > REQUEST_ACTION_LIMIT) return void 0;
  const length = rawLength;
  const keys = Reflect.ownKeys(value);
  if (keys.some((key) => typeof key === "symbol") || keys.length !== length + 1) return void 0;
  const present = /* @__PURE__ */ new Set();
  for (let index = 0; index < length; index += 1) {
    const descriptor = descriptors[String(index)];
    if (descriptor === void 0 || !("value" in descriptor) || descriptor.enumerable !== true || typeof descriptor.value !== "string" || !ACTIONS.has(descriptor.value)) return void 0;
    present.add(descriptor.value);
  }
  return Object.freeze(POLICY_ACTION_CLASSES.filter((action) => present.has(action)));
}
function normalizeRequest(raw) {
  const record = plainDataRecord(raw);
  if (record === void 0 || !exactKeys(record, ["mode", "tool", "actions", "cwd"])) return void 0;
  const mode = record.descriptors.mode.value;
  const tool = record.descriptors.tool.value;
  const cwd = record.descriptors.cwd.value;
  const actions2 = normalizeActions(record.descriptors.actions.value);
  if (typeof mode !== "string" || !MODES.has(mode) || typeof tool !== "string" || !SURFACE_NAME.test(tool) || typeof cwd !== "string" || actions2 === void 0) return void 0;
  return Object.freeze({ mode, tool, actions: actions2, cwd: boundedCwd(cwd) });
}
function descriptorAllows(descriptor, tool, action) {
  const exact = hasOwn(descriptor.actionClasses, tool) ? descriptor.actionClasses[tool] : void 0;
  if (action === "planning-write") return tool === "ca-plan" && exact === "planning-write";
  if (Object.values(descriptor.actionClasses).includes(action)) return exact === action;
  if (exact === action) return true;
  if (!hasOwn(descriptor.toolClasses, tool)) return false;
  const category = descriptor.toolClasses[tool];
  return category !== void 0 && TOOL_ACTIONS[category].includes(action);
}
function evaluatePolicy(descriptor, rawRequest) {
  try {
    if (descriptor === null || typeof descriptor !== "object" || utilTypes.isProxy(descriptor) || !COMPILED.has(descriptor)) return DENY;
    const request = normalizeRequest(rawRequest);
    if (request === void 0) return DENY;
    const ownedAction = hasOwn(descriptor.actionClasses, request.tool) ? descriptor.actionClasses[request.tool] : void 0;
    if (ownedAction !== void 0 && !request.actions.includes(ownedAction)) return DENY;
    let decision = "allow";
    let consequenceAction;
    for (const action of request.actions) {
      if (!descriptorAllows(descriptor, request.tool, action)) return DENY;
      const actionDecision = POLICY_TABLE[request.mode][action];
      if (actionDecision === "deny") return DENY;
      if (actionDecision === "ask") {
        decision = "ask";
        consequenceAction = action;
      }
    }
    if (decision === "allow") return ALLOW;
    if (consequenceAction === void 0) return DENY;
    return Object.freeze({
      decision: "ask",
      confirmation: Object.freeze({
        actionClasses: request.actions,
        cwd: request.cwd,
        consequence: POLICY_CONSEQUENCES[consequenceAction]
      })
    });
  } catch {
    return DENY;
  }
}

// src/tool-guard.ts
var STANDALONE_GENERATION = Object.freeze({});
var CONFIRMATION_TITLE = "Allow governed operation?";
var CONFIRMATION_TIMEOUT_MS = 6e4;
var COMMAND_LIMIT = 8192;
var SHELL_CONTROL = /[\r\n\u0000;&|<>`(){}]|\$\(/u;
var DANGEROUS_INSPECTION_OPTION = /(?:^|\s)(?:--ext-diff|--textconv|--config-env|--output|--pre|--hostname-bin|--search-zip)(?:[=\s]|$)/iu;
var CONFIG_PATH = /(?:^|\/)(?:\.codearbiter|\.github)(?:\/|$)|(?:^|\/)(?:package(?:-lock)?\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|tsconfig(?:\.[^/]*)?\.json|pyproject\.toml|cargo\.toml|cargo\.lock|go\.mod|go\.sum|dockerfile|makefile|\.env(?:\.[^/]*)?|[^/]+\.(?:json|ya?ml|toml|ini|cfg|conf|lock))(?:$)/iu;
var INSPECTION_COMMANDS = Object.freeze([
  /^(?:pwd|cd|ls|dir|Get-ChildItem|Get-Location)(?:\s+[^;&|<>`]*)?$/iu,
  /^(?:cat|type|Get-Content|head|tail|wc|where|where\.exe|Get-Command)(?:\s+[^;&|<>`]*)?$/iu,
  /^(?:rg|grep|findstr)(?![^\r\n]*(?:--pre|--hostname-bin|--search-zip))(?:\s+[^;&|<>`]*)?$/iu,
  /^git\s+(?:status(?:\s+[^;&|<>`]*)?|log(?=[^;&|<>`]*--no-ext-diff(?:\s|$))(?=[^;&|<>`]*--no-textconv(?:\s|$))(?:\s+[^;&|<>`]*)?|show(?=[^;&|<>`]*--no-ext-diff(?:\s|$))(?=[^;&|<>`]*--no-textconv(?:\s|$))(?:\s+[^;&|<>`]*)?|branch\s+--show-current|rev-parse(?:\s+[^;&|<>`]*)?|diff(?=[^;&|<>`]*--no-ext-diff(?:\s|$))(?=[^;&|<>`]*--no-textconv(?:\s|$))(?:\s+[^;&|<>`]*)?|add\s+[^;&|<>`]*--dry-run[^;&|<>`]*)$/iu
]);
var DEPENDENCY_COMMAND = /(?:^|\s)(?:npm\s+(?:i|install|ci|uninstall|update)|pnpm\s+(?:add|install|remove|update)|yarn\s+(?:add|install|remove|upgrade)|bun\s+(?:add|install|remove|update)|pip(?:3)?\s+(?:install|uninstall)|python(?:3)?\s+-m\s+pip\s+(?:install|uninstall)|cargo\s+(?:add|remove|update)|dotnet\s+(?:add|remove)\s+package)(?:\s|$)/iu;
var NETWORK_COMMAND = /(?:^|\s)(?:curl|wget|Invoke-WebRequest|iwr|git\s+(?:push|pull|fetch)|gh\s+|npm\s+(?:i|install|ci|publish)|pnpm\s+(?:add|install)|yarn\s+(?:add|install)|bun\s+(?:add|install)|pip(?:3)?\s+install|python(?:3)?\s+-m\s+pip\s+install|cargo\s+(?:add|publish)|twine\s+upload)(?:\s|$)/iu;
var EXTERNAL_COMMAND = /(?:^|\s)(?:curl|wget|Invoke-WebRequest|iwr|gh\s+|git\s+push|npm\s+(?:i|install|ci|publish)|pnpm\s+(?:add|install)|yarn\s+(?:add|install)|bun\s+(?:add|install)|pip(?:3)?\s+install|python(?:3)?\s+-m\s+pip\s+install|cargo\s+(?:add|publish)|twine\s+upload)(?:\s|$)/iu;
var PUSH_COMMAND = /(?:^|\s)git\s+push(?:\s|$)/iu;
var RELEASE_COMMAND = /(?:^|\s)(?:gh\s+release|npm\s+publish|cargo\s+publish|twine\s+upload|dotnet\s+nuget\s+push|git\s+tag)(?:\s|$)/iu;
function hasOwn2(value, key) {
  return Object.prototype.hasOwnProperty.call(value, key);
}
function compileBuiltinPermissionPolicy(toolClasses, actionClasses) {
  return compilePermissionPolicyDescriptor({ toolClasses: { ...toolClasses }, actionClasses: { ...actionClasses } });
}
function orderedActions(values) {
  return Object.freeze(POLICY_ACTION_CLASSES.filter((value) => values.has(value)));
}
function normalizedPath(params) {
  const value = hasOwn2(params, "path") ? params.path : hasOwn2(params, "file_path") ? params.file_path : void 0;
  if (typeof value !== "string" || value.length === 0 || value.length > 4096 || /[\u0000-\u001f\u007f]/u.test(value)) return void 0;
  return value.replace(/\\/gu, "/");
}
function classifyPermissionActions(descriptor, tool, params) {
  try {
    if (!hasOwn2(descriptor.toolClasses, tool)) return void 0;
    const category = descriptor.toolClasses[tool];
    if (category === "OTHER" || category === void 0) return void 0;
    const exact = hasOwn2(descriptor.actionClasses, tool) ? descriptor.actionClasses[tool] : void 0;
    const background = exact === "background-launch";
    if (exact !== void 0 && !background) return orderedActions(/* @__PURE__ */ new Set([exact]));
    if (category === "READ") return Object.freeze(["read"]);
    if (category === "WRITE" || category === "EDIT") {
      const path = normalizedPath(params);
      if (path === void 0) return void 0;
      const config = CONFIG_PATH.test(path);
      return Object.freeze([category === "WRITE" ? config ? "config-write" : "source-write" : config ? "config-edit" : "source-edit"]);
    }
    if (category !== "EXEC") return void 0;
    const command = hasOwn2(params, "command") ? params.command : void 0;
    if (typeof command !== "string" || command.length === 0 || command.length > COMMAND_LIMIT) return void 0;
    const normalized2 = command.trim().replace(/\s+/gu, " ");
    const labels = /* @__PURE__ */ new Set(["shell-mutation"]);
    if (background) labels.add("background-launch");
    if (normalized2 === "" || SHELL_CONTROL.test(command) || DANGEROUS_INSPECTION_OPTION.test(normalized2)) {
      return orderedActions(labels);
    }
    if (!background && INSPECTION_COMMANDS.some((pattern) => pattern.test(normalized2))) return Object.freeze(["inspection"]);
    if (DEPENDENCY_COMMAND.test(normalized2)) labels.add("dependency-change");
    if (NETWORK_COMMAND.test(normalized2)) labels.add("network-side-effect");
    if (EXTERNAL_COMMAND.test(normalized2)) labels.add("external-side-effect");
    if (PUSH_COMMAND.test(normalized2)) labels.add("push");
    if (RELEASE_COMMAND.test(normalized2)) labels.add("release");
    return orderedActions(labels);
  } catch {
    return void 0;
  }
}
function auditCorrelation(toolCallId) {
  return createHash4("sha256").update(toolCallId, "utf8").digest("hex");
}
var TRUST_WITHDRAWN_MESSAGE = "codeArbiter project trust is not affirmative; mutation blocked; run /trust in Pi, approve this project, then start a new session.";
var LIFECYCLE_STALE_MESSAGE = "codeArbiter lifecycle changed while approval was pending; mutation blocked; run /ca-doctor.";
function liveProjectTrust(context, source) {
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
function permissionAuditRow(toolCallId, toolClass, actionClasses, decision) {
  return Object.freeze({
    timestamp: (/* @__PURE__ */ new Date()).toISOString(),
    correlation: auditCorrelation(toolCallId),
    toolClass,
    actionClasses: Object.freeze([...actionClasses]),
    decision
  });
}
function permissionAuditCodeRow(toolCallId, toolClass, auditCode) {
  return Object.freeze({
    timestamp: (/* @__PURE__ */ new Date()).toISOString(),
    correlation: auditCorrelation(toolCallId),
    toolClass,
    auditCode
  });
}
function failTool(message) {
  throw new Error(safeDiagnostic(message));
}
function appendWarning(result, warning) {
  const content = Array.isArray(result.content) ? [...result.content] : [];
  if (!JSON.stringify(content).includes(warning)) content.push({ type: "text", text: warning });
  return { ...result, content };
}
function canonicalSnapshot(value, seen = /* @__PURE__ */ new Set(), depth = 0) {
  if (depth > 32) throw new TypeError("parameters exceed nesting limit");
  if (value === null || typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new TypeError("parameters contain a non-finite number");
    return value;
  }
  if (typeof value !== "object" || seen.has(value) || utilTypes2.isProxy(value)) throw new TypeError("parameters are not acyclic JSON");
  seen.add(value);
  try {
    if (Array.isArray(value)) {
      const descriptors2 = Object.getOwnPropertyDescriptors(value);
      const length = descriptors2.length?.value;
      if (!Number.isSafeInteger(length) || length < 0 || Reflect.ownKeys(value).length !== length + 1) {
        throw new TypeError("parameters contain a sparse or decorated array");
      }
      const output2 = [];
      for (let index = 0; index < length; index += 1) {
        const descriptor = descriptors2[String(index)];
        if (descriptor === void 0 || !("value" in descriptor) || descriptor.enumerable !== true) {
          throw new TypeError("parameters contain an accessor");
        }
        output2.push(canonicalSnapshot(descriptor.value, seen, depth + 1));
      }
      return Object.freeze(output2);
    }
    const prototype = Object.getPrototypeOf(value);
    if (prototype !== Object.prototype && prototype !== null) throw new TypeError("parameters contain a non-plain object");
    const output = {};
    const descriptors = Object.getOwnPropertyDescriptors(value);
    for (const key of Reflect.ownKeys(value)) {
      if (typeof key !== "string") throw new TypeError("parameters contain a symbol key");
      if (key === "__proto__" || key === "constructor" || key === "prototype") throw new TypeError("parameters contain an unsafe key");
      const descriptor = descriptors[key];
      if (descriptor === void 0 || !("value" in descriptor) || descriptor.enumerable !== true) {
        throw new TypeError("parameters contain an accessor");
      }
      output[key] = canonicalSnapshot(descriptor.value, seen, depth + 1);
    }
    return Object.freeze(output);
  } finally {
    seen.delete(value);
  }
}
function matchesSnapshot(raw, snapshot, seen = /* @__PURE__ */ new Set(), depth = 0) {
  if (depth > 32) return false;
  if (snapshot === null || typeof snapshot !== "object") return Object.is(raw, snapshot);
  if (raw === null || typeof raw !== "object" || utilTypes2.isProxy(raw) || seen.has(raw)) return false;
  seen.add(raw);
  try {
    if (Array.isArray(snapshot)) {
      if (!Array.isArray(raw)) return false;
      const descriptors2 = Object.getOwnPropertyDescriptors(raw);
      if (descriptors2.length?.value !== snapshot.length || Reflect.ownKeys(raw).length !== snapshot.length + 1) return false;
      return snapshot.every((item, index) => {
        const descriptor = descriptors2[String(index)];
        return descriptor !== void 0 && "value" in descriptor && descriptor.enumerable === true && matchesSnapshot(descriptor.value, item, seen, depth + 1);
      });
    }
    if (Array.isArray(raw) || Object.getPrototypeOf(raw) !== Object.prototype && Object.getPrototypeOf(raw) !== null) return false;
    const descriptors = Object.getOwnPropertyDescriptors(raw);
    const rawKeys = Reflect.ownKeys(raw);
    const snapshotKeys = Object.keys(snapshot);
    if (rawKeys.some((key) => typeof key !== "string") || rawKeys.length !== snapshotKeys.length) return false;
    return snapshotKeys.every((key) => {
      const descriptor = descriptors[key];
      return descriptor !== void 0 && "value" in descriptor && descriptor.enumerable === true && matchesSnapshot(descriptor.value, snapshot[key], seen, depth + 1);
    });
  } catch {
    return false;
  } finally {
    seen.delete(raw);
  }
}
function currentMode(getMode) {
  try {
    const mode = getMode();
    return mode === "execute" || mode === "plan" ? mode : void 0;
  } catch {
    return void 0;
  }
}
function registryOwns(pi, tool, wrapperSourcePath) {
  try {
    if (pi.getActiveTools().filter((name) => name === tool).length !== 1) return false;
    const matches = pi.getAllTools().filter((candidate) => candidate.name === tool);
    return matches.length === 1 && samePath(matches[0].sourceInfo.path, wrapperSourcePath);
  } catch {
    return false;
  }
}
function delegationMessage(tool, cwd, params, description) {
  const worktree = safeDiagnosticLine(cwd, 280);
  if (description !== void 0 && typeof description !== "string") {
    return [
      "Release file hold only?",
      `Working directory: ${worktree}`,
      `Target: ${safeDiagnosticLine(description.target, 380)}`,
      `Earlier operation: ${description.operationId}`,
      `Before: ${description.previousHash}`,
      `Current: ${description.currentHash}`,
      "The earlier outcome remains unknown. Review the current file and confirm no writer is active.",
      "This records a decision to release the hold. It leaves the file unchanged. A new request and approval are required to write."
    ].join("\n");
  }
  const exact = JSON.stringify(params);
  const action = tool === "bash" ? [
    `Command summary: ${safeDiagnosticLine(params.command, 650)}`,
    ...description === void 0 ? [] : [safeDiagnosticLine(description, 360)],
    "Approved commands have host filesystem and network access."
  ] : [`Target: ${safeDiagnosticLine(params.path, 500)}`, tool === "write" ? `Write ${Buffer.byteLength(String(params.content), "utf8")} bytes. This may replace an existing file.` : `Apply ${Array.isArray(params.edits) ? params.edits.length : 1} edit(s) to the file.`];
  return [
    `Delegated ${tool} in ${worktree}`,
    ...action,
    `SHA-256: ${createHash4("sha256").update(exact).digest("hex")}`,
    "The parent executes this exact request on the trusted host. Decline if the summary is insufficient."
  ].join("\n");
}
function confirmationMessage(actions2, cwd, consequence) {
  return [
    `Action classes: ${actions2.join(", ")}`,
    `Working directory: ${cwd}`,
    `Consequence: ${consequence}`
  ].join("\n");
}
function confirmationUi(context) {
  try {
    if (context?.mode !== "tui" || context.hasUI !== true) return void 0;
    const ui = context.ui;
    const confirm = ui?.confirm;
    return ui !== void 0 && typeof confirm === "function" ? Object.freeze({ ui, confirm }) : void 0;
  } catch {
    return void 0;
  }
}
function nativeSessionId(context) {
  const manager = context?.sessionManager;
  if (manager === void 0 || typeof manager.getSessionId !== "function") return void 0;
  try {
    const value = manager.getSessionId.call(manager);
    if (typeof value !== "string" || value.trim() === "" || value.length > 1024) return void 0;
    return value;
  } catch {
    return void 0;
  }
}
function fixedFallbackSessionId() {
  const fallback = randomUUID2();
  return (context) => nativeSessionId(context) ?? fallback;
}
function executionCwd(context, fallback) {
  return context !== null && typeof context === "object" && typeof context.cwd === "string" ? context.cwd : fallback;
}
function wrappedDefinition(pi, toolName, factory, nativeFactory, category, cwd, bridge, boundGeneration, activeGeneration, isReady, sessionIdFor, permissionPolicy, getMode, permissionAudit, wrapperSourcePath, projectTrust, onTrustWithdrawn, allowNativeFallback = true, bridgeToolName = toolName, delegated) {
  const original = factory(cwd);
  if (original.name !== toolName || typeof original.execute !== "function") {
    throw new Error(`Pi built-in ${toolName} factory identity is invalid; run /ca-doctor.`);
  }
  const originalExecute = original.execute;
  const executeNativeFromContext = async (toolCallId, params, signal, onUpdate, context) => {
    const currentCwd = executionCwd(context, cwd);
    const native = nativeFactory(currentCwd);
    return await native.execute(toolCallId, params, signal, onUpdate, context);
  };
  return {
    ...original,
    execute: async (toolCallId, params, signal, onUpdate, context) => {
      const trustHeld = () => {
        if (liveProjectTrust(context, projectTrust)) return true;
        onTrustWithdrawn();
        return false;
      };
      const trusted = trustHeld();
      const generation = activeGeneration();
      if (generation === void 0 || generation !== boundGeneration || !isReady() || !trusted) {
        if (!allowNativeFallback || generation !== void 0 && category !== "READ") {
          return failTool(trusted ? "codeArbiter enforcement is not ready; mutation blocked; run /ca-doctor." : TRUST_WITHDRAWN_MESSAGE);
        }
        return await executeNativeFromContext(toolCallId, params, signal, onUpdate, context);
      }
      let approved;
      try {
        approved = canonicalSnapshot(params);
      } catch {
        return failTool("Pi tool parameters are not canonical JSON; mutation blocked; run /ca-doctor.");
      }
      let response;
      try {
        response = await bridge.call({
          version: 1,
          event: "tool_call",
          cwd,
          ...category === "READ" ? { sessionId: sessionIdFor(context) } : {},
          tool: bridgeToolName,
          input: approved,
          correlation: auditCorrelation(toolCallId)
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
      const actions2 = classifyPermissionActions(permissionPolicy, toolName, approved);
      const policy = mode === void 0 || actions2 === void 0 ? { decision: "deny" } : evaluatePolicy(permissionPolicy, { mode, tool: toolName, actions: actions2, cwd });
      const audit = async (decision) => {
        if (actions2 === void 0 || permissionAudit === void 0) return false;
        try {
          return await permissionAudit(
            cwd,
            permissionAuditRow(toolCallId, category, actions2, decision)
          ) === true;
        } catch {
          return false;
        }
      };
      const auditFixed = async (auditCode) => {
        if (permissionAudit === void 0) return false;
        try {
          return await permissionAudit(cwd, permissionAuditCodeRow(toolCallId, category, auditCode)) === true;
        } catch {
          return false;
        }
      };
      if (policy.decision === "deny" || actions2 === void 0 || mode === void 0) {
        if (actions2 === void 0) await auditFixed("PI_PERMISSION_UNCLASSIFIED");
        else if (mode === void 0) await auditFixed("PI_PERMISSION_INVALID_MODE");
        else await audit("denied");
        return failTool("Pi permission policy denied this operation; run /ca-doctor.");
      }
      const executeOriginal = async () => await originalExecute.call(original, toolCallId, approved, signal, onUpdate, context);
      const revalidate = () => {
        const requestStable = currentMode(getMode) === mode && registryOwns(pi, toolName, wrapperSourcePath) && original.execute === originalExecute && matchesSnapshot(params, approved) && (delegated === void 0 || delegated.current()) && signal?.aborted !== true;
        if (!requestStable) return "request-stale";
        if (!trustHeld()) return "lifecycle-stale";
        return activeGeneration() === generation && generation === boundGeneration && isReady() ? "current" : "lifecycle-stale";
      };
      if (policy.decision === "ask" || delegated !== void 0) {
        const confirmation = confirmationUi(context);
        if (confirmation === void 0) {
          await audit("denied");
          return failTool("Pi confirmation UI is unavailable; mutation blocked.");
        }
        if (!registryOwns(pi, toolName, wrapperSourcePath) || original.execute !== originalExecute || delegated !== void 0 && revalidate() !== "current") {
          await audit("denied");
          return failTool("Pi tool ownership changed before confirmation; mutation blocked; run /ca-doctor.");
        }
        let confirmed = false;
        try {
          confirmed = await confirmation.confirm.call(
            confirmation.ui,
            CONFIRMATION_TITLE,
            delegated?.confirmation ?? (policy.decision === "ask" ? confirmationMessage(policy.confirmation.actionClasses, policy.confirmation.cwd, policy.confirmation.consequence) : "Allow this exact governed operation?"),
            { timeout: CONFIRMATION_TIMEOUT_MS, signal }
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
        await audit("allow");
        const current = revalidate();
        if (current !== "current") {
          if (current === "lifecycle-stale" && category === "READ") {
            return await executeNativeFromContext(toolCallId, approved, signal, onUpdate, context);
          }
          return failTool("Pi permission allowance became stale; operation blocked; run /ca-doctor.");
        }
      }
      const result = delegated === void 0 ? await executeOriginal() : await delegated.effect(approved, () => revalidate() === "current");
      if (activeGeneration() !== generation) return result;
      if (category === "READ") {
        const patch = applyToolResultNotice(result, response);
        return patch === void 0 ? result : { ...result, ...patch };
      }
      if ((response.outcome === "warn" || response.outcome === "notice") && response.message !== void 0) {
        return appendWarning(result, response.message);
      }
      return result;
    }
  };
}
function wrapMissingBuiltins(pi, bridge, options, wrapped, definitions, definitionGenerations, activeGeneration = () => STANDALONE_GENERATION, isReady = () => true, sessionIdFor = fixedFallbackSessionId(), onTrustWithdrawn = () => void 0) {
  const boundGeneration = activeGeneration() ?? STANDALONE_GENERATION;
  const permissionPolicy = options.permissionPolicy ?? compileBuiltinPermissionPolicy(options.descriptor, {});
  if (permissionPolicy === void 0) throw new Error("Pi permission policy descriptor is invalid; run /ca-doctor.");
  const getMode = options.getMode ?? (() => "execute");
  for (const name of ["bash", "write", "edit", "read"]) {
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
      onTrustWithdrawn
    );
    pi.registerTool(definition);
    definitions?.set(name, definition);
    definitionGenerations?.set(name, boundGeneration);
    wrapped.add(name);
  }
}
var EnforcementInstaller = class {
  bootstrapInstalled = false;
  bootstrapActive = false;
  ready = false;
  guardInstalled = false;
  resultsInstalled = false;
  wrapped = /* @__PURE__ */ new Set();
  definitions = /* @__PURE__ */ new Map();
  definitionGenerations = /* @__PURE__ */ new Map();
  fallbackSessionId;
  lifecycleGeneration;
  trustRevoked = false;
  delegatedBuiltins;
  sessionIdFor(context) {
    const native = nativeSessionId(context);
    if (native !== void 0) return native;
    this.fallbackSessionId ??= randomUUID2();
    return this.fallbackSessionId;
  }
  ensureBootstrap(pi, descriptor) {
    if (this.bootstrapInstalled) return;
    pi.on("tool_call", (event) => {
      if (!this.bootstrapActive || this.ready) return void 0;
      const name = typeof event.toolName === "string" ? event.toolName : "";
      if ((descriptor[name] ?? "OTHER") === "READ") return void 0;
      return {
        block: true,
        reason: "codeArbiter enforcement is not ready; this Pi tool is potentially mutating and is blocked; run /ca-doctor."
      };
    });
    this.bootstrapInstalled = true;
  }
  beginBlockedGeneration() {
    this.bootstrapActive = true;
    this.ready = false;
    this.trustRevoked = false;
    this.fallbackSessionId = randomUUID2();
    this.lifecycleGeneration = Object.freeze({});
  }
  /**
   * Retires the ready lifecycle the instant live project trust stops being
   * affirmative. Every wrapper stays bound to the previous generation, so its
   * mutators fail closed and its reads fall back to the untrusted native path.
   * Enforcement only returns through a new affirmatively trusted session.
   */
  revokeForTrustWithdrawal() {
    if (this.trustRevoked || this.lifecycleGeneration === void 0) return;
    this.trustRevoked = true;
    this.ready = false;
    this.lifecycleGeneration = Object.freeze({});
  }
  beginActivation() {
    this.beginBlockedGeneration();
  }
  beginBootstrap() {
    this.beginBlockedGeneration();
  }
  markReady() {
    if (this.bootstrapActive && !this.trustRevoked) this.ready = true;
  }
  deactivate() {
    this.bootstrapActive = false;
    this.ready = false;
    this.trustRevoked = false;
    this.fallbackSessionId = void 0;
    this.lifecycleGeneration = void 0;
    this.delegatedBuiltins = void 0;
  }
  ensureGuard(pi, descriptor, wrapperSourcePath) {
    if (this.guardInstalled) return;
    guardUnknownTools(pi, descriptor, wrapperSourcePath, () => this.bootstrapActive);
    this.guardInstalled = true;
  }
  ensureResults(pi, bridge, descriptor) {
    if (this.resultsInstalled) return;
    bridgeToolResults(pi, bridge, descriptor, () => this.lifecycleGeneration);
    this.resultsInstalled = true;
  }
  ensureBuiltins(pi, bridge, options) {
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
      () => this.revokeForTrustWithdrawal()
    );
    if (this.lifecycleGeneration !== void 0) {
      this.delegatedBuiltins = { pi, bridge, options, generation: this.lifecycleGeneration };
    }
  }
  /** Parent dispatch cannot revive enforcement after the host withdraws trust. */
  delegationReady(context) {
    const saved = this.delegatedBuiltins;
    if (!saved || saved.generation !== this.lifecycleGeneration || !this.ready) return false;
    if (!liveProjectTrust(context, saved.options.projectTrust) || !liveProjectTrust(void 0, saved.options.projectTrust)) {
      this.revokeForTrustWithdrawal();
      return false;
    }
    return context.cwd === saved.options.cwd && currentMode(saved.options.getMode ?? (() => "execute")) === "execute" && confirmationUi(context) !== void 0 && registryOwns(saved.pi, "codearbiter_dispatch", saved.options.wrapperSourcePath);
  }
  /** Reuse the parent's final gate while substituting only its owned effect executor.
   * Context is the original parent dispatch context, never child-supplied data. */
  async executeDelegated(tool, toolCallId, params, signal, context, effect, executionDescription) {
    const declined = () => ({ admitted: false, result: {
      isError: true,
      content: [{ type: "text", text: "Parent permission gate refused the delegated operation." }]
    } });
    if (confirmationUi(context) === void 0) {
      return { ...declined(), reason: "no-parent-ui" };
    }
    const saved = this.delegatedBuiltins;
    if (saved === void 0 || saved.generation !== this.lifecycleGeneration || !this.ready) {
      return declined();
    }
    const { pi, bridge, options, generation } = saved;
    const policy = options.permissionPolicy ?? compileBuiltinPermissionPolicy(options.descriptor, {});
    if (policy === void 0) return declined();
    let admitted = false;
    const registered = this.definitions.get(tool);
    if (!registered || this.definitionGenerations.get(tool) !== generation) return declined();
    const registeredExecute = registered.execute;
    const factory = options.factories[tool];
    let snapshot;
    try {
      snapshot = canonicalSnapshot(params);
    } catch {
      return declined();
    }
    const confirmation = delegationMessage(tool, options.cwd, snapshot, executionDescription);
    const definition = wrappedDefinition(
      pi,
      tool,
      () => registered,
      () => registered,
      options.descriptor[tool] ?? "OTHER",
      options.cwd,
      bridge,
      generation,
      () => this.lifecycleGeneration,
      () => this.ready,
      (ctx) => this.sessionIdFor(ctx),
      policy,
      options.getMode ?? (() => "execute"),
      options.permissionAudit,
      options.wrapperSourcePath,
      options.projectTrust,
      () => this.revokeForTrustWithdrawal(),
      false,
      tool,
      {
        confirmation,
        current: () => this.delegatedBuiltins === saved && this.definitions.get(tool) === registered && registered.execute === registeredExecute && options.factories[tool] === factory && context.cwd === options.cwd && currentMode(options.getMode ?? (() => "execute")) === "execute" && confirmationUi(context) !== void 0 && matchesSnapshot(params, snapshot),
        effect: async (approved, current) => {
          admitted = true;
          return await effect(approved, current);
        }
      }
    );
    try {
      const result = await definition.execute(toolCallId, snapshot, signal, void 0, context);
      return { admitted, result };
    } catch (error) {
      if (admitted) throw error;
      return declined();
    }
  }
  ensureCustomTool(pi, bridge, options) {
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
    const permissionPolicy = options.permissionPolicy ?? compileBuiltinPermissionPolicy(options.descriptor, {});
    if (permissionPolicy === void 0) throw new Error("Pi permission policy descriptor is invalid; run /ca-doctor.");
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
      options.getMode ?? (() => "execute"),
      options.permissionAudit,
      options.wrapperSourcePath,
      options.projectTrust,
      () => this.revokeForTrustWithdrawal(),
      false,
      bridgeToolName
    );
    pi.registerTool(definition);
    this.definitions.set(options.name, definition);
    this.definitionGenerations.set(options.name, boundGeneration);
    this.wrapped.add(options.name);
  }
  async runDoctorWrapperSelfTest(signal) {
    const bash = this.definitions.get("bash");
    if (bash === void 0) throw new Error("The active Pi bash wrapper is unavailable; run /ca-doctor.");
    return await bash.execute(
      "codearbiter-doctor-wrapper-self-test",
      { command: "git add --all --dry-run" },
      signal ?? new AbortController().signal
    );
  }
};
function samePath(left, right) {
  const equal = (a, b) => process.platform === "win32" ? a.toLowerCase() === b.toLowerCase() : a === b;
  if (equal(left, right)) return true;
  try {
    return equal(realpathSync2(left), realpathSync2(right));
  } catch {
    return false;
  }
}
function guardUnknownTools(pi, descriptor, wrapperSourcePath, isActive = () => true) {
  pi.on("tool_call", (event) => {
    if (!isActive()) return void 0;
    const name = typeof event.toolName === "string" ? event.toolName : "";
    const category = descriptor[name] ?? "OTHER";
    if (category === "OTHER") {
      return { block: true, reason: "An unknown Pi tool is potentially mutating and is blocked; classify it in the generated descriptor or run /ca-doctor." };
    }
    if (category === "READ") return void 0;
    const active = new Set(pi.getActiveTools());
    const info = pi.getAllTools().find((tool) => tool.name === name);
    if (!active.has(name) || info === void 0 || !samePath(info.sourceInfo.path, wrapperSourcePath)) {
      return { block: true, reason: `Governed Pi tool ${name} has source drift or no active final-execution wrapper; mutation blocked; run /ca-doctor.` };
    }
    return void 0;
  });
}
function bridgeToolResults(pi, bridge, descriptor, activeGeneration = () => STANDALONE_GENERATION) {
  pi.on("tool_result", async (event, context) => {
    const generation = activeGeneration();
    if (generation === void 0) return void 0;
    const name = typeof event.toolName === "string" ? event.toolName : "";
    const category = descriptor[name] ?? "OTHER";
    if (category !== "WRITE" && category !== "EDIT") return void 0;
    const toolCallId = typeof event.toolCallId === "string" && event.toolCallId !== "" ? event.toolCallId : void 0;
    let response;
    try {
      response = await bridge.call({
        version: 1,
        event: "tool_result",
        cwd: context.cwd,
        tool: name,
        input: event.input,
        result: { content: event.content, isError: event.isError === true },
        ...toolCallId === void 0 ? {} : { correlation: auditCorrelation(toolCallId) }
      }, context.signal ?? new AbortController().signal);
    } catch (error) {
      if (activeGeneration() !== generation) return void 0;
      throw error;
    }
    if (activeGeneration() !== generation) return void 0;
    if (response.outcome === "warn" && response.message !== void 0) {
      context.ui.notify(response.message, "warning");
    }
    return applyToolResultNotice(event, response);
  });
}

// src/delegation-contract.ts
import { createHash as createHash5, timingSafeEqual } from "node:crypto";
import { types as utilTypes3 } from "node:util";
var DELEGATION_PROFILE = "trusted-host-exact-operation-v1";
var BOOTSTRAP_ENVELOPE_VERSION = 2;
var MAX_BOOTSTRAP_BYTES = 512;
var OPERATION_PROTOCOL_VERSION = 1;
var MAX_OPERATION_REQUEST_BYTES = 1048576;
var MAX_OPERATION_RESULT_TEXT_BYTES = 65536;
var MAX_BASH_COMMAND_BYTES = 131072;
var MAX_BASH_TIMEOUT_SECONDS = 600;
var MAX_EDITS_PER_OPERATION = 64;
var DELEGATED_TOOLS = Object.freeze(["write", "edit", "bash"]);
var ADMISSION_STATES = Object.freeze(["admitted", "denied", "cancelled", "expired", "revoked", "unavailable"]);
var EXECUTION_STATES = Object.freeze(["not-started", "executing", "completed", "failed", "outcome-unknown"]);
var CONTAINMENT_STATES = Object.freeze(["not-applicable", "running", "verified-stopped", "unverified"]);
var OBSERVATION_STATES = Object.freeze(["exact", "target-state-only", "unavailable", "stale"]);
var RECOVERY_STATES = Object.freeze(["none", "read-only-reconciliation", "new-operation-required", "dependent-resource-held"]);
var DELEGATION_REASONS = Object.freeze([
  "protocol-invalid",
  "token-invalid",
  "sequence-invalid",
  "digest-mismatch",
  "operation-id-reused",
  "grant-expired",
  "grant-revoked",
  "grant-exhausted",
  "tool-not-delegated",
  "target-invalid",
  "permission-denied",
  "no-parent-ui",
  "journal-unavailable",
  "journal-unknown",
  "containment-unverified",
  "executor-failed",
  "executor-unavailable",
  "busy"
]);
var HEX32 = /^[0-9a-f]{32}$/u;
var HEX64 = /^[0-9a-f]{64}$/u;
var REQUEST_ID = /^[A-Za-z0-9_-]{1,64}$/u;
var ENDPOINT = /^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})\/v1\/operation$/u;
var DelegationContractError = class extends Error {
  constructor(reason) {
    super(`codeArbiter delegation refused (${reason}).`);
    this.reason = reason;
    this.name = "DelegationContractError";
  }
  reason;
};
function refuse(reason) {
  throw new DelegationContractError(reason);
}
function plainRecord(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value) || utilTypes3.isProxy(value)) return false;
  const prototype = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}
function exactKeys2(value, required, optional = []) {
  const keys = Object.keys(value);
  return required.every((key) => Object.prototype.hasOwnProperty.call(value, key)) && keys.every((key) => required.includes(key) || optional.includes(key)) && Reflect.ownKeys(value).length === keys.length;
}
function boundedText(value, maxBytes) {
  return typeof value === "string" && !value.includes("\0") && Buffer.byteLength(value, "utf8") <= maxBytes;
}
function canonicalJson(value, depth = 0) {
  if (depth > 16) refuse("protocol-invalid");
  if (value === null || typeof value === "boolean") return JSON.stringify(value);
  if (typeof value === "number") return Number.isFinite(value) ? JSON.stringify(value) : refuse("protocol-invalid");
  if (typeof value === "string") return JSON.stringify(value);
  if (Array.isArray(value) && !utilTypes3.isProxy(value)) {
    return `[${value.map((item) => canonicalJson(item, depth + 1)).join(",")}]`;
  }
  if (!plainRecord(value)) refuse("protocol-invalid");
  return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key], depth + 1)}`).join(",")}}`;
}
function parseCanonical(text) {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    refuse("protocol-invalid");
  }
  let canonical;
  try {
    canonical = canonicalJson(value);
  } catch {
    refuse("protocol-invalid");
  }
  if (canonical !== text) refuse("protocol-invalid");
  return value;
}
function deepFreeze(value) {
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}
function operationDigest(tool, params) {
  return createHash5("sha256").update(canonicalJson({ profile: DELEGATION_PROFILE, tool, params }), "utf8").digest("hex");
}
function encodeBootstrapEnvelope(envelope) {
  if (!HEX32.test(envelope.nonce)) refuse("protocol-invalid");
  if (envelope.delegation !== void 0 && (!ENDPOINT.test(envelope.delegation.endpoint) || Number(ENDPOINT.exec(envelope.delegation.endpoint)[1]) > 65535 || !HEX64.test(envelope.delegation.token))) refuse("protocol-invalid");
  const text = canonicalJson({
    v: BOOTSTRAP_ENVELOPE_VERSION,
    nonce: envelope.nonce,
    ...envelope.delegation === void 0 ? {} : {
      delegation: { endpoint: envelope.delegation.endpoint, token: envelope.delegation.token }
    }
  });
  if (Buffer.byteLength(text, "utf8") > MAX_BOOTSTRAP_BYTES) refuse("protocol-invalid");
  return text;
}
function decodeBootstrapEnvelope(text) {
  if (typeof text !== "string" || Buffer.byteLength(text, "utf8") > MAX_BOOTSTRAP_BYTES) refuse("protocol-invalid");
  const value = parseCanonical(text);
  if (!plainRecord(value) || !exactKeys2(value, ["v", "nonce"], ["delegation"]) || value.v !== BOOTSTRAP_ENVELOPE_VERSION || typeof value.nonce !== "string" || !HEX32.test(value.nonce)) {
    refuse("protocol-invalid");
  }
  if (value.delegation === void 0) return Object.freeze({ nonce: value.nonce });
  const delegation = value.delegation;
  if (!plainRecord(delegation) || !exactKeys2(delegation, ["endpoint", "token"]) || typeof delegation.endpoint !== "string" || !ENDPOINT.test(delegation.endpoint) || Number(ENDPOINT.exec(delegation.endpoint)[1]) > 65535 || typeof delegation.token !== "string" || !HEX64.test(delegation.token)) refuse("protocol-invalid");
  return Object.freeze({
    nonce: value.nonce,
    delegation: Object.freeze({ endpoint: delegation.endpoint, token: delegation.token })
  });
}
function validDelegatedParams(tool, params) {
  if (!plainRecord(params)) return false;
  if (tool === "write") {
    return exactKeys2(params, ["path", "content"]) && boundedText(params.path, 4096) && params.path !== "" && boundedText(params.content, MAX_OPERATION_REQUEST_BYTES);
  }
  if (tool === "edit") {
    const edits = params.edits;
    return exactKeys2(params, ["path", "edits"]) && boundedText(params.path, 4096) && params.path !== "" && Array.isArray(edits) && !utilTypes3.isProxy(edits) && edits.length > 0 && edits.length <= MAX_EDITS_PER_OPERATION && edits.every((edit) => plainRecord(edit) && exactKeys2(edit, ["oldText", "newText"]) && boundedText(edit.oldText, MAX_OPERATION_REQUEST_BYTES) && edit.oldText !== "" && boundedText(edit.newText, MAX_OPERATION_REQUEST_BYTES));
  }
  return exactKeys2(params, ["command"], ["timeout"]) && boundedText(params.command, MAX_BASH_COMMAND_BYTES) && params.command.trim() !== "" && (params.timeout === void 0 || typeof params.timeout === "number" && Number.isFinite(params.timeout) && params.timeout > 0 && params.timeout <= MAX_BASH_TIMEOUT_SECONDS);
}
function encodeOperationRequest(input) {
  if (!Number.isSafeInteger(input.seq) || input.seq < 1 || !REQUEST_ID.test(input.requestId) || !DELEGATED_TOOLS.includes(input.tool) || !validDelegatedParams(input.tool, input.params)) refuse("protocol-invalid");
  const text = canonicalJson({
    v: OPERATION_PROTOCOL_VERSION,
    seq: input.seq,
    requestId: input.requestId,
    tool: input.tool,
    params: input.params,
    digest: operationDigest(input.tool, input.params)
  });
  if (Buffer.byteLength(text, "utf8") > MAX_OPERATION_REQUEST_BYTES) refuse("protocol-invalid");
  return text;
}
function validResult(value) {
  return plainRecord(value) && exactKeys2(value, ["content", "isError"]) && typeof value.isError === "boolean" && Array.isArray(value.content) && value.content.length <= 16 && value.content.every((block) => plainRecord(block) && exactKeys2(block, ["type", "text"]) && block.type === "text" && boundedText(block.text, MAX_OPERATION_RESULT_TEXT_BYTES));
}
function consistentAxes(response) {
  const { admission, execution, result, reason } = response;
  if (admission !== "admitted") {
    return execution === "not-started" && result === void 0 && reason !== void 0 && response.containment === "not-applicable";
  }
  if (response.observation === "stale" && execution !== "failed") return false;
  if (execution === "executing") return result === void 0 && response.recovery !== "none";
  if (response.containment === "running") return false;
  if (execution === "completed") return result !== void 0 && reason === void 0;
  if (execution === "outcome-unknown") return result === void 0 && response.recovery !== "none";
  if (execution === "failed") return reason !== void 0 || result !== void 0;
  return result === void 0 && reason !== void 0;
}
function decodeOperationResponse(text) {
  if (typeof text !== "string" || Buffer.byteLength(text, "utf8") > 16 * MAX_OPERATION_RESULT_TEXT_BYTES + 4096) refuse("protocol-invalid");
  const value = parseCanonical(text);
  if (!plainRecord(value) || !exactKeys2(value, ["v", "requestId", "admission", "execution", "containment", "observation", "recovery"], ["reason", "result"]) || value.v !== OPERATION_PROTOCOL_VERSION || typeof value.requestId !== "string" || !REQUEST_ID.test(value.requestId) || !ADMISSION_STATES.includes(value.admission) || !EXECUTION_STATES.includes(value.execution) || !CONTAINMENT_STATES.includes(value.containment) || !OBSERVATION_STATES.includes(value.observation) || !RECOVERY_STATES.includes(value.recovery) || value.reason !== void 0 && !DELEGATION_REASONS.includes(value.reason) || value.result !== void 0 && !validResult(value.result)) refuse("protocol-invalid");
  const response = value;
  if (!consistentAxes(response)) refuse("protocol-invalid");
  return deepFreeze(response);
}
var JOURNAL_PHASES = Object.freeze(["claimed", "started", "observed"]);

// src/delegation-client.ts
import { randomUUID as randomUUID3 } from "node:crypto";
import { request as httpRequest } from "node:http";
var MAX_RESPONSE_BYTES = 11e5;
function createDelegationClient(endpoint) {
  decodeBootstrapEnvelope(encodeBootstrapEnvelope({ nonce: "0".repeat(32), delegation: endpoint }));
  const connection = Object.freeze({ endpoint: endpoint.endpoint, token: endpoint.token });
  let sequence = 0;
  let tail = Promise.resolve();
  return Object.freeze({
    execute(tool, params, signal) {
      const text = encodeOperationRequest({ seq: ++sequence, requestId: randomUUID3(), tool, params });
      const send = () => new Promise((resolve6, reject) => {
        if (signal?.aborted) {
          reject(new Error("Delegation cancelled."));
          return;
        }
        const request = httpRequest(
          connection.endpoint,
          {
            method: "POST",
            signal,
            headers: { authorization: `Bearer ${connection.token}`, "content-type": "application/json", "content-length": Buffer.byteLength(text) }
          },
          (response2) => {
            if (response2.statusCode !== 200) {
              response2.resume();
              reject(new Error("Delegation unavailable."));
              return;
            }
            const chunks = [];
            let bytes = 0;
            response2.on("data", (raw) => {
              bytes += raw.length;
              if (bytes > MAX_RESPONSE_BYTES) {
                response2.destroy();
                reject(new Error("Delegation response exceeded bounds."));
              } else chunks.push(raw);
            });
            response2.on("error", () => reject(new Error("Delegation response unavailable.")));
            response2.on("end", () => {
              try {
                resolve6(decodeOperationResponse(Buffer.concat(chunks).toString("utf8")));
              } catch {
                reject(new Error("Delegation response invalid."));
              }
            });
          }
        );
        request.setTimeout(61e4, () => request.destroy(new Error("Delegation timed out.")));
        request.on("error", () => reject(new Error("Delegation transport unavailable; effect outcome is unknown.")));
        request.end(text);
      });
      const response = tail.then(send);
      tail = response.catch(() => void 0);
      return response;
    }
  });
}
function delegatedToolFactory(tool, native, client, ready) {
  return (cwd) => {
    const metadata = native(cwd);
    return { ...metadata, execute: async (_id, params, signal) => {
      if (!ready()) throw new Error("Delegated child is not ready.");
      try {
        const response = await client.execute(tool, params, signal);
        if (response.result !== void 0) return { ...response.result, details: response };
        return { content: [{ type: "text", text: JSON.stringify(response) }], isError: true, details: response };
      } catch {
        return { content: [{ type: "text", text: "Parent delegation unavailable; effect outcome may be unknown. Observe before any new attempt." }], isError: true };
      }
    } };
  };
}

// src/child-extension.ts
var HANDSHAKE_COMMAND = "codearbiter-internal-child-handshake";
var NONCE = /^[0-9a-f]{32}$/u;
var HANDSHAKE_ARGS = /^([0-9a-f]{32}) ([0-9a-f]{32})$/u;
var CHILD_TOOLS = /* @__PURE__ */ new Set(["read", "bash", "edit", "write"]);
function fixedFailure(message) {
  return new Error(`codeArbiter child handshake ${message}; child remains blocked; run /ca-doctor.`);
}
function installChild(pi, dependencies) {
  const descriptor = dependencies.descriptor ?? { read: "READ", bash: "EXEC", edit: "EDIT", write: "WRITE" };
  const enforcement = new EnforcementInstaller();
  let consumed = false;
  let activeCwd = dependencies.cwd;
  let wrappersInstalled = false;
  let handshakeReady = false;
  const delegation = dependencies.delegation === void 0 ? void 0 : createDelegationClient(dependencies.delegation);
  enforcement.ensureBootstrap(pi, descriptor);
  enforcement.beginActivation();
  if (dependencies.wrapperSourcePath !== void 0) enforcement.ensureGuard(pi, descriptor, dependencies.wrapperSourcePath);
  if (dependencies.bridge !== void 0) enforcement.ensureResults(pi, dependencies.bridge, descriptor);
  const installWrappers = (cwd) => {
    if (dependencies.bridge === void 0 || dependencies.factories === void 0 || dependencies.wrapperSourcePath === void 0) return false;
    enforcement.ensureBuiltins(pi, dependencies.bridge, {
      cwd,
      descriptor,
      factories: dependencies.factories,
      nativeFactories: dependencies.nativeFactories ?? dependencies.factories,
      wrapperSourcePath: dependencies.wrapperSourcePath,
      // The child runs deliberately with Pi project trust false: its handshake
      // rejects any context whose isProjectTrusted is not false, and its authority
      // is the consumed nonce plus the operator attestation, not project trust.
      projectTrust: "not-required"
    });
    if (delegation !== void 0) {
      for (const tool of ["write", "edit", "bash"]) {
        if (pi.getActiveTools().includes(tool)) {
          pi.registerTool(delegatedToolFactory(tool, dependencies.factories[tool], delegation, () => handshakeReady)(cwd));
        }
      }
    }
    wrappersInstalled = true;
    return true;
  };
  pi.on("session_start", (_event, context) => {
    handshakeReady = false;
    activeCwd = context.cwd;
    enforcement.beginBootstrap();
    installWrappers(context.cwd);
  });
  pi.on("session_shutdown", () => {
    handshakeReady = false;
    enforcement.deactivate();
    consumed = true;
  });
  pi.registerCommand(HANDSHAKE_COMMAND, {
    handler: async (args, context) => {
      if (dependencies.marker !== "1") throw fixedFailure("has no validated subagent marker");
      if (consumed) throw fixedFailure("nonce was already consumed");
      if (dependencies.expectedNonce === void 0) throw fixedFailure("capability is missing");
      if (!NONCE.test(dependencies.expectedNonce)) throw fixedFailure("capability is malformed");
      const framing = HANDSHAKE_ARGS.exec(args.trim());
      if (framing === null) throw fixedFailure("nonce or challenge is malformed");
      const [, nonce, challenge] = framing;
      if (nonce === void 0 || challenge === void 0) throw fixedFailure("nonce or challenge is malformed");
      if (nonce !== dependencies.expectedNonce) throw fixedFailure("nonce does not match the parent capability");
      consumed = true;
      const cwd = activeCwd ?? context.cwd;
      if (cwd !== void 0) installWrappers(cwd);
      if (!wrappersInstalled) throw fixedFailure("enforcement is unavailable");
      const activeTools = [...pi.getActiveTools()].sort();
      let projectTrusted;
      try {
        projectTrusted = context.isProjectTrusted?.() ?? true;
      } catch {
        throw fixedFailure("attestation context is unavailable");
      }
      if (context.mode !== "rpc" || context.hasUI !== true || context.ui.confirm === void 0 || projectTrusted !== false || typeof cwd !== "string" || cwd === "" || context.model === void 0 || typeof context.model.provider !== "string" || context.model.provider === "" || typeof context.model.id !== "string" || context.model.id === "" || new Set(activeTools).size !== activeTools.length || activeTools.some((tool) => !CHILD_TOOLS.has(tool) || descriptor[tool] === void 0)) {
        throw fixedFailure("attestation context is invalid");
      }
      const digest = childAttestationDigest({
        nonce,
        challenge,
        cwd,
        provider: context.model.provider,
        model: context.model.id,
        tools: activeTools,
        projectTrusted: false,
        mode: "rpc"
      });
      let confirmed;
      try {
        confirmed = await context.ui.confirm(CHILD_ATTESTATION_TITLE, digest, { timeout: CHILD_ATTESTATION_TIMEOUT_MS });
      } catch {
        throw fixedFailure("attestation confirmation failed");
      }
      if (!confirmed) throw fixedFailure("attestation confirmation was rejected");
      enforcement.markReady();
      handshakeReady = true;
    }
  });
}
async function readChildBootstrap(source = createReadStream("", { fd: 3, autoClose: true })) {
  let value = "";
  let bytes = 0;
  try {
    for await (const chunk of source) {
      const text = typeof chunk === "string" ? chunk : chunk.toString("utf8");
      bytes += Buffer.byteLength(text, "utf8");
      if (bytes > MAX_BOOTSTRAP_BYTES) throw fixedFailure("capability is oversized");
      value += text;
    }
  } catch (error) {
    if (error instanceof Error && error.message.startsWith("codeArbiter child handshake")) throw error;
    throw fixedFailure("capability pipe is unavailable");
  }
  try {
    return decodeBootstrapEnvelope(value);
  } catch {
    throw fixedFailure("capability is malformed");
  }
}
async function readChildCapability(source) {
  return (await readChildBootstrap(source)).nonce;
}
function loadToolClasses(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw fixedFailure("descriptor is unavailable");
  const allowed = /* @__PURE__ */ new Set(["EXEC", "WRITE", "EDIT", "READ", "OTHER"]);
  const descriptor = {};
  for (const [name, category] of Object.entries(value)) {
    if (name === "" || typeof category !== "string" || !allowed.has(category)) throw fixedFailure("descriptor is invalid");
    descriptor[name] = category;
  }
  return Object.freeze(descriptor);
}
async function codeArbiterPiChild(pi) {
  if (process.env.CODEARBITER_SUBAGENT !== "1") throw fixedFailure("has no validated subagent marker");
  const bootstrap = await readChildBootstrap();
  const expectedNonce = bootstrap.nonce;
  const runtimeIdentity = await resolvePiRuntimeIdentity();
  const direction = compatibilityDirection({ piVersion: runtimeIdentity.version, nodeVersion: process.versions.node, pythonMajor: 3 });
  if (direction !== null) throw new Error(direction);
  const runtime = await loadPiRuntime(runtimeIdentity);
  const modulePath = await realpath4(fileURLToPath2(import.meta.url));
  let packageRoot = dirname3(modulePath);
  while (true) {
    try {
      const manifest = JSON.parse(await readFile2(resolve5(packageRoot, "package.json"), "utf8"));
      if (manifest.name === "@arbiterforge/ca-pi") break;
    } catch {
    }
    const parent = dirname3(packageRoot);
    if (parent === packageRoot) throw fixedFailure("could not locate the ca-pi package");
    packageRoot = parent;
  }
  const cwd = process.cwd();
  const python = resolvePythonCommand(process.platform, void 0, packageRoot, cwd);
  const gitExecutable = resolveGitExecutable(cwd);
  const descriptor = loadToolClasses(define_CODEARBITER_PI_TOOL_CLASSES_default);
  const bridge = new BridgeClient({
    bridgeScript: resolve5(packageRoot, "hooks", "pi-bridge.py"),
    packageRoot,
    pythonExecutable: python.executable,
    pythonPrefixArgs: python.prefixArgs,
    gitExecutable,
    toolClasses: descriptor
  });
  const factories = {
    bash: (root) => {
      const settings = runtime.SettingsManager.create(root, runtime.getAgentDir(), { projectTrusted: false });
      return runtime.createBashToolDefinition(root, { commandPrefix: settings.getShellCommandPrefix(), shellPath: settings.getShellPath() });
    },
    read: (root) => {
      const settings = runtime.SettingsManager.create(root, runtime.getAgentDir(), { projectTrusted: false });
      return runtime.createReadToolDefinition(root, { autoResizeImages: settings.getImageAutoResize() });
    },
    edit: (root) => runtime.createEditToolDefinition(root),
    write: (root) => runtime.createWriteToolDefinition(root)
  };
  installChild(pi, {
    marker: process.env.CODEARBITER_SUBAGENT,
    expectedNonce,
    cwd,
    wrapperSourcePath: modulePath,
    descriptor,
    bridge,
    factories,
    nativeFactories: factories,
    ...bootstrap.delegation === void 0 ? {} : { delegation: bootstrap.delegation }
  });
}
export {
  codeArbiterPiChild as default,
  installChild,
  readChildBootstrap,
  readChildCapability
};
