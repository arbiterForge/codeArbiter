"""Closed compatibility declaration and independent retirement checks.

Validating the declaration never authorizes removing a route. Named user approval
and fresh publication evidence remain separate requirements for a future change.
"""
import re
from typing import NamedTuple

_REMOVAL_POLICY = {
    "minimumVersion": {"claude": "3.0.0", "codex": "1.0.0", "pi": "1.0.0"},
    "decision": "separately-approved-named-removal",
    "evidence": "fresh-exact-confirmed-non-draft-release",
}

# Frozen by RA-11. Historical, individually approved command retirements are
# not permissions to remove any of these five aliases.
_ALIASES = {
    "cleanup": "pr --cleanup",
    "context-check": "status drift",
    "create-context": "init --brownfield",
    "decompose": "init --greenfield",
    "watch": "pr --watch",
}
_CLOCKS = {
    "claude": ("2.16.0", "2.17.0"),
    "codex": ("0.8.0", "0.9.0"),
    "pi": ("0.9.0", "0.10.0"),
}


class ReleaseIdentity(NamedTuple):
    target: str
    tag: str
    tag_object: str
    tag_commit: str
    release_id: int


class RetirementDecision(NamedTuple):
    """Binding supplied only by a separately reviewed, accepted product decision."""
    route: str
    decision_blob: str
    decision_sha256: str
    versions: tuple[tuple[str, str], ...]
    publications: tuple[ReleaseIdentity, ...]


# No approved decision covers the remaining aliases. Neither a candidate
# declaration nor the publication observer is an approval source.
APPROVED_RETIREMENTS: tuple[RetirementDecision, ...] = ()


def validate_removal_policy(value):
    if not isinstance(value, dict) or value != _REMOVAL_POLICY:
        raise ValueError("compatibility.removalRequires must declare the supported version floors, "
                         "separately approved named removal and fresh exact non-draft release evidence")
    return value


def removal_policy_text(value):
    policy = validate_removal_policy(value)
    floors = policy["minimumVersion"]
    return (
        f"ca retains these routes through every 2.x release, with no removal before a separately "
        f"approved {floors['claude']}. ca-codex and ca-pi retain them through every later 0.x release, "
        f"with no removal before a separately approved {floors['codex']} and {floors['pi']} respectively. "
        "Passing a version floor never authorizes removal: removal needs a new governed decision "
        "naming the affected route and fresh compatibility evidence for the exact confirmed "
        "non-draft release. This declaration does not approve a removal or infer publication "
        "from a version, tag or draft."
    )


def retirement_routes(registry, *, historical=False):
    """Find actual removals, refusing a rewritten clock or disguised alias loss."""
    if (not isinstance(registry, dict) or type(registry.get("schemaVersion")) is not int
            or registry["schemaVersion"] != 1):
        raise ValueError("unknown command registry schema for retirement")
    policy = registry.get("compatibility")
    if (not isinstance(policy, dict) or set(policy) != {"clockStarts", "removalRequires", "targets"}
            or policy.get("clockStarts") != "confirmed-non-draft-github-release"):
        raise ValueError("unrecognized compatibility clock")
    # The real first-containing tags predate the structured declaration.
    # Only their exact historical fields are recognized, and only in Git.
    legacy = historical and policy.get("removalRequires") == "separately-approved-major"
    if not legacy:
        validate_removal_policy(policy.get("removalRequires"))
    targets = {}
    for target, (baseline, first) in _CLOCKS.items():
        entry = {"publishedWithoutMetadata": baseline, "firstContainingRelease": first}
        if legacy:
            entry.update(retainThrough="2.x" if target == "claude" else "0.x",
                         earliestRemoval=_REMOVAL_POLICY["minimumVersion"][target])
        targets[target] = entry
    if policy.get("targets") != targets:
        raise ValueError("compatibility clock differs from the first-containing releases")

    commands = registry.get("commands")
    if not isinstance(commands, dict):
        raise ValueError("missing command inventory for retirement")
    removed = []
    for route, replacement in _ALIASES.items():
        canonical, mode = replacement.split()
        owner = commands.get(canonical)
        if not isinstance(owner, dict) or owner.get("canonical") != canonical:
            raise ValueError(f"{route}: missing canonical owner")
        routes = owner.get("legacyRoutes")
        modes = owner.get("modes", [])
        if not isinstance(routes, list) or not isinstance(modes, list):
            raise ValueError(f"{route}: invalid canonical routing")
        if route not in commands:
            if historical or route in routes:
                raise ValueError(f"{route}: missing declared alias")
            removed.append(route)
            continue
        entry = commands[route]
        if (not isinstance(entry, dict) or entry.get("visibility") != "alias"
                or entry.get("canonical") != canonical or entry.get("replacement") != replacement
                or routes.count(route) != 1 or modes.count(mode) != 1):
            raise ValueError(f"{route}: compatibility alias or replacement changed")
    return tuple(removed)


def validate_migration_notice(route, text):
    """The original tagged wrapper must have advertised this exact migration."""
    start = "<!-- catalog-compatibility-notice:start -->"
    end = "<!-- catalog-compatibility-notice:end -->"
    canonical, mode = _ALIASES[route].split()
    expected = f"Prefer `{{{{CMD:{canonical}}}}} {mode}`"
    if (text.count(start) != 1 or text.count(end) != 1
            or expected not in text[text.index(start) + len(start):text.index(end)]):
        raise ValueError(f"{route}: missing or mismatched tagged migration notice")


def retirement_decisions(routes, versions, decisions):
    """One accepted decision per changed route, scoped to all affected payloads."""
    if (not isinstance(decisions, tuple)
            or any(not isinstance(item, RetirementDecision) for item in decisions)):
        raise ValueError("invalid removal decision inventory")
    approved = []
    for route in routes:
        matches = [decision for decision in decisions if decision.route == route]
        if len(matches) != 1:
            raise ValueError(f"{route}: requires one separately approved named removal decision")
        decision = matches[0]
        if (not isinstance(decision.decision_blob, str)
                or not re.fullmatch("[a-f0-9]{40}", decision.decision_blob)
                or not isinstance(decision.decision_sha256, str)
                or not re.fullmatch("[a-f0-9]{64}", decision.decision_sha256)
                or decision.versions != tuple(sorted(versions.items()))
                or not isinstance(decision.publications, tuple)
                or len(decision.publications) != len(_CLOCKS)
                or any(not isinstance(row, ReleaseIdentity) or type(row.release_id) is not int
                       for row in decision.publications)):
            raise ValueError(f"{route}: invalid or mismatched removal decision")
        for target, floor in _REMOVAL_POLICY["minimumVersion"].items():
            # Both versions have already passed strict release parsing.
            if tuple(map(int, versions[target].split("."))) < tuple(map(int, floor.split("."))):
                raise ValueError(f"{route}: {target} is below its removal floor {floor}")
        approved.append(decision)
    return tuple(approved)
