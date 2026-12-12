---
title: Troubleshooting
description: "Use /ca:doctor or $ca-doctor to diagnose dormant gates, persona loading, trust, payload, and host-specific installation problems."
journey:
  level: Power user
  time: Symptom-driven
  outcome: "a deterministic diagnosis path from visible symptom to activation, interpreter, cache, hook, or host-adapter cause."
  prerequisites:
    - Run doctor first when possible
  proof: "You can distinguish installed files from active enforcement and choose the smallest remediation that restores a live hook proof."
---

Run `/ca:doctor` in Claude Code or `$ca-doctor` in Codex when codeArbiter is not behaving as
expected. The command is a read-only health check over interpreter, payload, cache, activation, and
live-fire enforcement. Claude also checks statusline wiring. Codex instead requires its hook set to
be trusted through `/hooks`; start a fresh thread after approving a changed set.

For a defect in **your application**, use [Investigate and fix a defect](/guides/investigate-and-fix/).
Doctor diagnoses codeArbiter installation and enforcement; it is not an application root-cause analysis.

## Run the check

Open the project where the problem appears and run the host-native command:

```text
/ca:doctor
$ca-doctor
```

Doctor prints a result for each check and exits 0 if all pass, non-zero otherwise. Fix failures in the order reported: later failures are often downstream of the first.

## What doctor checks

### Interpreter health

Doctor confirms that the interpreter selected by the active adapter resolves. Claude Code carries
its documented `python3`/`python` fallback shape. Codex uses OS-specific hook handlers and reports a
loud failure if the selected interpreter is absent. Pi keeps its TypeScript wrappers active and
blocks mutating calls with an interpreter breadcrumb until the Python bridge is healthy. In every
case, a failed interpreter row means governance is not healthy.

**To fix:** add Python 3 to PATH. Verify outside Claude Code with `python3 --version` or `python --version`. At least one must succeed.

### Payload integrity

Doctor checks that the plugin payload is internally consistent and all expected files are present.

**To fix:** if integrity fails, reinstall or update the plugin.

### Stale-cache detection

Cached payload data and settings paths can lag behind a plugin update. Doctor detects outdated entries and reports which ones are stale.

**To fix:** run `/ca:doctor` after every plugin update and follow the remediation it prints.

### Repo activation

Doctor reads `.codearbiter/CONTEXT.md` and checks three things:

1. The file exists at the repo root.
2. The leading YAML frontmatter opens with `---` on line 1 and closes with a second `---`.
3. The closed block contains `arbiter: enabled`.

A repo without the file is dormant: the gates do not fire and no orchestrator persona is injected. An unclosed frontmatter block surfaces as a malformed-state error rather than silently treating the repo as disabled.

**To fix:** confirm that `.codearbiter/CONTEXT.md` opens with a frontmatter block that starts on
line 1, closes with a second `---` and contains `arbiter: enabled`. A fresh scaffold writes these
first five lines; `arbiter: enabled` is the activation flag, and `stage` and `context-format` record the
maturity stage and the context format:

```text capture="context-scaffold-frontmatter"
```

If the file is absent, run `/ca:init` to scaffold it.

<figure class="ca-diagram">
  <img
    src="/diagrams/activation-states.svg"
    alt="Activation classification flow: a missing CONTEXT.md or missing leading frontmatter is dormant; an unclosed block is malformed and surfaces an error; a closed block containing arbiter enabled activates the persona and gates."
    loading="lazy"
    width="900"
    height="430"
  />
  <figcaption>Use the same three-state classification when reading doctor output.</figcaption>
</figure>

### Live-fire hook probe

Doctor runs a hook invocation to confirm a hook binary actually executes end-to-end, not just that an interpreter binary is on PATH. A passing interpreter check alongside a failing probe points to a registration or permissions problem with the hook files themselves.

**To fix:** reinstall the plugin to repair hook registration.

### Statusline wiring

**Claude Code only.** Codex has no statusline surface; do not treat that absence as a failed check.

Doctor checks that the `statusLine.command` entry in `~/.claude/settings.json` points to the current version of `statusline.py`. The stored path is absolute and version-pinned, so a plugin update can leave it pointing at the previous version. The `SessionStart` hook repairs this automatically each session, but doctor will report a stale wire before the first post-update session runs.

**To fix:** run `/ca:statusline` to re-wire explicitly, or open a new Claude Code session to trigger the automatic repair.

## Typed specifications and plans

Doctor inspects the installation-pinned artifact capability and, when HTML artifacts exist,
a bounded artifact catalog. Preserve its exact code and package identity before remediation.

| Diagnostic | Meaning | Next action |
|---|---|---|
| `CAPABILITY_MISSING`, `INVALID_INSTALLATION`, `PACKAGE_INTEGRITY` | Missing or mismatched installed payload | Repair the qualified installed package; do not select a repository binary |
| `UNVERIFIED_PLATFORM`, `UNSUPPORTED_PLATFORM` | The selected platform/storage cell is not qualified | Check supported environments; do not override the platform identity |
| `DRAFT_BINDING` | The requested operation needs a different specification binding | Inspect the selected identity and use native binding maintenance; draft status does not block ordinary authorized work |
| `AUTHORITY_UNVERIFIED` | An explicit attestation operation lacks required evidence | Keep that proof claim unverified and inspect its evidence boundary; continue independent authorized work |
| `REVISION_CONFLICT`, `STALE_CURSOR` | The prior read is stale | Reread and reconsider; never force the old write |
| `LOCK_BUSY` | Another bounded writer owns the lock | Preserve the conflict; do not delete lock files |
| `RECOVERY_REQUIRED`, `COMMIT_OUTCOME_UNKNOWN` | Transaction outcome needs reconciliation | Keep the operation ID and inspect recovery before another write |
| `UNSUPPORTED_VERSION`, `UNSUPPORTED_RENDERER` | Format/renderer compatibility is not established | Use a reviewed upgrade path, not raw HTML/JSON editing |

[Resume and recover](/guides/resume-and-recover/) gives the operator procedure. Existing Markdown
work remains on its exact legacy path; a failure on HTML is not permission to switch formats.
A valid HTML rendering or passing schema check does not authenticate an approval or prove tests
were run.

## Pi

`ca-pi` currently ships as a Feature Forge `preview`. Real use and feedback are
welcome; reports from live repositories help it graduate.

On Pi, run `/ca-doctor` first. It is the diagnostic entry point, checking the active package path,
canonical Pi CLI and package origin, command ownership, supported-version fingerprints,
Python/core/bridge health, child fingerprint, final mutator wrappers, and the H-03 wrapper
self-test.

Pi has several distinct inactive or blocked states that look alike but have different fixes:

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Nothing enforces, no orchestrator persona | `.codearbiter/CONTEXT.md` missing or `arbiter: enabled` not set | Run `/ca-init`, per [Repo activation](#repo-activation) above |
| Repo is enabled, but Pi reports it is waiting for project trust and blocks every tool except read | Pi project trust not granted | Grant Pi project trust for the repo, then start a fresh session |
| Trust was just granted but tools are still blocked | Trust was granted in the current session, not a fresh one | Start a new session after granting trust: the parent registers repository-aware dispatch only on a fresh session that reports the trust decision |
| Mutating calls fail, or an interpreter breadcrumb appears | Python 3 not on `PATH` | Add Python 3 to `PATH`; `ca-pi` blocks mutating calls rather than failing silently when the interpreter is missing |
| `/ca-<name>` doesn't do anything | Wrong invocation syntax | Pi uses `/ca-<name>` generated aliases with `/skill:ca-<name>` as the host-native fallback. This differs from Codex's `$ca-<name>` convention |
| Doctor reports an unsupported version | Pi CLI is not %%fact=pi.supported%% | Install Pi %%fact=pi.supported%%, the supported version for this release line; see [Compatibility](/getting-started/compatibility/) |

## Symptom reference

| Symptom | Likely cause | Suggested check |
|---------|--------------|-----------------|
| Claude gates don't fire in any repo | neither registered interpreter resolves | Claude doctor's interpreter section; verify `python3 --version` or `python --version` in a shell |
| Codex hook handler fails before evaluating a gate | its OS-specific Python command does not resolve | Codex doctor's interpreter section and the exact handler error |
| Pi mutation is blocked with an interpreter breadcrumb | Python bridge is unavailable | `/ca-doctor`, then add Python 3 to `PATH` and start a fresh session |
| Gates don't fire in one specific repo | `arbiter: enabled` missing or frontmatter unclosed | Doctor's repo activation section; inspect `.codearbiter/CONTEXT.md` |
| Orchestrator persona not loading | Repo not opted in; `SessionStart` finds no activation flag | Doctor's repo activation section; run `/ca:init` if the file is absent |
| Stale behavior after a plugin update | Cached payload or statusline path is outdated | Doctor's stale-cache and statusline sections |
| Statusline shows wrong stage or stale data | Statusline wired to previous `statusline.py` path | Doctor's statusline section; run `/ca:statusline` to re-wire |
| Malformed-state error on session start | Frontmatter opens with `---` but never closes | Inspect the complete leading frontmatter for the missing closing `---`; line 2 may legitimately contain a field |
| Merged PR but task still open on board | Merged-but-not-flipped task | Doctor runs a read-only reconciliation sweep and reports any such tasks |

## Related

- [Enforcement and Security](/enforcement/) for the activation contract and dual-interpreter registration
- [Hooks reference](/hooks/) for per-hook behavior and fail postures that doctor inspects
- [doctor command reference](/reference/commands/doctor/) for the full command description
