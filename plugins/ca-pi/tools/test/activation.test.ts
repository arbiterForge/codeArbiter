import { access, link, mkdir, mkdtemp, readFile, readdir, realpath, rename, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { createHash } from "node:crypto";
import { resolve } from "node:path";

import { afterEach, describe, expect, test, vi } from "vitest";

import { isEnabled, readCachedUpdateVersion } from "../src/activation.ts";
import { BridgeClient } from "../src/bridge.ts";
import * as bridgeModule from "../src/bridge.ts";
import * as runtimeModule from "../src/runtime-resolver.ts";
import { createDelegationClient } from "../src/delegation-client.ts";
import { operationId } from "../src/delegation-contract.ts";
import { openDelegationJournal } from "../src/delegation-journal.ts";
import { runPiChild } from "../src/runner.ts";
import type {
  BridgePort,
  PiWorkflowRecoverySnapshot,
  BridgeRequest,
  BridgeResponse,
  CommandCatalogEntry,
  ExtensionContextPort,
  ParentPiPort,
  ToolDefinitionPort,
} from "../src/contracts.ts";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import * as extensionModule from "../src/extension.ts";
import { boundedPiEnvironment, createCodeArbiterPi, installParent, loadPersonaFrom, renderPiDoctorReportBlock, resolvePiBackgroundShell } from "../src/extension.ts";
import { collectPiDoctorInput, diagnosePi, formatPiDoctorReport } from "../src/doctor.ts";
import type { NativeBackgroundController } from "../src/commands.ts";

// Keep dispatch's real role selection and private launch closure, without starting a Pi host.
vi.mock("../src/runner.ts", async (original) => ({
  ...await original<typeof import("../src/runner.ts")>(), runPiChild: vi.fn(),
}));

type Handler = (event: Record<string, unknown>, context: ExtensionContextPort) => unknown;

interface ActivationFixture {
  name: string;
  text: string;
  enabled: boolean;
  malformed: boolean;
}

interface ActivationContract {
  version: number;
  canonicalParser: string;
  fixtures: ActivationFixture[];
}

class FakeBridge implements BridgePort {
  readonly calls: BridgeRequest[] = [];
  private readonly contexts = ["stage: implementation\nhost: pi", "stage: verification\nhost: pi"];

  async call(request: BridgeRequest, _signal: AbortSignal): Promise<BridgeResponse> {
    this.calls.push(structuredClone(request));
    return { version: 1, outcome: "notice", context: this.contexts.shift() ?? "host: pi" };
  }
}

class FakePi implements ParentPiPort {
  readonly handlers = new Map<string, Handler[]>();
  readonly registered = new Map<string, { description?: string; handler: (args: string, ctx: ExtensionContextPort) => unknown }>();
  readonly userMessages: string[] = [];
  readonly statusCalls: Array<{ key: string; text: string | undefined }> = [];
  readonly notifications: Array<{ message: string; level?: "info" | "warning" | "error" }> = [];
  readonly extraCommands: ReturnType<ParentPiPort["getCommands"]> = [];

  constructor(private readonly packageRoot: string, private readonly catalog: CommandCatalogEntry[]) {}

  on(event: string, handler: Handler): void {
    const values = this.handlers.get(event) ?? [];
    values.push(handler);
    this.handlers.set(event, values);
  }

  registerCommand(
    name: string,
    options: { description?: string; handler: (args: string, ctx: ExtensionContextPort) => unknown },
  ): void {
    this.registered.set(name, options);
  }

  sendUserMessage(content: string): void {
    this.userMessages.push(content);
  }

  getCommands() {
    const sourceInfo = {
      path: resolve(this.packageRoot, "extensions", "codearbiter.js"),
      source: "fixture",
      scope: "user",
      origin: "package",
      baseDir: this.packageRoot,
    } as const;
    return [
      ...[...this.registered.keys()].map((name) => ({ name, source: "extension" as const, sourceInfo })),
      ...this.catalog.map((entry) => ({
        name: `skill:ca-${entry.name}`,
        source: "skill" as const,
        sourceInfo: {
          ...sourceInfo,
          path: resolve(this.packageRoot, ...entry.skillPath.split("/")),
        },
      })),
      ...this.extraCommands,
    ];
  }

  context(cwd: string, projectTrusted: boolean | null = true): ExtensionContextPort {
    const context: ExtensionContextPort = {
      cwd,
      signal: undefined,
      ui: {
        notify: (message, level) => { this.notifications.push({ message, level }); },
        setStatus: (key, text) => this.statusCalls.push({ key, text }),
      },
    };
    if (projectTrusted !== null) context.isProjectTrusted = () => projectTrusted;
    return context;
  }

  async emit(event: string, payload: Record<string, unknown>, context: ExtensionContextPort): Promise<unknown[]> {
    const results = [];
    for (const handler of this.handlers.get(event) ?? []) results.push(await handler({ type: event, ...payload }, context));
    return results;
  }
}

const roots: string[] = [];
const TRUST_REQUIRED = "codeArbiter host: pi waiting for project trust - run /trust in Pi, approve this project, then start a new session";

async function project(context: string): Promise<string> {
  const root = await mkdtemp(resolve(tmpdir(), "ca-pi-activation-"));
  roots.push(root);
  if (context !== "") {
    await mkdir(resolve(root, ".codearbiter"), { recursive: true });
    await writeFile(resolve(root, ".codearbiter", "CONTEXT.md"), context, "utf8");
  }
  return root;
}

afterEach(async () => {
  await Promise.all(roots.splice(0).map((root) => rm(root, { recursive: true, force: true })));
});

describe("Pi activation", () => {
  test("workflow recovery presentation is independent of persona, dedups each delivered sink and refreshes changed pages", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n"); const packageRoot = await project("");
    const host = new FakePi(packageRoot, []); const bridge = new FakeBridge();
    let page: PiWorkflowRecoverySnapshot = { status: "partial", revision: 1, pending: 1, claimed: 0, unavailable: 0,
      cursor: "next", bytesRead: 10, reason: null, notice: "Inventory partial: unscanned obligations unknown.", fingerprint: "a".repeat(64) };
    let reads = 0;
    installParent(host, { packageRoot, catalog: [], bridge, loadPersona: async () => { throw Error("persona unavailable"); },
      readWorkflowRecovery: async () => { reads++; return page; } });
    const context = { ...host.context(cwd), mode: "rpc" as const, hasUI: false };
    await host.emit("session_start", {}, context);
    expect(host.notifications.filter((notice) => notice.message === page.notice)).toHaveLength(0);
    const first = await host.emit("before_agent_start", { systemPrompt: "BASE" }, context);
    expect(JSON.stringify(first)).toContain(page.notice);
    const repeated = await host.emit("before_agent_start", { systemPrompt: "BASE" }, context);
    expect(JSON.stringify(repeated)).not.toContain(page.notice);
    expect(host.notifications.filter((notice) => notice.message === page.notice)).toHaveLength(0);
    context.hasUI = true;
    expect(JSON.stringify(await host.emit("before_agent_start", {}, context))).not.toContain(page.notice);
    expect(host.notifications.filter((notice) => notice.message === page.notice)).toHaveLength(1);
    context.hasUI = false;
    page = { ...page, revision: 2, notice: "Changed recovery page.", fingerprint: "b".repeat(64) };
    expect(JSON.stringify(await host.emit("before_agent_start", {}, context))).toContain(page.notice);
    expect(host.notifications.filter((notice) => notice.message === page.notice)).toHaveLength(0);
    expect(reads).toBe(5);
  });
  test("workflow notice retries failed delivery and ignores retired or newly untrusted observations", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n"); const packageRoot = await project("");
    const host = new FakePi(packageRoot, []); const bridge = new FakeBridge();
    const page: PiWorkflowRecoverySnapshot = { status: "complete", revision: 1, pending: 1, claimed: 0, unavailable: 0,
      cursor: null, bytesRead: 10, reason: null, notice: "Pending recovery item.", fingerprint: "a".repeat(64) };
    let finish: ((value: PiWorkflowRecoverySnapshot) => void) | undefined;
    let delayed = false; let trusted = true; let fail = true;
    installParent(host, { packageRoot, catalog: [], bridge, loadPersona: async () => "PERSONA",
      readWorkflowRecovery: async () => delayed ? await new Promise((resolve) => { finish = resolve; }) : page });
    const context = host.context(cwd); context.hasUI = true; context.isProjectTrusted = () => trusted;
    const notify = context.ui.notify;
    context.ui.notify = (message, level) => { if (message === page.notice && fail) { fail = false; throw Error("delivery"); } notify(message, level); };
    await host.emit("session_start", {}, context);
    expect(host.notifications.filter((notice) => notice.message === page.notice)).toHaveLength(0);
    await host.emit("before_agent_start", {}, context);
    expect(host.notifications.filter((notice) => notice.message === page.notice)).toHaveLength(1);
    delayed = true;
    const stale = host.emit("before_agent_start", {}, context);
    await Promise.resolve(); trusted = false;
    finish?.({ ...page, notice: "Must not show.", fingerprint: "b".repeat(64) });
    expect(await stale).toEqual([undefined]);
    expect(host.notifications.some((notice) => notice.message === "Must not show.")).toBe(false);
    trusted = true;
    const retired = host.emit("before_agent_start", {}, context);
    await Promise.resolve(); await host.emit("session_shutdown", {}, context);
    finish?.({ ...page, notice: "Retired.", fingerprint: "c".repeat(64) });
    expect(await retired).toEqual([undefined]);
    expect(host.notifications.some((notice) => notice.message === "Retired.")).toBe(false);
  });
  test.each([false, null])("workflow recovery is never observed without affirmative trust: %j", async (trusted) => {
    const cwd = await project("---\narbiter: enabled\n---\n"); const packageRoot = await project(""); const host = new FakePi(packageRoot, []);
    let reads = 0;
    installParent(host, { packageRoot, catalog: [], bridge: new FakeBridge(), loadPersona: async () => "PERSONA",
      readWorkflowRecovery: async () => { reads++; return undefined; } });
    const context = host.context(cwd, trusted);
    await host.emit("session_start", {}, context); await host.emit("before_agent_start", {}, context);
    expect(reads).toBe(0);
  });
  test("unavailable workflow observation preserves a known pending page in the delivered prompt and independent work", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n"); const packageRoot = await project("");
    const host = new FakePi(packageRoot, []); let available = true;
    const page: PiWorkflowRecoverySnapshot = { status: "complete", revision: 1, pending: 1, claimed: 0, unavailable: 0,
      cursor: null, bytesRead: 10, reason: null, notice: "Retained pending page.", fingerprint: "a".repeat(64) };
    installParent(host, { packageRoot, catalog: [], bridge: new FakeBridge(), loadPersona: async () => "PERSONA",
      readWorkflowRecovery: async () => available ? page : undefined });
    const context = host.context(cwd); await host.emit("session_start", {}, context); available = false;
    const result = JSON.stringify(await host.emit("before_agent_start", { systemPrompt: "INDEPENDENT WORK" }, context));
    expect(result).toContain("Retained pending page."); expect(result).toContain("observation unavailable");
    expect(result).toContain("INDEPENDENT WORK");
  });
  test("disabled projects have zero workflow observers", async () => {
    const cwd = await project(""); const packageRoot = await project(""); const host = new FakePi(packageRoot, []);
    const observe = vi.fn(async () => undefined);
    installParent(host, { packageRoot, catalog: [], bridge: new FakeBridge(), loadPersona: async () => "PERSONA", readWorkflowRecovery: observe });
    await host.emit("session_start", {}, host.context(cwd)); await host.emit("before_agent_start", {}, host.context(cwd));
    expect(observe).not.toHaveBeenCalled();
  });
  test("delegation recovery observation is nonblocking and late results cannot notify a retired session", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n"); const packageRoot = await project("");
    const host = new FakePi(packageRoot, []); const bridge = new FakeBridge();
    let complete!: (value: { state: "pending"; count: number; operationIds: string[] }) => void;
    const recovery = new Promise<{ state: "pending"; count: number; operationIds: string[] }>((resolve) => { complete = resolve; });
    let observations = 0;
    installParent(host, { packageRoot, catalog: [], bridge, loadPersona: async () => "PERSONA",
      readDelegationRecovery: async () => { observations++; return await recovery; } });
    const context = host.context(cwd);
    await host.emit("session_start", {}, context);
    expect(observations).toBe(1); expect(bridge.calls.some((call) => call.event === "session_start")).toBe(true);
    await host.emit("session_shutdown", {}, context);
    complete({ state: "pending", count: 1, operationIds: ["a".repeat(64)] });
    await Promise.resolve(); await Promise.resolve();
    expect(host.notifications.filter((notice) => notice.message.includes("unresolved operation"))).toEqual([]);
  });
  test("bounds the OS environment and resolves the configured shell to an absolute identity", async () => {
    expect(boundedPiEnvironment({ SAFE: "1", OMITTED: undefined })).toEqual([["SAFE", "1"], ["OMITTED", undefined]]);
    expect(boundedPiEnvironment(Object.fromEntries(Array.from({ length: 257 }, (_, index) => [`K${index}`, "v"])))).toBeUndefined();
    expect(boundedPiEnvironment(new Proxy({}, {}))).toBeUndefined();
    await expect(resolvePiBackgroundShell(process.execPath, {}, process.platform)).resolves.toBe(await realpath(process.execPath));
    await expect(resolvePiBackgroundShell("definitely-not-a-shell", {}, process.platform)).resolves.toBeUndefined();
  });
  test("installs parent jobs only for trusted interactive sessions and waits for verified shutdown cleanup", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    await mkdir(resolve(packageRoot, "extensions"), { recursive: true });
    await writeFile(resolve(packageRoot, "extensions", "codearbiter.js"), "export default () => {};\n", "utf8");
    const host = new FakePi(packageRoot, []);
    const stops: string[] = [];
    let currentLifecycle: (() => object | undefined) | undefined;
    let dispatchActivity: (() => { publish(event: never): void } | undefined) | undefined;
    let backgroundActivity: (() => { publish(event: never): void } | undefined) | undefined;
    let releaseStop!: () => void;
    let blockStop = false;
    const stopped = new Promise<void>((resolveStopped) => { releaseStop = resolveStopped; });
    let installedBackgroundFactory = false;
    const controller: NativeBackgroundController = {
      register: (context) => {
        if (context.mode !== "tui" || context.hasUI !== true || context.isProjectTrusted?.() !== true) return false;
        host.registerCommand("ca-jobs", { handler: () => undefined });
        return true;
      },
      activate: () => true,
      toolFactory: () => ({ name: "codearbiter_background_bash", execute: async () => ({}) }),
      stop: async (reason) => {
        expect(currentLifecycle?.()).toBeUndefined();
        stops.push(reason);
        if (blockStop) await stopped;
        return true;
      },
      healthy: () => true,
    };
    installParent(host, {
      bridge: new FakeBridge(), catalog: [], packageRoot,
      loadPersona: async () => "persona",
      readActivation: async () => true,
      installDispatch: (_lifecycle, activity) => { dispatchActivity = activity; },
      installBackground: (lifecycle, activity) => {
        currentLifecycle = lifecycle;
        backgroundActivity = activity;
        return controller;
      },
      installEnforcement: async (_root, _context, _mode, backgroundFactory) => {
        installedBackgroundFactory = backgroundFactory !== undefined;
      },
    });
    const printContext = { ...host.context(cwd), mode: "print" as const, hasUI: false, sessionManager: { getSessionId: () => "print" } };
    await host.emit("session_start", {}, printContext);
    expect(host.registered.has("ca-jobs")).toBe(false);
    expect(installedBackgroundFactory).toBe(false);

    const context = { ...host.context(cwd), mode: "tui" as const, hasUI: true, sessionManager: { getSessionId: () => "session-1" } };
    await host.emit("session_start", {}, context);
    expect(dispatchActivity?.()).toBeDefined();
    expect(backgroundActivity?.()).toBe(dispatchActivity?.());
    expect(host.registered.has("ca-jobs")).toBe(true);
    expect(installedBackgroundFactory).toBe(true);
    const before = stops.length;
    await host.emit("session_before_switch", { reason: "resume" }, context);
    expect(stops).toHaveLength(before);

    blockStop = true;
    const shutdown = host.emit("session_shutdown", { reason: "resume" }, context);
    await Promise.resolve();
    expect(stops.at(-1)).toBe("session-switch");
    expect(backgroundActivity?.()).toBeDefined();
    let complete = false;
    void shutdown.then(() => { complete = true; });
    await Promise.resolve();
    expect(complete).toBe(false);
    releaseStop();
    await shutdown;
    expect(complete).toBe(true);
    expect(backgroundActivity?.()).toBeUndefined();
  });
  test("wires the native plan mode only to the current parent interactive lifecycle", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    await mkdir(resolve(packageRoot, "extensions"), { recursive: true });
    await writeFile(resolve(packageRoot, "extensions", "codearbiter.js"), "export default () => {};\n", "utf8");
    await writeFile(resolve(packageRoot, "package.json"), JSON.stringify({
      name: "@arbiterforge/ca-pi", pi: { extensions: ["./extensions/codearbiter.js"], skills: ["./skills"] },
    }), "utf8");
    const ledger = "| Task | Status |\n|---|---|\n| T01 | PENDING |\n";
    const appended: Array<{ customType: string; data: unknown }> = [];
    let getMode: (() => "plan" | "execute") | undefined;
    let dispatchLease: (() => object | undefined) | undefined;
    const bridge: BridgePort = {
      call: async (request) => request.event === "plan_file"
        ? {
          version: 1, outcome: "notice", resultPatch: { planFile: {
            status: "unchanged", exists: true,
            hash: createHash("sha256").update(ledger).digest("hex"),
            contentBase64: Buffer.from(ledger).toString("base64"),
          } },
        }
        : { version: 1, outcome: "notice", context: "host: pi" },
    };
    const host = new FakePi(packageRoot, []);
    installParent(host, {
      bridge,
      catalog: [],
      packageRoot,
      loadPersona: async () => "PERSONA",
      planCommandDescriptor: { "ca-plan": "planning-write" },
      appendPlanEntry: (customType, data) => { appended.push({ customType, data }); },
      installEnforcement: (_root, _context, currentMode) => { getMode = currentMode; },
      installDispatch: (current) => { dispatchLease = current; },
    });
    const context = host.context(cwd);
    context.mode = "tui";
    context.hasUI = true;
    context.sessionManager = { getSessionId: () => "session-1", getEntries: () => [] };

    await host.emit("session_start", {}, context);
    expect(host.registered.has("ca-plan")).toBe(true);
    expect(getMode?.()).toBe("execute");
    const granted = dispatchLease?.();
    expect(granted).toBeDefined();
    await host.registered.get("ca-plan")!.handler("enter sprint-alpha", context);
    expect(getMode?.()).toBe("plan");
    expect(appended).toHaveLength(1);
    const planNotice = host.notifications.at(-1);

    await host.emit("session_before_switch", { reason: "new" }, context);
    expect(getMode?.()).toBe("plan");
    expect(appended).toHaveLength(1);
    expect(host.notifications.at(-1)).toEqual(planNotice);
    await host.registered.get("ca-plan")!.handler("status", context);
    expect(getMode?.()).toBe("plan");
    expect(appended).toHaveLength(1);
    await host.registered.get("ca-plan")!.handler("cancel", context);
    expect(getMode?.()).toBe("execute");
    expect(dispatchLease?.()).toBeDefined();
    expect(dispatchLease?.()).not.toBe(granted);
    expect(granted).toMatchObject({ signal: { aborted: true } });
    await host.registered.get("ca-plan")!.handler("enter sprint-alpha", context);
    expect(getMode?.()).toBe("plan");
    await host.emit("session_shutdown", { reason: "new" }, context);
    expect(getMode?.()).toBe("execute");
  });

  test("reports a truthful native ownership startup collision and blocks invocation before effects", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    await mkdir(resolve(packageRoot, "extensions"), { recursive: true });
    await writeFile(resolve(packageRoot, "extensions", "codearbiter.js"), "export default () => {};\n", "utf8");
    await writeFile(resolve(packageRoot, "package.json"), JSON.stringify({
      name: "@arbiterforge/ca-pi", pi: { extensions: ["./extensions/codearbiter.js"], skills: ["./skills"] },
    }), "utf8");
    const bridge = new FakeBridge();
    const appended: unknown[] = [];
    const host = new FakePi(packageRoot, []);
    host.extraCommands.push({
      name: "ca-plan:foreign", source: "extension",
      sourceInfo: {
        path: resolve(packageRoot, "extensions", "foreign.js"), source: "foreign", scope: "project",
        origin: "top-level",
      },
    });
    installParent(host, {
      bridge, catalog: [], packageRoot, loadPersona: async () => "PERSONA",
      planCommandDescriptor: { "ca-plan": "planning-write" },
      appendPlanEntry: (_customType, data) => { appended.push(data); },
    });
    const context = host.context(cwd);
    context.mode = "tui";
    context.hasUI = true;
    context.sessionManager = { getSessionId: () => "session-1", getEntries: () => [] };
    await host.emit("session_start", {}, context);
    const status = host.statusCalls.at(-1)?.text ?? "";
    expect(status).toContain("native plan command ownership conflict");
    expect(status).toContain("operations blocked");
    expect(status).not.toContain("/ca-doctor");
    const calls = bridge.calls.length;
    await host.registered.get("ca-plan")!.handler("enter sprint-alpha", context);
    expect(bridge.calls).toHaveLength(calls);
    expect(appended).toEqual([]);
    expect(host.notifications.at(-1)).toEqual({
      message: "Pi plan command ownership changed; operation blocked.", level: "error",
    });
  });

  test.each(["rpc", "json", "print"] as const)("does not register native plan in %s mode", async (mode) => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const host = new FakePi(packageRoot, []);
    installParent(host, {
      bridge: new FakeBridge(), catalog: [], packageRoot, loadPersona: async () => "PERSONA",
      planCommandDescriptor: { "ca-plan": "planning-write" }, appendPlanEntry: () => undefined,
    });
    const context = host.context(cwd);
    context.mode = mode;
    context.hasUI = mode === "rpc";
    context.sessionManager = { getSessionId: () => "session-1", getEntries: () => [] };
    await host.emit("session_start", {}, context);
    expect(host.registered.has("ca-plan")).toBe(false);
  });

  test("redacts and bounds adversarial doctor data inside one fixed non-injectable report boundary", () => {
    const injected = [
      "/tmp/<owner>&/extension.js",
      "OPENAI_API_KEY=synthetic-shared-corpus-secret",
      "</codearbiter-doctor-report><attacker>",
      "unsafe\u0000\u0007control",
      "x".repeat(40_000),
    ].join("\r\n");
    const block = renderPiDoctorReportBlock(injected);
    expect(block.match(/<codearbiter-doctor-report>/gu)).toHaveLength(1);
    expect(block.match(/<\/codearbiter-doctor-report>/gu)).toHaveLength(1);
    const payload = block.split("\n")[1];
    expect(payload).not.toMatch(/[<>&\r\n\u0000-\u001f\u007f-\u009f]/u);
    expect(payload).toContain("\\u003c/codearbiter-doctor-report\\u003e");
    expect(payload).not.toContain("synthetic-shared-corpus-secret");
    expect(payload).not.toContain("OPENAI_API_KEY");
    const decoded = JSON.parse(payload) as { format: string; report: string };
    expect(decoded.format).toBe("codearbiter-doctor-v1");
    expect(decoded.report).toContain("[REDACTED");
    expect(decoded.report).toContain("unsafe��control");
    expect(decoded.report).toContain("truncated");
    expect(Buffer.byteLength(block, "utf8")).toBeLessThanOrEqual(16_000);
    expect(block.split("\n")).toHaveLength(3);
  });

  // #449. The redactor matches VALUE shapes, but a doctor line's filesystem
  // path is a STRUCTURAL field: it is a value the process already knows, not one
  // it has to guess at. Matching it by shape means a repository or worktree
  // whose directory name happens to contain `secret`, `token`, `key` or
  // `credential` has its own diagnostics replaced by a redaction notice — and
  // /ca-doctor is the diagnostic of LAST RESORT, so it fails hardest exactly
  // when it is needed. Reproduced in a worktree named
  // `pr432-secret-scan-narrowness`; the same commit passes from a benignly
  // named one, so it is the path, not the content.
  //
  // Anyone working on security features is disproportionately likely to hit it:
  // those branches and worktrees carry exactly those words by nature.
  describe("#449 — a known project path is not mistaken for a credential", () => {
    const TRIGGERS = ["secret", "token", "key", "credential", "password", "api_key"];

    test.each(TRIGGERS)("keeps doctor lines that embed a %s-named project root", (trigger) => {
      const projectRoot = `/home/dev/codeArbiter-worktrees/pr432-${trigger}-scan-narrowness`;
      const packageRoot = `${projectRoot}/plugins/ca-pi`;
      const report = [
        `package: ${packageRoot}`,
        `core: ${projectRoot}/.codearbiter`,
        `child: ${packageRoot}/extensions/codearbiter-child.js`,
      ].join("\n");

      const block = renderPiDoctorReportBlock(report, [projectRoot, packageRoot]);
      const decoded = JSON.parse(block.split("\n")[1]!) as { report: string };
      expect(decoded.report).not.toContain("[REDACTED");
      expect(decoded.report).toContain(`package: ${packageRoot}`);
      expect(decoded.report).toContain(`core: ${projectRoot}/.codearbiter`);
      expect(decoded.report).toContain("codearbiter-child.js");
    });

    test("a benignly named project root is unaffected (control)", () => {
      const projectRoot = "/home/dev/codeArbiter-worktrees/pr432-narrowness";
      const report = `package: ${projectRoot}/plugins/ca-pi`;
      const block = renderPiDoctorReportBlock(report, [projectRoot]);
      const decoded = JSON.parse(block.split("\n")[1]!) as { report: string };
      expect(decoded.report).toBe(report);
    });

    test("a real credential on a line is STILL redacted, exempt path or not", () => {
      const projectRoot = "/home/dev/secret-probe";
      const report = [
        `package: ${projectRoot}/plugins/ca-pi`,
        `OPENAI_API_KEY=synthetic-shared-corpus-secret`,
        `wrote ${projectRoot}/.env with token=ghp_${"a".repeat(36)}`,
      ].join("\n");
      const block = renderPiDoctorReportBlock(report, [projectRoot]);
      const decoded = JSON.parse(block.split("\n")[1]!) as { report: string };
      expect(decoded.report).toContain(`package: ${projectRoot}/plugins/ca-pi`);
      expect(decoded.report).not.toContain("synthetic-shared-corpus-secret");
      expect(decoded.report).not.toContain("OPENAI_API_KEY");
      expect(decoded.report).not.toContain("ghp_");
      expect(decoded.report.match(/\[REDACTED/gu)).toHaveLength(2);
    });

    test("exempting nothing preserves the pre-#449 behaviour exactly", () => {
      // The exemption is opt-in per call site. A caller that names no benign
      // path gets the old, aggressive redaction — so this cannot widen any
      // other boundary by accident.
      const report = "package: /home/dev/secret-probe/plugins/ca-pi";
      const decoded = JSON.parse(renderPiDoctorReportBlock(report).split("\n")[1]!) as { report: string };
      expect(decoded.report).toContain("[REDACTED");
    });

    test("a hostile report cannot forge the internal placeholder", () => {
      // The mask is an implementation detail the content must not be able to
      // reach. Even if a report contains placeholder-shaped text, restoring it
      // must never invent a path the caller did not name.
      const projectRoot = "/home/dev/secret-probe";
      const report = [
        "\u0001codearbiter-benign-0\u0001",
        "\u0001codearbiter-benign-99\u0001",
        `package: ${projectRoot}`,
      ].join("\n");
      const block = renderPiDoctorReportBlock(report, [projectRoot]);
      const decoded = JSON.parse(block.split("\n")[1]!) as { report: string };
      // The genuine path survives exactly once — on the line that really had it.
      expect(decoded.report.match(new RegExp(projectRoot, "gu"))).toHaveLength(1);
    });
  });

  test.each([
    ["markup", "<".repeat(40_000)],
    ["quotes", "\"".repeat(40_000)],
    ["backslashes", "\\".repeat(40_000)],
    ["C1 controls", "\u0080".repeat(40_000)],
    ["multibyte", "\ud83e\uddea".repeat(40_000)],
  ])("bounds the complete encoded doctor envelope for %s", (_name, report) => {
    const block = renderPiDoctorReportBlock(report);
    expect(Buffer.byteLength(block, "utf8")).toBeLessThanOrEqual(16_000);
    expect(block.match(/<codearbiter-doctor-report>/gu)).toHaveLength(1);
    expect(block.match(/<\/codearbiter-doctor-report>/gu)).toHaveLength(1);
    const payload = block.split("\n")[1]!;
    const decoded = JSON.parse(payload) as { format: string; report: string };
    expect(decoded.format).toBe("codearbiter-doctor-v1");
    expect(decoded.report).toContain("truncated");
  });
  test("recognizes canonical enabled frontmatter in .codearbiter/CONTEXT.md", async () => {
    const enabled = await project("---\narbiter: enabled\n---\nbody\n");
    const bodyOnly = await project("arbiter: enabled\n");
    const wrongValue = await project("---\narbiter: disabled\n---\narbiter: enabled\n");
    const malformed = await project("---\narbiter: enabled\nbody\n");
    const eofDelimiter = await project("---\narbiter: enabled\n---");
    const duplicate = await project("---\narbiter: enabled\narbiter: enabled\n---\n");
    const bare = await project("");

    await expect(isEnabled(enabled)).resolves.toBe(true);
    await expect(isEnabled(bodyOnly)).resolves.toBe(false);
    await expect(isEnabled(wrongValue)).resolves.toBe(false);
    await expect(isEnabled(malformed)).resolves.toBe(false);
    await expect(isEnabled(eofDelimiter)).resolves.toBe(true);
    await expect(isEnabled(duplicate)).resolves.toBe(true);
    await expect(isEnabled(bare)).resolves.toBe(false);
  });

  test.skipIf(process.platform !== "win32")("reads update availability only from the fixed user-global cache and installed package version", async () => {
    const packageRoot = await project("");
    const fakeHome = await project("");
    const stateRoot = resolve(fakeHome, ".codearbiter");
    await mkdir(stateRoot);
    await writeFile(resolve(packageRoot, "package.json"), '{"name":"@arbiterforge/ca-pi","version":"1.4.0"}\n', "utf8");
    await writeFile(resolve(stateRoot, "update-state.json"), '{"latest":"1.5.0","checked_at":1}\n', "utf8");
    const previousProfile = process.env.USERPROFILE;
    process.env.USERPROFILE = fakeHome;
    try {
      await expect(readCachedUpdateVersion(packageRoot)).resolves.toBe("1.5.0");
      await writeFile(resolve(stateRoot, "update-state.json"), '{"latest":"1.3.9","checked_at":1}\n', "utf8");
      await expect(readCachedUpdateVersion(packageRoot)).resolves.toBeUndefined();
      await writeFile(resolve(stateRoot, "update-state.json"), "x".repeat(4_097), "utf8");
      await expect(readCachedUpdateVersion(packageRoot)).resolves.toBeUndefined();
      const target = resolve(fakeHome, "update-target.json");
      await writeFile(target, '{"latest":"9.9.9","checked_at":1}\n', "utf8");
      await rm(resolve(stateRoot, "update-state.json"));
      await symlink(target, resolve(stateRoot, "update-state.json"), "file");
      await expect(readCachedUpdateVersion(packageRoot)).resolves.toBeUndefined();
    } finally {
      if (previousProfile === undefined) delete process.env.USERPROFILE;
      else process.env.USERPROFILE = previousProfile;
    }
  });

  test("matches the canonical shared activation contract", async () => {
    const contractPath = resolve(import.meta.dirname, "../../../..", "core", "activation-contract.json");
    const contract = JSON.parse(await readFile(contractPath, "utf8")) as ActivationContract;
    expect(contract.version).toBe(1);
    expect(contract.canonicalParser).toBe("core/pysrc/_hooklib.py::frontmatter_enabled_text");
    for (const fixture of contract.fixtures) {
      const cwd = await project(fixture.text);
      expect.soft(await isEnabled(cwd), fixture.name).toBe(fixture.enabled);
    }
  });

  test("stays fully dormant without arbiter: enabled", async () => {
    const cwd = await project("");
    const packageRoot = await project("");
    const bridge = new FakeBridge();
    const host = new FakePi(packageRoot, []);
    let bridgePreparations = 0;
    installParent(host, {
      bridge,
      catalog: [],
      packageRoot,
      loadPersona: async () => "GENERATED PERSONA",
      prepareBridge: () => { bridgePreparations += 1; },
    });

    await host.emit("session_start", { reason: "startup" }, host.context(cwd));

    expect(bridgePreparations).toBe(0);
    expect(bridge.calls).toEqual([]);
    expect(host.userMessages).toEqual([]);
    expect(host.statusCalls).toEqual([]);
  });

  test.each([
    ["missing", null],
    ["false", false],
  ] as const)("keeps enabled %s trust before every repository-aware startup operation", async (_name, trusted) => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const bridge = new FakeBridge();
    const host = new FakePi(packageRoot, []);
    const operations: string[] = [];
    const readiness: string[] = [];
    installParent(host, {
      bridge,
      catalog: [],
      packageRoot,
      resetBridge: () => { operations.push("reset"); },
      prepareBridge: () => { operations.push("prepare"); },
      installEnforcement: () => { operations.push("enforce"); },
      loadPersona: async () => { operations.push("persona"); return "PERSONA"; },
      enforcementReadiness: {
        beginActivation: () => { readiness.push("activation"); },
        beginBootstrap: () => { readiness.push("bootstrap"); },
        markReady: () => { readiness.push("ready"); },
        deactivate: () => { readiness.push("inactive"); },
      },
    });
    const context = host.context(cwd, trusted);

    await host.emit("session_start", {}, context);
    const beforeAgent = await host.emit("before_agent_start", { systemPrompt: "base" }, context);

    expect(operations).toEqual(["reset"]);
    expect(bridge.calls).toEqual([]);
    expect(beforeAgent).toEqual([undefined]);
    expect(readiness).toEqual(["inactive", "activation"]);
    expect(host.statusCalls).toEqual([{ key: "codearbiter", text: TRUST_REQUIRED }]);
    expect(host.notifications).toEqual([{ message: TRUST_REQUIRED, level: "warning" }]);

    await host.emit("session_shutdown", {}, context);
    expect(host.statusCalls.at(-1)).toEqual({ key: "codearbiter", text: undefined });
    expect(readiness.at(-1)).toBe("inactive");
  });

  test("refreshes normally when the same process changes from untrusted to trusted", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const bridge = new FakeBridge();
    const host = new FakePi(packageRoot, []);
    const operations: string[] = [];
    let trusted = false;
    installParent(host, {
      bridge,
      catalog: [],
      packageRoot,
      resetBridge: () => { operations.push("reset"); },
      prepareBridge: () => { operations.push("prepare"); },
      installEnforcement: () => { operations.push("enforce"); },
      loadPersona: async () => { operations.push("persona"); return "PERSONA"; },
    });
    const context = host.context(cwd);
    context.isProjectTrusted = () => trusted;

    await host.emit("session_start", {}, context);
    expect(operations).toEqual(["reset"]);
    expect(bridge.calls).toEqual([]);
    trusted = true;
    await host.emit("session_start", {}, context);

    expect(operations).toEqual(["reset", "reset", "prepare", "enforce", "persona"]);
    expect(bridge.calls.map((call) => call.event)).toEqual(["session_start"]);
    expect(host.statusCalls).toContainEqual({ key: "codearbiter", text: undefined });
    expect(host.statusCalls.at(-1)?.text).toBe("codeArbiter host: pi governed");
  });

  test("prepares the bridge only after enabled activation reaches Pi trust context", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const bridge = new FakeBridge();
    const host = new FakePi(packageRoot, []);
    const preparations: Array<{ cwd: string; trusted: boolean }> = [];
    installParent(host, {
      bridge,
      catalog: [],
      packageRoot,
      loadPersona: async () => "GENERATED PERSONA",
      prepareBridge: (preparedCwd, context) => {
        preparations.push({ cwd: preparedCwd, trusted: context.isProjectTrusted?.() ?? false });
      },
    });
    const context = host.context(cwd);
    context.isProjectTrusted = () => true;

    await host.emit("session_start", { reason: "startup" }, context);

    expect(preparations).toEqual([{ cwd, trusted: true }]);
    expect(bridge.calls).toHaveLength(1);
  });

  test("keeps the actual dormant doctor command side-effect free while the bridge is unprepared", async () => {
    const cwd = await project("");
    const packageRoot = await project("");
    const stateRoot = resolve(cwd, ".codearbiter");
    const auditPath = resolve(stateRoot, "gate-events.log");
    const sentinel = resolve(cwd, "python-sentinel");
    const extensionPath = resolve(packageRoot, "extensions", "codearbiter.js");
    const childPath = resolve(packageRoot, "extensions", "codearbiter-child.js");
    const bridgeScript = resolve(packageRoot, "hooks", "pi-bridge.py");
    const skillPath = resolve(packageRoot, "skills", "ca-doctor", "SKILL.md");
    await mkdir(stateRoot);
    await mkdir(resolve(packageRoot, "extensions"));
    await mkdir(resolve(packageRoot, "hooks"));
    await mkdir(resolve(packageRoot, "skills", "ca-doctor"), { recursive: true });
    await writeFile(auditPath, "existing-audit\n", "utf8");
    await writeFile(
      resolve(packageRoot, "package.json"),
      '{"name":"@arbiterforge/ca-pi","version":"0.1.0","pi":{"extensions":["./extensions/codearbiter.js"],"skills":["./skills"]}}\n',
      "utf8",
    );
    await writeFile(extensionPath, "export default () => {};\n", "utf8");
    await writeFile(childPath, "export default () => {};\n", "utf8");
    await writeFile(
      bridgeScript,
      `from pathlib import Path\nPath(${JSON.stringify(sentinel.replaceAll("\\", "/"))}).write_text("executed", encoding="utf-8")\n`,
      "utf8",
    );
    await writeFile(skillPath, "# Doctor\n\nRead-only diagnostics.\n", "utf8");
    const catalog = [{ name: "doctor", description: "doctor", skillPath: "skills/ca-doctor/SKILL.md" }];
    const host = new FakePi(packageRoot, catalog);
    const bridge: BridgePort = {
      call: async (request, signal) => await new BridgeClient({
        bridgeScript,
        packageRoot,
        pythonExecutable: undefined,
        toolClasses: {},
      }).call(request, signal),
    };
    let doctorHealth: unknown;
    installParent(host, {
      bridge,
      catalog,
      packageRoot,
      loadPersona: async () => "GENERATED PERSONA",
      doctorReport: async (context, health) => {
        doctorHealth = health;
        const input = await collectPiDoctorInput({
          packageRoot,
          packageScope: "user",
          extensionPath,
          runtime: {
            piVersion: "0.80.6",
            nodeVersion: process.versions.node,
            pythonMajor: null,
            cliEntry: resolve(packageRoot, "runtime", "cli.js"),
            moduleEntry: resolve(packageRoot, "runtime", "index.js"),
            packageRoot: resolve(packageRoot, "runtime"),
          },
          context,
          commands: host.getCommands(),
          catalog,
          bridge,
          bridgePrepared: false,
          footerExpected: health.footer.expected,
          footerInitialized: health.footer.initialized,
          sidebarExpected: health.sidebar.expected,
          sidebarInstalled: health.sidebar.installed,
          sidebarDegraded: health.sidebar.degraded,
          backgroundExpected: health.background.expected,
          backgroundInitialized: health.background.initialized,
          backgroundHealthy: health.background.healthy,
          projectTrustRequired: false,
          childPath,
          wrapperSourcePath: extensionPath,
          activeTools: [],
          allTools: [],
          expansionFingerprints: {},
          childFingerprint: "0".repeat(64),
        });
        return formatPiDoctorReport(diagnosePi(input));
      },
    });
    const rootEntriesBefore = await readdir(cwd);
    const stateEntriesBefore = await readdir(stateRoot);

    await host.registered.get("ca-doctor")!.handler("", host.context(cwd));

    await expect(access(sentinel)).rejects.toThrow();
    await expect(readFile(auditPath, "utf8")).resolves.toBe("existing-audit\n");
    await expect(readdir(cwd)).resolves.toEqual(rootEntriesBefore);
    await expect(readdir(stateRoot)).resolves.toEqual(stateEntriesBefore);
    expect(host.userMessages).toHaveLength(1);
    expect(doctorHealth).toEqual({
      footer: { expected: false, initialized: false },
      sidebar: { expected: false, installed: false, degraded: false },
      background: { expected: false, initialized: false, healthy: false },
    });
  });

  test("appends generated persona and refreshed state without retaining the raw prompt", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const bridge = new FakeBridge();
    const host = new FakePi(packageRoot, []);
    installParent(host, { bridge, catalog: [], packageRoot, loadPersona: async () => "GENERATED PERSONA" });
    const context = host.context(cwd);

    await host.emit("session_start", { reason: "startup" }, context);
    const results = await host.emit("before_agent_start", {
      prompt: "RAW USER PROMPT MUST NOT BE STORED",
      systemPrompt: "ORIGINAL CHAINED SYSTEM PROMPT",
      systemPromptOptions: {},
    }, context);

    expect(bridge.calls.map((call) => call.event)).toEqual(["session_start", "before_agent_start"]);
    expect(JSON.stringify(bridge.calls)).not.toContain("RAW USER PROMPT MUST NOT BE STORED");
    expect(results).toHaveLength(1);
    expect(results[0]).toEqual({
      systemPrompt: expect.stringContaining("ORIGINAL CHAINED SYSTEM PROMPT\n\nGENERATED PERSONA"),
    });
    expect((results[0] as { systemPrompt: string }).systemPrompt).toContain("stage: verification\nhost: pi");
    expect((results[0] as { systemPrompt: string }).systemPrompt).not.toContain("RAW USER PROMPT MUST NOT BE STORED");
  });

  test("surfaces an advisory session bridge failure as degraded without blocking startup", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const warnings: string[] = [];
    const host = new FakePi(packageRoot, []);
    const bridge: BridgePort = {
      call: async () => ({ version: 1, outcome: "warn", ruleId: "PI-BRIDGE", message: "bridge failed; run /ca-doctor" }),
    };
    installParent(host, { bridge, catalog: [], packageRoot, loadPersona: async () => "PERSONA" });
    const context = host.context(cwd);
    context.ui.notify = (message) => warnings.push(message);

    await host.emit("session_start", {}, context);

    expect(warnings).toEqual(["bridge failed; run /ca-doctor"]);
    expect(host.statusCalls.at(-1)?.text).toContain("degraded");
    expect(host.statusCalls.at(-1)?.text).toContain("/ca-doctor");
  });

  // PI-L01 / SF02: persona readiness is its own prerequisite. A failed persona
  // read used to be stored as bridge degradation, so the next successful bridge
  // refresh published "governed" while the persona stayed empty forever.
  describe("persona readiness is independent of bridge health (PI-L01)", () => {
    const GOVERNED = "codeArbiter host: pi governed";
    async function personaHarness(loadPersona: () => Promise<string>) {
      const cwd = await project("---\narbiter: enabled\n---\n");
      const packageRoot = await project("");
      const bridge = new FakeBridge();
      const host = new FakePi(packageRoot, []);
      let dispatchLifecycle: (() => unknown) | undefined;
      installParent(host, {
        bridge, catalog: [], packageRoot, loadPersona,
        installDispatch: (lifecycle) => { dispatchLifecycle = lifecycle; },
      });
      const context = host.context(cwd);
      const agentStart = async () => (await host.emit("before_agent_start", {
        prompt: "p", systemPrompt: "BASE", systemPromptOptions: {},
      }, context))[0] as { systemPrompt: string } | undefined;
      return { host, bridge, context, agentStart, dispatchLifecycle: () => dispatchLifecycle?.() };
    }

    test("persona failure followed by bridge success alone stays persona-unavailable", async () => {
      const h = await personaHarness(async () => { throw new Error("arbiter.md missing"); });
      await h.host.emit("session_start", {}, h.context);
      expect(h.host.statusCalls.at(-1)?.text).toContain("persona unavailable");
      expect(h.host.statusCalls.map((call) => call.text)).not.toContain(GOVERNED);
      expect(h.dispatchLifecycle()).toBeUndefined();

      const result = await h.agentStart();
      // The bridge refreshed successfully; that must not heal the persona.
      expect(h.bridge.calls.map((call) => call.event)).toEqual(["session_start", "before_agent_start"]);
      expect(result?.systemPrompt).toContain("codeArbiter persona unavailable");
      await h.host.emit("agent_start", {}, h.context);
      expect(h.host.statusCalls.at(-1)?.text).toContain("persona unavailable");
      expect(h.host.statusCalls.map((call) => call.text)).not.toContain(GOVERNED);
      expect(h.dispatchLifecycle()).toBeUndefined();
    });

    test("a successful persona retry in the current lifecycle restores prompt and readiness once", async () => {
      let attempts = 0;
      const h = await personaHarness(async () => {
        attempts += 1;
        if (attempts === 1) throw new Error("transient read failure");
        return "RECOVERED PERSONA";
      });
      await h.host.emit("session_start", {}, h.context);
      expect(h.dispatchLifecycle()).toBeUndefined();
      const first = await h.agentStart();
      expect(attempts).toBe(2);
      expect(first?.systemPrompt).toContain("BASE\n\nRECOVERED PERSONA");
      expect(first?.systemPrompt.split("RECOVERED PERSONA")).toHaveLength(2);
      expect(first?.systemPrompt).not.toContain("persona unavailable");
      expect(h.dispatchLifecycle()).toBeDefined();
      await h.host.emit("agent_start", {}, h.context);
      expect(h.host.statusCalls.at(-1)?.text).toBe(GOVERNED);
      // Once loaded, later turns do not reload.
      await h.agentStart();
      expect(attempts).toBe(2);
    });

    test("a healthy start reports starting then governed, never persona unavailable", async () => {
      const h = await personaHarness(async () => "PERSONA");
      await h.host.emit("session_start", {}, h.context);
      const texts = h.host.statusCalls.map((call) => call.text);
      expect(texts).toContain("codeArbiter host: pi starting");
      expect(texts.at(-1)).toBe(GOVERNED);
      expect(texts.some((text) => text?.includes("persona unavailable"))).toBe(false);
      expect(h.dispatchLifecycle()).toBeDefined();
    });

    test("an empty persona cannot mark the session governed", async () => {
      const h = await personaHarness(async () => "  \n");
      await h.host.emit("session_start", {}, h.context);
      expect(h.host.statusCalls.at(-1)?.text).toContain("persona unavailable");
      expect(h.dispatchLifecycle()).toBeUndefined();
    });

    test("a late persona from a retired session never populates the next session", async () => {
      let release!: (value: string) => void;
      let calls = 0;
      const h = await personaHarness(() => {
        calls += 1;
        return calls === 1 ? new Promise<string>((resolveLoad) => { release = resolveLoad; }) : Promise.resolve("NEW PERSONA");
      });
      const oldStart = h.host.emit("session_start", {}, h.context);
      await vi.waitFor(() => expect(calls).toBe(1));
      await h.host.emit("session_start", {}, h.context);
      release("OLD PERSONA");
      await oldStart;
      const result = await h.agentStart();
      expect(result?.systemPrompt).toContain("NEW PERSONA");
      expect(result?.systemPrompt).not.toContain("OLD PERSONA");
    });

    test("shutdown during persona load publishes no governed status afterwards", async () => {
      let release!: (value: string) => void;
      const h = await personaHarness(() => new Promise<string>((resolveLoad) => { release = resolveLoad; }));
      const start = h.host.emit("session_start", {}, h.context);
      await vi.waitFor(() => expect(release).toBeDefined());
      await h.host.emit("session_shutdown", {}, h.context);
      release("LATE PERSONA");
      await start;
      expect(h.host.statusCalls.at(-1)?.text).toBeUndefined();
      expect(h.host.statusCalls.map((call) => call.text)).not.toContain(GOVERNED);
      expect(h.dispatchLifecycle()).toBeUndefined();
    });

    test("a retry racing a concurrent bridge refresh loads the persona once", async () => {
      let attempts = 0;
      let release!: (value: string) => void;
      const h = await personaHarness(() => {
        attempts += 1;
        if (attempts === 1) return Promise.reject(new Error("first read failed"));
        return new Promise<string>((resolveLoad) => { release = resolveLoad; });
      });
      await h.host.emit("session_start", {}, h.context);
      const turnA = h.agentStart();
      const turnB = h.agentStart();
      await vi.waitFor(() => expect(release).toBeDefined());
      release("RETRIED PERSONA");
      const [a, b] = await Promise.all([turnA, turnB]);
      expect(attempts).toBe(2);
      expect(a?.systemPrompt).toContain("RETRIED PERSONA");
      expect(b?.systemPrompt).toContain("RETRIED PERSONA");
    });
  });

  test("hard-stops enabled activation on enforcement failure and retries successfully", async () => {
    const cwd = await project("---\narbiter: enabled\n---\n");
    const packageRoot = await project("");
    const bridge = new FakeBridge();
    const host = new FakePi(packageRoot, []);
    let attempts = 0;
    const readiness: string[] = [];
    installParent(host, {
      bridge,
      catalog: [],
      packageRoot,
      loadPersona: async () => "PERSONA",
      installEnforcement: () => { attempts += 1; if (attempts === 1) throw new Error("guard failed"); },
      enforcementReadiness: {
        beginActivation: () => { readiness.push("activation"); },
        beginBootstrap: () => { readiness.push("begin"); },
        markReady: () => { readiness.push("ready"); },
        deactivate: () => { readiness.push("inactive"); },
      },
    });
    const context = host.context(cwd);
    const firstStart = host.emit("session_start", {}, context);
    expect(readiness).toEqual(["inactive", "activation"]);
    await expect(firstStart).rejects.toThrow("/ca-doctor");
    expect(bridge.calls).toEqual([]);
    // A failed enabled activation stays bootstrap-active and unready so the
    // preinstalled fail-closed handler continues blocking mutations until the
    // next shutdown/start transition explicitly deactivates it.
    expect(readiness).toEqual(["inactive", "activation", "begin"]);
    await host.emit("session_shutdown", {}, context);
    expect(host.statusCalls.at(-1)).toEqual({ key: "codearbiter", text: undefined });
    expect(readiness).toEqual(["inactive", "activation", "begin", "inactive"]);
    const retry = host.emit("session_start", {}, context);
    expect(readiness).toEqual(["inactive", "activation", "begin", "inactive", "inactive", "activation"]);
    await expect(retry).resolves.toHaveLength(1);
    expect(attempts).toBe(2);
    expect(bridge.calls).toHaveLength(1);
    expect(readiness).toEqual(["inactive", "activation", "begin", "inactive", "inactive", "activation", "begin", "ready"]);
  });

  test("removes mutable runtime identity exports and touches no API on incompatibility", () => {
    expect("HOST_PI_VERSION" in extensionModule).toBe(false);
    expect("HOST_RUNTIME_IDENTITY" in extensionModule).toBe(false);
    let apiAccesses = 0;
    const api = new Proxy({}, { get: () => { apiAccesses += 1; return () => undefined; } }) as ExtensionAPI;
    expect(() => createCodeArbiterPi({
      piVersion: "0.80.4",
      nodeVersion: "24.0.0",
      pythonMajor: 3,
    })(api)).toThrow("/ca-doctor");
    expect(apiAccesses).toBe(0);
  });
});

describe("production Pi dispatch authority", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.mocked(runPiChild).mockReset();
  });

  async function startParent() {
    const root = await realpath(await project(""));
    const cwd = resolve(root, "worktree");
    const marker = resolve(cwd, ".codearbiter", "CONTEXT.md");
    const enabled = "---\narbiter: enabled\n---\n";
    await mkdir(resolve(cwd, ".codearbiter"), { recursive: true });
    await mkdir(resolve(cwd, ".git"));
    await writeFile(marker, enabled);
    const shell = { path: resolve(root, "shell"), prefix: "initial" };
    await writeFile(shell.path, "shell identity fixture");
    const plugin = resolve(import.meta.dirname, "../..");
    const source = await realpath(resolve(import.meta.dirname, "../src/extension.ts"));
    const descriptor = JSON.parse(await readFile(resolve(plugin, "../../core/hosts.json"), "utf8"))
      .hosts.find((item: { name: string }) => item.name === "pi");
    vi.stubGlobal("__CODEARBITER_PI_TOOL_CLASSES__", descriptor.tool_classes);
    vi.stubGlobal("__CODEARBITER_PI_PERMISSION_POLICY_SURFACES__", descriptor.permission_policy.surfaces);
    const catalog = extensionModule.commandCatalogEntries(JSON.parse(await readFile(resolve(plugin, "generated/command-catalog.json"), "utf8")));
    const tools = new Map<string, ToolDefinitionPort>();
    const host = Object.assign(new FakePi(plugin, catalog), {
      appendEntry: vi.fn(),
      registerTool: (tool: ToolDefinitionPort) => tools.set(tool.name, tool),
      getActiveTools: () => [...tools.keys()],
      getAllTools: () => [...tools.keys()].map((name) => ({ name, sourceInfo: { path: source } })),
    });
    const write = vi.fn(async (_call: string, params: Record<string, unknown>) => {
      await writeFile(params.path as string, params.content as string);
      return { content: [{ type: "text", text: "written" }] };
    });
    const identity = { version: "1.5.0", cliEntry: resolve(root, "cli.js"), moduleEntry: resolve(root, "index.js"),
      packageRoot: root, manifestPath: resolve(root, "package.json") };
    vi.spyOn(runtimeModule, "resolvePiRuntimeIdentity").mockResolvedValue(identity);
    vi.spyOn(runtimeModule, "loadPiRuntime").mockResolvedValue({
      ...identity, ModelRegistry: class {}, getAgentDir: () => root,
      SettingsManager: { create: () => ({
        getShellPath: () => shell.path, getShellCommandPrefix: () => shell.prefix, getImageAutoResize: () => false,
      }) },
      createWriteToolDefinition: () => ({ name: "write", execute: write }),
      createEditToolDefinition: () => ({ name: "edit", execute: vi.fn() }),
      createReadToolDefinition: () => ({ name: "read", execute: vi.fn() }),
      createBashToolDefinition: () => ({ name: "bash", execute: vi.fn() }),
    });
    vi.spyOn(bridgeModule, "resolvePythonCommand").mockReturnValue({ executable: process.execPath, prefixArgs: [] });
    vi.spyOn(bridgeModule, "resolveGitExecutable").mockReturnValue(process.execPath);
    const ledger = "| Task | Status |\n|---|---|\n| T01 | PENDING |\n";
    const bridge = vi.spyOn(BridgeClient.prototype, "call").mockImplementation(async (request) =>
      request.event === "plan_file" ? { version: 1, outcome: "notice", resultPatch: { planFile: {
        status: "unchanged", exists: true, hash: createHash("sha256").update(ledger).digest("hex"),
        contentBase64: Buffer.from(ledger).toString("base64"),
      } } } : { version: 1, outcome: "allow" });
    await extensionModule.default(host as unknown as ExtensionAPI);
    const session: ExtensionContextPort = {
      ...host.context(cwd), mode: "tui", hasUI: true, model: { provider: "fixture", id: "fixture" },
      sessionManager: { getSessionId: () => "parent", getEntries: () => [] },
    };
    await host.emit("session_start", {}, session);
    const confirm = vi.fn(async () => true);
    const context = { ...session, ui: { ...session.ui, confirm } };
    async function dispatch<T>(exercise: (client: ReturnType<typeof createDelegationClient>) => Promise<T>, runId = "a".repeat(32)) {
      // Dispatch normally converts child failures to a bounded result. Retain the underlying
      // promise so an unexpected authority or transport failure cannot pass a refusal test.
      let result: Promise<T> | undefined;
      vi.mocked(runPiChild).mockImplementationOnce(async (launch, signal) => {
        result = (async () => {
          const channel = await launch.openDelegation!(runId, signal);
          try {
            expect(channel.activate()).toBe(true);
            return await exercise(createDelegationClient(channel));
          } finally { await channel.close(); }
        })();
        await result;
        return { terminal: "completed", output: JSON.stringify({ state: "accepted", summary: "fixture" }) };
      });
      await tools.get("codearbiter_dispatch")!.execute("host-call", {
        mode: "single", roles: ["backend-author"], task: "Write a fixture.",
      }, undefined, undefined, context);
      if (!result) throw new Error("The registered dispatch never reached the runner.");
      return await result;
    }
    return { root, cwd, marker, enabled, host, shell, session, context, confirm, bridge, write, dispatch };
  }

  const params = { path: "result.txt", content: "approved fixture" };

  test("the registered author uses the host call, approval, and durable parent executor exactly once", async () => {
    const parent = await startParent();
    try {
      const reply = await parent.dispatch((client) => client.execute("write", params));
      expect(reply).toMatchObject({ admission: "admitted", execution: "completed", observation: "exact" });
      const caller = createHash("sha256").update("host-call").digest("hex");
      const permission = createHash("sha256").update(`host-call:${reply.requestId}`).digest("hex");
      expect(parent.bridge).toHaveBeenCalledWith(expect.objectContaining({
        event: "tool_call", tool: "write", input: params, correlation: permission,
      }), expect.any(AbortSignal));
      expect(parent.confirm).toHaveBeenCalledOnce();
      expect(parent.write).toHaveBeenCalledOnce();
      expect(parent.write.mock.calls[0]![0]).toBe(`${caller}:${reply.requestId}`);
      expect(await readFile(resolve(parent.cwd, params.path), "utf8")).toBe(params.content);
      const journal = (await openDelegationJournal(parent.cwd))!;
      expect(await journal.read(operationId("a".repeat(32), reply.requestId))).toMatchObject({
        claim: { callerCorrelation: caller, permissionCorrelation: permission, role: "backend-author" },
        observed: { execution: "completed" },
      });
    } finally { await parent.host.emit("session_shutdown", {}, parent.session); }
  });

  test.each(["headless", "plan"] as const)("refuses a %s parent before opening an author grant", async (kind) => {
    const parent = await startParent();
    try {
      if (kind === "headless") parent.context.mode = "rpc";
      else await parent.host.registered.get("ca-plan")!.handler("enter fixture", parent.session);
      await expect(parent.dispatch((client) => client.execute("write", params))).rejects.toThrow(
        kind === "headless" ? "no-parent-ui" : "Parent delegation authority is unavailable",
      );
      expect(parent.confirm).not.toHaveBeenCalled();
      expect(parent.write).not.toHaveBeenCalled();
    } finally { await parent.host.emit("session_shutdown", {}, parent.session); }
  });

  test("the registered author cannot use an outside path, link or repository metadata to widen a file grant", async () => {
    const parent = await startParent();
    try {
      const outside = resolve(parent.root, "outside.txt");
      await writeFile(outside, "untouched");
      await link(outside, resolve(parent.cwd, "alias.txt"));
      await symlink(parent.root, resolve(parent.cwd, "redirect"), process.platform === "win32" ? "junction" : "dir");
      await parent.dispatch(async (client) => {
        for (const path of ["../outside.txt", outside, "redirect/outside.txt", "alias.txt", ".git/config"]) {
          const refused = await client.execute("write", { ...params, path });
          expect(refused, path).toMatchObject({ admission: "denied", execution: "not-started", reason: "target-invalid" });
        }
        expect(parent.confirm).not.toHaveBeenCalled();
        expect(parent.write).not.toHaveBeenCalled();
        const accepted = await client.execute("write", params);
        expect(accepted.execution).toBe("completed");
      });
      expect(await readFile(outside, "utf8")).toBe("untouched");
      expect(await readFile(resolve(parent.cwd, params.path), "utf8")).toBe(params.content);
      expect(parent.confirm).toHaveBeenCalledOnce();
      expect(parent.write).toHaveBeenCalledOnce();
    } finally { await parent.host.emit("session_shutdown", {}, parent.session); }
  });

  test("a declined operation leaves current authority available for a separately approved request", async () => {
    const parent = await startParent();
    parent.confirm.mockResolvedValueOnce(false);
    try {
      await parent.dispatch(async (client) => {
        const declined = await client.execute("write", params);
        expect(declined).toMatchObject({ admission: "denied", execution: "not-started" });
        expect(parent.write).not.toHaveBeenCalled();
        const approved = await client.execute("write", params);
        expect(approved.requestId).not.toBe(declined.requestId);
        expect(approved.execution).toBe("completed");
      });
      expect(parent.confirm).toHaveBeenCalledTimes(2);
      expect(parent.write).toHaveBeenCalledOnce();
    } finally { await parent.host.emit("session_shutdown", {}, parent.session); }
  });

  test.each(["tool trust", "session trust", "plan round trip", "session switch", "dispatch registry",
    "host mode", "host cwd", "activation", "worktree identity", "shell prefix", "shell prefix at decline",
    "missing shell", "shell executable"] as const)(
    "retires the grant on %s change during approval, even after restoration", async (change) => {
      const parent = await startParent();
      const { host, cwd, session, context, shell, root } = parent;
      let restore: () => void | Promise<void> = () => {};
      let changed = false;
      parent.confirm.mockImplementationOnce(async () => {
        switch (change) {
          case "tool trust":
          case "session trust": {
            const owner = change === "tool trust" ? context : session;
            owner.isProjectTrusted = () => false;
            restore = () => { owner.isProjectTrusted = () => true; };
            break;
          }
          case "plan round trip": {
            const plan = host.registered.get("ca-plan")!;
            await plan.handler("enter fixture", session);
            await plan.handler("cancel", session);
            break;
          }
          case "session switch":
            await host.emit("session_shutdown", { reason: "new" }, session);
            await host.emit("session_start", {}, session);
            break;
          case "dispatch registry": {
            const active = host.getActiveTools();
            const registry = vi.spyOn(host, "getActiveTools").mockReturnValue(active.filter((name) => name !== "codearbiter_dispatch"));
            restore = () => { registry.mockRestore(); };
            break;
          }
          case "host mode":
            context.mode = "rpc";
            restore = () => { context.mode = "tui"; };
            break;
          case "host cwd":
            context.cwd = root;
            restore = () => { context.cwd = cwd; };
            break;
          case "activation":
            await writeFile(parent.marker, "---\narbiter: disabled\n---\n");
            restore = () => writeFile(parent.marker, parent.enabled);
            break;
          case "worktree identity": {
            const saved = resolve(root, "saved-worktree");
            await rename(cwd, saved);
            await mkdir(resolve(cwd, ".codearbiter"), { recursive: true });
            await writeFile(parent.marker, parent.enabled);
            restore = async () => {
              await rename(cwd, resolve(root, "replacement"));
              await rename(saved, cwd);
            };
            break;
          }
          case "shell prefix":
          case "shell prefix at decline":
            shell.prefix = "changed";
            restore = () => { shell.prefix = "initial"; };
            break;
          case "missing shell":
            shell.path = resolve(root, "missing");
            restore = () => { shell.path = resolve(root, "shell"); };
            break;
          case "shell executable":
            await rename(shell.path, resolve(root, "original"));
            await writeFile(shell.path, "replacement executable at the same configured path");
            restore = () => rename(resolve(root, "original"), shell.path);
            break;
        }
        changed = true;
        return change !== "shell prefix at decline";
      });
      try {
        const first = await parent.dispatch(async (client) => {
          const response = await client.execute("write", params);
          expect(changed).toBe(true);
          await restore();
          expect(await client.execute("write", params)).toMatchObject({ admission: "revoked", execution: "not-started" });
          return response;
        });
        expect(first.execution).toBe("not-started");
        expect(parent.confirm).toHaveBeenCalledOnce();
        expect(parent.write).not.toHaveBeenCalled();
        await expect(access(resolve(cwd, params.path))).rejects.toMatchObject({ code: "ENOENT" });
        if (change === "session switch" || change === "plan round trip" || change === "host mode" || change === "host cwd") {
          const fresh = await parent.dispatch((client) => client.execute("write", params), "b".repeat(32));
          expect(fresh.execution).toBe("completed");
          expect(parent.confirm).toHaveBeenCalledTimes(2);
          expect(parent.write).toHaveBeenCalledOnce();
        }
      } finally { await host.emit("session_shutdown", {}, session); }
    });
});

describe("persona composition", () => {
  // The default loadPersona was the ONE dependency no test ever exercised:
  // every activation test injects a fake, so the real factory's file path was
  // unpinned. It named ORCHESTRATOR.md, which #437 renamed, and the resulting
  // ENOENT is raised INSIDE the same try that wraps the bridge call — so a
  // missing persona file was reported as "bridge unavailable", session_start
  // was never sent, and the git-enforcer install behind it never ran. A Pi
  // session lost its H-01/H-02 backstop and said only that the bridge was
  // down. These tests pin the paths against the real plugin root.
  const pluginRoot = resolve(import.meta.dirname, "..", "..");

  test("composes safety-core with the arbiter body from the real plugin root", async () => {
    const persona = await loadPersonaFrom(pluginRoot);
    const safetyCore = await readFile(resolve(pluginRoot, "includes", "safety-core.md"), "utf8");
    const arbiter = await readFile(resolve(pluginRoot, "arbiter.md"), "utf8");
    const safetyOpening = safetyCore.trimStart().split("\n")[0];
    const arbiterOpening = arbiter.trimStart().split("\n")[0];
    expect(persona).toContain(safetyOpening);
    expect(persona).toContain(arbiterOpening);
    // Order matters: the always-on floor precedes the mode body, matching the
    // Claude/Codex injector so all three hosts compose one shape.
    expect(persona.indexOf(safetyOpening)).toBeLessThan(persona.indexOf(arbiterOpening));
  });

  test("ends with the persona sentinel", async () => {
    // The same stable literal the Python injector appends, so a transcript
    // scan identifies an injected persona identically on every host.
    const persona = await loadPersonaFrom(pluginRoot);
    expect(persona.trimEnd().endsWith("<!-- codearbiter:persona-sentinel -->")).toBe(true);
  });

  test("rejects rather than resolving empty when a persona file is absent", async () => {
    // Fail LOUD. A resolved-but-empty persona would leave the model ungoverned
    // while every status line reported a healthy session.
    const empty = await mkdtemp(resolve(await realpath(tmpdir()), "ca-persona-"));
    try {
      await expect(loadPersonaFrom(empty)).rejects.toThrow();
    } finally {
      await rm(empty, { recursive: true, force: true });
    }
  });
});
