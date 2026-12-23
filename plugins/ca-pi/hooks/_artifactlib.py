#!/usr/bin/env python3
"""Bounded stdlib bridge to an installation-pinned ca-artifact executable.

No imports perform I/O. No native-binary PATH search, environment-selected
engine, schema parser duplication, document command execution, or host registration.
The caller supplies a trusted installation directory, never a repository setting.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import sys
import subprocess
import tempfile
import threading
from typing import Any
from _artifactmanifestlib import validate_release_manifest

PROTOCOL = "codearbiter.artifact-api/0.1.0"
SCHEMA_VERSION = "0.3.2"
MAX_REQUEST = 8 << 20
MAX_RESPONSE = 65536
READ_OPERATIONS = frozenset({"capabilities", "schema", "read", "outline", "identity", "validate", "index", "snapshot", "diff", "repair-preview", "eligible", "task-context", "verification-status", "farm-verify", "migration-preview", "knowledge-context", "work-get", "work-context", "work-view", "work-list", "work-origins", "project-view", "cycle-view", "work-provider-get", "work-project-get", "work-transition-map-get"})


class ArtifactError(RuntimeError):
    def __init__(self, code: str, message: str, field: str | None = None):
        self.code = code
        self.field = field
        suffix = f" [field: {field!r}]" if field else ""
        super().__init__(f"{code}: {message}{suffix}")


def _object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ArtifactError("INVALID_RESPONSE", "duplicate JSON key")
        value[key] = item
    return value


def _decode(raw: bytes, *, max_bytes: int = MAX_RESPONSE) -> Any:
    if len(raw) > max_bytes:
        raise ArtifactError("INVALID_RESPONSE", "oversized JSON envelope")
    # Bound nesting independently of the interpreter's recursion-limit setting.
    depth = 0
    quoted = escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > 128:
                raise ArtifactError("INVALID_RESPONSE", "JSON nesting exceeds 128 levels")
        elif byte in (93, 125):
            depth -= 1
    try:
        return json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=_object,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ArtifactError("INVALID_RESPONSE", "invalid bounded JSON") from exc


def helper_installation(helper_file: str) -> Path:
    """Shipped helpers live in <plugin>/hooks; the trusted payload is a sibling.

    Source-checkout callers use an explicit installation instead of guessing a
    binary under the repository being governed.
    """
    return Path(helper_file).resolve().parent.parent / "helpers" / "artifacts"


def read_context_preview_request(root: str | Path, request_file: str | Path) -> dict[str, Any]:
    """Read a bounded inert preview request from this repository only."""
    repository = _trusted_directory(root, "UNSAFE_ROOT")
    candidate = Path(request_file)
    if not candidate.is_absolute():
        candidate = repository / candidate
    try:
        relative = candidate.resolve(strict=True).relative_to(repository)
        if not relative.parts:
            raise ValueError("request names the repository root")
        fd = _open_pinned_regular(candidate)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > (1 << 20):
                raise ArtifactError("INVALID_CONTEXT_REQUEST", "preview request is not a bounded regular file")
            raw = os.read(fd, (1 << 20) + 1)
        finally:
            os.close(fd)
        value = _decode(raw, max_bytes=1 << 20)
    except (OSError, ValueError) as exc:
        raise ArtifactError("INVALID_CONTEXT_REQUEST", "preview request is unavailable or outside the repository") from exc
    if not isinstance(value, dict):
        raise ArtifactError("INVALID_CONTEXT_REQUEST", "preview request must be an object")
    return value


_CONTEXT_TARGETS = {
    "CONTEXT": ".codearbiter/CONTEXT.md",
    "tech-stack": ".codearbiter/tech-stack.md",
    "coding-standards": ".codearbiter/coding-standards.md",
    "security-controls": ".codearbiter/security-controls.md",
    "code-map": ".codearbiter/code-map.md",
}
_CONTEXT_PREVIEW_KEYS = frozenset({
    "operation_id", "mode", "document_id", "target_path", "typed",
    "selections", "expected_document_sha256", "expected_provenance_sha256",
    "proposed_provenance",
})
_CONTEXT_FINALIZE_KEYS = frozenset({
    "operation_id", "mode", "document_id", "target_path", "expected",
})
_CONTEXT_FINALIZE_PATHS = frozenset({
    *(_CONTEXT_TARGETS.values()),
    *(f".codearbiter/.provenance/{name}.json" for name in _CONTEXT_TARGETS),
    ".codearbiter/open-tasks.md", ".codearbiter/open-questions.md",
    ".codearbiter/overrides.log",
})


def context_writer_qualified() -> bool:
    """Inspect this shipped package's actual context writer, without caller flags."""
    installation = helper_installation(__file__)
    try:
        client = ArtifactClient(installation.parent.parent, installation)
        client.require_context_workflow()
    except ArtifactError:
        return False
    return True


def validate_context_writer_request(request: dict[str, Any]) -> tuple[str, dict]:
    """Parse an inert preview or its exact apply reference; never infer approval."""
    if not isinstance(request, dict):
        raise ArtifactError("INVALID_CONTEXT_REQUEST", "context request must be an object")
    operation = request.get("operation")
    if operation == "preview" and set(request) == {"operation", "preview"}:
        preview = request["preview"]
        mode = preview.get("mode") if isinstance(preview, dict) else None
        document_id = preview.get("document_id") if isinstance(preview, dict) else None
        regular = (isinstance(preview, dict) and set(preview) == _CONTEXT_PREVIEW_KEYS
                   and isinstance(mode, str) and mode in {"create", "adopt", "update"}
                   and isinstance(document_id, str)
                   and _CONTEXT_TARGETS.get(document_id) == preview.get("target_path"))
        final = (isinstance(preview, dict) and set(preview) == _CONTEXT_FINALIZE_KEYS
                 and isinstance(mode, str) and mode == "finalize" and document_id == "CONTEXT"
                 and preview.get("target_path") == _CONTEXT_TARGETS["CONTEXT"]
                 and isinstance(preview.get("expected"), dict)
                 and set(preview["expected"]) == _CONTEXT_FINALIZE_PATHS
                 and all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                         for value in preview["expected"].values()))
        if not (regular or final):
            raise ArtifactError("INVALID_CONTEXT_REQUEST", "preview must name one bounded context target")
    elif operation == "apply" and set(request) == {"operation", "preview_ref", "preview_sha256"}:
        preview_ref = request["preview_ref"]
        preview_sha256 = request["preview_sha256"]
        if (not isinstance(preview_ref, str) or re.fullmatch(
                r"\.codearbiter/\.artifacts/context-previews/[0-9a-f]{64}\.json", preview_ref) is None
                or not isinstance(preview_sha256, str)
                or re.fullmatch(r"[0-9a-f]{64}", preview_sha256) is None):
            raise ArtifactError("INVALID_CONTEXT_REQUEST", "apply requires an exact retained preview reference and digest")
        return "apply", {"preview_ref": preview_ref, "preview_sha256": preview_sha256}
    elif operation == "apply" and set(request) == {"operation", "receipt"}:
        receipt = request["receipt"]
        if (not isinstance(receipt, str) or re.fullmatch(
                r"\.codearbiter/\.artifacts/receipts/[0-9a-f]{64}\.json", receipt) is None):
            raise ArtifactError("INVALID_CONTEXT_REQUEST", "apply requires one receipt reference")
    else:
        raise ArtifactError("INVALID_CONTEXT_REQUEST", "select a closed preview or exact apply request")

    return ("preview", preview) if operation == "preview" else ("apply", {"receipt": receipt})


def context_writer_client(root: str | Path) -> "ArtifactClient":
    """Construct the installed writer; each context call checks its capability.

    Avoid a duplicate native probe here. Request validation precedes construction
    and ArtifactClient.call admits the actual mutation through the pinned binary.
    """
    return ArtifactClient(root, helper_installation(__file__))


def _open_pinned_regular(path: Path) -> int:
    """Open without following the final link and pin Windows replacement.

    The Windows handle shares reads only, so a verified executable cannot be
    replaced or opened for writing before CreateProcess consumes its path.
    """
    if os.name != "nt":
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
        return os.open(path, flags)
    import ctypes
    import msvcrt
    create_file = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create_file.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                            ctypes.c_void_p]
    create_file.restype = ctypes.c_void_p
    handle = create_file(str(path), 0x80000000, 0x00000001, None, 3,
                         0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), "CreateFileW failed", str(path))
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except BaseException:
        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)
        raise


def _stage_darwin_executable(fd: int, directory: Path) -> Path:
    """Materialize verified descriptor bytes for macOS executable launch.

    macOS exposes inherited descriptors below /dev/fd but does not permit
    executing a native binary through that path. The caller supplies a fresh,
    private temporary directory; no installation or repository pathname is
    reopened while producing the executable image.
    """
    target = directory / "ca-artifact"
    output = os.open(
        target,
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0),
        stat.S_IRUSR | stat.S_IWUSR,
    )
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        while chunk := os.read(fd, 1 << 20):
            remaining = memoryview(chunk)
            while remaining:
                written = os.write(output, remaining)
                if written <= 0:
                    raise OSError("short write while staging verified executable")
                remaining = remaining[written:]
        os.fsync(output)
        os.fchmod(output, stat.S_IRUSR | stat.S_IXUSR)
    finally:
        os.close(output)
    return target


def _trusted_directory(path: str | Path, code: str) -> Path:
    requested = Path(path).absolute()
    try:
        if os.name == "nt":
            import ctypes
            attributes = ctypes.WinDLL("kernel32", use_last_error=True).GetFileAttributesW
            attributes.argtypes = [ctypes.c_wchar_p]
            attributes.restype = ctypes.c_uint32
            current = requested
            while current != current.parent:
                value = attributes(str(current))
                if value == 0xffffffff or value & 0x400:
                    raise OSError("reparse point or unreadable component")
                current = current.parent
        elif Path(os.path.realpath(requested)) != requested:
            raise OSError("symlink component")
        resolved = requested.resolve(strict=True)
        if not resolved.is_dir():
            raise OSError("not a directory")
        return resolved
    except OSError as exc:
        raise ArtifactError(code, "directory must be an existing real path without links or reparse points") from exc


def _workflow_path_exists(root: Path, path: Path) -> bool:
    """Inspect one canonical artifact path without following links or writing."""
    for parent in (root / ".codearbiter", path.parent):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ArtifactError(
                "UNSAFE_ARTIFACT_PATH", "canonical artifact directory is unreadable"
            ) from exc
        reparse = getattr(info, "st_file_attributes", 0) & getattr(
            stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
        )
        if stat.S_ISLNK(info.st_mode) or reparse or not stat.S_ISDIR(info.st_mode):
            raise ArtifactError(
                "UNSAFE_ARTIFACT_PATH",
                "canonical artifact directory must be a real directory",
            )
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ArtifactError(
            "UNSAFE_ARTIFACT_PATH", "canonical artifact path is unreadable"
        ) from exc
    reparse = getattr(info, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
    )
    if stat.S_ISLNK(info.st_mode) or reparse or not stat.S_ISREG(info.st_mode):
        raise ArtifactError(
            "UNSAFE_ARTIFACT_PATH", "canonical artifact path must be a regular file"
        )
    return True


def _resolve_workflow_pair(root: str | Path, slug: str) -> dict[str, object]:
    """Select an exact-format spec/plan authority without parsing or writing it."""
    trusted_root = _trusted_directory(root, "UNSAFE_ROOT")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,99}", slug):
        raise ArtifactError("INVALID_SLUG", "slug must match the canonical artifact slug grammar")

    candidates = {
        kind: {
            extension: trusted_root / ".codearbiter" / f"{kind}s" / f"{slug}.{extension}"
            for extension in ("md", "html")
        }
        for kind in ("spec", "plan")
    }
    present = {
        kind: [
            extension
            for extension, path in paths.items()
            if _workflow_path_exists(trusted_root, path)
        ]
        for kind, paths in candidates.items()
    }
    if len(present["spec"]) > 1 or len(present["plan"]) > 1:
        raise ArtifactError(
            "AMBIGUOUS_ARTIFACT", "multiple canonical files claim the workflow slug"
        )
    if present["plan"] and not present["spec"]:
        raise ArtifactError("ORPHAN_PLAN", "canonical plan has no matching spec")
    if present["spec"] and present["plan"] and present["spec"] != present["plan"]:
        raise ArtifactError(
            "AMBIGUOUS_ARTIFACT", "spec and plan use different authority formats"
        )

    extension = present["spec"][0] if present["spec"] else "html"
    state = "pair" if present["plan"] else "spec" if present["spec"] else "absent"
    return {
        "slug": slug,
        "format": extension,
        "state": state,
        "spec_path": candidates["spec"][extension],
        "plan_path": candidates["plan"][extension],
    }


def _installed_workflow_preflight(installation: Path) -> dict[str, object]:
    """Inspect installed prerequisites, not host trust or live-event evidence.

    This never imports an adapter, executes a hook, or writes consumer state.
    Package integrity and the actual authority boundaries remain separate checks.
    A successful engine capabilities call alone cannot admit a host workflow.
    """
    result: dict[str, object] = {
        "host": None, "adapter_version": None, "resources_available": False,
        "evidence_kind": "installed-resource-preflight", "live_host_verified": False,
        "missing": [],
    }
    missing: list[str] = []
    if installation.name != "artifacts" or installation.parent.name != "helpers":
        result["missing"] = ["installed host package layout"]
        return result
    plugin = installation.parent.parent

    def resource(relative: str, *, document: bool = False):
        path = plugin / relative
        try:
            _trusted_directory(installation, "HOST_WORKFLOW_UNAVAILABLE")
            _trusted_directory(path.parent, "HOST_WORKFLOW_UNAVAILABLE")
            descriptor = _open_pinned_regular(path)
            try:
                info = os.fstat(descriptor)
                reparse = getattr(info, "st_file_attributes", 0) & getattr(
                    stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                if reparse or not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
                    raise OSError("required installed resource is not a nonempty regular file")
                return _decode(os.read(descriptor, MAX_RESPONSE + 1)) if document else True
            finally:
                os.close(descriptor)
        except (OSError, ArtifactError):
            missing.append(relative)
            return None

    manifests = [("claude", "ca", ".claude-plugin/plugin.json"),
                 ("codex", "ca-codex", ".codex-plugin/plugin.json")]
    present = [row for row in manifests if (plugin / row[2]).exists()
               or (plugin / row[2]).is_symlink()]
    if not present:
        present = [("pi", "@arbiterforge/ca-pi", "package.json")]
    if len(present) != 1:
        result["missing"] = ["one unambiguous installed host manifest"]
        return result
    host, name, manifest_path = present[0]
    manifest = resource(manifest_path, document=True)
    if (not isinstance(manifest, dict) or manifest.get("name") != name
            or not isinstance(manifest.get("version"), str)
            or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?",
                            manifest["version"]) is None):
        result["missing"] = ["matching installed host identity"]
        return result
    result.update(host=host, adapter_version=manifest["version"])
    if host == "pi":
        result["missing"] = ["Pi production prompt, verification and review authority"]
        return result

    for filename in ("_approvallib.py", "_prerequisitelib.py", "_sprintapprovallib.py",
                     "_reconciliationlib.py", "_artifactauthoritylib.py", "_artifactpromptlib.py", "_gitexec.py", "_replylib.py",
                     "artifact-authority.py", "artifact-authority-hook.py", "prompt-submit.py"):
        resource("hooks/" + filename)
    if host == "claude":
        resource("agents/authority-reviewer.md")
    registry = resource("hooks/hooks.json", document=True)
    hooks = registry.get("hooks") if isinstance(registry, dict) else None
    if not isinstance(hooks, dict):
        result["missing"] = sorted(set(missing + ["valid installed hook registry"]))
        return result

    token = "${CLAUDE_PLUGIN_ROOT}" if host == "claude" else "${PLUGIN_ROOT}"
    command_field = "commandWindows" if host == "codex" and sys.platform == "win32" else "command"

    def registered(event: str, tool: str | None, script: str) -> bool:
        groups = hooks.get(event)
        if not isinstance(groups, list):
            return False
        commands = {f'{python} "{token}/hooks/{script}"' for python in ("python", "python3")}
        for group in groups:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher", "")
            if not isinstance(matcher, str):
                continue
            # Check the shipped literal alternatives, not a second regex DSL.
            if (tool is None and matcher not in {"", "*"}) or (
                    tool is not None and tool not in matcher.split("|")):
                continue
            entries = group.get("hooks")
            if not isinstance(entries, list):
                continue
            if any(isinstance(entry, dict) and entry.get("type") == "command"
                   and entry.get("async", False) is False
                   and isinstance(entry.get(command_field), str)
                   and entry[command_field] in commands for entry in entries):
                return True
        return False

    required = [("UserPromptSubmit", None, "prompt-submit.py")]
    tools = ("Bash", "Agent") if host == "claude" else (
        "Bash", "shell_command", "exec_command", "unified_exec", "spawn_agent",
        "collaborationspawn_agent", "multi_agent_v1send_input", "multi_agent_v1resume_agent",
        "multi_agent_v1close_agent", "collaborationsend_message", "collaborationfollowup_task",
        "collaborationinterrupt_agent")
    required += [(event, tool, "artifact-authority-hook.py")
                 for event in ("PreToolUse", "PostToolUse") for tool in tools]
    required += [(event, None, "artifact-authority-hook.py")
                 for event in ("SubagentStart", "SubagentStop")]
    if host == "claude":
        required += [("PostToolUseFailure", "Bash", "artifact-authority-hook.py"),
                     ("PreToolUse", "SendMessage", "artifact-authority-hook.py")]
    missing.extend(f"{event}:{tool or '*'}:{script}"
                   for event, tool, script in required if not registered(event, tool, script))
    result["missing"] = sorted(set(missing))
    result["resources_available"] = not missing
    return result


PAYLOAD_REPAIR_HINT = (
    "Claude Code: /plugin marketplace update codearbiter, then /plugin update ca@codearbiter; "
    "Codex (registered without --ref): codex plugin remove ca-codex@codearbiter, "
    "codex plugin marketplace remove codearbiter, "
    "codex plugin marketplace add arbiterForge/codeArbiter --ref ca-codex-marketplace, "
    "then codex plugin add ca-codex@codearbiter; Pi: pi install npm:@arbiterforge/ca-pi"
)


def _require_authoring_capability(client: "ArtifactClient") -> None:
    """Fail one default-HTML route with a bounded repair diagnostic."""
    try:
        capabilities = client.call("capabilities")
    except ArtifactError as exc:
        raise ArtifactError(
            "CAPABILITY_MISSING",
            f"repair or reinstall the pinned artifact payload ({exc.code}); "
            f"new HTML work cannot fall back to Markdown. Repair: {PAYLOAD_REPAIR_HINT}",
        ) from exc
    if (
        not isinstance(capabilities, dict)
        or capabilities.get("repository_operations_available") is not True
        or capabilities.get("host_default_enabled") is not True
    ):
        raise ArtifactError(
            "CAPABILITY_MISSING",
            "repair or reinstall the qualified default-on artifact payload; "
            f"new HTML work cannot fall back to Markdown. Repair: {PAYLOAD_REPAIR_HINT}",
        )


def _select_authoring_route(
    root: str | Path,
    slug: str,
    *,
    workflow: str,
    lane: str,
    client: object | None = None,
    html_requested: bool = False,
) -> dict[str, object]:
    """Select inline or exact-format authoring without creating artifacts."""
    if workflow not in {"feature", "sprint"}:
        raise ArtifactError("INVALID_WORKFLOW", "workflow must be feature or sprint")
    if lane not in {"small", "full"}:
        raise ArtifactError("INVALID_LANE", "lane must be small or full")
    if type(html_requested) is not bool:
        raise ArtifactError(
            "INVALID_ROUTE", "html_requested must be an explicit boolean"
        )
    # Retain the rollout-era keyword for internal caller compatibility. It no
    # longer opts an absent full-lane slug back into Markdown authority.
    if lane == "small":
        return {
            "workflow": workflow,
            "lane": lane,
            "mode": "inline",
            "slug": slug,
            "spec_path": None,
            "plan_path": None,
        }

    selected = _resolve_workflow_pair(root, slug)
    if selected["format"] == "html":
        trusted_root = Path(selected["spec_path"]).parent.parent.parent
        if type(client) is not ArtifactClient or client.root != trusted_root:
            raise ArtifactError(
                "CAPABILITY_MISSING",
                "an installation-pinned artifact client bound to this repository is required",
            )
        _require_authoring_capability(client)
        if _resolve_workflow_pair(root, slug) != selected:
            raise ArtifactError("STALE_ROUTE", "artifact namespace changed during the capability probe")
    return {"workflow": workflow, "lane": lane, "mode": "artifact", **selected}


def _preflight_plan_authoring(
    selected: dict[str, object],
    client: object,
    *,
    spec_artifact_id: str,
    spec_normative_sha256: str,
    draft_for_pair: bool = False,
) -> Path:
    """Resolve the exact source and safe target without an artifact approval.

    Drafts may be incomplete. This checks structural identity, not ready-state
    completeness, user consent, command support, or future reviewer availability.
    draft_for_pair remains a typed compatibility keyword, not an execution mode.
    """
    if type(draft_for_pair) is not bool:
        raise ArtifactError("INVALID_ROUTE", "draft_for_pair must be an explicit boolean")
    if not isinstance(selected, dict):
        raise ArtifactError("INVALID_ROUTE", "plan authoring requires a selected route")
    slug = selected.get("slug")
    spec_path = selected.get("spec_path")
    plan_path = selected.get("plan_path")
    if (
        selected.get("mode") != "artifact"
        or selected.get("format") != "html"
        or selected.get("state") != "spec"
        or not isinstance(slug, str)
        or not isinstance(spec_path, Path)
        or not isinstance(plan_path, Path)
    ):
        raise ArtifactError(
            "INVALID_ROUTE",
            "plan authoring requires one existing HTML spec and no plan",
        )
    root = spec_path.parent.parent.parent
    current = _resolve_workflow_pair(root, slug)
    if any(
        current.get(field) != selected.get(field)
        for field in ("slug", "format", "state", "spec_path", "plan_path")
    ):
        raise ArtifactError("STALE_ROUTE", "selected artifact route is no longer current")
    if (
        spec_path != root / ".codearbiter" / "specs" / f"{slug}.html"
        or plan_path != root / ".codearbiter" / "plans" / f"{slug}.html"
    ):
        raise ArtifactError("INVALID_ROUTE", "plan target must match the HTML spec slug")
    if type(client) is not ArtifactClient or client.root != root:
        raise ArtifactError(
            "CAPABILITY_MISSING",
            "an installation-pinned artifact client must be bound to the selected repository",
        )
    if not isinstance(spec_artifact_id, str) or not spec_artifact_id:
        raise ArtifactError("AUTHORITY_MISMATCH", "spec artifact identity is required")
    if not isinstance(spec_normative_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", spec_normative_sha256
    ):
        raise ArtifactError("AUTHORITY_MISMATCH", "spec normative digest is invalid")

    _require_authoring_capability(client)
    identity = client.call("identity", {"artifact_id": spec_artifact_id})
    expected_path = f".codearbiter/specs/{slug}.html"
    if (
        identity.get("artifact_id") != spec_artifact_id
        or identity.get("kind") != "spec"
        or identity.get("path") != expected_path
        or identity.get("normative_sha256") != spec_normative_sha256
    ):
        raise ArtifactError(
            "AUTHORITY_MISMATCH",
            "caller spec identity does not match the selected current HTML spec",
        )
    checked = client.call(
        "validate", {"artifact_id": spec_artifact_id, "gate": "structural"},
        permit_invalid=True,
    )
    if (
        checked.get("valid") is not True
        or checked.get("artifact_id") != spec_artifact_id
        or checked.get("normative_sha256") != spec_normative_sha256
        or checked.get("model_sha256") != identity.get("model_sha256")
    ):
        raise ArtifactError(
            "SOURCE_INVALID",
            "plan authoring requires the selected structurally valid, unchanged spec",
        )
    if _resolve_workflow_pair(root, slug) != current:
        raise ArtifactError(
            "STALE_ROUTE",
            "artifact namespace changed during plan-authoring preflight",
        )
    return plan_path


def _preflight_current_acceptance(
    selected: dict[str, object],
    client: object,
    *,
    spec_artifact_id: str,
    plan_artifact_id: str,
) -> dict[str, object]:
    """Return engine-bound proof that one exact HTML pair is currently accepted.

    This is a private workflow boundary, not a public command. Caller-provided
    labels, hashes, state, or receipts are deliberately outside its input shape.
    """
    route_fields = {"slug", "format", "state", "spec_path", "plan_path"}
    if not isinstance(selected, dict) or set(selected) != route_fields:
        raise ArtifactError(
            "INVALID_ROUTE",
            "current acceptance requires an exact resolver-produced route",
        )
    slug = selected.get("slug")
    spec_path = selected.get("spec_path")
    plan_path = selected.get("plan_path")
    if (
        selected.get("format") != "html"
        or selected.get("state") != "pair"
        or not isinstance(slug, str)
        or not isinstance(spec_path, Path)
        or not isinstance(plan_path, Path)
    ):
        raise ArtifactError(
            "INVALID_ROUTE", "current acceptance requires one complete HTML pair"
        )
    root = spec_path.parent.parent.parent
    if (
        spec_path != root / ".codearbiter" / "specs" / f"{slug}.html"
        or plan_path != root / ".codearbiter" / "plans" / f"{slug}.html"
    ):
        raise ArtifactError(
            "INVALID_ROUTE", "selected paths must be the canonical same-slug HTML pair"
        )
    current = _resolve_workflow_pair(root, slug)
    if any(current.get(field) != selected.get(field) for field in route_fields):
        raise ArtifactError(
            "STALE_ROUTE", "selected HTML pair is no longer the sole current authority"
        )
    if type(client) is not ArtifactClient or client.root != root:
        raise ArtifactError(
            "CAPABILITY_MISSING",
            "an installation-pinned artifact client must be bound to the selected repository",
        )
    if not all(
        isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z0-9_-]{0,127}", value)
        for value in (spec_artifact_id, plan_artifact_id)
    ):
        raise ArtifactError(
            "AUTHORITY_MISMATCH", "exact spec and plan artifact identities are required"
        )

    expected = {
        "spec": f".codearbiter/specs/{slug}.html",
        "plan": f".codearbiter/plans/{slug}.html",
    }
    entries = {}
    for kind, artifact_id in (
        ("spec", spec_artifact_id),
        ("plan", plan_artifact_id),
    ):
        matches = [entry for entry in client.index(kind) if entry.get("path") == expected[kind]]
        if len(matches) != 1 or matches[0].get("artifact_id") != artifact_id:
            raise ArtifactError(
                "AUTHORITY_MISMATCH",
                f"caller {kind} identity does not match the selected HTML pair",
            )
        entries[kind] = matches[0]

    identities = {}
    for kind, artifact_id in (
        ("spec", spec_artifact_id),
        ("plan", plan_artifact_id),
    ):
        identity = client.call("identity", {"artifact_id": artifact_id})
        authority = identity.get("authority")
        if (
            identity.get("artifact_id") != artifact_id
            or identity.get("kind") != kind
            or identity.get("path") != expected[kind]
            or identity.get("model_sha256") != entries[kind].get("model_sha256")
            or identity.get("normative_sha256")
            != entries[kind].get("normative_sha256")
            or not isinstance(authority, dict)
            or authority.get("state") != "approved"
            or authority.get("authority_verified") is not True
        ):
            raise ArtifactError(
                "AUTHORITY_UNVERIFIED",
                f"selected {kind} lacks exact current workflow approval",
            )
        identities[kind] = identity

    eligible = client.call("verification-status", {"artifact_id": plan_artifact_id})
    if (
        eligible.get("artifact_id") != plan_artifact_id
        or eligible.get("model_sha256") != identities["plan"].get("model_sha256")
        or eligible.get("all_accepted_and_current") is not True
        or not isinstance(eligible.get("tasks"), list)
        or not eligible["tasks"]
        or any(
            not isinstance(task, dict)
            or task.get("state") != "ACCEPTED"
            or task.get("current_evidence") is not True
            for task in eligible["tasks"]
        )
    ):
        raise ArtifactError(
            "ACCEPTANCE_REQUIRED",
            "the exact selected HTML plan is not fully accepted with current evidence",
        )

    task_ids = [
        record.get("id")
        for record in client.outline(plan_artifact_id)
        if record.get("kind") == "tasks" and record.get("retired") is False
    ]
    if not task_ids or any(not isinstance(task_id, str) for task_id in task_ids):
        raise ArtifactError("INVALID_RESPONSE", "accepted plan has no live task identity")
    pages = list(client.contextual_pages(plan_artifact_id, task_ids[0], 65536))
    if not pages:
        raise ArtifactError("INVALID_RESPONSE", "engine returned no acceptance context")
    records = {
        item.get("key"): item.get("record")
        for page in pages
        for item in page.get("items", [])
        if isinstance(item, dict)
    }
    plan_context = records.get(f"{plan_artifact_id}#@context")
    spec_context = records.get(f"{spec_artifact_id}#@context")
    spec_ref = plan_context.get("spec_ref") if isinstance(plan_context, dict) else None
    if (
        not isinstance(spec_context, dict)
        or not isinstance(spec_ref, dict)
        or spec_ref.get("artifact_id") != spec_artifact_id
        or spec_ref.get("normative_sha256")
        != identities["spec"].get("normative_sha256")
        or spec_ref.get("binding_mode") != "approved_source"
    ):
        raise ArtifactError(
            "AUTHORITY_MISMATCH",
            "selected plan is not bound to the exact approved HTML spec",
        )
    final_page = pages[-1]
    receipts = {
        "context_ticket": final_page.get("context_ticket"),
        "vector_sha256": final_page.get("vector_sha256"),
        "manifest_sha256": final_page.get("manifest_sha256"),
        "input_sha256": eligible.get("input_sha256"),
    }
    if any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
        for value in receipts.values()
    ):
        raise ArtifactError(
            "INVALID_RESPONSE", "engine acceptance proof lacks bounded receipt identities"
        )

    final_spec = client.call("identity", {"artifact_id": spec_artifact_id})
    final_plan = client.call("identity", {"artifact_id": plan_artifact_id})
    final_eligible = client.call("verification-status", {"artifact_id": plan_artifact_id})
    if (
        final_spec.get("model_sha256") != identities["spec"].get("model_sha256")
        or final_plan.get("model_sha256") != identities["plan"].get("model_sha256")
        or final_eligible != eligible
    ):
        raise ArtifactError(
            "STALE_ROUTE", "artifact identity or acceptance changed during preflight"
        )
    final_route = _resolve_workflow_pair(root, slug)
    if final_route != selected:
        raise ArtifactError(
            "STALE_ROUTE", "selected HTML pair changed during acceptance preflight"
        )
    return {
        "spec_identity": identities["spec"],
        "plan_identity": identities["plan"],
        "eligible": eligible,
        "receipts": receipts,
    }


def _native_git_excludes(git: Path, root: Path) -> dict[str, str]:
    """Resolve only the governed root's ignore policy with the producer's Git.

    Git expands the explicit setting or its documented XDG/home default. No
    general configuration or host environment crosses the native boundary.
    Mapped roots with different policies still must pass exact closure equality.
    """
    from _gitexec import root_bound_git_env

    default = os.environ.get("XDG_CONFIG_HOME")
    default = str(Path(default) / "git" / "ignore") if default else "~/.config/git/ignore"
    environment = root_bound_git_env()
    environment.pop("GIT_CONFIG", None)  # git-config-only override; inventory commands ignore it.
    try:
        code, raw, _ = _bounded_child(
            [str(git), "--no-lazy-fetch", "--no-optional-locks", "-C", str(root),
             "-c", "core.fsmonitor=false", "-c", "protocol.allow=never", "config",
             "--null", "--path", "--default", default, "--get", "core.excludesFile"],
            b"", None, 5, environment=environment, cwd=root)
        if code != 0 or not raw.endswith(b"\0") or b"\0" in raw[:-1] or len(raw) > 4096:
            return {}
        value = raw[:-1].decode("utf-8", "strict")
        if not value:
            return {}
        path = Path(value)
        path = (path if path.is_absolute() else root / path).resolve()
    except (ArtifactError, OSError, RuntimeError, UnicodeError, ValueError):
        return {}
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile",
            "GIT_CONFIG_VALUE_0": str(path)}


def _native_child_environment(argv: list[str]) -> dict[str, str]:
    """Transport one host Git identity for fixed native workspace probes only.

    CODEARBITER_GIT_EXECUTABLE is the shared _gitexec host override. Resolve the
    ordinary host PATH in this bridge, excluding CWD/relative entries and the
    governed checkout; the native engine receives only that identity and the
    resolved core.excludesFile setting, never PATH or general ambient state.
    Cold ordinary operations remain usable when no safe Git is available.
    """
    try:
        root = Path(argv[argv.index("--root") + 1]).resolve(strict=True)
        boundaries = [root, *(parent for parent in root.parents if (parent / ".git").exists())]
    except (ValueError, IndexError, OSError):
        return {}
    configured = os.environ.get("CODEARBITER_GIT_EXECUTABLE")
    if configured:
        candidates = [Path(configured)]
    else:
        name = "git.exe" if os.name == "nt" else "git"
        candidates = [Path(directory) / name for directory in os.environ.get("PATH", "").split(os.pathsep)
                      if directory and Path(directory).is_absolute()]
    for candidate in candidates:
        try:
            if not candidate.is_absolute() or any(candidate.is_relative_to(boundary) for boundary in boundaries):
                continue
            resolved = candidate.resolve(strict=True)
            if (any(resolved.is_relative_to(boundary) for boundary in boundaries)
                    or not stat.S_ISREG(resolved.stat().st_mode) or not os.access(resolved, os.X_OK)):
                continue
        except (OSError, RuntimeError):
            continue
        return {"CODEARBITER_GIT_EXECUTABLE": str(resolved),
                **_native_git_excludes(resolved, root)}
    return {}


def _bounded_child(argv: list[str], request: bytes, fd: int | None, timeout: float,
                   *, environment: dict[str, str] | None = None,
                   cwd: Path | None = None) -> tuple[int, bytes, bytes]:
    options = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   close_fds=True, start_new_session=True,
                   env=_native_child_environment(argv) if environment is None else environment)
    if cwd is not None:
        options["cwd"] = cwd
    if os.name != "nt" and fd is not None:
        options["pass_fds"] = (fd,)
    process = subprocess.Popen(argv, **options)
    buffers = [bytearray(), bytearray()]
    overflow = threading.Event()

    def drain(pipe, slot, limit):
        try:
            while True:
                chunk = pipe.read(4096)
                if not chunk:
                    return
                if len(buffers[slot]) + len(chunk) > limit:
                    overflow.set()
                    process.kill()
                    return
                buffers[slot].extend(chunk)
        finally:
            pipe.close()

    def write():
        try:
            process.stdin.write(request)
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass

    threads = [threading.Thread(target=drain, args=(process.stdout, 0, MAX_RESPONSE), daemon=True),
               threading.Thread(target=drain, args=(process.stderr, 1, 8192), daemon=True),
               threading.Thread(target=write, daemon=True)]
    for thread in threads:
        thread.start()
    timed_out = False
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
        process.wait()
    for thread in threads:
        thread.join(timeout=2)
    if timed_out:
        raise ArtifactError("TIMEOUT", "subprocess interrupted; reconcile mutation operation_id before retry")
    if overflow.is_set() or any(t.is_alive() for t in threads):
        raise ArtifactError("RESPONSE_TOO_LARGE", "subprocess output exceeded its contract")
    return process.returncode, bytes(buffers[0]), bytes(buffers[1])


DEFAULT_ENGINE_TIMEOUT_SECONDS = 120
ENGINE_TIMEOUT_ENV = "CODEARBITER_ENGINE_TIMEOUT"
_MAX_ENGINE_TIMEOUT_SECONDS = 3600


def _engine_timeout() -> float:
    """Resolve the operator override; a malformed value refuses, never defaults."""
    raw = os.environ.get(ENGINE_TIMEOUT_ENV)
    if raw is None:
        return DEFAULT_ENGINE_TIMEOUT_SECONDS
    try:
        if raw != raw.strip():
            raise ValueError("surrounding whitespace")
        value = float(raw)
    except ValueError:
        value = None
    # Comparisons with NaN are false and infinity exceeds the cap, so this
    # single range check also refuses non-finite values.
    if value is None or not 0 < value <= _MAX_ENGINE_TIMEOUT_SECONDS:
        raise ArtifactError("INVALID_ENGINE_TIMEOUT",
                            f"{ENGINE_TIMEOUT_ENV} must be a number of seconds in (0, {_MAX_ENGINE_TIMEOUT_SECONDS}]")
    return value


# IMAGE_FILE_MACHINE values IsWow64Process2 reports for the native machine.
_WINDOWS_NATIVE_MACHINES = {0x8664: "amd64", 0xAA64: "arm64"}


def _windows_native_architecture() -> str | None:
    """Ask Windows itself for the native machine, through IsWow64Process2.

    platform.machine() asks WMI first and then falls back to PROCESSOR_*
    environment variables. A read-only sandbox can block WMI and strip that
    environment, which left the architecture empty (#986). The kernel call
    needs neither, and the environment is never consulted. None means the OS
    gave no answer, and the caller fails closed."""
    try:
        import ctypes
        query = ctypes.WinDLL("kernel32", use_last_error=True).IsWow64Process2
    except (ImportError, OSError, AttributeError):
        return None
    # BOOL IsWow64Process2(HANDLE, USHORT *process, USHORT *native); the
    # current-process pseudo-handle is -1. One-element arrays pass as pointers.
    query.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    query.restype = ctypes.c_uint32
    process, native = (ctypes.c_uint16 * 1)(), (ctypes.c_uint16 * 1)()
    if not query(ctypes.c_void_p(-1), process, native):
        return None
    return _WINDOWS_NATIVE_MACHINES.get(native[0])


def _host_platform() -> tuple[str, str]:
    """The installed binary's platform cell, or UNSUPPORTED_PLATFORM."""
    system = {"linux":"linux", "darwin":"darwin", "win32":"windows"}.get(sys.platform)
    if system == "windows":
        arch = _windows_native_architecture()
    else:
        arch = {"x86_64":"amd64", "amd64":"amd64", "aarch64":"arm64", "arm64":"arm64"}.get(platform.machine().lower())
    if system is None or arch is None:
        raise ArtifactError("UNSUPPORTED_PLATFORM", "unsupported architecture")
    return system, arch


def remedy(script):
    target = helper_installation(script)
    plugin = target.parent.parent
    build = plugin.parent.parent / "tools" / "build-artifacts.py"
    if plugin.parent.name == "plugins" and build.is_file():
        action = (f'From the trusted source checkout run python3 tools/build-artifacts.py '
                  f'--output "plugins/{plugin.name}/helpers/artifacts" with native tests enabled.')
    else:
        action = "Repair the installed native payload for this platform or reinstall the published bundle."
    return f"{target}: {action}"


class ArtifactClient:
    def __init__(self, root: str | Path, installation: str | Path, *, timeout: float | None = None,
                 initialize_store: bool = True):
        self.root = _trusted_directory(root, "UNSAFE_ROOT")
        try:
            self.installation = _trusted_directory(installation, "CAPABILITY_MISSING")
        except ArtifactError as error:
            raise ArtifactError(error.code, f"Cannot use native helper directory {installation}. "
                                + remedy(__file__)) from error
        self.timeout = _engine_timeout() if timeout is None else timeout
        # A fresh clone or worktree has no local store, and reads never create
        # one. With this set, the client creates it once through init-store.
        self.initialize_store = initialize_store

    def workflow_preflight(self) -> dict[str, object]:
        """Read fresh installed prerequisites; never attest live host authority."""
        return _installed_workflow_preflight(self.installation)

    def require_context_workflow(self) -> dict[str, object]:
        """Check the installed writer's API, without a second host approval gate.

        The capabilities call verifies the installation-pinned, native-tested
        binary through the normal bridge. Package/host observations remain
        evidence, not permission to update already-authorized context.
        """
        capability = self.call("capabilities")
        context = capability.get("repository_context")
        required = {"context-preview", "context-finalize-preview", "context-apply"}
        operations = capability.get("operations")
        if (not isinstance(context, dict)
                or context.get("source_present") is not True
                or context.get("kind_registered") is not True
                or context.get("host_default_enabled") is not True
                or context.get("permission_model") != "host-owned"
                or context.get("mutation_available") is not True
                or not isinstance(operations, list)
                or any(name not in operations for name in required)):
            raise ArtifactError("CONTEXT_WORKFLOW_UNAVAILABLE", "installed binary lacks the assistive repository-context writer")
        return dict(context)

    def _open_binary(self) -> int:
        system, arch = _host_platform()
        manifest_path = self.installation / "release.json"
        try:
            mf = _open_pinned_regular(manifest_path)
            try:
                info = os.fstat(mf)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                    raise ArtifactError("INVALID_INSTALLATION", "release manifest must be a bounded regular file")
                raw = os.read(mf, 65537)
                if len(raw) > 65536:
                    raise ArtifactError("INVALID_INSTALLATION", "oversized release manifest")
            finally:
                os.close(mf)
            try:
                manifest = _decode(raw)
            except ArtifactError as exc:
                raise ArtifactError("INVALID_INSTALLATION", "invalid release manifest JSON") from exc
            if not isinstance(manifest, dict) or set(manifest) not in (
                    {"format", "version", "protocol", "schema_version", "binaries"},
                    {"format", "version", "protocol", "schema_version", "binaries", "context_qualification"}):
                raise ArtifactError("INVALID_INSTALLATION", "unexpected release manifest")
            if manifest["format"] != "codearbiter.artifact-release/0.1.0" or manifest["protocol"] != PROTOCOL or manifest["schema_version"] != SCHEMA_VERSION:
                raise ArtifactError("UNSUPPORTED_VERSION", "installed binary/adapter version mismatch")
            if not isinstance(manifest["binaries"], dict) or not isinstance(manifest["version"], str):
                raise ArtifactError("INVALID_INSTALLATION", "malformed release manifest fields")
            entry = manifest["binaries"].get(f"{system}/{arch}")
            if not isinstance(entry, dict) or set(entry) != {"file", "sha256", "native_tested"}:
                raise ArtifactError("CAPABILITY_MISSING", "no matching tested binary in the installation")
            if entry["native_tested"] is not True:
                raise ArtifactError("UNVERIFIED_PLATFORM", "cross-compilation is not native qualification")
            try:
                validate_release_manifest(manifest)
            except ValueError as error:
                raise ArtifactError("INVALID_INSTALLATION", str(error)) from error
            name = entry["file"]
            expected_name = f"ca-artifact-{system}-{arch}" + (".exe" if system == "windows" else "")
            if name != expected_name:
                raise ArtifactError("INVALID_INSTALLATION", "binary filename does not match the selected platform")
            if not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
                raise ArtifactError("INVALID_INSTALLATION", "binary digest is malformed")
            binary_path = self.installation / name
            fd = _open_pinned_regular(binary_path)
        except OSError as exc:
            raise ArtifactError("CAPABILITY_MISSING", "install the pinned artifact payload; no PATH fallback is permitted") from exc
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_size > 32 << 20
                    or (system != "windows" and not info.st_mode & stat.S_IXUSR)):
                raise ArtifactError("INVALID_INSTALLATION", "binary is not a bounded executable regular file")
            digest = hashlib.sha256()
            while chunk := os.read(fd, 1 << 20):
                digest.update(chunk)
            if digest.hexdigest() != entry["sha256"]:
                raise ArtifactError("PACKAGE_INTEGRITY", "installed executable bytes differ from release manifest")
            os.lseek(fd, 0, os.SEEK_SET)
            header = os.read(fd, 4)
            magic = {"linux":(b"\x7fELF",), "darwin":(b"\xcf\xfa\xed\xfe",b"\xca\xfe\xba\xbe",b"\xbe\xba\xfe\xca"), "windows":(b"MZ",)}[system]
            if not header.startswith(magic):
                raise ArtifactError("INVALID_INSTALLATION", "unexpected native executable format")
            os.lseek(fd, 0, os.SEEK_SET)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def validate(self, request: dict[str, Any]) -> dict:
        """Return structured invalid-draft diagnostics. Transport failures still raise."""
        return self.call("validate", request, permit_invalid=True)

    def call(self, operation: str, request: dict[str, Any] | None = None, *, permit_invalid: bool = False) -> dict:
        try:
            return self._exchange(operation, request, permit_invalid)
        except ArtifactError as exc:
            if exc.code != "NO_LOCAL_STORE" or operation == "init-store" or not self.initialize_store:
                raise
        # One explicit initialization, then one retry of the original request.
        try:
            self._exchange("init-store", {}, False)
        except ArtifactError as refused:
            raise ArtifactError(
                "NO_LOCAL_STORE",
                f"local artifact store is absent and initialization was refused ({refused.code})",
            ) from refused
        return self._exchange(operation, request, permit_invalid)

    def _exchange(self, operation: str, request: dict[str, Any] | None, permit_invalid: bool) -> dict:
        if not re.fullmatch(r"[a-z][a-z-]{0,39}", operation):
            raise ArtifactError("UNKNOWN_OPERATION", "invalid internal operation name")
        if operation in {"context-preview", "context-finalize-preview", "context-apply"}:
            self.require_context_workflow()
        request = dict(request or {})
        if "protocol" in request and request["protocol"] != PROTOCOL:
            raise ArtifactError("UNSUPPORTED_VERSION", "request protocol mismatch")
        request["protocol"] = PROTOCOL
        try:
            raw = json.dumps(request, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
        except (TypeError, ValueError) as exc:
            raise ArtifactError("INVALID_REQUEST", "request must contain finite JSON values") from exc
        if len(raw) > MAX_REQUEST:
            raise ArtifactError("REQUEST_TOO_LARGE", "request exceeds 8 MiB")
        fd = self._open_binary()
        try:
            # Execute the verified open descriptor, not a raceable pathname.
            if sys.platform == "linux":
                executable = f"/proc/self/fd/{fd}"
            elif sys.platform == "darwin":
                with tempfile.TemporaryDirectory(prefix="ca-artifact-exec-") as temporary:
                    try:
                        directory = Path(os.path.realpath(temporary))
                        executable = _stage_darwin_executable(fd, directory)
                        os.chmod(directory, stat.S_IRUSR | stat.S_IXUSR)
                        code, stdout, stderr = _bounded_child(
                            [str(executable), operation, "--root", str(self.root), "--request", "-"],
                            raw, fd, self.timeout)
                    except OSError as exc:
                        raise ArtifactError(
                            "CAPABILITY_MISSING",
                            "could not stage the verified macOS artifact executable",
                        ) from exc
                    finally:
                        os.chmod(directory, stat.S_IRWXU)
                executable = None
            else:
                executable = str(self.installation / self._binary_name())
            if executable is not None:
                code, stdout, stderr = _bounded_child(
                    [executable, operation, "--root", str(self.root), "--request", "-"],
                    raw, fd, self.timeout)
        finally:
            os.close(fd)
        result = _decode(stdout)
        if not isinstance(result, dict) or result.get("protocol") != PROTOCOL or result.get("operation") != operation or not isinstance(result.get("ok"), bool):
            raise ArtifactError("INVALID_RESPONSE", "subprocess response does not match request")
        if not result["ok"]:
            error = result.get("error")
            if (set(result) != {"protocol", "operation", "ok", "error"}
                    or not isinstance(error, dict)
                    or not {"code", "message"} <= set(error)
                    or set(error) - {"code", "message", "symbol", "field", "operation_id"}
                    or any(not isinstance(v, str) for v in error.values())
                    or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", error["code"])
                    or code == 0):
                raise ArtifactError("INVALID_RESPONSE", "malformed failure envelope")
            field = error.get("field")
            if field is not None:
                try:
                    field_bytes = field.encode("utf-8")
                except UnicodeError as exc:
                    raise ArtifactError("INVALID_RESPONSE", "failure field is not valid Unicode") from exc
                if len(field_bytes) > 1024:
                    raise ArtifactError("INVALID_RESPONSE", "failure field exceeds bound")
            raise ArtifactError(error["code"], error["message"][:512], field)
        if set(result) != {"protocol", "operation", "ok", "result"} or not isinstance(result.get("result"), dict):
            raise ArtifactError("INVALID_RESPONSE", "malformed success envelope")
        if code != 0 and not (permit_invalid and operation == "validate" and code == 2 and result["result"].get("valid") is False):
            raise ArtifactError("SUBPROCESS_FAILED", f"operation returned exit {code}")
        if not isinstance(result.get("result"), dict):
            raise ArtifactError("INVALID_RESPONSE", "subprocess result must be an object")
        return result["result"]

    @staticmethod
    def _binary_name() -> str:
        system, arch = _host_platform()
        return f"ca-artifact-{system}-{arch}" + (".exe" if system == "windows" else "")

    @staticmethod
    def _check_page(page: dict, offset: int, field: str):
        if not isinstance(page, dict):
            raise ArtifactError("INVALID_RESPONSE", "malformed bounded page")
        values = page.get(field)
        total = page.get("total")
        if (not isinstance(values, list) or type(total) is not int or total < 0
                or offset > total or len(values) > total - offset
                or "next_offset" not in page):
            raise ArtifactError("INVALID_RESPONSE", "malformed bounded page")
        next_offset = page["next_offset"]
        if next_offset is not None and (type(next_offset) is not int or next_offset <= offset
                                        or next_offset >= total or not values):
            raise ArtifactError("INVALID_RESPONSE", "pagination must make forward progress")

    @staticmethod
    def _page_digest(value: object) -> bool:
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    @classmethod
    def _check_index_page(cls, page: dict, offset: int, previous: tuple[str, int] | None,
                          kind: str | None):
        cls._check_page(page, offset, "entries")
        digest = page.get("catalog_sha256")
        total = page["total"]
        if not cls._page_digest(digest) or (previous is not None and previous != (digest, total)):
            raise ArtifactError("INVALID_RESPONSE", "malformed index continuation")
        next_offset = page["next_offset"]
        if not kind and (total if next_offset is None else next_offset) != offset + len(page["entries"]):
            raise ArtifactError("INVALID_RESPONSE", "malformed index continuation")
        if kind and next_offset is not None and next_offset < offset + len(page["entries"]):
            raise ArtifactError("INVALID_RESPONSE", "filtered index continuation overlaps returned entries")
        for row in page["entries"]:
            if not isinstance(row, dict) or not {
                "artifact_id", "kind", "path", "revision", "model_sha256",
                "normative_sha256", "symbol_count", "title", "governs", "authority",
            } <= row.keys():
                raise ArtifactError("INVALID_RESPONSE", "malformed index row")
            authority = row["authority"]
            if (any(not isinstance(row[key], str) or not row[key]
                    for key in ("artifact_id", "kind", "path", "title"))
                    or row["kind"] not in ("spec", "plan", "knowledge", "decomposition")
                    or type(row["revision"]) is not int or row["revision"] < 1
                    or type(row["symbol_count"]) is not int or row["symbol_count"] < 0
                    or not cls._page_digest(row["model_sha256"])
                    or not cls._page_digest(row["normative_sha256"])
                    or (kind and row["kind"] != kind)
                    or (row["kind"] == "spec" and not isinstance(row["governs"], list))
                    or (row["governs"] is not None and
                        (not isinstance(row["governs"], list) or
                         any(not isinstance(value, str) or not value for value in row["governs"])))
                    or not isinstance(authority, dict)
                    or not isinstance(authority.get("state"), str)
                    or type(authority.get("authority_verified")) is not bool
                    or not isinstance(authority.get("trust_model"), str)
                    or ("diagnostic" in authority and not isinstance(authority["diagnostic"], str))):
                raise ArtifactError("INVALID_RESPONSE", "malformed index row")
        return digest, total

    @classmethod
    def _check_outline_page(cls, page: dict, artifact_id: str, offset: int,
                            previous: tuple[str, str, int, int] | None):
        cls._check_page(page, offset, "records")
        digest = page.get("model_sha256")
        normative = page.get("normative_sha256")
        revision = page.get("revision")
        total = page["total"]
        values = page["records"]
        next_offset = page["next_offset"]
        if (page.get("artifact_id") != artifact_id or type(page.get("offset")) is not int
                or page["offset"] != offset
                or not cls._page_digest(digest) or not cls._page_digest(normative)
                or type(revision) is not int or revision < 1
                or offset + len(values) > total
                or (next_offset is None and offset + len(values) != total)
                or (next_offset is not None and next_offset != offset + len(values))
                or (previous is not None and previous != (digest, normative, revision, total))):
            raise ArtifactError("INVALID_RESPONSE", "malformed outline continuation")
        for row in values:
            if (not isinstance(row, dict) or not {"id", "kind", "retired", "title"} <= row.keys()
                    or not isinstance(row["id"], str) or not row["id"]
                    or not isinstance(row["kind"], str) or not row["kind"]
                    or type(row["retired"]) is not bool
                    or (row["title"] is not None and not isinstance(row["title"], str))):
                raise ArtifactError("INVALID_RESPONSE", "malformed outline row")
        return digest, normative, revision, total

    def index(self, kind: str | None = None):
        request = {"budget": 16384}
        if kind:
            request["kind"] = kind
        previous = None
        for _ in range(1025):
            page = self.call("index", request)
            previous = self._check_index_page(page, request.get("offset", 0), previous, kind)
            yield from page["entries"]
            if page["next_offset"] is None:
                return
            request.update(offset=page["next_offset"], catalog_sha256=page["catalog_sha256"])
        raise ArtifactError("INVALID_RESPONSE", "index did not terminate")

    def outline(self, artifact_id: str):
        request = {"artifact_id": artifact_id, "budget": 16384}
        previous = None
        for _ in range(8193):
            page = self.call("outline", request)
            previous = self._check_outline_page(page, artifact_id, request.get("offset", 0), previous)
            yield from page["records"]
            if page["next_offset"] is None:
                return
            request.update(offset=page["next_offset"], model_sha256=page["model_sha256"])
        raise ArtifactError("INVALID_RESPONSE", "outline did not terminate")

    def contextual_pages(self, artifact_id: str, symbol: str, budget: int = 16384):
        request = {"artifact_id": artifact_id, "symbol": symbol, "mode": "contextual", "budget": budget}
        for _ in range(8193):
            page = self.call("read", request)
            complete = page.get("context_complete")
            if type(complete) is not bool:
                raise ArtifactError("INVALID_RESPONSE", "context page lacks a completeness flag")
            if not complete and (not page.get("next_cursor") or page["next_cursor"] == request.get("cursor")):
                raise ArtifactError("INCOMPLETE_CONTEXT", "incomplete context must have an advancing continuation")
            yield page
            if complete:
                return
            request["cursor"] = page["next_cursor"]
        raise ArtifactError("INVALID_RESPONSE", "context did not terminate")


def has_html(root: str | Path) -> bool:
    root = Path(root)
    return any(
        next((root / ".codearbiter" / kind).glob("*.html"), None) is not None for kind in ("specs", "plans"))


def checked_spec_index(root, installation) -> list[dict]:
    """Fresh validated advisory pointers, including receipt-free draft specs."""
    if not has_html(root):
        return []
    client = ArtifactClient(root, installation)
    return [{"spec": x["artifact_id"], "path": x["path"], "globs": x["governs"],
             "artifact_html": True, "governance_state": x["authority"]["state"]}
            for x in client.index("spec")
            if x["authority"].get("state") in ("draft", "ready", "approved") and x.get("governs")]


def resolve_spec_file(filename, installation) -> tuple[ArtifactClient, dict]:
    path = Path(filename).absolute()
    if path.suffix != ".html" or path.parent.name != "specs" or path.parent.parent.name != ".codearbiter":
        raise ArtifactError("INVALID_PATH", "expected canonical HTML spec path")
    root = path.parent.parent.parent
    client = ArtifactClient(root, installation)
    relative = path.relative_to(root).as_posix()
    matches = [x for x in client.index("spec") if x["path"] == relative]
    if len(matches) != 1:
        raise ArtifactError("SPEC_NOT_FOUND", "canonical path did not resolve uniquely")
    return client, matches[0]
