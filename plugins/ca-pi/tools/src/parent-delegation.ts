/** Parent-generated run authority joining the final gate, durable executor and private channel. */
import { createHash } from "node:crypto";
import { deepFreeze, MAX_OPERATIONS_PER_GRANT, refusalResponse } from "./delegation-contract.ts";
import type { OperationRequest, OperationResponse, RunGrant } from "./delegation-contract.ts";
import { startDelegationChannel } from "./delegation-session.ts";
import type { PiRole } from "./roles.ts";
import type { createDelegatedExecutor } from "./delegated-executor.ts";
import type { DelegatedEffect, ExecutionDescription } from "./tool-guard.ts";

type Axes = Omit<OperationResponse, "v">;
export interface ParentDelegationOptions {
  readonly runId: string;
  readonly role: PiRole;
  readonly parentToolCallId: string;
  readonly worktree: string;
  readonly isCurrent: () => boolean;
  readonly enabled: () => Promise<boolean>;
  readonly signal: AbortSignal;
  readonly executor: ReturnType<typeof createDelegatedExecutor>;
  readonly commandBinding?: Readonly<{ shellPath: string; commandPrefix?: string }> | null;
  readonly gate: (request: OperationRequest, signal: AbortSignal,
    effect: DelegatedEffect, executionDescription?: ExecutionDescription) => Promise<{ admitted: boolean; reason?: "no-parent-ui" }>;
}
export async function openParentDelegation(options: ParentDelegationOptions) {
  const retired = new AbortController();
  const signal = AbortSignal.any([options.signal, retired.signal]);
  const current = (check?: () => boolean) => {
    try {
      if (!signal.aborted && options.isCurrent() === true && (!check || check() === true)) return true;
    } catch { /* A failed probe cannot preserve a live grant. */ }
    retired.abort();
    return false;
  };
  const enabled = async (check?: () => boolean) => {
    try { if (current(check) && await options.enabled() === true && current(check)) return true; }
    catch { /* Revoke on settings or project-state read failure. */ }
    retired.abort();
    return false;
  };
  if (options.role.classification !== "author" || options.parentToolCallId.trim() === ""
    || !await enabled()) throw new Error("Parent delegation authority is unavailable.");
  const tools = options.role.tools.filter((tool): tool is "write" | "edit" | "bash" => tool !== "read");
  const grant: RunGrant = deepFreeze({ runId: options.runId, role: options.role.name,
    callerCorrelation: createHash("sha256").update(options.parentToolCallId).digest("hex"), worktree: options.worktree,
    tools, maxOperations: MAX_OPERATIONS_PER_GRANT, expiresAtMonotonicMs: performance.now() + 120_000 });
  const channel = await startDelegationChannel({ grant, isCurrent: current, signal, requireHandshake: true,
    execute: async (request, signal) => {
      if (!await enabled()) return refusalResponse(request.requestId, "revoked", "grant-revoked");
      const prepared = request.tool === "bash" ? undefined
        : await options.executor.prepareFile(grant, request.tool, request.params.path as string);
      if (request.tool !== "bash" && !prepared) return refusalResponse(request.requestId, "denied", "target-invalid");
      if (signal.aborted || !await enabled()) return refusalResponse(request.requestId, "revoked", "grant-revoked");
      const binding = options.commandBinding;
      const shell = !binding ? "Shell unavailable" : `Shell: ${binding.shellPath}`
        + (binding.commandPrefix ? ` (configured prefix SHA-256: ${createHash("sha256").update(binding.commandPrefix).digest("hex")})` : "");
      let outcome: Axes | undefined;
      const gated = await options.gate(request, signal, async (approved, check) => {
        if (typeof check !== "function") {
          retired.abort();
          return { content: [], isError: true };
        }
        outcome = await options.executor.execute({ grant, requestId: request.requestId, tool: request.tool,
          params: approved, digest: request.digest, toolCallId: `${grant.callerCorrelation}:${request.requestId}`, signal,
          prepared, authorized: () => current(check),
          permissionCorrelation: createHash("sha256").update(`${options.parentToolCallId}:${request.requestId}`).digest("hex"),
          ...(options.commandBinding === undefined ? {} : { shellBinding: options.commandBinding }),
          isCurrent: () => enabled(check) });
        return { content: outcome.result?.content ?? [], isError: outcome.execution !== "completed" };
      }, request.tool === "bash" ? shell : prepared?.release);
      // Refusal bypasses the executor's authority checks. Observe any lost binding
      // before replying, so restoring the host cannot revive this grant between polls.
      if (!gated.admitted && !await enabled()) return refusalResponse(request.requestId, "revoked", "grant-revoked");
      return gated.admitted && outcome !== undefined ? outcome : refusalResponse(request.requestId,
        gated.reason === "no-parent-ui" ? "unavailable" : "denied", gated.reason ?? "permission-denied");
    },
  });
  let observing = false;
  const monitor = setInterval(() => {
    if (observing) return;
    observing = true;
    void enabled().finally(() => { observing = false; });
  }, 250);
  monitor.unref();
  if (signal.aborted) clearInterval(monitor);
  else signal.addEventListener("abort", () => clearInterval(monitor), { once: true });
  const revoke = () => { clearInterval(monitor); retired.abort(); channel.revoke(); };
  return Object.freeze({ endpoint: channel.endpoint, token: channel.token, activate: channel.activate, revoke, summary: channel.summary,
    close: async () => { revoke(); await channel.close(); } });
}
