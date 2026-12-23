"""Discover missing declarations without interpreting repository text as permission."""
import hashlib
import json
import re
import secrets
import time
from pathlib import Path

from _gitexec import staged_changes
from _scopelib import is_dependency_path
from _knowledgelib import LEGACY_PATHS

# Stable keys are also the titles of current knowledge records. The same
# spelling works as a Markdown list label for retained legacy projects.
GROUPS = {
    "setup": {
        "project": ("outcome", "failure-experience", "integrations", "risks", "distribution"),
        "tech-stack": ("default-branch", "remote", "forge", "tracker", "merge-evidence"),
        "security-controls": ("allowed-licenses", "bundled-licenses", "registries",
                              "secret-store", "prohibited-crypto", "review-paths"),
    },
    "implementation": {
        "tech-stack": ("runtime-version", "packaging", "platforms", "test-framework",
                       "coverage-profile", "coverage", "audit", "test", "lint", "secrets-scan"),
        "coding-standards": ("conventions",),
    },
}
COMMANDS = {"test", "lint", "secrets-scan", "audit", "coverage"}
PLACEHOLDER = re.compile(r"(?:unknown|tbd|todo|n/?a|none|null|not set|undecided|pending|[-?]+)[.!]?", re.I)


def _usable(record, key):
    value = record.get("statement", "")
    if not isinstance(value, str):
        return False
    value = value.strip()
    if not value or PLACEHOLDER.fullmatch(value):
        return False
    if record.get("basis") != "user-reported":
        return False
    if key in COMMANDS:
        command = record.get("command", {})
        if not isinstance(command, dict):
            return False
        purpose = "other" if key in ("audit", "coverage") else key
        argv = command.get("argv")
        return (record.get("type") == "command" and command.get("purpose") == purpose
                and isinstance(command.get("cwd"), str) and bool(command["cwd"].strip()) and isinstance(argv, list) and bool(argv)
                and all(isinstance(x, str) and x.strip() and "\x00" not in x for x in argv)
                and not PLACEHOLDER.fullmatch(argv[0].strip())
                and argv[0].strip().casefold() not in {"true", "echo", ":"})
    return record.get("type") != "command"


def inventory(read, phase, *, bindings=None):
    missing, documents = [], {}
    for group, owners in GROUPS.items():
        if phase not in ("all", group):
            continue
        for owner, keys in owners.items():
            if owner not in documents:
                documents[owner] = read(owner)
            records = documents[owner]
            for key in keys:
                candidates = [r for r in records if r.get("title", "").strip().casefold() == key]
                if len(candidates) != 1 or not _usable(candidates[0], key):
                    missing.append({"id": "setup-" + owner + "-" + key,
                                    "action": f"Confirm {key} in {owner} before {group}",
                                    "key": key, "owner": owner, "group": group,
                                    "reason": "missing" if not candidates else
                                    "conflict" if len(candidates) > 1 else "unconfirmed or incomplete"})
                elif bindings is not None:
                    data = json.dumps([owner, group, candidates[0]], sort_keys=True, separators=(",", ":"))
                    bindings[key] = hashlib.sha256(data.encode()).hexdigest()
    return {"version": 1, "phase": phase, "missing": missing,
            "declarations_complete": not missing, "execution_authorized": False}


def legacy_records(root, owner):
    path = Path(root) / LEGACY_PATHS[owner]
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(f"cannot inspect {owner} safely")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"- ([a-z-]+) \[user-reported\]: (.+)", line)
        if match:
            key, value = match.groups()
            row = {"title": key, "statement": value, "basis": "user-reported"}
            if key in COMMANDS:
                command = json.loads(value)
                if not isinstance(command, dict):
                    raise ValueError(f"expected a command object for {key}")
                row.update(type="command", command=command)
            rows.append(row)
    return rows


def staged_dependencies(root):
    changes = staged_changes(root, preserve_index=True)
    if changes is None:
        raise ValueError("cannot inspect staged manifests")
    return sorted(p for p in changes if is_dependency_path(p))

def _location(root):
    from _workflowrecoverylib import _common_directory
    common = _common_directory(Path(root).resolve())
    directory = common / "codearbiter-decisions"
    if directory.is_symlink() or directory.resolve() != common.resolve() / directory.name:
        raise ValueError("Unsafe decision directory")
    return directory


def _state(root):
    from _adrlifecyclewrite import _file_bytes
    path = _location(root) / "confirmed.json"
    raw = _file_bytes(path)
    data = json.loads(raw) if raw else {}
    if not isinstance(data, dict):
        raise ValueError("Unreadable project decisions")
    return data


def review(root, read, phase, *, request=False):
    values = {}
    result = inventory(read, phase, bindings=values)
    prior = _state(root)
    changed = {k: v for k, v in values.items() if prior.get(k, {}).get("digest") != v}
    result["unconfirmed"] = sorted(changed)
    result["confirmed"] = not changed and not result["missing"]
    if request and changed and not result["missing"]:
        from _replylib import _write
        directory = _location(root)
        directory.mkdir(mode=0o700, exist_ok=True)
        code = secrets.token_hex(6)
        _write(directory / "pending.json", {"phase": phase, "values": changed, "code": code,
                                           "root": str(Path(root).resolve()), "expires": time.time() + 900})
        result["reply"] = "confirm project " + code
    return result


def capture(root, read, prompt, host, session):
    from _adrlifecyclewrite import _file_bytes
    from _hooklib import acquire_lock, audit_lock_key, release_lock
    from _replylib import _write
    directory = _location(root)
    path = directory / "pending.json"
    lock = acquire_lock(audit_lock_key(root, Path(root) / ".codearbiter" / "CONTEXT.md"))
    if lock is None:
        raise ValueError("Decision capture is busy")
    try:
        raw = _file_bytes(path)
        if not raw or not isinstance(session, str) or not session:
            raise ValueError("No pending project confirmation for this session")
        pending = json.loads(raw)
        if (pending["expires"] < time.time() or pending["root"] != str(Path(root).resolve())
                or not secrets.compare_digest(prompt, "confirm project " + pending["code"])):
            raise ValueError("Confirmation expired or mismatched")
        values = {}
        result = inventory(read, pending["phase"], bindings=values)
        prior = _state(root)
        changed = {k: v for k, v in values.items() if prior.get(k, {}).get("digest") != v}
        if result["missing"] or changed != pending["values"] or not changed:
            raise ValueError("Choices changed since review")
        for key, digest in changed.items():
            prior[key] = {"digest": digest, "host": host, "session": session, "at": int(time.time())}
        _write(directory / "confirmed.json", prior)
        if _file_bytes(path) == raw:
            path.unlink()
    finally:
        release_lock(lock)


def capture_prompt(root, prompt, host, session):
    if not re.fullmatch(r"confirm project [0-9a-f]{12}", prompt):
        return ""
    try:
        import knowledge
        client = knowledge._client(root) if knowledge.kl.context_format(root) == "html" else None
        def read(doc):
            if client is None:
                return legacy_records(root, doc)
            return knowledge._records(client, knowledge._doc_id(doc))
        capture(root, read, prompt, host, session)
        return "Project declarations confirmed. Execution still requires separate authority."
    except Exception:
        return "Confirmation unavailable. Recheck knowledge.py readiness --request and current decisions."


def sync_questions(root, result):
    """Update only exact, previously generated questions for the inspected phase."""
    from _activationlib import arbiter_active
    from _adrlifecyclewrite import _file_bytes
    from _hooklib import acquire_lock, audit_lock_key, release_lock, write_text_atomic
    # Windows temp paths can have a short spelling. Bind activation, the
    # lock key and the destination to one physical worktree.
    root = Path(root).resolve(strict=True)
    cad = root / ".codearbiter"
    if (cad.is_symlink() or getattr(cad.lstat(), "st_file_attributes", 0) & 0x400
            or not arbiter_active(root)):
        raise ValueError("Expected an enabled project with a local state directory")
    path = cad / "open-questions.md"
    lock = acquire_lock(audit_lock_key(root, path))
    if lock is None:
        raise ValueError("Question writer is busy")
    try:
        raw = _file_bytes(path)
        if raw is None or len(raw) > 1024 * 1024 or b"\0" in raw:
            raise ValueError("Repair open-questions.md before synchronizing")
        body = raw.decode("utf-8")
        eol = "\r\n" if "\r\n" in body else "\n"
        pending = {row["key"] for row in result["missing"]} | set(result["unconfirmed"])
        rows = {}
        for phase, owners in GROUPS.items():
            if result["phase"] not in ("all", phase):
                continue
            for owner, keys in owners.items():
                for key in keys:
                    number = int(hashlib.sha256(("setup-" + key).encode()).hexdigest()[:12], 16)
                    label = f"[CONFIRM-{number}]"
                    line = f"- {label} Confirm {key} in {owner} before {phase}. <!-- ca:setup:{key} -->"
                    if body.count(label) != body.splitlines().count(line) or body.count(label) > 1:
                        raise ValueError(f"Conflicting question {label}. Preserve human edits and reconcile.")
                    rows[line] = key in pending
        kept = []
        for line in body.splitlines(keepends=True):
            text = line.rstrip("\r\n")
            if text in rows:
                if not rows.pop(text):
                    continue
            elif text == "_None open._" and pending:
                continue
            kept.append(line)
        after = "".join(kept)
        additions = [line for line, needed in rows.items() if needed]
        if additions:
            if after and not after.endswith("\n"):
                after += eol
            after += eol.join(additions) + eol
        if after != body:
            if _file_bytes(path) != raw:
                raise ValueError("Question file changed. Inspect and retry.")
            write_text_atomic(str(path), after, newline="\n")
        return len(pending)
    finally:
        release_lock(lock)
