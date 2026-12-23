#!/usr/bin/env python3
# codeArbiter — shared hook helpers (issues #24, #25).
#
# Replaces the bash+jq hook layer with a cross-platform, fail-LOUD Python
# implementation. The bash hooks began with `which jq > /dev/null || exit 0`,
# so on any machine without jq (e.g. a stock Windows install) EVERY safety gate
# silently evaporated with no signal — the plugin appeared installed but was
# inert. Python is already a plugin dependency (statusline, scaffolder), needs
# no jq, and lets a hook fail loud instead of fail open.
#
# Blocking contract: a PreToolUse hook BLOCKS the tool call by exiting 2 (its
# stderr is fed back to Claude). Exit 0 allows. The prior bash hooks used
# exit 1 — a NON-blocking error under Claude Code's hook contract — so their
# "BLOCKED" gates may not have been stopping the tool at all; this port closes
# that latent gap.
#
# Interpreter launch: hooks.json registers every hook TWICE — `python <script>`
# plus a fallback `python -c "" || python3 <script>`. Preferring `python` avoids
# activating Windows' python3 MSIX app-execution alias for every hook; POSIX
# installs that expose only python3 still use the fallback. A single
# `python x || python3 x` entry would be wrong: when python exists and the
# script BLOCKS (exit 2), `||` would re-run it against a
# drained stdin and the rerun's exit 0 would swallow the block. Separate hook
# entries each receive their own stdin, so the block survives.
#
# Public API:
#   get_host() -> Host                   the process's Host instance (hostapi.load_host(), cached)
#   set_host(host) -> None               DI seam (#257): prime the process-cached Host that
#                                         get_host() returns. Every entry script's run(host) calls
#                                         this BEFORE main(), so the Host the __main__ guard already
#                                         loaded is the one get_host() serves — main() no longer
#                                         triggers a second hostapi.load_host(), and a test calling
#                                         run(fake_host) genuinely runs against fake_host.
#   utf8_stdio() -> None                 force UTF-8 on stdout/stderr
#   norm_path(p) -> str                  normalize path separators to forward-slash
#   frontmatter_enabled(ctx_path) -> tuple[bool, bool]   (enabled, malformed)
#   frontmatter_enabled_text(text) -> tuple[bool, bool]  same, over content not a path
#   arbiter_active(root) -> bool         True iff repo opted in via CONTEXT.md frontmatter
#   read_input() -> dict                 parse hook JSON from stdin; fail-open on error
#   tool_input(data) -> dict             extract tool_input sub-dict from hook payload
#   project_root(payload=None) -> str    CLAUDE_PROJECT_DIR, else git repo root, else cwd
#                                         (memoized per process, keyed on the
#                                         inputs that could change it — #260)
#   marker_root(payload=None) -> str     project_root(payload), escalated to the MAIN
#                                         checkout when that names a LINKED worktree's
#                                         own checkout — the root gate MARKERS
#                                         (.codearbiter/.markers/) live under (#604)
#   repo_rel(fpath, root) -> str         repo-relative POSIX path, or "" if outside root
#   line_digest(line, path=None) -> str  path-bound sha256 of one diff line (H-09b/H-10b gate)
#   content_digest(text) -> str          sha256 hex of a whole file's content (H-14 gate)
#   migration_globs(root) -> tuple[list, list]   (includes, excludes) for migration detection
#   scope_globs(root, defaults, decl_re) -> tuple[list, list]   generic glob scope resolver
#   path_in_globs(rel, root, defaults, decl_re) -> bool         True iff path matches scope
#   is_migration_path(rel, root) -> bool  True iff rel is a DB migration (H-14)
#   is_ci_path(rel, root) -> bool         True iff rel is a CI/CD workflow (H-15)
#   is_deploy_path(rel, root) -> bool     True iff rel is a deployment/IaC manifest (H-16)
#   is_audit_log(rel) -> bool             True iff rel is an append-only audit log (H-05)
#   is_tail_append(current, old, new) -> bool  True iff old_string is current's exact
#                                          trailing content AND new_string extends it (H-05)
#   is_decisions_path(rel) -> bool        True iff rel is an ADR under decisions/ (H-11)
#   is_context_md(rel) -> bool            True iff rel is the CONTEXT.md activation file (#159)
#   is_marker_path(rel) -> bool           True iff rel is under .codearbiter/.markers/ (#160)
#   classify_protected(fpath, root) -> set  protected classes hit, raw+realpath (#162)
#   is_sensitive_scan_exempt(rel) -> bool  True iff rel is exempt from the H-09b/H-10b
#                                         crypto/secret scan (gate-events.log only, #279)
#   SECURITY_DIFF_GIT_ARGS                pinned `git diff` argv suffix (fixed a/ b/
#                                         prefixes, no external diff) every H-09b/H-10b
#                                         sensitive-line reader MUST use (#279 review)
#   diff_added_lines(diff_text) -> list[tuple[str|None, str]]  path-aware walk of a unified
#                                         diff's added ('+') lines (from SECURITY_DIFF_GIT_ARGS
#                                         output), paired with the destination path each
#                                         belongs to, attributed from `+++ b/<path>` via a
#                                         fixed-prefix strip within an unspoofable `diff `
#                                         section (#279 review)
#   sensitive_scan_added_lines(diff_text) -> list[str]  diff_added_lines() narrowed to the
#                                         H-09b/H-10b candidate set (exempt paths dropped)
#   MARKER_FRESHNESS_MINUTES -> int        the single H-11 authoring-marker
#                                         freshness window (30 minutes). Issue
#                                         #567: this used to be five
#                                         independent hardcoded `30` literals
#                                         (pre-write.py, pre-edit.py,
#                                         _bashguardlib.py, git-enforce.py,
#                                         _protectedstatelib.py) with no
#                                         import relationship, so widening or
#                                         narrowing one silently desynced the
#                                         window across enforcement flanks.
#                                         Declared HERE, beside marker_fresh
#                                         itself (the one freshness
#                                         implementation every caller already
#                                         delegates to) — every flank now
#                                         imports this name rather than
#                                         restating the literal.
#   marker_fresh(path, minutes) -> bool   True iff marker file exists and is recent
#   write_text_atomic(path, text) -> None  crash-safe write (temp + os.replace)
#   acquire_lock(path, wait_seconds=None) -> handle|None
#                                         OS-owned cross-process file lock (#271 C-2);
#                                         non-blocking + bounded LOCK_WAIT retry spin,
#                                         fail-soft None on contention/timeout/OSError
#   release_lock(handle) -> None          release + close; None handle is a no-op
#   audit_lock_key(root, path) -> str     trusted Git-owned key for an audit path
#   block(tag, msg) -> None              BLOCK tool call: print to stderr and exit 2
#   remind(tag, msg) -> None             non-blocking nudge to stderr
#   warn(msg) -> None                    loud degradation breadcrumb to stderr
#   staleness_warning(root, now=None, window_minutes=30) -> list[str]
#                                         (CONFIRM-09) active-flow audit-log staleness
#                                         messages, WARN-only, never raises

import datetime
import errno
import hashlib
import json
import os
import re
import stat
import subprocess  # noqa: F401 — no longer used directly; kept so any external
#                     consumer referencing _hooklib.subprocess keeps resolving
import sys
import tempfile
import threading
import time

import hostapi

# Issue #321 - the H-09b/H-10b sensitive-line scan moved to _sensitivelib, the
# protected-path classifiers to _protectedlib, the H-14/H-15/H-16 scope
# detection to _scopelib, activation and the host/root caches to
# _activationlib, and the path primitives to the
# _pathnorm floor beneath both. Re-exported here, unchanged, so
# every one of the 59 consuming files keeps importing from _hooklib and the
# pre-existing suites prove parity without moving. New code SHOULD import from
# the owning module; this facade exists so the partition costs no caller a diff.
from _pathnorm import norm_path, repo_rel  # noqa: F401
from _activationlib import (  # noqa: F401
    # `_HOST` is deliberately ABSENT: importing a mutable global binds its VALUE,
    # so a later set_host() would rebind it in _activationlib and leave a stale
    # copy here forever. The accessors below all read and write that module's
    # global, so one cache is shared however a caller reached them. Verified that
    # nothing in the repo reads _hooklib._HOST directly.
    # `_reset_root_cache` is a FUNCTION and has a consumer (test_hooklib calls it
    # through `_hooklib.`), so it is re-exported: a function binding stays live.
    # `_ROOT_CACHE` and `_root_cache_key` have none and are dropped rather than
    # relocated.
    _reset_root_cache,
    ARBITER_RE,
    arbiter_active,
    frontmatter_enabled,
    frontmatter_enabled_text,
    initialized_body_text,
    get_host,
    marker_root,
    project_root,
    reset_host,
    set_host,
)
from _scopelib import (  # noqa: F401
    # The private names are re-exported too, deliberately. `_read_controls`,
    # `_glob_to_re` and the precompiled default tuples have real consumers
    # (test_hooklib reaches them through `_hooklib.`), and `_CONTROLS_CACHE` is
    # mutated in place rather than rebound, so sharing the binding shares the
    # cache correctly. Slice 1 taught this: an underscore prefix means "not
    # public", never "unused".
    _CI_DECL_RE,
    _CI_DEFAULT_RES,
    _CONTROLS_CACHE,
    _DEFAULT_RES_BY_GLOBS,
    _DEPLOY_DECL_RE,
    _DEPLOY_DEFAULT_RES,
    _MIG_DECL_RE,
    _MIGRATION_DEFAULT_RES,
    _controls_mtime,
    _custom_re_cache,
    _glob_to_re,
    _read_controls,
    _scope_res,
    CI_DEFAULT_GLOBS,
    DEPLOY_DEFAULT_GLOBS,
    MIGRATION_DEFAULT_GLOBS,
    is_ci_path,
    is_deploy_path,
    is_migration_path,
    migration_globs,
    path_in_globs,
    scope_globs,
)
from _protectedlib import (  # noqa: F401
    AUDIT_LOG_BASENAMES,
    AUDIT_LOG_FLAT_BASENAMES,
    AUDIT_LOG_NAMES,
    AUDIT_LOG_RE,
    CONTEXT_MD_RE,
    DECISIONS_DIR_RE,
    DECISIONS_PATH_RE,
    DECISION_LOG_BASENAME,
    ADR_LIFECYCLE_LOG_BASENAME,
    DECISION_AUDIT_LOG_NAMES,
    DECISION_LOG_RE,
    ADR_LIFECYCLE_LOG_RE,
    GATE_MARKER_NAMES,
    MARKERS_RE,
    classify_protected,
    is_audit_log,
    is_context_md,
    is_decisions_path,
    is_marker_path,
    is_tail_append,
)
from _sensitivelib import (  # noqa: F401
    BINARY_SECURITY_CONTEXT,
    BinarySecurityContext,
    CRYPTO_RE,
    SECRET_RE,
    SECURITY_DIFF_GIT_ARGS,
    SENSITIVE_SCAN_EXEMPT_RELPATHS,
    binary_override_binding,
    content_digest,
    diff_added_rows,
    diff_added_lines,
    is_sensitive_scan_exempt,
    line_digest,
    migration_candidate_binding,
    sensitive_scan_added_lines,
    sensitive_scan_added_rows,
    SecurityFinding,
    SecurityScan,
    staged_candidate_binding,
    security_scan_diff,
    security_scan_lines,
    security_scan_source,
    worktree_marker_binding,
)


def binary_security_recovery():
    """Precise continuation when Git withholds text rows as binary."""
    return (
        "Git classified staged content as binary, so the crypto/secret text review "
        "cannot inspect it. If this is source or other text, remove or correct the "
        "responsible .gitattributes rule, stage the exact intended files again, and "
        "retry the ordinary review. If this is a genuine binary that must be committed, "
        f"run {get_host().cmd_ref('override')} and name the binary path plus the reason "
        "for explicitly skipping "
        "the text review; the PASS producer cannot approve unavailable text context."
    )


def mixed_binary_security_recovery():
    """Executable continuation when binary and reviewable findings are mixed."""
    return (
        "The staged candidate also contains reviewable crypto or secret text, so a "
        "binary override cannot cover it. First unstage the binary changes, run the "
        "ordinary independent security review and commit the text candidate. Then "
        "stage the intended binary changes separately, run "
        f"{get_host().cmd_ref('override')}, and retry the binary-only commit."
    )


def _message_command(script, root):
    """Display one bounded process invocation without shell interpolation."""
    invocation = {"argv": [sys.executable, script, "--root", root],
                  "environment": {}}
    # A pre-commit hook may expose a temporary index (often ``index.lock``)
    # that Git removes as soon as the hook refuses the commit. Replaying that
    # serialized path can scan an empty or unrelated candidate, so recovery
    # omits it. Standalone producers still preserve a deliberate live alternate
    # index and explicitly refuse an inherited index path that has disappeared.
    for name in ("CODEARBITER_GIT_EXECUTABLE",):
        value = os.environ.get(name)
        if value:
            invocation["environment"][name] = value
    return json.dumps(invocation, ensure_ascii=False, separators=(",", ":"))


def security_finding_summary(findings, *, crypto_fallback=False):
    """Count candidate rows, not the multiple bindings one row may require."""
    identities = {"crypto": set(), "secret": set()}
    locations = set()
    for finding in findings:
        key = ((finding.path, finding.line) if finding.line is not None else
               (finding.path, finding.digest))
        if finding.category in identities:
            identities[finding.category].add(key)
        locations.add(
            f"{finding.path}:{finding.line}" if finding.path and finding.line else
            (finding.path or "<unattributed>"))
    crypto_count = len(identities["crypto"])
    if crypto_fallback and not crypto_count:
        crypto_count = 1
    return crypto_count, len(identities["secret"]), sorted(locations)


def security_gate_recovery(plugin_root, root, crypto_count, sensitive_match_count, locations,
                           *, requires_staging=False):
    """Non-authorizing recovery text shared by both security backstops."""
    kinds = []
    reviewers = []
    if crypto_count:
        kinds.append(f"crypto/TLS={crypto_count}")
        reviewers.append("run the crypto-compliance skill, then dispatch independent "
                         "auth-crypto-reviewer")
    if sensitive_match_count:
        kinds.append(f"secret={sensitive_match_count}")
        reviewers.append("run the secret-handling review")
    shown = locations[:20]
    omitted = len(locations) - len(shown)
    location_text = ", ".join(
        json.dumps(value, ensure_ascii=False) for value in shown
    ) or json.dumps("<unattributed>")
    if omitted:
        location_text += f" (+{omitted} more location(s) omitted)"
    script = os.path.join(plugin_root, "hooks", "security-pass.py")
    command = _message_command(script, root)
    staging = (
        "First stage the exact intended files explicitly, then use a plain git commit "
        "without -a, a commit pathspec, or an in-command git add. "
        if requires_staging else "")
    return (
        f"Candidate categories: {', '.join(kinds)}. Safe locations: {location_text}. "
        f"Sanctioned continuation: {staging}{' and '.join(reviewers)} on the exact staged diff "
        f"in {json.dumps(root, ensure_ascii=False)}; the change author must not "
        f"self-approve. On genuine PASS only, "
        f"run this as its own process with the exact invocation JSON (argv plus any required "
        f"environment) from that reviewed checkout: {command}. Verify "
        f"the producer reports the bound sensitive-row count, then retry the commit. "
        f"Recording a genuine PASS is the intended route, not a bypass; "
        f"{get_host().cmd_ref('override')} is "
        f"only for explicitly skipping the review."
    )


def migration_gate_recovery(plugin_root, root, locations, *, requires_staging=False):
    """Non-authorizing H-14 PASS-to-record recovery shared by both backstops."""
    script = os.path.join(plugin_root, "hooks", "migration-pass.py")
    command = _message_command(script, root)
    shown = locations[:20]
    omitted = len(locations) - len(shown)
    location_text = ", ".join(
        json.dumps(value, ensure_ascii=False) for value in shown
    ) or json.dumps("<unattributed>")
    if omitted:
        location_text += f" (+{omitted} more location(s) omitted)"
    staging = (
        "first stage the exact intended files explicitly, then use a plain git commit "
        "without -a, a commit pathspec, or an in-command git add; "
        if requires_staging else "")
    return (
        f"Affected migrations: {location_text}. Sanctioned continuation: {staging}dispatch "
        f"independent migration-reviewer on the exact staged files in "
        f"{json.dumps(root, ensure_ascii=False)}. On "
        f"genuine PASS only, run this as its own process with the exact invocation JSON (argv plus "
        f"any required environment) from that reviewed checkout: "
        f"{command}. Verify the bound migration count, then retry the commit. Recording "
        f"a genuine PASS is not a bypass; {get_host().cmd_ref('override')} is only for explicitly skipping "
        f"the review."
    )


def gate_marker_producer_guidance(plugin_root, root):
    """Explain H-19's legitimate producers without authorizing either."""
    security = _message_command(os.path.join(plugin_root, "hooks", "security-pass.py"), root)
    migration = _message_command(os.path.join(plugin_root, "hooks", "migration-pass.py"), root)
    return (
        "Never write a marker directly. After an independent auth-crypto-reviewer or "
        "secret-handling PASS on the exact staged diff, run the standalone sanctioned "
        f"producer {security}. After an independent migration-reviewer PASS, run "
        f"{migration}. A BLOCK or unreadable candidate remains blocked."
    )


def audit_append_guidance():
    """Cross-shell UTF-8 append continuation for H-05 diagnostics."""
    return (
        "Use one tail-anchored Edit whose old_string is the exact current tail and whose "
        "new_string extends it. If a shell is required: PowerShell 5.1 "
        "[IO.File]::AppendAllText(<path>, <line>, (New-Object "
        "Text.UTF8Encoding($false))); PowerShell 7 Add-Content -LiteralPath <path> "
        "-Value <line> -Encoding utf8NoBOM; Git Bash printf '%s\\n' <line> >> <path>."
    )


# Serialize same-process writers before taking the bounded cross-process lock.
# POSIX flock and Windows byte-range locks are process-scoped, so sibling
# threads can otherwise burn the shared wait budget contending with each other.
_GATE_EVENTS_PROCESS_LOCK = threading.Lock()
GATE_EVENT_LOCK_WAIT_SECONDS = 5.0
_WINDOWS_LOCK_TIMEOUT_SECONDS = 5.0
_WINDOWS_LOCK_RETRY_SECONDS = 0.01
_WINDOWS_CRT_EDEADLK = 36

# Bounded best-effort wait for another cross-process writer to release
# acquire_lock()'s sidecar lock file (#271 C-2). Originally _ledgerlib-private
# (the statusline's cost/token ledger); hoisted here so taskwrite.py's board
# writer (a second, genuinely different caller) can share ONE lock
# implementation instead of a second hand-rolled copy. _ledgerlib re-exports
# this name (`from _hooklib import LOCK_WAIT`) so its own module-level
# mock.patch.object(L, "LOCK_WAIT", ...) test seam keeps working unchanged.
LOCK_WAIT = 0.2


def _is_lock_contention(exc):
    """True only for CRT/Windows byte-range lock conflict errors."""
    return (getattr(exc, "errno", None) in (errno.EACCES, _WINDOWS_CRT_EDEADLK) or
            getattr(exc, "winerror", None) in (32, 33))
















def utf8_stdio():
    """Force UTF-8 on stdout/stderr. Windows pipes default to the locale code
    page (cp1252), and ORCHESTRATOR.md contains non-cp1252 glyphs — without this
    the SessionStart injection dies with UnicodeEncodeError."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass






def read_input():
    """Parse the hook JSON from stdin.

    Deliberately fail-open on unreadable input: a malformed stdin payload must
    NOT brick the session by blocking every subsequent tool call. This is an
    explicit, documented exception to the fail-loud principle — the correct
    behaviour here is warn + allow, not warn + block.

    "Unreadable" covers a malformed SHAPE as well as malformed syntax
    (ADR-0020). A payload that is valid JSON but not an object — `[]`, `3`,
    `"str"`, `true`, `null` — parses cleanly and never reaches the except
    branch, so it used to be handed downstream as a non-dict: `tool_input()`
    evaluates `(data or {}).get(...)`, which makes the falsy ones accidentally
    safe and raises AttributeError out of the guard on the truthy ones. Both
    are normalized to `{}` here instead, at the one chokepoint that decides it.

    The distinction between the two failures carries no security content: the
    hook envelope is host-produced (Claude Code, Codex, Pi), not
    model-produced. A model can place hostile content INSIDE `tool_input`, but
    cannot make the top-level object a list — so a non-dict envelope means host
    misbehaviour or version drift, the same compatibility event the parse-error
    branch already rules on.
    """
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception as e:  # noqa: BLE001 — any malformed input
        warn(f"hook input unparseable ({e}); proceeding without enforcement")
        return {}
    if not isinstance(data, dict):
        warn(f"hook input is a JSON {type(data).__name__}, not an object; "
             "proceeding without enforcement")
        return {}
    return data


def tool_input(data):
    return (data or {}).get("tool_input", {}) or {}










def write_text_atomic(path, text, newline=None):
    """Write `text` to `path` atomically: a sibling temp file in the same dir,
    then os.replace() into place (atomic on POSIX; a same-volume rename on
    Windows). A crash between open() and the rename never leaves a half-written
    file at `path`. The gate-marker writers (migration-pass / security-pass) rely
    on this so a partial digest set can't be read back as an unrecognized token
    and force a spurious gate re-run (migration-002). On any failure the temp
    file is cleaned up and the original `path` is left untouched.

    `newline` is passed through to open()/fdopen() unchanged (default None keeps
    the prior text-mode translation behaviour for existing callers); pass "\\n"
    to force LF output regardless of platform (e.g. for a canonical-EOL file)."""
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def acquire_lock(path, wait_seconds=None):
    """Acquire an OS-owned cross-process file lock keyed on `path`; process
    death releases it automatically (#271 C-2 — hoisted from the
    statusline-ledger-only `_ledgerlib._acquire_lock`, now shared with
    taskwrite.py's board writer).

    Sidecar lock file `f"{abspath(path)}.lock"`, opened `"a+b"` and seeded
    with one byte so the OS byte-range lock has a byte to lock (an empty file
    has no range to range-lock). Non-blocking (`msvcrt.locking(..., LK_NBLCK,
    1)` on Windows, `fcntl.flock(..., LOCK_EX | LOCK_NB)` elsewhere) with a
    bounded `LOCK_WAIT`-second retry spin (or an explicit non-negative
    `wait_seconds` budget); any `OSError` opening the lock file,
    or exhausting the deadline still contended, is FAIL-SOFT: returns `None`
    rather than raising or blocking indefinitely. Callers decide what
    "fail-soft" means for them — `_ledgerlib.ledger_update`/`persist_sess_start`
    treat `None` as a disposable no-op (a statusline render is throwaway), but
    `taskwrite.py` treats it as a hard error (a board write is NOT disposable;
    see its module docstring)."""
    lock_path = f"{os.path.abspath(path)}.lock"
    parent = os.path.dirname(lock_path)
    try:
        os.makedirs(parent, exist_ok=True)
        handle = open(lock_path, "a+b")
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
    except OSError:
        return None
    wait_seconds = LOCK_WAIT if wait_seconds is None else max(0.0, wait_seconds)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except (OSError, BlockingIOError):
            if time.monotonic() >= deadline:
                handle.close()
                return None
            time.sleep(0.005)


def release_lock(handle):
    """Release + close a handle from acquire_lock(). None is a no-op —
    callers that never got the lock don't need to guard the release call."""
    if handle is None:
        return
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        try:
            handle.close()
        except OSError:
            pass


def audit_lock_key(root, path):
    """Return a deterministic audit lock key beneath Git-owned metadata.

    Audit paths and their siblings are repository-controlled, so an adjacent
    lock can be a checked-out symlink that redirects acquire_lock's seed byte
    outside the checkout. Linked worktrees resolve to their common Git
    directory and therefore share one trusted key per repository-relative path.
    """
    root = os.path.abspath(os.fspath(root))
    path = os.path.abspath(os.fspath(path))
    try:
        if os.path.normcase(os.path.commonpath((root, path))) != os.path.normcase(root):
            raise ValueError
    except (OSError, ValueError) as error:
        raise OSError("audit lock target is outside the repository root") from error

    dotgit = os.path.join(root, ".git")
    if os.path.isdir(dotgit):
        common = dotgit
    elif os.path.isfile(dotgit):
        try:
            with open(dotgit, encoding="utf-8") as handle:
                pointer = handle.read(4097)
        except OSError as error:
            raise OSError("cannot read linked-worktree Git metadata") from error
        if len(pointer) > 4096 or not pointer.startswith("gitdir:"):
            raise OSError("linked-worktree Git metadata is malformed")
        gitdir = pointer[7:].strip()
        if not gitdir:
            raise OSError("linked-worktree Git directory is empty")
        if not os.path.isabs(gitdir):
            gitdir = os.path.join(root, gitdir)
        commondir_file = os.path.join(gitdir, "commondir")
        if os.path.isfile(commondir_file):
            try:
                with open(commondir_file, encoding="utf-8") as handle:
                    relative_common = handle.read(4097).strip()
            except OSError as error:
                raise OSError("cannot read Git common-directory metadata") from error
            if not relative_common or len(relative_common) > 4096:
                raise OSError("Git common-directory metadata is malformed")
            common = relative_common if os.path.isabs(relative_common) else os.path.join(
                gitdir, relative_common
            )
        else:
            common = gitdir
    else:
        raise OSError("repository Git metadata is unavailable for audit locking")

    common = os.path.realpath(common)
    if not os.path.isdir(common):
        raise OSError("Git common directory is unavailable for audit locking")
    relative = os.path.relpath(path, root).replace("\\", "/")
    digest = hashlib.sha256(relative.encode("utf-8")).hexdigest()
    return os.path.join(common, "codearbiter-audit-locks", digest)


# The H-11 authoring-marker freshness window (issue #567) — the single
# declaration every `marker_fresh(marker, minutes)` call site resolves by
# import. Previously five independent `30` literals (pre-write.py,
# pre-edit.py, _bashguardlib.py, git-enforce.py, _protectedstatelib.py) with
# no shared source, so a change to one never propagated to the others and
# nothing went red. All five call sites use this exact marker-freshness
# shape (a marker file minted immediately before a gated action and checked
# fresh at the point of use) with no documented reason to diverge, so this is
# ONE window, not several disguised as one.
MARKER_FRESHNESS_MINUTES = 30


def marker_fresh(path, minutes):
    """True if the marker file exists and was touched within `minutes`."""
    try:
        return os.path.isfile(path) and (time.time() - os.path.getmtime(path)) < minutes * 60
    except Exception:  # noqa: BLE001
        return False


def _open_gate_event_log(cad):
    """Open the audit sink without following a repository-controlled link."""
    info = os.lstat(cad)
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise OSError("gate-event state directory is a link or reparse point")
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    if os.name != "nt":
        directory = os.open(cad, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open("gate-events.log", flags | os.O_NOFOLLOW, 0o600,
                         dir_fd=directory)
        finally:
            os.close(directory)
    else:
        fd = os.open(os.path.join(cad, "gate-events.log"), flags, 0o600)
    try:
        opened = os.fstat(fd)
        current_dir = os.lstat(cad)
        current = os.lstat(os.path.join(cad, "gate-events.log"))
        if (not stat.S_ISREG(opened.st_mode) or not stat.S_ISREG(current.st_mode)
                or opened.st_nlink != 1 or current.st_nlink != 1
                or getattr(current, "st_file_attributes", 0) & 0x400
                or getattr(opened, "st_file_attributes", 0) & 0x400
                or getattr(current_dir, "st_file_attributes", 0) & 0x400
                or (current_dir.st_dev, current_dir.st_ino) != (info.st_dev, info.st_ino)
                or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)):
            raise OSError("gate-event log is not a repository-local regular file")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _log_gate_event(kind, tag, msg):
    """Best-effort durable append of one gate decision to
    Git common directory under codearbiter-events/<worktree>/gate-events.log — the durable
    sink block() funnels every BLOCK through, so a decision is no longer
    visible ONLY in the ephemeral per-turn stderr transcript.

    remind()/warn() do NOT call this (2026-09-17 scope-down): measured on a
    live repo, REMIND/WARN accounted for 76% of the file's lines and 60% were
    one repeated boilerplate reminder carrying no information past its first
    occurrence, while the file's git-tracked + H-05 append-only status gave
    that noise the full cost of a protected audit artifact — two branches
    that both merely touched it, independently, produced a real merge
    conflict; _releaselib.py's clean-tree probe carries its own comment about
    working around a mid-window REMIND/WARN append poisoning a release gate.
    BLOCK is the one kind with real forensic value (evidence for diagnosing a
    hook that misfired); REMIND/WARN remain full-strength on stderr, just not
    persisted. Not ADR-governed — issue #186 shipped this as an implementation
    detail of `_hooklib`, not an architectural decision, so scoping it back
    down is the same kind of call.

    One line per event: `[ISO-8601Z] KIND [tag] host=<host> hook=<script> | msg`.
    `tag` may be None (warn() carries no tag) — the bracket is simply omitted
    then. `hook` is the invoking script's basename (`sys.argv[0]`), the one
    "which hook fired this" signal available at this shared layer without
    threading a new parameter through all 21 call sites across the 16 entry
    hooks. `host` is `get_host().name` ("claude"/"codex"/"unknown") — added
    for observability-001/ADR-0012: with three hosts now sharing one
    gate-events.log (ADR-0011), a line could not be attributed to the host
    that wrote it. Placed BEFORE `hook=` (both are `key=value` tokens with no
    internal whitespace, so the line stays trivially greppable/parseable by
    either field, and existing `hook=<script>` substring matches are
    unaffected).

    FAIL-OPEN BY CONTRACT (AC-2): this function must NEVER raise and must
    NEVER be allowed to change the caller's exit code or suppress its stderr
    output. A missing `.codearbiter/` dir, an unwritable/locked/missing log
    file, project_root() itself misbehaving, or host resolution itself
    misbehaving are ALL swallowed silently here — the ONE deliberate
    exception to this module's fail-loud discipline, mirroring the documented
    fail-open exception in read_input()."""
    try:
        root = project_root()
        cad = os.path.join(root, ".codearbiter")
        if not os.path.isdir(cad):
            return  # repo never opted in (no .codearbiter/) — nothing to append to
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        hook = os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "-"
        try:
            host = get_host().name
        except Exception:  # noqa: BLE001 — host resolution must never break the sink
            host = "unknown"
        def one_line(value):
            return str(value).replace("\\", "\\\\").replace("\r", "\\r").replace("\n", "\\n")

        tag_part = f"[{one_line(tag)}] " if tag else ""
        line = (f"[{ts}] {one_line(kind)} {tag_part}host={one_line(host)} "
                f"hook={one_line(hook)} | {one_line(msg)}\n")
        # Keep the stable lock key, but runtime telemetry must never mutate
        # a tracked audit file (including historical logs on older branches).
        from pathlib import Path
        from _workflowrecoverylib import _common_directory, _directory_child
        log_path = os.path.join(cad, "gate-events.log")
        common = _common_directory(Path(root))
        events = _directory_child(common, "codearbiter-events", create=True)
        worktree = hashlib.sha256(os.fsencode(os.path.realpath(root))).hexdigest()
        cad = str(_directory_child(events, worktree, create=True))
        process_lock_acquired = False
        try:
            _GATE_EVENTS_PROCESS_LOCK.acquire()
            process_lock_acquired = True
            audit_lock = acquire_lock(
                audit_lock_key(root, log_path),
                wait_seconds=GATE_EVENT_LOCK_WAIT_SECONDS,
            )
        except Exception:
            if process_lock_acquired:
                _GATE_EVENTS_PROCESS_LOCK.release()
            raise
        if audit_lock is None:
            if process_lock_acquired:
                _GATE_EVENTS_PROCESS_LOCK.release()
            return
        fd = None
        os_lock_acquired = False
        try:
            fd = _open_gate_event_log(cad)
            # The trusted sidecar already serializes current writers. Keep the
            # legacy descriptor lock for compatibility once the log has data,
            # but Windows cannot reliably lock byte zero of a new empty file.
            if os.name == "nt" and os.fstat(fd).st_size:
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                lock_mode = getattr(msvcrt, "LK_NBLCK", msvcrt.LK_LOCK)
                lock_deadline = time.monotonic() + _WINDOWS_LOCK_TIMEOUT_SECONDS
                while True:
                    try:
                        msvcrt.locking(fd, lock_mode, 1)
                        os_lock_acquired = True
                        break
                    except OSError as exc:
                        if not _is_lock_contention(exc):
                            raise
                        if time.monotonic() >= lock_deadline:
                            raise
                        time.sleep(_WINDOWS_LOCK_RETRY_SECONDS)
            os.write(fd, line.encode("utf-8"))
        finally:
            if os.name == "nt" and os_lock_acquired:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except Exception:  # noqa: BLE001 — outer sink remains fail-open
                    pass
            try:
                if fd is not None:
                    os.close(fd)
            finally:
                try:
                    release_lock(audit_lock)
                finally:
                    if process_lock_acquired:
                        _GATE_EVENTS_PROCESS_LOCK.release()
    except Exception:  # noqa: BLE001 — fail-open: the sink must never affect the gate
        pass


def block(tag, msg):
    """BLOCK the tool call: stderr is surfaced to Claude, exit 2."""
    _log_gate_event("BLOCK", tag, msg)
    print(f"BLOCKED [{tag}]: {msg}", file=sys.stderr)
    sys.exit(2)


def remind(tag, msg):
    """Non-blocking nudge to stderr. Deliberately NOT persisted to
    gate-events.log (see _log_gate_event's 2026-09-17 scope-down note)."""
    print(f"REMINDER [{tag}]: {msg}", file=sys.stderr)


def warn(msg):
    """Loud degradation/diagnostic breadcrumb — never silent. Deliberately
    NOT persisted to gate-events.log (see _log_gate_event's 2026-09-17
    scope-down note)."""
    print(f"codeArbiter hook: {msg}", file=sys.stderr)


# --- CONFIRM-09: audit-trail completeness staleness-warn ---------------------
# The H-05 guards above are INTEGRITY controls (a written audit line can't be
# rewritten/deleted) — they don't compel a write in the first place. This is
# the accepted-strategy (a) completeness half (security-controls.md § Audit
# trail, 2026-07-02): a lightweight WARN, never a gate, surfaced when an
# active long-running flow's marker has sat around past `window_minutes` with
# no matching activity in its expected audit log.
#
# Only the mode plane and /sprint have a persistent "in-progress" marker
# today (.codearbiter/.markers/mode.d/ and .codearbiter/sprint-active — the same
# state _arbiterstatelib.current_mode()/arbiter_state() already read; the
# mode marker is #437's direct successor to the retired dev-active marker
# this comment originally described). /override is a single synchronous
# action (announce-then-log in one turn, per override.md) with no analogous
# "still in progress" marker anywhere in the framework, so per CONFIRM-09's
# own "do not invent new state" constraint it is not tracked here — there is
# no existing signal to detect it from.
#
# #271 C-5 (pre-#437): this staleness WARN is presence + age based (marker
# mtime vs. an audit-log write), which was unaffected by session-start.py's
# then-newer session-scoped CLEARING decision for the SAME dev-active
# marker — the two consumers ask different questions ("has this sat around
# too long with no matching log activity?" vs. "am I sure enough this
# belongs to nobody live right now that I should force-close it?") and
# neither needs to agree with the other's answer. The same reasoning now
# applies to the mode marker: a non-arbiter entry owned by a still-live
# different session can legitimately trip THIS warning even though
# SessionStart correctly declines to clobber a live session's own entry.
_STALE_FLOWS = (
    # (flow name, marker path parts, expected-log path parts)
    #
    # #437 (mode-plane-deterministic-flip): the 'dev'/'dev-active' entry this
    # tuple used to carry is RENAMED, not removed — the mode marker is the
    # direct successor of dev-active (Decided parameters: dev-active is not
    # dual-written; every reader migrates to the mode file). Missing this
    # rename is the one hazard this whole registry exists to avoid: it is a
    # WARN, not a gate, so a stale matcher fails PERMANENTLY SILENT with an
    # otherwise green suite — nothing else in the repo would ever notice.
    #
    # #681 moved the target again, from that one file to the per-session entry
    # DIRECTORY, for the same reason: pointed at `mode`, this row would have
    # kept matching a file nothing writes any more and gone silent exactly as
    # the note above warns. This row's marker is therefore a directory, and
    # `_mode_plane_active_since` — not `os.path.isfile` + `getmtime` — answers
    # both "is anything active" and "since when" for it.
    ("mode", (".markers", "mode.d"), ("overrides.log",)),
    ("sprint", ("sprint-active",), ("sprint-log.md",)),
)


def _mode_marker_has_non_arbiter_entry(marker):
    """AC-36: True iff the mode marker JSON names at least one session in a
    non-'arbiter' posture. Presence alone is NOT "active" for this flow the
    way it was for the old boolean dev-active marker — the mode file is a
    persistent `{session_id: mode}` map (#437's State: decided parameter)
    that legitimately keeps existing, with plenty of purely-'arbiter'
    entries, long after every non-arbiter session has flipped back or
    ended. Warning on mere file presence would trip AC-36's negative arm
    (never warn for arbiter) permanently, for every repo that has ever used
    the mode plane at all — exactly the "warns on everything" matcher the
    negative-arm assertion exists to catch.

    Deliberately duplicates the literal 'arbiter' value here rather than
    importing `_modelib.MODES[0]`: `_modelib` imports `write_text_atomic`
    FROM this module, so importing back the other way would be circular.
    Never raises: an absent/corrupt/malformed marker answers False — the
    same fail-toward-silent convention `staleness_warning`'s own try/except
    already applies to every other stat/read in this loop."""
    try:
        with open(marker, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001 — unreadable/corrupt -> nothing provably active
        return False
    if not isinstance(data, dict):
        return False
    return any(v != "arbiter" for v in data.values())


# Worst-case bound on the entry scan below: the all-arbiter case, where the
# newest-first early exit never fires and every entry would otherwise be read
# on every prompt. 64 is far above any plausible count of sessions live at once
# and far below the unbounded total a long-lived repo accumulates. Capping
# costs only a WARN — a flow older than the 64 most recently touched sessions
# goes unreported, which this registry's own contract already tolerates
# ("a missed warn is acceptable; a crash is not", prune-transcript.py).
_MODE_ENTRY_SCAN_MAX = 64


def _mode_plane_active_since(cad):
    """(#681) Newest mtime among per-session mode entries in a NON-arbiter
    posture, or None when the mode plane is not active.

    Replaces the single marker file's stat for this flow. The plane is now a
    directory of one-file-per-session entries (`_modelib.mode_entry_dir`),
    which changes both halves of the question this registry asks:

    - *Active* is still "some session is non-arbiter", but it is now answered
      per entry rather than over one map's values.
    - *Since when* gets strictly more accurate. The shared map's mtime was
      bumped by ANY session's write, so one arbiter session flipping reset the
      staleness clock for a different session sitting in `dangerous`. An
      entry's own mtime is that session's own last flip.

    Bounded: entries are examined newest-first and the scan stops at the first
    non-arbiter one (which is by definition the newest), with a hard
    `_MODE_ENTRY_SCAN_MAX` ceiling for the all-arbiter case.

    Falls back to the pre-split map so a repo upgraded mid-flow keeps warning.
    Never raises: this whole registry is a WARN, and a matcher that stopped
    matching would fail permanently SILENT with a green suite — the exact
    hazard `_STALE_FLOWS`' own comment names.

    Duplicates the literal 'arbiter' for the same reason
    `_mode_marker_has_non_arbiter_entry` does: `_modelib` imports
    `write_text_atomic` from this module, so importing back would be circular.
    """
    entries = []
    entry_dir = os.path.join(cad, ".markers", "mode.d")
    try:
        with os.scandir(entry_dir) as it:
            for item in it:
                try:
                    entries.append((item.stat().st_mtime, item.path))
                except OSError:
                    continue
    except OSError:  # no directory yet -> no per-session entries to weigh
        entries = []
    # NEWEST FIRST, and stop at the first non-arbiter entry: that entry IS the
    # newest non-arbiter mtime, so the ordering turns "read every entry" into
    # "usually read one". This runs on the prompt seam — `prune-transcript.py`
    # calls `staleness_warning` on every UserPromptSubmit — and entries are
    # never reaped, so an unordered full scan would make every prompt pay for
    # every session the repo has ever had.
    entries.sort(reverse=True)
    for mtime, path in entries[:_MODE_ENTRY_SCAN_MAX]:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:  # noqa: BLE001 — unreadable entry proves nothing active
            continue
        if isinstance(data, dict) and data.get("mode") not in (None, "arbiter"):
            return mtime
    legacy = os.path.join(cad, ".markers", "mode")
    if os.path.isfile(legacy) and _mode_marker_has_non_arbiter_entry(legacy):
        try:
            return os.path.getmtime(legacy)
        except OSError:
            return None
    return None


def staleness_warning(root, now=None, window_minutes=30):
    """(CONFIRM-09) One WARN message per active flow (see _STALE_FLOWS) whose
    marker has existed for at least `window_minutes` with no audit-log
    activity (marker touch OR log write) inside that same window. Returns []
    when nothing is stale (including when no flow is active at all).

    WARN-ONLY BY CONTRACT: this function only computes strings — it has no
    side effects, never calls warn()/block() itself, and can NEVER raise (any
    per-flow stat failure just skips that flow, exactly like marker_fresh's
    own degrade-to-False). The caller decides whether to surface the result,
    typically via warn(), which is itself non-blocking."""
    now = time.time() if now is None else now
    cad = os.path.join(root, ".codearbiter")
    messages = []
    for name, marker_parts, log_parts in _STALE_FLOWS:
        try:
            marker = os.path.join(cad, *marker_parts)
            if name == "mode":
                # AC-36: never warn for arbiter — presence alone isn't "active".
                marker_mtime = _mode_plane_active_since(cad)
                if marker_mtime is None:
                    continue
            else:
                if not os.path.isfile(marker):
                    continue
                marker_mtime = os.path.getmtime(marker)
            if now - marker_mtime < window_minutes * 60:
                continue  # flow started too recently to call it stale yet
            log_path = os.path.join(cad, *log_parts)
            try:
                log_mtime = os.path.getmtime(log_path)
            except OSError:
                log_mtime = 0  # log never written at all -> definitely stale
            last_activity = max(marker_mtime, log_mtime)
            if now - last_activity >= window_minutes * 60:
                messages.append(
                    f"/{name} has been active for over {window_minutes} min with no "
                    f"matching {os.path.basename(log_path)} entry since — confirm the "
                    f"expected audit line landed (CONFIRM-09)."
                )
        except Exception:  # noqa: BLE001 — never raise; skip this flow, not the caller
            continue
    return messages
