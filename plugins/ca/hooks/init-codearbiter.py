#!/usr/bin/env python3
# codeArbiter — first-run scaffolder. Creates the root-level .codearbiter/ project
# state directory that opts a repo into arbiter management. Idempotent: it never
# overwrites a file that already exists, so it is safe to re-run.
#
# The `arbiter: enabled` frontmatter in CONTEXT.md is the single activation flag —
# it gates both the SessionStart persona injection and the arbiter statusline
# segments. CONTEXT.md is scaffolded WITHOUT the <!--INITIALIZED--> body sentinel,
# so the next session routes to /ca:create-context (source exists) or /ca:decompose
# (greenfield) to populate it.
#
# Usage:
#   python init-codearbiter.py [--root PATH] [--stage N]
#   python init-codearbiter.py --check        # report state, create nothing
#   python init-codearbiter.py --check --passive --root PATH  # external pre-session read
#   python init-codearbiter.py --repair-lock-exclusion [--root PATH]
#   python init-codearbiter.py --repair-work-attributes [--root PATH]
#   python init-codearbiter.py --root PATH --context-request FILE  # bounded writer bridge, including initialized refresh

import argparse
import json
import subprocess
import os
import re
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _gitexec import git_executable, root_bound_git_env  # noqa: E402
from _taskboardlib import DONE_TASKS  # noqa: E402 — shared archive template (#625)
import hostapi  # noqa: E402 — host seam (ADR-0011)
import _hooklib  # noqa: E402 — set_host DI seam (#257)
import _entrylib  # noqa: E402 — shared run() dispatch (jscpd dedup)
from _activationlib import passive_activation_inventory  # noqa: E402
import _artifactlib  # noqa: E402

# NOTE: this stub deliberately does NOT contain the initialization sentinel
# (an HTML comment wrapping the word INITIALIZED). The SessionStart hook greps
# for that exact token to decide whether the project is populated, so emitting it
# here — even inside a comment — would falsely mark an empty stub as initialized.
# The populator flow (/ca:create-context or /ca:decompose) adds it on its own line.
CONTEXT = """\
---
arbiter: enabled
stage: {stage}
{format_line}---

# Project: {name}

<!-- This .codearbiter/ directory is the root-level project-state store. It lives
outside .claude/ so it survives even if the codeArbiter plugin is uninstalled.
The `arbiter: enabled` frontmatter above is the activation flag.

When the initialization sentinel is absent, the orchestrator routes you to {create_context} (if source already exists) or
{decompose} (greenfield) to populate the real project context. That flow writes
the sentinel and normal operation begins. -->

_Before first use, populate through {create_context} or {decompose}. The standalone initialization marker records completion._
"""

OPEN_TASKS = """\
# Open tasks

In-flight and queued work. One top-level `- ` bullet per task; the statusline and
SessionStart hook count these, EXCLUDING done (`- [x]`).

Schema (one task = a lifecycle line + indented content sub-bullets):

```
- [~] poc.auth.0001 - Validate session tokens  (started 2026-06-18)
  - Desc: reject expired/forged tokens at the auth middleware
  - Done when: an expired token returns 401; a valid one passes
  - Boundaries: auth, secrets
```

- Marker: `[ ]` queued | `[~]` in-progress | `[x]` done. In-progress and done
  carry a dated `(started YYYY-MM-DD)` / `(done YYYY-MM-DD)` parenthetical; a
  stale `[~]` is surfaced at SessionStart.
- ID `<group>.<type>.<seq>`: `group` = build phase (poc/mvp1/v1...), `type` =
  domain (auth/api/ui/infra...), `seq` = >=4-digit, numbered within each
  `group.type`. ID + title + marker are required.
- `Desc` / `Done when` / `Boundaries` are filled when known (`TBD` until then).
  Keep `Done when` to one coarse sentence — per-step verification belongs to a
  plan, not here. `Boundaries` names the security/trust boundary the task is
  expected to touch (auth, crypto, secrets, ...).
"""

OPEN_QUESTIONS = """\
# Open questions

Unresolved `[CONFIRM-NN]` items. Each blocks dependent work until resolved.
The SessionStart hook and statusline count `CONFIRM-NN` occurrences here.

_None open._
"""

OVERRIDES = """\
# codeArbiter override log - append-only audit artifact. Never edit or delete prior lines.
# Format: [ISO-8601] | BY: <git user.email> | GATE: <gate bypassed> | REASON: <reason>
# Written only by /override. The statusline counts non-comment lines after the
# last-checkpoint marker as "overrides since last checkpoint."
"""

# Native artifact HTML is bound to its exact bytes. Git line-ending conversion
# (core.autocrlf on Windows) would rewrite it on checkout and the engine would
# then refuse to read it, so these paths are never converted.
GITATTRIBUTES = """# codeArbiter native artifacts are hash-bound to their exact bytes.
specs/*.html -text
plans/*.html -text
context/*.html -text
decomposition/*.html -text
work/*.html -text
work/*.json -text
legacy/*.md -text
"""

WORK_ATTRIBUTES = ("work/*.html -text", "work/*.json -text", "legacy/*.md -text")

FILES = {
    ".gitignore": "/.markers/\n",
    "open-tasks.md": OPEN_TASKS,
    ".gitattributes": GITATTRIBUTES,
    # B-23: scaffolded at init rather than created on first archive. An
    # append-only file that springs into existence mid-sweep has no
    # reviewed initial content and no header explaining what it is — and
    # `archive`'s first write would be the thing that defines the format.
    "done-tasks.md": DONE_TASKS,
    "open-questions.md": OPEN_QUESTIONS,
    "overrides.log": OVERRIDES,
    "last-checkpoint": "0\n",
}
NATIVE_FILES = {name: body for name, body in FILES.items()
                if name not in {"open-tasks.md", "done-tasks.md"}}
NATIVE_FILES["security-controls.md"] = """# Path scope overrides

Full security policy lives in the HTML security-controls document.
These optional sections extend or narrow the built-in path defaults.

<!-- migration-paths -->
<!-- /migration-paths -->
<!-- ci-paths -->
<!-- /ci-paths -->
<!-- deploy-paths -->
<!-- /deploy-paths -->
"""
RUNTIME_MARKER_FILES = frozenset({
    "dev-session-owner.json",
    "mode-session-seen.json",
})


def project_root(opt):
    if opt:
        return os.path.abspath(opt)
    # prefer git toplevel; fall back to cwd
    try:
        out = subprocess.run([git_executable(), "rev-parse", "--show-toplevel"],
                             env=root_bound_git_env(), capture_output=True, text=True, timeout=2)
        top = out.stdout.strip()
        if out.returncode == 0 and top:
            return os.path.abspath(top)
    except Exception:
        pass
    return os.path.abspath(os.getcwd())


def _regular_scaffold_entry(path, *, directory):
    """Reject aliases and reparse points before reading or creating scaffold state."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    reparse = getattr(info, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return not reparse and (stat.S_ISDIR(info.st_mode) if directory
                            else stat.S_ISREG(info.st_mode))


def _runtime_marker_snapshot(marker_dir):
    """Return one bounded, no-follow identity snapshot of safe pre-init markers."""
    def identity(info):
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            getattr(info, "st_file_attributes", 0),
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    try:
        before = os.lstat(marker_dir)
        reparse = getattr(before, "st_file_attributes", 0) & getattr(
            stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if reparse or not stat.S_ISDIR(before.st_mode):
            return None
        children = []
        with os.scandir(marker_dir) as entries:
            for entry in entries:
                if len(children) >= len(RUNTIME_MARKER_FILES):
                    return None
                if entry.name not in RUNTIME_MARKER_FILES:
                    return None
                info = entry.stat(follow_symlinks=False)
                entry_reparse = getattr(info, "st_file_attributes", 0) & getattr(
                    stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                if entry_reparse or not stat.S_ISREG(info.st_mode):
                    return None
                children.append((entry.name, identity(info)))
        after = os.lstat(marker_dir)
    except OSError:
        return None
    if identity(before) != identity(after):
        return None
    return identity(after), tuple(sorted(children))


def _unexpected_project_state(cad, expected):
    """Return entries outside the scaffold and exact host runtime markers."""
    if not os.path.isdir(cad):
        return set()
    entries = set(os.listdir(cad))
    marker_dir = os.path.join(cad, ".markers")
    if ".markers" in entries:
        marker_snapshot = _runtime_marker_snapshot(marker_dir)
        if marker_snapshot is not None and marker_snapshot == _runtime_marker_snapshot(marker_dir):
            entries.remove(".markers")
    return entries - set(expected)


def _scaffold_inventory(cad, ctx, requested_stage, requested_format):
    """Return absent scaffold names only when surviving state is safe to retain."""
    if os.path.lexists(cad) and not _regular_scaffold_entry(cad, directory=True):
        raise SystemExit(f"REFUSING: {cad} is not a regular project-state directory.")
    present = {name for name in ("CONTEXT.md", *FILES, "security-controls.md")
               if os.path.lexists(os.path.join(cad, name))}
    if "done-tasks.md" in present and "open-tasks.md" not in present:
        raise SystemExit("REFUSING: legacy archive exists without its selected task board.")
    # A retained board owns work regardless of context format. Once CONTEXT.md
    # exists its format owns partial recovery; --format only chooses a new root.
    selected_format = requested_format
    if "CONTEXT.md" not in present and "open-tasks.md" in present:
        selected_format = "markdown"  # An old partial board keeps its legacy format.
    if "CONTEXT.md" in present:
        if not _regular_scaffold_entry(ctx, directory=False):
            raise SystemExit(f"REFUSING: {ctx} is not a regular scaffold file.")
        try:
            with open(ctx, encoding="utf-8") as handle:
                body = handle.read()
        except (OSError, UnicodeError) as exc:
            raise SystemExit(f"REFUSING: cannot inspect {ctx}: {exc}") from None
        lines = body.splitlines()
        boundary = next((index for index, line in enumerate(lines[1:], 1)
                         if line.strip() == "---"), None)
        formats = ([line.strip() for line in lines[1:boundary]
                    if line.strip().startswith("context-format:")]
                   if lines and lines[0].strip() == "---" and boundary is not None else [])
        if len(formats) > 1 or formats and formats[0] != "context-format: html":
            raise SystemExit(f"REFUSING: {ctx} has an unsupported context format.")
        selected_format = "html" if formats else "markdown"
    work_dir = os.path.join(cad, "work")
    if os.path.lexists(work_dir):
        if not _regular_scaffold_entry(work_dir, directory=True):
            raise SystemExit(f"REFUSING: {work_dir} is not a regular work directory.")
        with os.scandir(work_dir) as entries:
            has_work = next(entries, None) is not None
        if has_work:
            raise SystemExit("REFUSING: native work state already exists; inspect ownership and recovery before scaffolding.")
    selected_files = FILES if selected_format == "markdown" or "open-tasks.md" in present else NATIVE_FILES
    names = ("CONTEXT.md", *selected_files)
    if not present:
        if _unexpected_project_state(cad, ()):
            raise SystemExit(f"REFUSING: {cad} has existing state without a scaffold; inspect it first.")
        return list(names), False, selected_files, selected_format
    for name in present:
        path = os.path.join(cad, name)
        if not _regular_scaffold_entry(path, directory=False):
            raise SystemExit(f"REFUSING: {path} is not a regular scaffold file.")
    if "CONTEXT.md" not in present:
        # A missing stub amid content/provenance may be an interrupted native
        # transaction. Only the known scaffold prefix can be resumed here.
        unexpected = _unexpected_project_state(cad, FILES)
        if unexpected:
            raise SystemExit(f"REFUSING: {ctx} is absent amid other project state; inspect prior write outcome.")
    else:
        try:
            with open(ctx, encoding="utf-8") as handle:
                body = handle.read()
        except (OSError, UnicodeError) as exc:
            raise SystemExit(f"REFUSING: cannot inspect {ctx}: {exc}") from None
        enabled, malformed = _hooklib.frontmatter_enabled_text(body)
        lines = body.splitlines()
        boundary = next((index for index, line in enumerate(lines[1:], 1)
                         if line.strip() == "---"), None)
        stages = ([match.group(1) for line in lines[1:boundary]
                   if (match := re.fullmatch(r"\s*stage:\s*([1-9][0-9]*)\s*", line))]
                  if boundary is not None else [])
        if (not enabled or malformed or len(stages) != 1 or
                _hooklib.initialized_body_text(body)):
            raise SystemExit(f"REFUSING: {ctx} is invalid or initialized; inspect before recovery.")
        if requested_stage is not None and int(stages[0]) != requested_stage:
            raise SystemExit(f"REFUSING: {ctx} stage differs from --stage; preserve existing context.")
    headers = {"open-tasks.md": "# Open tasks", "done-tasks.md": "# Done tasks",
               "open-questions.md": "# Open questions",
               "overrides.log": "# codeArbiter override log"}
    for name in present & headers.keys():
        path = os.path.join(cad, name)
        try:
            with open(path, encoding="utf-8") as handle:
                valid = handle.readline().rstrip("\r\n").startswith(headers[name])
        except (OSError, UnicodeError):
            valid = False
        if not valid:
            raise SystemExit(f"REFUSING: {path} has an unrecognized header; preserve it for review.")
    if "last-checkpoint" in present:
        try:
            with open(os.path.join(cad, "last-checkpoint"), encoding="utf-8") as handle:
                valid = bool(re.fullmatch(r"[0-9]+\s*", handle.read()))
        except (OSError, UnicodeError):
            valid = False
        if not valid:
            raise SystemExit("REFUSING: last-checkpoint is malformed; preserve it for review.")
    return [name for name in names if name not in present], True, selected_files, selected_format


def _create_scaffold_file(path, content, *, newline=None):
    """Create once; a concurrent new file is a conflict, never an overwrite."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o666)
    except FileExistsError:
        raise SystemExit(f"REFUSING: {path} appeared during scaffold recovery.") from None
    with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as handle:
        handle.write(content)


def _repair_work_attributes(cad):
    """Append only absent exact-byte work rules to an existing scaffold."""
    path = os.path.join(cad, ".gitattributes")
    if not os.path.lexists(path):
        _create_scaffold_file(path, GITATTRIBUTES, newline="\n")
        return "created"
    if not _regular_scaffold_entry(path, directory=False):
        raise SystemExit(f"REFUSING: {path} is not a regular Git attributes file.")
    flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "r+b", buffering=0) as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise SystemExit("REFUSING: Git attributes file is not a bounded regular file.")
        current = handle.read(65537)
        if len(current) > 65536 or b"\0" in current:
            raise SystemExit("REFUSING: Git attributes file is not bounded text.")
        try:
            lines = current.decode("utf-8").splitlines()
        except UnicodeError:
            raise SystemExit("REFUSING: Git attributes file is not UTF-8.") from None
        missing = [rule for rule in WORK_ATTRIBUTES if rule not in lines]
        if not missing:
            return "already protected"
        suffix = (b"" if not current or current.endswith(b"\n") else b"\n") + (
            "\n".join(missing) + "\n").encode("utf-8")
        if os.write(handle.fileno(), suffix) != len(suffix):
            raise SystemExit("REFUSING: Git attributes repair was incomplete; inspect the file.")
        os.fsync(handle.fileno())
        return "updated"


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--root")
    ap.add_argument("--stage", type=int)
    ap.add_argument("--format", choices=("html", "markdown"), default="html", help=(
        "narrative context format for a NEW scaffold: native HTML knowledge "
        "(default) or the legacy Markdown documents; an existing CONTEXT.md is never changed"))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--passive", action="store_true", help=(
        "inspect explicit root before host activation; no Git or network probes"))
    ap.add_argument("--context-request", help=argparse.SUPPRESS)
    ap.add_argument("--context-draft", help="preview an explicit whole-document context refresh from a UTF-8 draft")
    ap.add_argument("--document", choices=tuple(_artifactlib._CONTEXT_TARGETS))
    ap.add_argument("--source", action="append", default=[], help="repository-relative source supporting the draft; repeat as needed")
    ap.add_argument("--context-apply", help="apply the exact context preview reference returned by the writer")
    ap.add_argument("--context-finalize", action="store_true", help="preview initialization of the five populated context documents")
    ap.add_argument("--preview-sha256", help="SHA-256 of the retained context preview to apply")
    ap.add_argument("--repair-lock-exclusion", action="store_true", help=(
        "repair only Git-local info/exclude for an existing scaffold; retain the "
        "task-board OS lock, never rewrite project state (cannot combine with --check/--stage)"))
    ap.add_argument("--repair-work-attributes", action="store_true", help=(
        "append missing exact-byte work rules to an existing scaffold's Git attributes"))
    args = ap.parse_args(argv)
    context_modes = sum(bool(value) for value in (
        args.context_request, args.context_draft, args.context_apply, args.context_finalize))
    if context_modes:
        if context_modes != 1:
            ap.error("select exactly one context request, draft, finalize, or apply")
        if (not args.root or args.stage is not None or args.check or args.passive
                or args.repair_lock_exclusion or args.repair_work_attributes):
            ap.error("context writing requires --root and excludes scaffold flags")
        if (args.context_draft and (not args.document or not args.source or args.preview_sha256)
                or args.context_apply and (not args.preview_sha256 or args.document or args.source)
                or (args.context_request or args.context_finalize)
                and (args.document or args.source or args.preview_sha256)):
            ap.error("a draft requires --document and --source; apply requires only --preview-sha256")
        try:
            root = _artifactlib._trusted_directory(args.root, "UNSAFE_ROOT")
            if args.context_draft:
                from _contextwriterlib import prepare_document_preview
                request = {"operation": "preview", "preview": prepare_document_preview(
                    root, args.document, args.context_draft, args.source)}
            elif args.context_apply:
                request = {"operation": "apply", "preview_ref": args.context_apply,
                           "preview_sha256": args.preview_sha256}
            elif args.context_finalize:
                from _contextwriterlib import prepare_finalization_preview
                request = {"operation": "preview", "preview": prepare_finalization_preview(root)}
            else:
                request = _artifactlib.read_context_preview_request(root, args.context_request)
            operation, payload = _artifactlib.validate_context_writer_request(request)
            client = _artifactlib.context_writer_client(root)
            if operation == "preview":
                native_operation = ("context-finalize-preview" if payload["mode"] == "finalize"
                                    else "context-preview")
                result = client.call(native_operation, payload)
            else:
                result = client.call("context-apply", payload)
        except RuntimeError as exc:
            raise SystemExit(f"REFUSING context request: {exc}") from None
        print(json.dumps(result, sort_keys=True))
        return
    if args.document or args.source or args.preview_sha256:
        ap.error("context options require --context-draft or --context-apply")
    if args.passive:
        if (not args.check or not args.root or args.stage is not None
                or args.repair_lock_exclusion or args.repair_work_attributes):
            ap.error("--passive requires --check and --root; excludes --stage and repair")
        try:
            report = passive_activation_inventory(args.root)
        except (OSError, UnicodeError, ValueError) as exc:
            raise SystemExit(f"REFUSING passive inspection: {exc}") from None
        print(json.dumps(report, sort_keys=True))
        return
    if args.repair_lock_exclusion and (args.check or args.stage is not None):
        ap.error("--repair-lock-exclusion cannot combine with --check or --stage")
    if args.repair_work_attributes and (args.check or args.stage is not None or args.passive or args.repair_lock_exclusion):
        ap.error("--repair-work-attributes requires an existing scaffold and no other scaffold mode")
    requested_stage = args.stage
    if args.stage is None:
        args.stage = 1

    root = project_root(args.root)
    cad = os.path.join(root, ".codearbiter")
    ctx = os.path.join(cad, "CONTEXT.md")
    # Host-native command spellings for every populate pointer this scaffold
    # emits or writes into the stub (codex-support M3): the same text must
    # read /ca:create-context under Claude Code and $ca-create-context under
    # Codex, or the very first thing a Codex-only user sees is a dead pointer.
    _host = _hooklib.get_host()
    _cc = _host.cmd_ref("create-context")
    _dc = _host.cmd_ref("decompose")
    name = os.path.basename(root.rstrip("/\\")) or "project"

    if args.check:
        if os.path.lexists(cad) and not _regular_scaffold_entry(cad, directory=True):
            raise SystemExit(f"REFUSING: {cad} is not a regular project-state directory.")
        if os.path.lexists(ctx) and not _regular_scaffold_entry(ctx, directory=False):
            raise SystemExit(f"REFUSING: {ctx} is not a regular scaffold file.")
        if os.path.exists(ctx):
            print(f"ALREADY SCAFFOLDED: {ctx} exists.")
            with open(ctx, encoding="utf-8", errors="replace") as f:
                text = f.read()
            initd = _hooklib.initialized_body_text(text)
            enabled, _malformed = _hooklib.frontmatter_enabled_text(text)
            print("arbiter: " + ("enabled" if enabled else "not enabled"))
            print("initialized body: " + ("yes" if initd else
                  "no (run " + _cc + " or " + _dc + ")"))
        else:
            print(f"NOT SCAFFOLDED: {cad} would be created. Run without --check to scaffold.")
        return

    from _taskexcludelib import ensure_task_lock_excluded, TaskExclusionError
    if args.repair_lock_exclusion:
        if (not _regular_scaffold_entry(cad, directory=True) or
                not _regular_scaffold_entry(ctx, directory=False)):
            raise SystemExit("REFUSING: task lock exclusion repair requires an existing scaffold.")
        try:
            result = ensure_task_lock_excluded(root, required=True)
        except TaskExclusionError as exc:
            raise SystemExit(f"REFUSING: {exc}") from None
        print(f"task lock exclusion: {result}")
        return

    if args.repair_work_attributes:
        if (not _regular_scaffold_entry(cad, directory=True) or
                not _regular_scaffold_entry(ctx, directory=False)):
            raise SystemExit("REFUSING: work attributes repair requires an existing scaffold.")
        print("work Git attributes: " + _repair_work_attributes(cad))
        return

    absent, recovering, selected_files, selected_format = _scaffold_inventory(cad, ctx, requested_stage, args.format)
    if recovering and not absent:
        raise SystemExit(
            f"REFUSING: {ctx} already exists. .codearbiter/ is already scaffolded here. "
            f"To populate it, run {_cc} or {_dc}; to repair, edit by hand.")

    from _firstproject import require_git, require_html
    try:
        require_git(root)
        if selected_format == "html":
            require_html(root, __file__)
    except ValueError as error:
        raise SystemExit(f"REFUSING before scaffold writes: {error}") from None

    try:
        result = ensure_task_lock_excluded(root)
    except TaskExclusionError as exc:
        raise SystemExit(f"REFUSING: {exc}") from None
    if result:
        print(f"task lock exclusion: {result}")

    os.makedirs(cad, exist_ok=True)
    created = []
    if "CONTEXT.md" in absent:
        _create_scaffold_file(ctx, CONTEXT.format(
            stage=args.stage, name=name, create_context=_cc, decompose=_dc,
            format_line="context-format: html\n" if selected_format == "html" else ""))
        created.append("CONTEXT.md")
    for fname, content in selected_files.items():
        if fname in absent:
            # Match taskwrite's LF output for this shared append-only template
            # on Windows too; other scaffold files retain their existing EOLs.
            newline = "\n" if fname in {"done-tasks.md", ".gitattributes"} else None
            _create_scaffold_file(os.path.join(cad, fname), content, newline=newline)
            created.append(fname)

    # #161: install the git-level enforcement backstop (pre-commit/pre-push) so
    # git mutations are gated at the operation itself, not only at the literal
    # Bash command string. Best-effort — a repo without a git dir, or a foreign
    # existing hook, is reported by install(), never fatal to scaffolding.
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from _githooks import install as _install_git_hooks
        gh = _install_git_hooks(root)
        if gh:
            print("git hooks: " + ", ".join(gh))
    except Exception as e:  # noqa: BLE001
        print(f"git hooks: install skipped ({e})", file=sys.stderr)

    print(f"{'RECOVERED' if recovering else 'SCAFFOLDED'} .codearbiter/ at {cad}")
    print("created: " + ", ".join(created))
    if recovering and "CONTEXT.md" not in created:
        print("arbiter: enabled; existing uninitialized CONTEXT.md and history retained.")
    else:
        print(f"arbiter: enabled (stage {args.stage}); CONTEXT.md is a stub (no <!--INITIALIZED--> sentinel).")
    print(f"Next: run {_cc} (source exists) or {_dc} (greenfield) to populate.")


def run(host, argv=None):
    """Host-seam entry point (ADR-0011): the __main__ guard calls this with the
    plugin's loaded Host. Wraps main(argv) unchanged — main()'s return value
    stays discarded exactly as the old bare `main()` guard discarded it (so
    the process still exits 0 on a normal fall-through).

    Wires `host` live (#257): primes `_hooklib`'s process-cached Host via
    `set_host()` BEFORE main() runs, so any `get_host()` call downstream
    resolves to the SAME instance the caller passed here — no second
    `hostapi.load_host()`, and `run(fake_host)` genuinely exercises
    `fake_host`."""
    return _entrylib.dispatch(host, argv, main, _hooklib.set_host,
                               pass_argv=True, propagate_result=False)


if __name__ == "__main__":
    sys.exit(run(hostapi.load_host()) or 0)
