#!/usr/bin/env python3
"""Acceptance tests for descriptor-driven governance-host generation.

Run: python .github/scripts/test_host_descriptors.py

PI-AC-01..04 cover the canonical three-host registry, strict schema,
idempotent generation, byte-identical shared Python, canonical role charters,
and the absence of a handwritten Pi governance surface.
"""
import ast
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DESCRIPTORS_TOOL = REPO / "tools" / "host_descriptors.py"

_MARKER = re.compile(r"\{\{(IF:([a-z][a-z0-9-]*)|ELSE|END)\}\}")
_COMMAND = re.compile(r"\{\{CMD:([a-z][a-z0-9-]*)\}\}")
_COMMAND_PATH = re.compile(r"\{\{PLUGIN_ROOT\}\}/commands/([a-z0-9-]+)\.md")
_SKILLS_PATH = re.compile(r"\{\{PLUGIN_ROOT\}\}/skills/(?!ca-)")
_PI_ONLY_AGENT_FRONTMATTER = re.compile(
    r"^(?:classification|pi-skills):[^\n]*\n", re.MULTILINE
)
_PERSONA_SOURCES_INDEPENDENTLY = frozenset({
    "arbiter.md",
    "includes/safety-core.md",
    "includes/dangerous-mode.md",
    "includes/ops-mode.md",
})

# Exact non-policy artifact classes admitted at the Task 1 boundary. Built
# extension artifacts are intentionally empty until a later task defines and
# validates concrete output paths; no tools/** or dist/** prefix is trusted.
_PI_OPTIONAL_ARTIFACTS = frozenset({
    "hooks/_host.py",
    "hooks/pi-bridge.py",
    "package.json",
})
_PI_BUILT_EXTENSION_ARTIFACTS = frozenset()

_TASK_2_NON_POLICY_ARTIFACTS = frozenset({
    "CHANGELOG.md",
    "package.json",
    "extensions/codearbiter.js",
    "extensions/codearbiter-child.js",
    "tools/build.mjs",
    "tools/package.json",
    "tools/package-lock.json",
    "tools/tsconfig.json",
    "tools/vitest.config.ts",
    "tools/src/pi-api.d.ts",
    "tools/src/extension.ts",
    "tools/src/child-extension.ts",
    "tools/src/compatibility.ts",
    "tools/src/runtime-resolver.ts",
    "tools/test/package.test.ts",
})

_TASK_3_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/activation.ts",
    "tools/src/commands.ts",
    "tools/src/contracts.ts",
    "tools/src/status.ts",
    "tools/test/activation.test.ts",
    "tools/test/commands.test.ts",
    "tools/test/status.test.ts",
})

_TASK_4_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/bridge.ts",
    "tools/src/redaction.ts",
    "tools/src/tool-guard.ts",
    "tools/test/bridge.test.ts",
    "tools/test/tool-guard.test.ts",
})

_TASK_5_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/doctor.ts",
    "tools/src/notices.ts",
    "tools/test/doctor.test.ts",
    "tools/test/notices.test.ts",
})

# Exact implementation and test artifacts approved by Tasks 6 through 10.
# Keep these path-exact: an unlisted file under tools/ must still fail closed.
_TASK_6_THROUGH_10_NON_POLICY_ARTIFACTS = frozenset({
    "generated/roles.json",
    "helpers/windows-supervisor.js",
    "tools/src/attestation.ts",
    "tools/src/child-env.ts",
    "tools/src/compaction.ts",
    "tools/src/dispatch.ts",
    "tools/src/farm.ts",
    "tools/src/footer-state.ts",
    "tools/src/footer.ts",
    "tools/src/plan-mode.ts",
    "tools/src/process-tree.ts",
    "tools/src/policy.ts",
    "tools/src/roles.ts",
    "tools/src/runner.ts",
    "tools/src/windows-supervisor.ts",
    "tools/test/child-env.test.ts",
    "tools/test/compaction.test.ts",
    "tools/test/dispatch.test.ts",
    "tools/test/farm.test.ts",
    "tools/test/final-arguments.test.ts",
    "tools/test/footer.test.ts",
    "tools/test/plan-mode.test.ts",
    "tools/test/fixtures/pi-0.80.5-help.txt",
    "tools/test/fixtures/pi-0.80.6-help.txt",
    "tools/test/process-tree.test.ts",
    "tools/test/policy.test.ts",
    "tools/test/runner-isolation.test.ts",
    "tools/test/runtime-resolver.test.ts",
    "tools/test/security.test.ts",
    "tools/test/windows-supervisor.test.ts",
    "tools/test/benchmark-boundary.ts",
})

# Exact new implementation and test artifacts approved by Tasks 11 through 14.
_TASK_11_THROUGH_14_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/activity.ts",
    "tools/src/background-jobs.ts",
    "tools/test/activity.test.ts",
    "tools/test/background-jobs.test.ts",
})

# Exact artifacts created by the Pi module-structure remediation (#375, #376):
# the single owner of path containment, the three modules carved out of the
# former commands.ts god module, and their acceptance suites. None of these is
# generated from core/surface.
_MODULE_STRUCTURE_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/command-ownership.ts",
    "tools/src/native-background.ts",
    "tools/src/native-plan.ts",
    "tools/src/path-boundary.ts",
    "tools/src/session-identity.ts",
    "tools/test/module-structure.test.ts",
    "tools/test/path-boundary.test.ts",
})

# Exact test artifacts approved by issue #370's real-host final-argument
# authority proof. Path-exact like every set above, so an unlisted file under
# tools/ still fails closed.
_ISSUE_370_NON_POLICY_ARTIFACTS = frozenset({
    "tools/test/final-arguments-live.test.ts",
    "tools/test/fixtures/live-governed-extension.mjs",
    "tools/test/fixtures/live-later-extension.mjs",
    "tools/test/live-pi-host.ts",
})

# Exact artifacts approved by issue #374's single hardened audit sink. Path-exact
# like every set above, so an unlisted file under tools/ still fails closed.
_ISSUE_374_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/audit-sink.ts",
    "tools/test/audit-sink.test.ts",
})

# Exact artifacts of issue #455's loopback inference broker — the parent-side
# module that replaces the operator credential in the child with a per-child
# ephemeral token, plus its contract suite. Path-exact like every set above, so
# an unlisted file under tools/ still fails closed.
_ISSUE_455_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/inference-broker.ts",
    "tools/test/inference-broker.test.ts",
    # The broker's listener-teardown obligation, pinned behaviourally against the
    # real loopback port rather than by source text, because the runner closes the
    # broker at two independent call sites that share identical text.
    "tools/test/runner-broker-lifecycle.test.ts",
})


# Issue #464: the vitest setup file that repoints every home variable and
# PI_CODING_AGENT_DIR at a disposable root before any test runs, so
# security-controls.md's "tests use disposable Pi homes and dummy credentials"
# clause is true by construction rather than per test file. Build-time only --
# it is loaded by vitest, never by the shipped extension. Path-exact like every
# set above, so an unlisted file under tools/ still fails closed.
_ISSUE_464_NON_POLICY_ARTIFACTS = frozenset({
    "tools/test/setup-disposable-home.ts",
})


# Exact artifacts approved by the pi-footer-parity-gaps spec: the refresh-time
# git enrichment module for the rich footer (bounded explicit-argv spawn,
# trusted projects only) and its contract suite. Path-exact like every set
# above, so an unlisted file under tools/ still fails closed.
_FOOTER_PARITY_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/git-facts.ts",
    "tools/test/git-facts.test.ts",
})

_SIDEBAR_PANEL_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/sidebar.ts",
    "tools/src/sidebar-compositor.ts",
    "tools/src/sidebar-data.ts",
    "tools/src/sidebar-manager.ts",
    "tools/test/sidebar.test.ts",
    "tools/test/sidebar-compositor.test.ts",
    "tools/test/sidebar-data.test.ts",
    "tools/test/sidebar-manager.test.ts",
    "tools/test/sidebar-probe-live.test.ts",
    "tools/test/sidebar-window-contract.test.ts",
})

# Exact implementation and test artifacts of the private native approval
# producer. Unlisted helpers, hooks, and tools still fail closed.
_NATIVE_APPROVAL_NON_POLICY_ARTIFACTS = frozenset({
    "helpers/approval-dialog.js",
    "hooks/pi-approval.py",
    "tools/src/approval-dialog.ts",
    "tools/src/approval-entry.ts",
    "tools/test/approval-dialog.test.ts",
})


# HW-14 reviewed delegation implementation and recovery contract tests. Keep
# this inventory exact: neighboring tools and handwritten policy are refused.
_MAJOR_DELEGATION_NON_POLICY_ARTIFACTS = frozenset({
    "tools/src/delegated-executor.ts",
    "tools/src/delegation-client.ts",
    "tools/src/delegation-contract.ts",
    "tools/src/delegation-journal.ts",
    "tools/src/delegation-session.ts",
    "tools/src/delegation-target.ts",
    "tools/src/parent-delegation.ts",
    "tools/test/delegated-executor.test.ts",
    "tools/test/delegation-contract.test.ts",
    "tools/test/delegation-journal.test.ts",
    "tools/test/delegation-session.test.ts",
    "tools/test/parent-delegation.test.ts",
    "tools/test/workflow-recovery.test.ts",
})

def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _descriptors():
    if not DESCRIPTORS_TOOL.is_file():
        raise AssertionError("tools/host_descriptors.py does not exist")
    return _load_module("host_descriptors_acceptance", DESCRIPTORS_TOOL)


def _run_generator(path):
    result = subprocess.run(
        [sys.executable, str(REPO / path)], cwd=REPO,
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if result.returncode:
        raise AssertionError(
            f"{path} failed ({result.returncode})\nstdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    return result.stdout


def _snapshot_generated_trees():
    paths = {}
    for root in ("plugins/ca", "plugins/ca-codex", "plugins/ca-pi"):
        base = REPO / root
        if not base.is_dir():
            continue
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            rel = path.relative_to(REPO).as_posix()
            paths[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return paths


def _valid_document():
    return json.loads((REPO / "core" / "hosts.json").read_text(encoding="utf-8"))


def _span_owns_line(text, start, end):
    return (start == 0 or text[start - 1] == "\n") and text[end:end + 1] == "\n"


def _resolve_conditionals_independently(text, host, host_names, where):
    """Test-only implementation of the documented single-level grammar."""
    out = []
    pos = 0
    keeping = True
    in_region = False
    matched = False
    for marker in _MARKER.finditer(text):
        if keeping:
            out.append(text[pos:marker.start()])
        kind = marker.group(1)
        if kind.startswith("IF:"):
            if in_region or marker.group(2) not in host_names:
                raise AssertionError(f"{where}: invalid independent condition")
            in_region = True
            matched = marker.group(2) == host
            keeping = matched
        elif kind == "ELSE":
            if not in_region:
                raise AssertionError(f"{where}: independent ELSE outside IF")
            keeping = not matched
        else:
            if not in_region:
                raise AssertionError(f"{where}: independent END outside IF")
            in_region = False
            keeping = True
        pos = marker.end()
        if keeping and _span_owns_line(text, marker.start(), marker.end()):
            pos += 1
    if in_region:
        raise AssertionError(f"{where}: independent unclosed condition")
    if keeping:
        out.append(text[pos:])
    return "".join(out)


def _independent_output_path(rel, descriptor):
    for rule in descriptor.surface_rules:
        if not rel.startswith(rule.source_prefix):
            continue
        if rel in rule.exclude:
            return None, rule
        relative = rel[len(rule.source_prefix):]
        basename = Path(relative or rel).name
        stem = Path(basename).stem
        return rule.output_pattern.format(
            relative=relative, stem=stem, name=stem
        ), rule
    return None, None


def _yaml_safe_scalar_independently(value):
    if value.startswith('"'):
        try:
            if isinstance(json.loads(value), str):
                return value
        except json.JSONDecodeError:
            return json.dumps(value, ensure_ascii=False)
    if value.startswith(("[", "{")) or ": " in value or " | " in value:
        return json.dumps(value, ensure_ascii=False)
    return value


def _add_skill_frontmatter_independently(text, command_name, where):
    if not text.startswith("---\n"):
        raise AssertionError(f"{where}: command lacks frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise AssertionError(f"{where}: unterminated frontmatter")
    lines = []
    for line in text[4:end].split("\n"):
        if line.startswith(("description:", "argument-hint:")):
            key, value = line.split(":", 1)
            line = f"{key}: {_yaml_safe_scalar_independently(value.strip())}"
        lines.append(line)
    return f"---\nname: ca-{command_name}\n" + "\n".join(lines) + text[end:]


def _command_registry_independently(surface):
    """Read the canonical registry without importing the production parser."""
    path = surface / "command-routes.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("schemaVersion") != 1 or not isinstance(document.get("commands"), dict):
        raise AssertionError(f"{path}: independent registry shape mismatch")
    return document


def _frontmatter_description_independently(text, where):
    if not text.startswith("---\n"):
        raise AssertionError(f"{where}: command lacks frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise AssertionError(f"{where}: unterminated frontmatter")
    value = next(
        (
            line.split(":", 1)[1].strip()
            for line in text[4:end].split("\n")
            if line.startswith("description:")
        ),
        None,
    )
    if value is None:
        raise AssertionError(f"{where}: command lacks description")
    if value.startswith('"'):
        value = json.loads(value)
    return value


def _compose_entry_independently(text, source, surface, rule):
    """Independently expand the reviewed single-owner grammar, not production code."""
    if not text.startswith("{{SKILL_ENTRY:"):
        return text
    match = re.fullmatch(r"\{\{SKILL_ENTRY:([a-z][a-z0-9-]*)\}\}\n?", text)
    if match is None or source.parent != surface / "commands":
        raise AssertionError(f"{source}: invalid whole-entry declaration")
    name = match[1]
    owner = (surface / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    parts = owner.split("\n---\n", 1)
    if len(parts) != 2 or not parts[0].startswith("---\n"):
        raise AssertionError(f"{source}: incomplete owner")
    fields = dict(line.split(": ", 1) for line in parts[0][4:].splitlines())
    if set(fields) != {"name", "description", "argument-hint"} or fields["name"] != name:
        raise AssertionError(f"{source}: owner frontmatter differs from reviewed contract")
    lines = []
    for key in ("description", "argument-hint"):
        value = fields[key]
        if value.startswith('"'):
            # A JSON string is a YAML string; preserve explicit author quoting.
            rendered = json.dumps(json.loads(value), ensure_ascii=False)
        else:
            rendered = _yaml_safe_scalar_independently(value)
        lines.append(f"{key}: {rendered}")
    if not rule.add_skill_frontmatter:
        lines.append("disable-model-invocation: true")
    return "---\n" + "\n".join(lines) + "\n---\n" + parts[1]


def _resolve_facts_independently(text, surface):
    """Resolve only declared owner facts without consulting the production renderer."""
    def fact(match):
        key = match[1]
        if key == "tribunal-lens-count":
            count = sum(path.is_file() for path in
                        (surface / "skills/tribunal/references/lenses").glob("*.md"))
            words = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
            return words[count] if count < len(words) else str(count)
        if key.startswith("argument-hint:"):
            name = key.removeprefix("argument-hint:")
            if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
                raise AssertionError("invalid independent argument owner")
            owner = (surface / "commands" / (name + ".md")).read_text(encoding="utf-8")
            entry = re.fullmatch(r"\{\{SKILL_ENTRY:([a-z][a-z0-9-]*)\}\}\n?", owner)
            if entry:
                owner = (surface / "skills" / entry[1] / "SKILL.md").read_text(encoding="utf-8")
            if not owner.startswith("---\n") or "\n---\n" not in owner:
                raise AssertionError("independent argument owner lacks frontmatter")
            hints = re.findall(r"^argument-hint:[ \t]*(.+)$", owner.split("\n---\n", 1)[0], re.M)
            if len(hints) != 1:
                raise AssertionError("independent argument owner lacks one argument-hint")
            value = json.loads(hints[0]) if hints[0].startswith('"') else hints[0]
            if not isinstance(value, str):
                raise AssertionError("independent argument-hint is not text")
            return value.replace("|", "\\|")
        if key == "compatibility-removal-rule":
            policy = _command_registry_independently(surface)["compatibility"]["removalRequires"]
            if policy != {
                "minimumVersion": {"claude": "3.0.0", "codex": "1.0.0", "pi": "1.0.0"},
                "decision": "separately-approved-named-removal",
                "evidence": "fresh-exact-confirmed-non-draft-release",
            }:
                raise AssertionError("independent compatibility declaration changed")
            floors = policy["minimumVersion"]
            return (
                "ca retains these routes through every 2.x release, with no removal before a separately "
                f"approved {floors['claude']}. ca-codex and ca-pi retain them through every later 0.x release, "
                f"with no removal before a separately approved {floors['codex']} and {floors['pi']} respectively. "
                "Passing a version floor never authorizes removal: removal needs a new governed decision "
                "naming the affected route and fresh compatibility evidence for the exact confirmed "
                "non-draft release. This declaration does not approve a removal or infer publication "
                "from a version, tag or draft."
            )
        raise AssertionError(f"unknown independent fact: {key}")
    return re.sub(r"\{\{FACT:([^}]+)\}\}", fact, text)


def _independent_expected_surfaces(descriptor, descriptors):
    """Map canonical sources to host output without importing the generator."""
    surface = REPO / "core" / "surface"
    host_names = frozenset(item.name for item in descriptors)
    command_names = frozenset(path.stem for path in (surface / "commands").glob("*.md"))
    registry_document = _command_registry_independently(surface)
    command_registry = registry_document["commands"]
    if set(command_registry) != set(command_names):
        raise AssertionError("independent command registry inventory mismatch")
    expected = {}
    command_catalog = []
    for source in sorted(path for path in surface.rglob("*") if path.is_file()):
        rel = source.relative_to(surface).as_posix()
        dst, rule = _independent_output_path(rel, descriptor)
        if dst is None:
            continue
        where = f"core/surface/{rel}"
        source_text = _compose_entry_independently(
            source.read_text(encoding="utf-8"), source, surface, rule
        )
        text = _resolve_conditionals_independently(
            source_text, descriptor.name, host_names, where
        )
        if rel in _PERSONA_SOURCES_INDEPENDENTLY:
            # Persona maintainer headers stay in core/surface only.
            text = re.sub(r"\A<!--.*?-->[ \t]*\n(?:[ \t]*\n)*", "", text, count=1, flags=re.S)
        if rel.startswith("agents/") and descriptor.name != "pi":
            text = _PI_ONLY_AGENT_FRONTMATTER.sub("", text)

        def rewrite_command_path(match):
            command_rel = f"commands/{match.group(1)}.md"
            output, _ = _independent_output_path(command_rel, descriptor)
            if output is None:
                raise AssertionError(f"{where}: excluded command path escaped condition")
            return "{{PLUGIN_ROOT}}/" + output

        text = _COMMAND_PATH.sub(rewrite_command_path, text)
        skill_rule = next(
            (item for item in descriptor.surface_rules
             if item.source_prefix == "skills/"), None
        )
        if skill_rule and "{relative}" in skill_rule.output_pattern:
            prefix = skill_rule.output_pattern.format(relative="", stem="", name="")
            if prefix != "skills/":
                text = _SKILLS_PATH.sub("{{PLUGIN_ROOT}}/" + prefix, text)

        def rewrite_command(match):
            name = match.group(1)
            if name not in command_names:
                raise AssertionError(f"{where}: unknown canonical command {name}")
            output, _ = _independent_output_path(f"commands/{name}.md", descriptor)
            if output is None:
                raise AssertionError(f"{where}: excluded command escaped condition")
            return descriptor.command_form.format(name=name)

        text = _COMMAND.sub(rewrite_command, text)
        text = _resolve_facts_independently(text, surface)
        unresolved = set(re.findall(r"\{\{[^}]+\}\}", text)) - {
            "{{PLUGIN_ROOT}}", "{{PROJECT_DIR}}",
        }
        if unresolved:
            raise AssertionError(
                f"{where}: unresolved independent template token(s): {sorted(unresolved)}"
            )
        if rule.add_skill_frontmatter:
            text = _add_skill_frontmatter_independently(text, source.stem, where)
        if rel.startswith("commands/") and rel.endswith(".md"):
            metadata = command_registry[source.stem]
            entry = {
                "name": source.stem,
                "description": _frontmatter_description_independently(text, where),
                ("skillPath" if rule.add_skill_frontmatter else "commandPath"): dst,
                "visibility": metadata["visibility"],
                "workflow": metadata["workflow"],
            }
            for key in ("canonical", "replacement"):
                if key in metadata:
                    entry[key] = metadata[key]
            if "legacyRoutes" in metadata:
                entry["legacyRoutes"] = metadata["legacyRoutes"]
            command_catalog.append(entry)
        if dst in expected:
            raise AssertionError(f"{where}: independent output collision at {dst}")
        expected[dst] = text
    if "COMMANDS.md" in expected:
        marker = "<!-- command-visibility-summary -->"
        if expected["COMMANDS.md"].count(marker) != 1:
            raise AssertionError(
                "core/surface/COMMANDS.md must contain one visibility-summary marker"
            )
        counts = {
            visibility: sum(
                entry["visibility"] == visibility for entry in command_catalog
            )
            for visibility in registry_document["visibilityOrder"]
        }
        canonical_count = counts["core"] + counts["advanced"]
        summary = "\n".join([
            "## Installed surface",
            "",
            "| Visibility | Count |",
            "|---|---:|",
            f"| Core | {counts['core']} |",
            f"| Advanced | {counts['advanced']} |",
            f"| Canonical total | {canonical_count} |",
            f"| Compatibility aliases | {counts['alias']} |",
            f"| Internal | {counts['internal']} |",
            f"| Deprecated | {counts['deprecated']} |",
            f"| **Total** | **{len(command_catalog)}** |",
        ])
        expected["COMMANDS.md"] = expected["COMMANDS.md"].replace(marker, summary)
    catalog_document = {
        "schemaVersion": registry_document["schemaVersion"],
        "visibilityOrder": registry_document["visibilityOrder"],
        "workflowOrder": registry_document["workflowOrder"],
        "compatibility": registry_document["compatibility"],
        "commands": {
            item["name"]: item
            for item in sorted(command_catalog, key=lambda entry: entry["name"])
        },
    }
    expected["generated/command-catalog.json"] = (
        json.dumps(catalog_document, ensure_ascii=False, indent=2) + "\n"
    )
    if descriptor.name == "pi":
        # Notices are canonical package content, not handwritten-policy
        # exemptions. Derive them from their owners, independently of sync-core.
        for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            expected[notice] = (REPO / notice).read_bytes().decode("utf-8")
    return expected


def _materialize_host_tokens_independently(text, descriptor):
    """Project template tokens only; literal rendered prose is left intact."""
    for token, value in descriptor.tokens.items():
        text = text.replace("{{" + token + "}}", value)
    return text


def _pi_policy_surfaces_from_disk(pi_host):
    plugin = REPO / pi_host.plugin_dir
    shared_hooks = {
        f"hooks/{path.name}" for path in (REPO / "core" / "pysrc").glob("*.py")
    }
    exact_exemptions = (
        set(_PI_OPTIONAL_ARTIFACTS)
        | set(_TASK_2_NON_POLICY_ARTIFACTS)
        | set(_TASK_3_NON_POLICY_ARTIFACTS)
        | set(_TASK_4_NON_POLICY_ARTIFACTS)
        | set(_TASK_5_NON_POLICY_ARTIFACTS)
        | set(_TASK_6_THROUGH_10_NON_POLICY_ARTIFACTS)
        | set(_TASK_11_THROUGH_14_NON_POLICY_ARTIFACTS)
        | set(_MODULE_STRUCTURE_NON_POLICY_ARTIFACTS)
        | set(_ISSUE_370_NON_POLICY_ARTIFACTS)
        | set(_ISSUE_374_NON_POLICY_ARTIFACTS)
        | set(_ISSUE_455_NON_POLICY_ARTIFACTS)
        | set(_ISSUE_464_NON_POLICY_ARTIFACTS)
        | set(_FOOTER_PARITY_NON_POLICY_ARTIFACTS)
        | set(_SIDEBAR_PANEL_NON_POLICY_ARTIFACTS)
        | set(_NATIVE_APPROVAL_NON_POLICY_ARTIFACTS)
        | set(_MAJOR_DELEGATION_NON_POLICY_ARTIFACTS)
        | shared_hooks
        | ({pi_host.catalog} if pi_host.catalog else set())
    )
    actual = {}
    visible = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", pi_host.plugin_dir],
        cwd=REPO,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
    ).stdout.splitlines()
    for repo_relative in sorted(visible):
        path = REPO / repo_relative
        if not path.is_file():
            continue
        rel = path.relative_to(plugin).as_posix()
        if rel in exact_exemptions:
            continue
        actual[rel] = path.read_bytes().decode("utf-8")
    return actual, exact_exemptions


def _assert_pi_policy_matches_core(actual, expected):
    if set(actual) != set(expected):
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        raise AssertionError(f"Pi policy path drift; missing={missing}, extra={extra}")
    pi_host = _descriptors().host_descriptor("pi", str(REPO))
    for rel in sorted(expected):
        rendered = (expected[rel] if rel in {"LICENSE", "THIRD_PARTY_NOTICES.md"}
                    else _materialize_host_tokens_independently(expected[rel], pi_host))
        if actual[rel] != rendered:
            raise AssertionError(f"Pi policy body differs from canonical source: {rel}")


def _host_descriptor_ci_contract_violations(ci):
    """Return missing path-filter, execution, and aggregate-gate requirements."""
    violations = []
    required_filter_paths = (
        "core/hosts.json",
        "core/surface/**",
        "plugins/ca-pi/**",
        "tools/host_descriptors.py",
        "tools/build-surface.py",
        "tools/sync-core.py",
        "tools/build-host-packages.py",
        ".github/scripts/test_host_descriptors.py",
        ".github/workflows/ci.yml",
    )
    filter_match = re.search(
        r"(?ms)^            host-descriptors:\n(?P<body>.*?)(?=^            [a-z][a-z0-9-]*:\n)",
        ci,
    )
    filter_body = filter_match.group("body") if filter_match else ""
    for path in required_filter_paths:
        if f"- '{path}'" not in filter_body:
            violations.append(f"host-descriptors filter missing {path}")

    job_match = re.search(
        r"(?ms)^  host-descriptors:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n)",
        ci,
    )
    job_body = job_match.group("body") if job_match else ""
    if "if: needs.changes.outputs.host-descriptors == 'true'" not in job_body:
        violations.append("host-descriptors job is not scoped to its path output")
    if "run: python .github/scripts/test_host_descriptors.py" not in job_body:
        violations.append("host-descriptors job does not run the complete suite")

    aggregate_match = re.search(
        r"(?ms)^  ci-passed:\n(?P<body>.*)\Z",
        ci,
    )
    aggregate_body = aggregate_match.group("body") if aggregate_match else ""
    if re.search(r"(?m)^      - host-descriptors$", aggregate_body) is None:
        violations.append("ci-passed.needs does not require host-descriptors")
    return violations


class DescriptorContractTest(unittest.TestCase):
    def test_codex_root_contract_uses_native_hook_token_and_legacy_corroboration(self):
        module = _descriptors()
        codex = module.host_descriptor("codex", str(REPO))
        self.assertEqual(codex.tokens["PLUGIN_ROOT"], "${PLUGIN_ROOT}")
        self.assertEqual(codex.root_contract.ordinary_markdown, "relative")
        self.assertEqual(codex.root_contract.hook_token, "${PLUGIN_ROOT}")
        self.assertEqual(
            codex.root_contract.legacy_corroboration,
            "${CLAUDE_PLUGIN_ROOT}",
        )

        mutated = _valid_document()
        codex_document = next(
            host for host in mutated["hosts"] if host["name"] == "codex"
        )
        codex_document["tokens"]["PLUGIN_ROOT"] = "${CLAUDE_PLUGIN_ROOT}"
        with tempfile.TemporaryDirectory() as repo:
            core = Path(repo) / "core"
            core.mkdir()
            (core / "hosts.json").write_text(
                json.dumps(mutated), encoding="utf-8", newline="\n"
            )
            with self.assertRaises(module.DescriptorError):
                module.load_host_descriptors(repo)

    def test_live_experience_catalog_paths_are_host_specific(self):
        module = _descriptors()
        catalogs = {
            host.name: host.catalog
            for host in module.load_host_descriptors(str(REPO))
        }
        self.assertEqual(
            catalogs,
            {
                "claude": None,
                "codex": "skills/INDEX.md",
                "pi": "SKILLS.md",
            },
        )

    def test_pi_decision_0018_oracle_is_exact_versioned_and_descriptor_owned(self):
        module = _descriptors()
        pi = module.host_descriptor("pi", str(REPO))
        fingerprints = dict(pi.package["skill_expansion_fingerprints"])
        self.assertEqual(set(fingerprints), {"1.5.0"})
        self.assertTrue(all(re.fullmatch(r"[a-f0-9]{64}", value) for value in fingerprints.values()))
        doctor_source = (REPO / "plugins/ca-pi/tools/src/doctor.ts").read_text(encoding="utf-8")
        for fingerprint in fingerprints.values():
            self.assertNotIn(fingerprint, doctor_source)

    def test_pi_ac_01_three_governance_hosts_are_data_not_binary_switches(self):
        module = _descriptors()
        hosts = module.load_host_descriptors(str(REPO))
        self.assertEqual([host.name for host in hosts], ["claude", "codex", "pi"])
        self.assertEqual(
            [host.plugin_dir for host in hosts],
            ["plugins/ca", "plugins/ca-codex", "plugins/ca-pi"],
        )
        for path in ("tools/build-surface.py", "tools/sync-core.py"):
            text = (REPO / path).read_text(encoding="utf-8")
            self.assertNotIn('host == "claude"', text)
            self.assertNotIn('host == "codex"', text)
            self.assertNotIn('host == "pi"', text)

    def test_pi_ac_01_descriptor_objects_are_deeply_immutable(self):
        module = _descriptors()
        host = module.host_descriptor("pi", str(REPO))
        with self.assertRaises((AttributeError, TypeError)):
            host.name = "changed"
        with self.assertRaises(TypeError):
            host.tokens["PROJECT_DIR"] = "changed"
        with self.assertRaises(TypeError):
            host.capabilities["statusline"] = True
        with self.assertRaises(TypeError):
            host.tool_classes["rogue"] = "READ"
        with self.assertRaises(TypeError):
            host.permission_policy.surfaces["rogue"] = "read"
        self.assertIsInstance(host.surface_rules[0].exclude, frozenset)

    def test_pi_permission_policy_surfaces_are_exact_and_descriptor_owned(self):
        module = _descriptors()
        hosts = module.load_host_descriptors(str(REPO))
        pi = next(host for host in hosts if host.name == "pi")
        self.assertEqual(
            dict(pi.permission_policy.surfaces),
            {
                "ca-plan": "planning-write",
                "codearbiter_background_bash": "background-launch",
            },
        )
        self.assertEqual(pi.tool_classes["codearbiter_background_bash"], "EXEC")
        self.assertNotIn("ca-plan", pi.tool_classes)
        for host in hosts:
            if host.name != "pi":
                self.assertIsNone(host.permission_policy)
                self.assertNotIn("codearbiter_background_bash", host.tool_classes)

    def test_pi_ac_01_schema_rejects_invalid_documents(self):
        module = _descriptors()
        cases = []

        unknown = _valid_document()
        unknown["hosts"][0]["surprise"] = True
        cases.append(("unknown key", unknown))

        duplicate_name = _valid_document()
        duplicate_name["hosts"][1]["name"] = duplicate_name["hosts"][0]["name"]
        cases.append(("duplicate name", duplicate_name))

        duplicate_path = _valid_document()
        duplicate_path["hosts"][1]["plugin_dir"] = duplicate_path["hosts"][0]["plugin_dir"]
        cases.append(("duplicate path", duplicate_path))

        escaping = _valid_document()
        escaping["hosts"][0]["hooks_dir"] = "../outside"
        cases.append(("escaping path", escaping))

        malformed_command = _valid_document()
        malformed_command["hosts"][0]["command_form"] = "/ca:fixed"
        cases.append(("malformed command template", malformed_command))

        malformed_capability = _valid_document()
        malformed_capability["hosts"][0]["capabilities"]["condition_tags"] = ["ghost"]
        cases.append(("non-boolean capability", malformed_capability))

        noncanonical_tool = _valid_document()
        first_tool = next(iter(noncanonical_tool["hosts"][0]["tool_classes"]))
        noncanonical_tool["hosts"][0]["tool_classes"][first_tool] = "SHELL"
        cases.append(("noncanonical tool class", noncanonical_tool))

        unknown_policy_key = _valid_document()
        unknown_policy_key["hosts"][2]["permission_policy"] = {
            "surfaces": {}, "persistent_grants": True,
        }
        cases.append(("unknown permission policy key", unknown_policy_key))

        unknown_policy_action = _valid_document()
        unknown_policy_action["hosts"][2]["permission_policy"] = {
            "surfaces": {"ca-plan": "always-allow"},
        }
        cases.append(("unknown permission action", unknown_policy_action))

        malformed_policy_name = _valid_document()
        malformed_policy_name["hosts"][2]["permission_policy"] = {
            "surfaces": {"ca-plan\u001b[2J": "planning-write"},
        }
        cases.append(("malformed permission surface name", malformed_policy_name))

        oversized_policy_name = _valid_document()
        oversized_policy_name["hosts"][2]["permission_policy"] = {
            "surfaces": {"a" * 129: "planning-write"},
        }
        cases.append(("oversized permission surface name", oversized_policy_name))

        for label, document in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as repo:
                core = Path(repo) / "core"
                core.mkdir()
                (core / "hosts.json").write_text(
                    json.dumps(document), encoding="utf-8", newline="\n"
                )
                with self.assertRaises(module.DescriptorError):
                    module.load_host_descriptors(repo)

    def test_pi_ac_01_schema_rejects_unknown_or_malformed_condition_tags(self):
        module = _descriptors()
        for token in (
            "{{IF:ghost}}unknown{{END}}",
            "{{IF:Ghost}}case variant{{END}}",
            "{{IF:ghost!}}malformed{{END}}",
            "{{IF:ghost unclosed",
        ):
            with self.subTest(token=token), tempfile.TemporaryDirectory() as repo:
                core = Path(repo) / "core"
                surface = core / "surface"
                surface.mkdir(parents=True)
                (core / "hosts.json").write_text(
                    json.dumps(_valid_document()), encoding="utf-8", newline="\n"
                )
                (surface / "bad.md").write_text(
                    token + "\n", encoding="utf-8", newline="\n"
                )
                with self.assertRaises(module.DescriptorError):
                    module.load_host_descriptors(repo)


class OwnerFactOracleTest(unittest.TestCase):
    def test_owner_argument_hint_follows_entry_and_escapes_table_pipes(self):
        with tempfile.TemporaryDirectory() as tmp:
            surface = Path(tmp)
            (surface / "commands").mkdir()
            (surface / "skills/release").mkdir(parents=True)
            (surface / "commands/release.md").write_text("{{SKILL_ENTRY:release}}\n", encoding="utf-8")
            owner = surface / "skills/release/SKILL.md"
            owner.write_text('---\nargument-hint: "[\\\"title\\\"] | --dry-run"\n---\nBody\n', encoding="utf-8")
            self.assertEqual(_resolve_facts_independently("{{FACT:argument-hint:release}}", surface),
                             '["title"] \\| --dry-run')
            owner.write_text("---\nargument-hint: changed | hint\n---\nBody\n", encoding="utf-8")
            self.assertEqual(_resolve_facts_independently("{{FACT:argument-hint:release}}", surface),
                             "changed \\| hint")
            owner.write_text("---\ndescription: no hint\n---\nBody\n", encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "one argument-hint"):
                _resolve_facts_independently("{{FACT:argument-hint:release}}", surface)

    def test_lens_fact_counts_actual_cards_and_unknown_facts_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            surface = Path(tmp)
            lenses = surface / "skills/tribunal/references/lenses"
            lenses.mkdir(parents=True)
            for name in ("a.md", "b.md", "ignored.txt"):
                (lenses / name).write_text("card", encoding="utf-8")
            self.assertEqual(_resolve_facts_independently("{{FACT:tribunal-lens-count}}", surface), "two")
            (lenses / "c.md").write_text("card", encoding="utf-8")
            self.assertEqual(_resolve_facts_independently("{{FACT:tribunal-lens-count}}", surface), "three")
            with self.assertRaisesRegex(AssertionError, "unknown independent fact"):
                _resolve_facts_independently("{{FACT:unreviewed}}", surface)

    def test_removal_fact_closes_over_exact_declared_policy(self):
        policy = _command_registry_independently(REPO / "core/surface")
        with tempfile.TemporaryDirectory() as tmp:
            surface = Path(tmp)
            registry = surface / "command-routes.json"
            registry.write_text(json.dumps(policy), encoding="utf-8")
            text = _resolve_facts_independently("{{FACT:compatibility-removal-rule}}", surface)
            self.assertIn("approved 3.0.0", text)
            self.assertIn("fresh compatibility evidence", text)
            policy["compatibility"]["removalRequires"]["minimumVersion"]["claude"] = "2.0.0"
            registry.write_text(json.dumps(policy), encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "compatibility declaration changed"):
                _resolve_facts_independently("{{FACT:compatibility-removal-rule}}", surface)


class QuotedOwnerOracleTest(unittest.TestCase):
    """Check the independent oracle without asking production how to quote values."""

    def test_explicit_owner_quotes_are_preserved(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            surface = Path(tmp)
            source = surface / 'commands' / 'commit.md'
            owner = surface / 'skills' / 'commit-gate' / 'SKILL.md'
            owner.parent.mkdir(parents=True)
            for value in ('Fixes issue #612 now', 'true', "'x'", '*alias', '&anchor',
                          '!tag', '- item', '@scope', '%directive', '`literal`', '001', 'null'):
                for add_frontmatter in (False, True):
                    with self.subTest(value=value, add_frontmatter=add_frontmatter):
                        owner.write_text('---\nname: commit-gate\ndescription: '
                                         + json.dumps(value) + '\nargument-hint: '
                                         + json.dumps(value) + '\n---\nBody.\n')
                        rendered = _compose_entry_independently(
                            '{{SKILL_ENTRY:commit-gate}}\n', source, surface,
                            SimpleNamespace(add_skill_frontmatter=add_frontmatter))
                        for key in ('description', 'argument-hint'):
                            self.assertIn(key + ': ' + json.dumps(value) + '\n', rendered)


class GenerationContractTest(unittest.TestCase):
    def test_pi_command_catalog_oracle_preserves_loader_frontmatter_and_metadata(self):
        module = _descriptors()
        descriptors = module.load_host_descriptors(str(REPO))
        pi_host = next(host for host in descriptors if host.name == "pi")
        expected = _independent_expected_surfaces(pi_host, descriptors)
        catalog = json.loads(expected["generated/command-catalog.json"])["commands"].values()
        counts = {
            visibility: sum(item["visibility"] == visibility for item in catalog)
            for visibility in ("core", "advanced", "alias", "internal", "deprecated")
        }
        self.assertEqual(
            counts,
            {"core": 17, "advanced": 9, "alias": 5, "internal": 1, "deprecated": 0},
        )
        init_frontmatter = expected["skills/ca-init/SKILL.md"].split("\n---\n", 1)[0]
        self.assertEqual(
            [line.split(":", 1)[0] for line in init_frontmatter.splitlines()[1:]],
            ["name", "description", "argument-hint"],
        )

        mutated = {
            rel: (REPO / pi_host.plugin_dir / rel).read_bytes().decode("utf-8")
            for rel in expected
        }
        mutated_catalog = json.loads(mutated["generated/command-catalog.json"])
        mutated_catalog["commands"]["add-dep"]["visibility"] = "deprecated"
        mutated["generated/command-catalog.json"] = (
            json.dumps(mutated_catalog, ensure_ascii=False, indent=2) + "\n"
        )
        with self.assertRaisesRegex(AssertionError, "generated/command-catalog.json"):
            _assert_pi_policy_matches_core(mutated, expected)

    def test_plugin_reference_checker_follows_custom_pi_catalog_descriptor_path(self):
        with tempfile.TemporaryDirectory() as repo:
            root = Path(repo)
            (root / ".github/scripts").mkdir(parents=True)
            (root / "tools").mkdir()
            (root / "core").mkdir()
            (root / "plugins/ca-pi/skills/ca-demo").mkdir(parents=True)
            shutil.copy2(REPO / ".github/scripts/check-plugin-refs.py",
                         root / ".github/scripts/check-plugin-refs.py")
            shutil.copy2(REPO / "tools/host_descriptors.py",
                         root / "tools/host_descriptors.py")
            shutil.copy2(REPO / "core/hosts.json", root / "core/hosts.json")
            hosts_path = root / "core/hosts.json"
            document = json.loads(hosts_path.read_text(encoding="utf-8"))
            pi = next(host for host in document["hosts"] if host["name"] == "pi")
            pi["surface"]["catalog"] = "docs/ENTRY-CATALOG.md"
            hosts_path.write_text(
                json.dumps(document), encoding="utf-8", newline="\n"
            )
            (root / "plugins/ca-pi/skills/ca-demo/SKILL.md").write_text(
                "# demo\n", encoding="utf-8", newline="\n"
            )
            (root / "plugins/ca-pi/docs").mkdir()
            (root / "plugins/ca-pi/docs/ENTRY-CATALOG.md").write_text(
                "# Skills\n\nca-demo\n", encoding="utf-8", newline="\n"
            )
            (root / "plugins/ca-pi/COMMANDS.md").write_text(
                "# Commands\n\n/ca-demo\n", encoding="utf-8", newline="\n"
            )

            result = subprocess.run(
                [sys.executable, str(root / ".github/scripts/check-plugin-refs.py"),
                 "ca-pi"],
                cwd=root,
                text=True,
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pi_ac_02_generation_is_clean_on_second_run(self):
        _run_generator("tools/build-surface.py")
        _run_generator("tools/sync-core.py")
        first = _snapshot_generated_trees()
        self.assertTrue(
            any(path.startswith("plugins/ca-pi/") for path in first),
            "generators did not create the Pi target",
        )
        surface_out = _run_generator("tools/build-surface.py")
        core_out = _run_generator("tools/sync-core.py")
        self.assertEqual(_snapshot_generated_trees(), first)
        self.assertIn("0 file(s) changed", surface_out)
        self.assertIn("0 file(s) written", core_out)

    def test_pi_ac_03_shared_python_is_byte_identical_for_every_host(self):
        module = _descriptors()
        sources = sorted((REPO / "core" / "pysrc").glob("*.py"))
        self.assertTrue(sources)
        for host in module.load_host_descriptors(str(REPO)):
            for source in sources:
                if source.name == "_host.py":
                    continue
                target = REPO / host.hooks_dir / source.name
                self.assertTrue(target.is_file(), target)
                self.assertEqual(target.read_bytes(), source.read_bytes(), target)

    def test_pi_ac_04_charters_are_canonical_and_claude_bytes_are_unchanged(self):
        module = _descriptors()
        descriptors = module.load_host_descriptors(str(REPO))
        claude_host = next(item for item in descriptors if item.name == "claude")
        pi_host = next(item for item in descriptors if item.name == "pi")
        canonical = REPO / "core" / "surface" / "agents"
        claude = REPO / claude_host.plugin_dir / "agents"
        pi = REPO / pi_host.plugin_dir / "agents"
        source_names = sorted(p.name for p in canonical.glob("*.md"))

        def host_names(host):
            # A charter may be scoped to some hosts by a declared agents/ exclusion.
            excluded = {
                rel.split("/", 1)[1] for rule in host.surface_rules
                if rule.source_prefix == "agents/" for rel in rule.exclude
            }
            return sorted(set(source_names) - excluded)

        self.assertEqual(host_names(claude_host), sorted(p.name for p in claude.glob("*.md")))
        self.assertEqual(host_names(pi_host), sorted(p.name for p in pi.glob("*.md")))
        self.assertIn("authority-reviewer.md", host_names(claude_host))
        self.assertNotIn("authority-reviewer.md", host_names(pi_host))
        source_names = host_names(claude_host)
        expected = _independent_expected_surfaces(claude_host, descriptors)
        for name in source_names:
            text = expected[f"agents/{name}"]
            for token, value in claude_host.tokens.items():
                text = text.replace("{{" + token + "}}", value)
            self.assertEqual(text.encode("utf-8"), (claude / name).read_bytes())

    def test_pi_notices_match_owning_bytes_and_are_not_exemptions(self):
        descriptors = _descriptors().load_host_descriptors(str(REPO))
        pi_host = next(item for item in descriptors if item.name == "pi")
        expected = _independent_expected_surfaces(pi_host, descriptors)
        actual, exemptions = _pi_policy_surfaces_from_disk(pi_host)
        _assert_pi_policy_matches_core(actual, expected)
        for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            self.assertNotIn(notice, exemptions)
            self.assertEqual(expected[notice], (REPO / notice).read_bytes().decode("utf-8"))
            for mutation in ("missing", "altered"):
                changed = dict(actual)
                if mutation == "missing":
                    del changed[notice]
                else:
                    changed[notice] += "Changed package notice.\n"
                with self.subTest(notice=notice, mutation=mutation):
                    with self.assertRaisesRegex(AssertionError, re.escape(notice)):
                        _assert_pi_policy_matches_core(changed, expected)

    def test_pi_ac_04_literal_root_prose_is_not_a_path_token(self):
        """Raw rendered bytes keep literal root prose and reject unresolved tokens."""
        expected = {
            "includes/helper-invocation.md": (
                "The literal spelling <plugin-root> is explanatory.\n"
                "Execute {{PLUGIN_ROOT}}/hooks/taskwrite.py.\n"
            ),
            "includes/pi-host-notes.md": (
                "The literal spelling <plugin-root> is explanatory.\n"
                "Project path: {{PROJECT_DIR}}/data.\n"
            ),
        }
        actual = {
            "includes/helper-invocation.md": (
                "The literal spelling <plugin-root> is explanatory.\n"
                "Execute <plugin-root>/hooks/taskwrite.py.\n"
            ),
            "includes/pi-host-notes.md": (
                "The literal spelling <plugin-root> is explanatory.\n"
                "Project path: <project-root>/data.\n"
            ),
        }
        _assert_pi_policy_matches_core(actual, expected)
        unresolved = dict(actual)
        unresolved["includes/helper-invocation.md"] = (
            "The literal spelling <plugin-root> is explanatory.\n"
            "Execute {{PLUGIN_ROOT}}/hooks/taskwrite.py.\n"
        )
        with self.assertRaisesRegex(AssertionError, "includes/helper-invocation.md"):
            _assert_pi_policy_matches_core(unresolved, expected)

    def test_pi_ac_04_pi_governance_bodies_are_generated_only(self):
        module = _descriptors()
        descriptors = module.load_host_descriptors(str(REPO))
        pi_host = next(item for item in descriptors if item.name == "pi")
        expected = _independent_expected_surfaces(pi_host, descriptors)
        actual, exemptions = _pi_policy_surfaces_from_disk(pi_host)
        _assert_pi_policy_matches_core(actual, expected)
        self.assertNotIn("tools/rogue.js", exemptions)
        self.assertNotIn("dist/rogue.js", exemptions)

    def test_pi_ac_04_exact_task_2_through_14_non_policy_files_are_the_only_new_exemptions(self):
        module = _descriptors()
        descriptors = module.load_host_descriptors(str(REPO))
        pi_host = next(item for item in descriptors if item.name == "pi")
        expected = _independent_expected_surfaces(pi_host, descriptors)
        actual, exemptions = _pi_policy_surfaces_from_disk(pi_host)
        _assert_pi_policy_matches_core(actual, expected)
        for rel in (_TASK_2_NON_POLICY_ARTIFACTS | _TASK_3_NON_POLICY_ARTIFACTS
                    | _TASK_4_NON_POLICY_ARTIFACTS | _TASK_5_NON_POLICY_ARTIFACTS
                    | _TASK_6_THROUGH_10_NON_POLICY_ARTIFACTS | _TASK_11_THROUGH_14_NON_POLICY_ARTIFACTS
                    | _ISSUE_370_NON_POLICY_ARTIFACTS | _ISSUE_374_NON_POLICY_ARTIFACTS
                    | _MAJOR_DELEGATION_NON_POLICY_ARTIFACTS):
            with self.subTest(rel=rel):
                self.assertIn(rel, exemptions)
        self.assertFalse(any(item.startswith("tools/") and item.endswith("/**") for item in exemptions))
        self.assertFalse(any(item.startswith("extensions/") and item.endswith("/**") for item in exemptions))

    def test_pi_ac_04_unlisted_tools_and_governance_mutations_fail_closed(self):
        module = _descriptors()
        descriptors = module.load_host_descriptors(str(REPO))
        pi_host = next(item for item in descriptors if item.name == "pi")
        expected = _independent_expected_surfaces(pi_host, descriptors)
        actual, exemptions = _pi_policy_surfaces_from_disk(pi_host)
        for rogue in ("tools/rogue.js", "tools/rogue.ts", "tools/rogue.md"):
            with self.subTest(rogue=rogue):
                self.assertNotIn(rogue, exemptions)
                mutated = copy.deepcopy(actual)
                mutated[rogue] = "non-policy-looking payload\n"
                with self.assertRaisesRegex(AssertionError, re.escape(rogue)):
                    _assert_pi_policy_matches_core(mutated, expected)
        governance = "unlisted/handwritten-policy.md"
        mutated = copy.deepcopy(actual)
        mutated[governance] = "H-99 blocks all mutations. Reviewer policy: BLOCK.\n"
        with self.assertRaisesRegex(AssertionError, re.escape(governance)):
            _assert_pi_policy_matches_core(mutated, expected)

    def test_descriptor_suite_is_a_required_path_scoped_ci_job(self):
        ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertEqual(_host_descriptor_ci_contract_violations(ci), [])
        for needle, replacement in (
            ("              - 'core/hosts.json'\n", ""),
            ("              - 'tools/host_descriptors.py'\n", ""),
            (
                "              - 'tools/sync-core.py'\n"
                "              - 'tools/build-host-packages.py'\n",
                "              - 'tools/sync-core.py'\n",
            ),
            ("        run: python .github/scripts/test_host_descriptors.py\n", ""),
            ("      - host-descriptors\n", ""),
        ):
            with self.subTest(needle=needle):
                mutated = ci.replace(needle, replacement, 1)
                self.assertTrue(
                    _host_descriptor_ci_contract_violations(mutated),
                    f"CI mutation unexpectedly escaped: {needle.strip()}",
                )

    def test_pi_ac_04_independent_oracle_rejects_hardcoded_pi_governance(self):
        module = _descriptors()
        descriptors = module.load_host_descriptors(str(REPO))
        pi_host = next(item for item in descriptors if item.name == "pi")
        expected = _independent_expected_surfaces(pi_host, descriptors)
        actual, _ = _pi_policy_surfaces_from_disk(pi_host)
        mutated = copy.deepcopy(actual)
        target = "skills/ca-commit/SKILL.md"
        mutated[target] += "\nPi-only hardcoded governance paragraph.\n"
        with self.assertRaisesRegex(AssertionError, re.escape(target)):
            _assert_pi_policy_matches_core(mutated, expected)



class AdapterVersionIdentityTest(unittest.TestCase):
    def test_packaged_adapter_versions_match_manifests(self):
        # Manifest identity and the matching-only root validator must advance
        # together. Read literals without importing or executing adapter code.
        pairs = (
            ("core/pysrc/hostapi.py", "Host", "plugins/ca/.claude-plugin/plugin.json"),
            ("plugins/ca/hooks/_host.py", "ClaudeHost", "plugins/ca/.claude-plugin/plugin.json"),
            ("plugins/ca-codex/hooks/_host.py", "CodexHost", "plugins/ca-codex/.codex-plugin/plugin.json"),
            ("plugins/ca-codex/hooks/_host.py", "CodexHost", "plugins/ca-codex/package.json"),
            ("plugins/ca-pi/hooks/_host.py", "PiHost", "plugins/ca-pi/package.json"),
        )
        for source_path, class_name, manifest_path in pairs:
            with self.subTest(source=source_path, manifest=manifest_path):
                module = ast.parse((REPO / source_path).read_text(encoding="utf-8"))
                classes = [node for node in module.body
                           if isinstance(node, ast.ClassDef) and node.name == class_name]
                self.assertEqual(len(classes), 1)
                assignments = [node.value for node in classes[0].body
                               if isinstance(node, ast.Assign)
                               and any(isinstance(target, ast.Name) and target.id == "adapter_version"
                                       for target in node.targets)]
                self.assertEqual(len(assignments), 1)
                self.assertIsInstance(assignments[0], ast.Constant)
                declared = assignments[0].value
                expected = json.loads((REPO / manifest_path).read_text(encoding="utf-8"))["version"]
                self.assertIsInstance(declared, str)
                self.assertEqual(declared, expected,
                                 "Update adapter identity with its manifest; never weaken root validation")


if __name__ == "__main__":
    unittest.main(verbosity=2)
