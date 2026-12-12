---
title: Enforcement & Security
description: "How codeArbiter implements deterministic AI coding agent gates at the tool-call boundary: activation, blocking gates, advisory reminders, and fail-loud behavior."
journey:
  level: "Power user"
  time: "12 minutes"
  outcome: "Distinguish deterministic hook enforcement from orchestrator policy and diagnose the right layer."
  prerequisites:
    - "The gated-lane model"
  proof: "Given a blocked action, you can name its hook flank, gate id, and sanctioned remediation."
---

codeArbiter's AI coding agent gates are not advice the model can talk past. The hard gates run
at each host's tool-call boundary with no third-party Python dependencies. All three governance adapters consume the same
guard core. Claude Code receives its exit-2 verdict directly; Codex's `pre-tool-adapter.py`
converts the same verdict to a structured deny response so Windows shell exit handling cannot
weaken the block; Pi's trusted wrapper carries the shared verdict through its bridge. See the
[Claude Code + Codex evidence](/getting-started/claude-code-and-codex/).

For the per-hook breakdown, see the [Hooks reference](/hooks).

## Diagnose a block end to end

Start with the complete message. Do not begin by guessing which command or reviewer owns it:

```text
BLOCKED [H-03]: stage explicit file paths; broad staging is not allowed
```

Use this five-step trace:

1. **Keep the gate id and exact action.** `H-03` identifies the rule; the denied Git command
   identifies the boundary where it ran.
2. **Name the host flank.** Claude Code receives the Python hook's exit-2 block, Codex receives the
   adapter's structured deny result, and Pi receives the wrapper verdict. The policy is shared even
   though the delivery surface differs.
3. **Open the generated [Hook Gates reference](/reference/hooks-gates/).** Find `H-03` to see the
   emitting source line, event, matcher, and current message from the shipped payload.
4. **Choose the sanctioned remediation.** For H-03, inspect the worktree and stage explicit file
   paths. A security or migration gate instead routes through its owning review. An override is
   relevant only when the gate permits it and the exception is genuinely justified.
5. **Prove the next boundary.** Re-run the intended narrow action. If the block is missing,
   inconsistent across hosts, or appears before repository activation, run
   [`doctor`](/reference/commands/doctor/) and diagnose registration before changing policy.

The successful outcome is not merely "the command ran." It is that you can connect one visible
verdict to its gate id, host registration, source call site, remediation, and durable audit effect.

## The activation contract

codeArbiter is dormant until a repository opts in. Every enforcement hook calls `arbiter_active()`, which is true only when `.codearbiter/CONTEXT.md` carries `arbiter: enabled` in a properly closed leading YAML frontmatter block. A repo with no such file, or no such line, loads nothing and blocks nothing.

- **Opt-in by file, not by install.** Installing the plugin does not enforce anything. On Claude Code and Codex, enforcement begins the moment `CONTEXT.md` declares the repo enabled. Pi reads activation when a session starts, so a Pi session that started before the opt-in stays inert, and enforcement begins with the next session.
- **Persona injection.** On an enabled repo, codeArbiter adds its safety core and the current mode's persona to the model's context. On Claude Code and Codex the prompt hook does this the first time a session prompts in each mode; returning to a mode it has already added adds nothing, and on Claude Code a compaction starts that count again. On Pi, in a session that started with Pi's affirmative project trust, the persona is part of each run's system prompt; trust granted mid-session takes effect in the next session. The hooks decide the same whichever persona mode is on.
- **Malformed frontmatter fails loud on Claude Code and Codex.** A frontmatter block that opens (`---` on line 1) but never closes leaves every guard off, as if the flag were absent. On Claude Code and Codex, session start reports it as a malformed-state error rather than staying silent; Pi stays dormant without a message. A file with no frontmatter at all is simply dormant.

<figure class="ca-diagram">
  <img
    src="/diagrams/activation-states.svg"
    alt="Activation classification flow: a missing CONTEXT.md or missing leading frontmatter is dormant; an unclosed block is malformed and surfaces an error; a closed block containing arbiter enabled activates the persona and gates."
    loading="lazy"
    width="900"
    height="430"
  />
  <figcaption>One parser, three visible outcomes. A closed block without <code>arbiter: enabled</code> remains dormant.</figcaption>
</figure>

## Blocking commit-time gates

These originate in the shared Python guard core and reach each host through its registered hooks,
adapter, or wrappers. Each blocks the tool call outright. Ambiguity resolves **closed**: a spelling
that cannot be told apart from a destructive one is blocked. `/ca:override` is the sanctioned
escape hatch only for gates that permit bypass; H-18 deliberately does not.

| Gate | Enforces |
|------|----------|
| **H-01** | No direct commit or push to `main` or `master`, matched case-insensitively; a default branch with another name is not covered. Covers a **detached HEAD sitting on a protected branch's tip** (the commit still lands on that history), and protected **refspecs** (`HEAD:main`, `feature:main`, `:main` deletion, `refs/heads/main`), plus `--all`/`--mirror` bulk pushes that publish every ref. |
| **H-02** | No force-push. The guard refuses `--force`, `--force-with-lease`, `--force-if-includes`, a bare `-f` and a forcing `+refspec`. |
| **H-03** | No wildcard staging. Blocks the flag forms (`-A`, `--all`, `-u`, `.`) and the argument forms (globs, directories, pathspec magic). Staging must name files. |
| **H-05** | Append-only audit logs (`overrides.log`, `triage.log`, `gate-events.log`, `sprint-log.md`, `decisions/decision-log.md` and `decisions/adr-lifecycle.jsonl`). The Write/Edit flank refuses an overwrite, a patch, MultiEdit, `replace_all`, an **empty-`old_string` Edit** (not a verifiable append) and any Edit that does not extend the log's real last lines. The shell flank refuses the common rewrites that spell a log's path; it is a string check, so it reads a command only as written. |
| **H-09b / H-10b** | Crypto and secret commit gate. A commit that introduces a crypto/TLS or secret line is blocked unless the crypto-compliance / secret-handling gate has recorded a pass for **that exact staged change**. |
| **H-11** | ADRs are authored only via `/ca:adr`. Both the shell flank (redirects, `cp`, `rm`, `sed -i` into `decisions/`) and the Write/Edit flank are guarded; the skill drops a fresh authoring marker first. |
| **H-14** | Migration review. A commit staging a database migration is blocked unless a migration-review pass is recorded for that file's current content. |
| **H-18 / H-19** | H-18 refuses a Write or Edit that would remove or alter the `arbiter: enabled` frontmatter in `.codearbiter/CONTEXT.md`, any patch to that file, and the common shell rewrites that spell its path; the shell side is a string check, so it reads a command only as written. H-19 blocks common gate-pass marker forge paths as cooperative attestation; a determined same-user process remains outside that guarantee. |
| **H-20** | Refuses a `git commit` that carries `--no-verify` or `-n`, and a `git push` that carries `--no-verify`, since either would skip the repository's pre-commit or pre-push backstop. |
| **H-21** | A write or edit envelope the host adapter cannot decompose into guardable per-file operations is refused instead of being allowed through uninspected. Retry as a plain supported patch or split the operation. |

H-09b/H-10b is digest-bound: a recorded pass is bound to the exact staged change and to each sensitive line in it, so while the staged change still contains a sensitive line, any later addition, removal or edit needs a new pass. That closes a time-of-check / time-of-use gap between review and commit. ADR-0008 co-locates selected work state with its commit: the legacy writer owns `open-tasks.md` until explicit adoption, then native work records own progress. For the design rationale, see [Selected Hardening Notes](/concepts/hardening-history/).

## Advisory, non-blocking reminders

`post-write-edit.py` (`PostToolUse(Write|Edit)`) surfaces reminders right after a write. These **never block**. They nudge so the blocking gate is not a surprise at commit time.

- **H-09 / H-10:** crypto/TLS or secret pattern touched. Run the gate now; the commit will block until a pass is recorded.
- **H-12:** the file is governed by an ADR that is not superseded or rejected (`governs:` glob). Route to `/ca:reconcile` or `/ca:adr` rather than drift.
- **H-15:** CI/CD workflow changed. Dispatch `security-reviewer` before the PR merges.
- **H-16:** deployment / IaC manifest changed. Same.
- **H-17:** authentication/authorization logic touched (narrow, high-signal patterns only).
- Plus H-07 (dependency manifest changed) and an anti-slop prose check on user-facing docs.

These are advisory **because they bite at a later boundary, not at commit.** A bad CI workflow, IaC manifest, or auth change does damage only once merged or applied, and `security-reviewer` is the real enforcement point at the PR. The dangerous crypto and secret primitives, which land the moment code ships, stay hard-blocked by H-09b/H-10b.

## Sandbox isolation for untrusted repositories

codeArbiter runs untrusted repositories inside `ca-sandbox`, isolated as non-root (`--user 1000:1000`), with a `--read-only` root, `--cap-drop ALL`, `--security-opt no-new-privileges`, and a fail-closed network policy (default `--network none`; an unknown policy is a hard error, not a silent pass-through). No host bind mounts; the docker socket is never mounted. For selected rationale behind this posture, see [Selected Hardening Notes](/concepts/hardening-history/).

<figure class="ca-diagram">
  <img
    src="/diagrams/sandbox-boundary.svg"
    alt="ca-sandbox boundary: the untrusted repository lives in a Docker named volume inside a non-root, read-only container with dropped capabilities, no new privileges, resource limits, and network disabled by default. Host bind mounts and the Docker socket are blocked. Files leave only through host-initiated docker cp."
    loading="lazy"
    width="960"
    height="520"
  />
  <figcaption>The container can work in its named volume, but it has no path into the host filesystem or Docker daemon.</figcaption>
</figure>

## Pi: Project trust and child processes

The complete `ca-pi` adapter currently ships as a Feature Forge `preview`.
Real use and feedback are welcome while broader testing continues before
stable status or a claim of 100% validation.

Pi's activation contract is the same `arbiter: enabled` flag as Claude Code and Codex, plus one
addition: an enabled repository still requires Pi's own affirmative project-trust decision before
repository-aware startup. The parent registers repository-aware dispatch, farm preview, and native
compaction only after the current session reports that trust, the repository is enabled, and the
enforcement lifecycle is ready. A session opened before the repo opted in stays inert: nothing
repository-aware runs. A session opened in an enabled repo before trust is granted shows a
trust-required status and blocks every tool except read until you grant trust and start a fresh
session.

`codearbiter_dispatch` and `codearbiter_farm_preview` are **parent-only** EXEC tools. A child
process spawned to do author or reviewer work cannot escalate itself into repository-aware dispatch
or farm access. Ordinary child/subagent environments never receive `FARM_API_KEY` or other
governance secrets; that key is scoped to the trusted parent only.

Run `/ca-doctor` to verify this is actually live: it inspects the active package path, command
ownership, Python/core/bridge health, child fingerprint, and the H-03 wrapper self-test. Its
module-identity check proves self-consistency between the operator-launched Pi CLI, imported module,
package root, and reported version. It does **not** prove publisher authenticity. Verify the
installed source separately with `pi list` and `pi config`.

## Fail-loud, and when the guards stand down

The hooks fail loud: a blocking gate prints `BLOCKED [H-NN]: …` to stderr and exits 2. On Claude Code, the one deliberate fail-*open* is hook-input parsing: a malformed stdin must not brick the session by blocking every subsequent tool call (documented in `_hooklib.read_input()`). Codex's adapter fails closed instead on input it cannot route, and Pi blocks every mutating tool call when its bridge, Python 3 or Git is unavailable. Activation is separate: a malformed CONTEXT.md leaves every guard off on every host, and on Claude Code a machine without a working Python 3 runs no guard at all (see [Compatibility](/getting-started/compatibility/)).

Enforcement is resilient to host interpreter conventions. Claude Code carries its tested
interpreter fallback. Codex registers one OS-specific command per event (`python3` on POSIX,
`python` on Windows), avoiding concurrent handlers with conflicting results.
