"""Discover missing declarations without interpreting repository text as permission."""
import re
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
    value = record.get("statement", "").strip()
    if not value or PLACEHOLDER.fullmatch(value):
        return False
    if record.get("basis") != "user-reported":
        return False
    if key in COMMANDS:
        command = record.get("command", {})
        purpose = "other" if key in ("audit", "coverage") else key
        argv = command.get("argv")
        return (record.get("type") == "command" and command.get("purpose") == purpose
                and bool(command.get("cwd")) and isinstance(argv, list) and bool(argv)
                and all(isinstance(x, str) and x.strip() for x in argv))
    return record.get("type") != "command"


def inventory(read, phase):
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
                    missing.append({"key": key, "owner": owner, "group": group,
                                    "reason": "missing" if not candidates else
                                    "conflict" if len(candidates) > 1 else "unconfirmed or incomplete"})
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
                import json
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
