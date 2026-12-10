---
title: "Override a Gate Safely"
description: "Bypass an overridable gate with /ca:override: one audit line is appended to overrides.log, your identity comes from git config user.email, and the immediate exception stays in the append-only trail."
journey:
  level: "Power user"
  time: "9 minutes"
  outcome: "Distinguish a repair from a justified bypass and verify the immediate, append-only audit record."
  prerequisites:
    - "A specific blocked gate or review finding"
    - "A configured git user email"
  proof: "The immediate action proceeds and exactly one attributable line appears in overrides.log."
---

An overridable gate blocked your command and the action is genuinely justified. Use
`/ca:override "reason"` to bypass the immediate action. That is the only sanctioned bypass path,
because an alternate bypass leaves no record in the audit trail. H-18 activation protection is not
overridable from inside the governed session; [Uninstall & Disable](/guides/uninstalling/) documents
its external-edit boundary.

Before running it, identify which kind of gate you are facing. The two paths are different.

## Before you start

**Routine gate** — a lint rule, a style check, a scope-creep finding, a non-security review result. The single-confirm path described in [Run the command](#run-the-command) applies.

**Security-critical stop** — one of the following requires the heavier path described in [Security-critical stops](#security-critical-stops), never the single-confirm flow:

- A security CRITICAL finding.
- The crypto/secret commit gate (H-09b / H-10b): a commit introduces a banned crypto primitive or a secret line without a recorded gate pass.
- An irreversible operation: data loss, a destructive migration, anything that cannot be rolled back.

Under an autonomous `/ca:sprint` run, a security-critical stop is a hard-gate STOP. It surfaces to you and is never auto-decided.

## When not to override

Hard gates exist because the cost of the mistake they prevent is higher than the cost of stopping. A gate that trips often signals the spec or plan was too thin, not an obstacle to work around.

Do not use `/ca:override` when:

- H-18 blocked an attempt to disable repository activation. It has no in-session override path.
- The gate caught a real problem. Fix the problem instead: replace the banned primitive, correct the failing test, remove the secret.
- Routine work passed all gates. The command is not needed, and running it appends an audit entry for no reason.
- Two sources conflict rather than one blocking the other. Use `/ca:conflict` instead.

The bypass applies only to the immediate action; future commands still hit the gate.

## Run the command

```text
/ca:override "design review: retain the deprecated v2 compatibility selector until the documented v3 removal release; supported v2 clients still depend on it, this commit only"
```

The reason must name the gate and justify the action. A vague reason such as "just skip it" is rejected. codeArbiter asks for a specific one before proceeding.

Codex uses `$ca-override "reason"`; Claude Code uses `/ca:override "reason"`; Pi uses
`/ca-override "reason"`.

The command above is one illustrative design-review exception, not a captured production override.
The audit lines below are real output from the audit helper, run in a temporary repository whose Git identity is `you@example.com`, with the timestamp shown as `<timestamp>`.

## What happens

1. codeArbiter reads your identity from `git config user.email`. If that value is unset, it asks once. No second prompt.
2. One line is appended to `.codearbiter/overrides.log`:

   ```text capture="override-gate-row"
   ```

3. The blocked action proceeds. The response confirms that the override is logged.

The override covers only the immediate action.

## Verify the scope

After the action:

1. inspect the last line of `.codearbiter/overrides.log`;
2. confirm its timestamp, `BY`, gate, and reason match what you approved;
3. verify only the blocked immediate action advanced;
4. invoke or preview the next governed action and confirm the original gate is active again.

If the log line is absent, malformed, or unattributed, the bypass did not complete safely. Stop;
do not add a line by hand to make the record appear complete.

## Security-critical stops

These require explicit per-finding acknowledgement and a heavier log entry. The single-confirm flow is not available for any of these.

1. codeArbiter surfaces the specific finding verbatim: the exact primitive, secret, or operation, and the concrete risk. A generic "security override" is rejected.
2. You acknowledge that specific finding in your own words. A bare "yes" or "go ahead" is declined, the same way `/ca:conflict` declines a bare confirmation on a contested decision.
3. codeArbiter appends a `SECURITY-OVERRIDE` line that records the specific finding, not just a gate name.
   This one is the helper's output for an invented finding in the same temporary repository:

   ```text capture="override-security-row"
   ```

4. Only after steps 1 through 3 does the bypass record. For H-09b / H-10b, recording the bypass means running `security-pass.py`, which writes a digest-bound gate-pass marker covering the specific sensitive lines approved. The commit gate then allows the commit for those exact lines.

<!-- The section's earlier anchor, kept so existing links still land here. -->
<div id="the-audit-trail-is-permanent"></div>

## The audit trail is append-only

`overrides.log` is append-only, like the other audit logs (`triage.log`, `gate-events.log`, `sprint-log.md`, `decisions/decision-log.md` and `decisions/adr-lifecycle.jsonl`). H-05 refuses the agent's writes that could change past lines: a Write, which replaces the file; a patch or MultiEdit, which cannot prove a pure append; an Edit with `replace_all` or an empty `old_string`, which it refuses outright; an Edit that does not extend the log's real last lines; and the common shell rewrites that spell the log's path. The shell side is a string check, so it reads a command only as written.

These guards govern the agent, not the file. The log lives in your repository, its history is your Git history, and it is part of the governance record that `/ca:audit` assembles on demand.

## How overrides appear in the statusline

If the statusline is wired in, the arbiter row shows `over:N`, where N is the count of non-comment lines in `overrides.log` recorded after the last checkpoint. The segment turns red when N is greater than zero. Running `/ca:checkpoint` resets the counter by recording the current total as the new baseline.

## Related

- [override](/reference/commands/override/) command reference
- [Enforcement & Security](/enforcement/) (H-05: append-only audit log; H-09b / H-10b: crypto and secret commit gate)
- [Concepts](/concepts/) (gate strengths, the auditability model)
- [audit](/reference/commands/audit/) command reference (assembles the governance record on demand)
