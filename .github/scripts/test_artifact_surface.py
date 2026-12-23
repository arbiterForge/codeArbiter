#!/usr/bin/env python3
"""Artifact-engine public-surface and startup-context closure checks."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
INVENTORY_PATH = ROOT / "docs" / "artifacts" / "consumer-inventory.json"
POLICY_BASELINE_REVISION = "4c1fe026d2eb26ea842308d312f7f1250d835a51"
POLICY_STARTUP_FIXTURES = (
    "core/surface/arbiter.md",
    "core/pysrc/session-start.py",
)
# Historical artifact-policy baseline is immutable. PR843 separately reviewed
# the resident routing body; PR872 reviewed initialized-state parsing and bounded
# context-coverage notices. PR983 aligns resident sprint guidance with assistive
# execution. The 2026-10-23 command removal drops the /btw and /commands
# references from both. The context-and-decomposition conversion gives HTML-knowledge
# repositories a one-line pointer instead of a Markdown coverage count. The
# persona routing fix routes arbiter §7 to the override procedure and drops the
# hook-owned mode-transition logging order from §3. The persona context trim
# removes rules restated from safety-core or SPRINT.md, keeping the sprint
# bullet's "artifact state adds no permission gate" clause. Keep current
# content pins separate from the historical pilot.
# Dormant repositories return before local mode settlement. The global statusline repair remains available.
STARTUP_CONTENT_SHA256 = {
    "core/surface/arbiter.md": "1d6573386db5443a7d905e792ee72608d39569ff470c8bf6635b7d0c691b94a4",
    "core/pysrc/session-start.py": "987fffaa1a14b09f821c5cd47f5df317e966521d5578b51cdaa0e0074080b665",
}

# HW-14/HOST-D01 explicitly reviewed these two comment corrections and the
# bounded recovery presentation seam. Preserve the previous full-content pin:
# only byte-exact accepted changes are normalized for its comparison.
_REVIEWED_STARTUP_REPLACEMENTS = (
    # Exact detached-launch delta reviewed in commit6d8; keep the full historical pin.
    (b'    """Default spawner: launch `<python> -B <plugin>/hooks/update-refresh.py` fully\n', b'    """Default spawner: launch `<python> <plugin>/hooks/update-refresh.py` fully\n'),
    (b'    return subprocess.Popen([sys.executable, "-B", script], **kw)\n', b'    return subprocess.Popen([sys.executable, script], **kw)\n'),
    (b'# The active startup path owns setup and a state briefing. Mode cleanup and\n# healing an already host-owned global statusline pin precede activation; an\n# absent activation flag therefore does not imply zero maintenance effects.\n# Enabled startup may install Git enforcement and spawn bounded fetch/update\n# work. The explicit-root init --check --passive path is the inspection boundary.\n# Persona delivery belongs to prompt-submit.py on each applicable turn, rather\n# than SessionStart. Recovery scans read only the existing Git-common ledger;\n# a separate optional per-session marker remembers notices emitted by this hook.\n#\n', b'# Detects an arbiter-enabled repo and injects the orchestrator persona + startup\n# state into context. A plugin has no CLAUDE.md to load an always-on persona, so\n# the SessionStart hook does it: in a repo whose `.codearbiter/CONTEXT.md`\n# frontmatter sets `arbiter: enabled`, this prints ORCHESTRATOR.md (+ live state)\n# to stdout, which Claude Code adds to context.\n#\n'),
    (b'# After the narrow maintenance above, the activation flag gates project startup.\n', b'# In any repo WITHOUT the flag, the hook exits silently (dormant) \xe2\x80\x94 the plugin\n# can be installed globally and stays out of the way everywhere else.\n'),
    (b'    # This notice never performs a target effect or repairs the recovery store.\n    if host.name != "pi":\n        # Pi owns typed snapshot/UI/prompt delivery and its current-lease dedup.\n        try:\n            import _workflowrecoverylib\n            recovery_notice = _workflowrecoverylib.presentation(root, session_id)\n            if recovery_notice["text"]:\n                print(recovery_notice["text"], flush=True)\n                _workflowrecoverylib.record_notice_emitted(root, session_id, recovery_notice["fingerprint"])\n        except Exception:  # An optional notice cannot disable normal startup.\n            print("codeArbiter: workflow recovery notice unavailable; independent authorized work continues.")\n\n', b''),
)


def reviewed_startup_bytes(path: str, content: bytes) -> bytes:
    if path != "core/pysrc/session-start.py":
        return content
    for accepted, previous in _REVIEWED_STARTUP_REPLACEMENTS:
        if content.count(accepted) != 1:
            raise AssertionError("startup accepted recovery delta differs from reviewed bytes")
        content = content.replace(accepted, previous, 1)
    return content


HISTORICAL_ATTESTATION_GUIDANCE_PATHS = (
    "core/surface/includes/artifacts-attestation.md",
    "plugins/ca/includes/artifacts-attestation.md",
    "plugins/ca-codex/includes/artifacts-attestation.md",
    "plugins/ca-pi/includes/artifacts-attestation.md",
)


def load_inventory() -> dict:
    with INVENTORY_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def git_bytes(revision: str, path: str) -> bytes:
    result = subprocess.run(
        ["git", "show", f"{revision}:{path}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.decode(errors="replace"))
    return result.stdout


def tree_names(revision: str, path: str, suffix: str) -> list[str]:
    result = subprocess.run(
        ["git", "ls-tree", "--name-only", f"{revision}:{path}"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return sorted(
            pathlib.PurePosixPath(item).stem
        for item in result.stdout.splitlines()
        if item.endswith(suffix) and pathlib.PurePosixPath(item).name != "INDEX.md"
    )


def persistent_tool_names(text: str) -> list[str]:
    return sorted(
        set(re.findall(r'name:\s*["\'](codearbiter_[a-z0-9_]+)["\']', text))
    )


def surface_at_revision(revision: str | None = None) -> dict[str, list[str]]:
    if revision:
        routes = json.loads(
            git_bytes(revision, "core/surface/command-routes.json").decode()
        )
        agents = tree_names(revision, "core/surface/agents", ".md")
        skills = sorted(
            pathlib.PurePosixPath(item).name
            for item in subprocess.check_output(
                [
                    "git",
                    "ls-tree",
                    "-d",
                    "--name-only",
                    f"{revision}:core/surface/skills",
                ],
                cwd=ROOT,
                text=True,
            ).splitlines()
        )
        pi_paths = subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", revision, "plugins/ca-pi/tools/src"],
            cwd=ROOT,
            text=True,
        ).splitlines()
        pi_source_paths = [path for path in pi_paths if path.endswith(".ts")]
        pi_sources = "\n".join(
            git_bytes(revision, path).decode() for path in pi_source_paths
        )
    else:
        routes = json.loads(
            (ROOT / "core" / "surface" / "command-routes.json").read_text(
                encoding="utf-8"
            )
        )
        agents = sorted(
            path.stem
            for path in (ROOT / "core" / "surface" / "agents").glob("*.md")
            if path.name != "INDEX.md"
        )
        skills = sorted(
            path.name
            for path in (ROOT / "core" / "surface" / "skills").iterdir()
            if path.is_dir()
        )
        pi_sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(
                (ROOT / "plugins" / "ca-pi" / "tools" / "src").rglob("*.ts")
            )
        )
    return {
        "commands": sorted(routes["commands"]),
        "agents": agents,
        "top_level_skills": skills,
        "persistent_tools": persistent_tool_names(pi_sources),
    }


def surface_delta(expected: dict[str, list[str]], actual: dict[str, list[str]]) -> list[str]:
    findings: list[str] = []
    for category in sorted(expected):
        wanted = set(expected[category])
        found = set(actual.get(category, []))
        for name in sorted(found - wanted):
            findings.append(f"added {category}: {name}")
        for name in sorted(wanted - found):
            findings.append(f"removed {category}: {name}")
    return findings


def surface_digest(surface: dict[str, list[str]]) -> str:
    encoded = json.dumps(surface, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def eager_markers(text: str, forbidden: list[str]) -> list[str]:
    lowered = text.lower()
    return sorted(marker for marker in forbidden if marker.lower() in lowered)


def reviewed_surface(baseline: dict) -> dict[str, list[str]]:
    """Apply explicit reviewed deltas without rewriting the historical baseline."""
    surface = {key: list(value) for key, value in baseline["registrations"].items()}
    for addition in baseline.get("reviewed_additions", []):
        surface[addition["category"]] = sorted(surface[addition["category"]] + [addition["name"]])
    for removal in baseline.get("reviewed_removals", []):
        surface[removal["category"]].remove(removal["name"])
    return surface


class ArtifactSurfaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = load_inventory()
        self.baseline = self.inventory["public_surface_baseline"]
        self.reviewed = reviewed_surface(self.baseline)

    def test_no_added_discovery(self) -> None:
        self.assertEqual(self.inventory["baseline_revision"], POLICY_BASELINE_REVISION)
        historical = surface_at_revision(POLICY_BASELINE_REVISION)
        self.assertEqual(self.baseline["registrations"], historical)
        self.assertEqual(
            surface_digest(historical),
            self.baseline["registration_sha256"],
        )
        self.assertEqual(
            surface_delta(self.reviewed, surface_at_revision()),
            [],
        )

    def test_reviewed_additions_are_named_and_justified(self) -> None:
        additions = self.baseline.get("reviewed_additions", [])
        self.assertEqual(
            [(item["category"], item["name"]) for item in additions],
            [("agents", "authority-reviewer")],
        )
        for item in additions:
            self.assertEqual(
                set(item), {"category", "name", "hosts", "invocation", "rationale", "approved_by"}
            )
            self.assertTrue(all(isinstance(item[key], (str, list)) and item[key] for key in item))

    def test_reviewed_removals_are_exact_and_attributed(self) -> None:
        removals = self.baseline.get("reviewed_removals", [])
        self.assertEqual([(r["category"], r["name"]) for r in removals],
                         [("commands", "new-skill"), ("top_level_skills", "skill-author"),
                          ("commands", "btw"), ("commands", "commands"),
                          ("commands", "metrics"), ("commands", "preview")])
        for row in removals:
            self.assertEqual(set(row), {"category", "name", "rationale", "approved_by"})
            self.assertTrue(all(isinstance(v, str) and v for v in row.values()))
            self.assertIn("Explicit maintainer instruction", row["approved_by"])
        for row in removals[:2]:
            self.assertIn("2026-09-25, PR #854", row["approved_by"])
        for row in removals[2:]:
            self.assertIn("2026-10-23", row["approved_by"])

    def test_retired_registration_cannot_silently_return(self) -> None:
        for category, name in (("commands", "new-skill"), ("top_level_skills", "skill-author")):
            with self.subTest(category=category):
                candidate = surface_at_revision()
                candidate[category].append(name)
                self.assertEqual(surface_delta(self.reviewed, candidate),
                                 [f"added {category}: {name}"])

    def test_other_registration_removal_still_fails(self) -> None:
        for category, name in (("commands", "commit"), ("top_level_skills", "tdd")):
            with self.subTest(category=category):
                candidate = surface_at_revision()
                candidate[category].remove(name)
                self.assertEqual(surface_delta(self.reviewed, candidate),
                                 [f"removed {category}: {name}"])

    def test_pi_prompt_approval_is_explicitly_unsupported(self) -> None:
        warning = (
            "Pi 1.0.0 exposes an `input`\n"
            "event, but codeArbiter has no Pi-native authority adapter. Under Pi do not arm this\n"
            "adapter"
        )
        for relative in HISTORICAL_ATTESTATION_GUIDANCE_PATHS:
            text = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn(warning, text, relative)

    def test_authority_guidance_names_the_codex_only_production_seam(self) -> None:
        for relative in HISTORICAL_ATTESTATION_GUIDANCE_PATHS:
            text = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("Verification and review authority below is supported on Codex and Claude Code", text, relative)
            self.assertNotIn("Codex-only", text, relative)
            self.assertNotIn("corroborated exit 0", text, relative)
        host_notes = (ROOT / "core/surface/includes/codex-host-notes.md").read_text(encoding="utf-8")
        self.assertIn("`verify` command shown in `artifacts-attestation.md`", host_notes)
        self.assertNotIn("wrapper command returned by the", host_notes)

    def test_policy_baseline_is_in_candidate_history(self) -> None:
        result = subprocess.run(
            [
                "git",
                "merge-base",
                "--is-ancestor",
                POLICY_BASELINE_REVISION,
                "HEAD",
            ],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            "policy baseline must be reachable from the candidate history",
        )

    def test_added_spec_command_is_named(self) -> None:
        candidate = surface_at_revision()
        candidate["commands"] = sorted(candidate["commands"] + ["spec"])
        self.assertEqual(
            surface_delta(self.reviewed, candidate),
            ["added commands: spec"],
        )

    def test_added_persistent_artifact_tool_is_named(self) -> None:
        candidate = surface_at_revision()
        candidate["persistent_tools"] = sorted(
            candidate["persistent_tools"] + ["codearbiter_artifact"]
        )
        self.assertEqual(
            surface_delta(self.reviewed, candidate),
            ["added persistent_tools: codearbiter_artifact"],
        )

    def test_nested_persistent_tool_source_is_discovered(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            nested = root / "nested" / "registration.ts"
            nested.parent.mkdir()
            nested.write_text('name: "codearbiter_artifact"', encoding="utf-8")
            sources = "\n".join(
                path.read_text(encoding="utf-8")
                for path in sorted(root.rglob("*.ts"))
            )
            self.assertEqual(persistent_tool_names(sources), ["codearbiter_artifact"])

    def test_startup_fixtures_match_baseline(self) -> None:
        self.assertEqual(
            tuple(item["path"] for item in self.baseline["startup_fixtures"]),
            POLICY_STARTUP_FIXTURES,
        )
        for fixture in self.baseline["startup_fixtures"]:
            path = ROOT / fixture["path"]
            historical_digest = hashlib.sha256(
                git_bytes(POLICY_BASELINE_REVISION, fixture["path"])
            ).hexdigest()
            self.assertEqual(fixture["sha256"], historical_digest, fixture["path"])
            digest = hashlib.sha256(reviewed_startup_bytes(fixture["path"], path.read_bytes())).hexdigest()
            expected_digest = STARTUP_CONTENT_SHA256.get(fixture["path"], fixture["sha256"])
            self.assertEqual(digest, expected_digest, fixture["path"])

    def test_reviewed_startup_digest_is_narrow_and_history_independent(self) -> None:
        # A golden content digest survives a squash merge; a feature-branch
        # commit object or ancestry requirement would not. Historical baseline
        # provenance is still checked separately by test_startup_fixtures_match_baseline.
        self.assertEqual(set(STARTUP_CONTENT_SHA256), set(POLICY_STARTUP_FIXTURES))
        for path, expected in STARTUP_CONTENT_SHA256.items():
            self.assertIn(path, POLICY_STARTUP_FIXTURES)
            self.assertRegex(expected, r"^[0-9a-f]{64}$")
            self.assertEqual(hashlib.sha256(reviewed_startup_bytes(path, (ROOT / path).read_bytes())).hexdigest(), expected)

    def test_reviewed_startup_content_still_rejects_drift_and_eager_schema(self) -> None:
        for path, expected in STARTUP_CONTENT_SHA256.items():
            approved = reviewed_startup_bytes(path, (ROOT / path).read_bytes())
            self.assertEqual(hashlib.sha256(approved).hexdigest(), expected)
            self.assertNotEqual(hashlib.sha256(approved + b"\n").hexdigest(), expected)
            forbidden = self.baseline["forbidden_startup_markers"]
            self.assertTrue(forbidden)
            seeded = approved.decode() + "\n" + forbidden[0] + "\n"
            self.assertTrue(eager_markers(seeded, forbidden))

    def test_recovery_startup_delta_rejects_changed_effect_missing_and_duplicate_blocks(self) -> None:
        path = "core/pysrc/session-start.py"
        content = (ROOT / path).read_bytes()
        notice = _REVIEWED_STARTUP_REPLACEMENTS[-1][0]
        self.assertIn(b'_workflowrecoverylib.presentation(root, session_id)', notice)
        self.assertIn(b'if host.name != "pi":', notice)
        self.assertLess(notice.index(b'print(recovery_notice["text"]'),
                        notice.index(b'_workflowrecoverylib.record_notice_emitted('))
        for altered in (content.replace(b'_workflowrecoverylib.presentation(root, session_id)',
                                        b'_workflowrecoverylib.repair(root, session_id)'),
                        content.replace(notice, b''), content + notice):
            with self.subTest(length=len(altered)), self.assertRaisesRegex(AssertionError, "reviewed bytes"):
                reviewed_startup_bytes(path, altered)
        # Changes outside the exact additions still fail the retained full pin.
        drift = content.replace(b'def main():', b'def main():  # changed')
        self.assertNotEqual(content, drift)
        self.assertNotEqual(hashlib.sha256(reviewed_startup_bytes(path, drift)).hexdigest(),
                            STARTUP_CONTENT_SHA256[path])

    def test_detached_update_review_is_exact_and_keeps_startup_pin(self) -> None:
        path = "core/pysrc/session-start.py"
        content = (ROOT / path).read_bytes()
        accepted = b'    return subprocess.Popen([sys.executable, "-B", script], **kw)\n'
        previous = b'    return subprocess.Popen([sys.executable, script], **kw)\n'
        self.assertEqual(content.count(accepted), 1)
        self.assertEqual(hashlib.sha256(reviewed_startup_bytes(path, content)).hexdigest(),
                         STARTUP_CONTENT_SHA256[path])
        for altered in (content.replace(accepted, previous),
                        content.replace(accepted, accepted.replace(b'"-B"', b'"-I"')),
                        content + accepted):
            with self.subTest(length=len(altered)), self.assertRaisesRegex(AssertionError, "reviewed bytes"):
                reviewed_startup_bytes(path, altered)

    def test_startup_fixtures_do_not_eager_load_artifact_content(self) -> None:
        forbidden = self.baseline["forbidden_startup_markers"]
        for fixture in self.baseline["startup_fixtures"]:
            path = ROOT / fixture["path"]
            self.assertEqual(
                eager_markers(path.read_text(encoding="utf-8"), forbidden),
                [],
                fixture["path"],
            )

    def test_eager_schema_negative_control(self) -> None:
        text = "startup context: core/artifacts/schemas/spec.schema.json"
        self.assertEqual(
            eager_markers(text, self.baseline["forbidden_startup_markers"]),
            ["core/artifacts/schemas/spec.schema.json"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
