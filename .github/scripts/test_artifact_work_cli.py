#!/usr/bin/env python3
"""Real installed-candidate journey through the local work command."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "core/pysrc"))
import _artifactlib  # noqa: E402
import work  # noqa: E402
import taskwrite  # noqa: E402
import _worklib  # noqa: E402
import _workadopt  # noqa: E402
from _hooklib import acquire_lock, release_lock  # noqa: E402


class WorkCLITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.owned_candidate = None
        configured = os.environ.get("ARTIFACT_TEST_INSTALLATION")
        if configured:
            cls.installation = Path(configured).resolve(strict=True)
        else:
            cls.owned_candidate = tempfile.TemporaryDirectory(prefix="ca-work-candidate-")
            cls.installation = Path(cls.owned_candidate.name).resolve() / "payload"
            subprocess.run([sys.executable, str(REPO / "tools/build-artifacts.py"),
                            "--output", str(cls.installation)], cwd=REPO, check=True,
                           capture_output=True, text=True)

        # Run setup from an installed layout with this matrix cell's tested
        # native payload. Never resolve a binary from the governed checkout.
        bundle = tempfile.TemporaryDirectory(prefix="ca-work-plugin-")
        cls.addClassCleanup(bundle.cleanup)
        plugin = Path(bundle.name).resolve() / "ca"
        shutil.copytree(REPO / "plugins/ca/hooks", plugin / "hooks",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        shutil.copytree(cls.installation, plugin / "helpers/artifacts")
        cls.init_script = str(plugin / "hooks/init-codearbiter.py")

    def scaffold_script(self) -> str:
        subprocess.run(["git", "init", "--quiet", "-b", "feature/work-fixture", str(self.root)], check=True,
                       capture_output=True)
        return self.init_script

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.owned_candidate is not None:
            cls.owned_candidate.cleanup()

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory(prefix="ca-work-cli-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve(strict=True)
        self.client = _artifactlib.ArtifactClient(self.root, self.installation)
        root_patch = mock.patch.object(work, "project_root", return_value=str(self.root))
        client_patch = mock.patch.object(work, "_client", return_value=self.client)
        root_patch.start()
        client_patch.start()
        self.addCleanup(root_patch.stop)
        self.addCleanup(client_patch.stop)

    def run_work(self, *argv: str) -> dict:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(list(argv))
        result = json.loads(output.getvalue())
        self.assertEqual(code, 0, result)
        return result

    def test_transition_map_cli_keeps_progress_when_issue_is_unbound(self) -> None:
        item = self.run_work("create", "--title", "Mapped local work", "--intent",
                             "Keep local completion independent", "--type", "fix",
                             "--operation-id", "cli-map-create-001")
        provider = self.run_work("provider-configure", "--repository", "example/repo",
                                 "--credential-ref", "GH_TOKEN", "--timing", "after_merge",
                                 "--operation-id", "cli-map-provider-001")
        mapping = self.run_work("transition-map-configure", "--issue-complete", "closed",
                                "--issue-reopen", "open", "--operation-id", "cli-map-configure-001")
        self.assertEqual(mapping["issue_generation"], provider["binding_generation"])
        self.assertTrue(self.run_work("transition-map-get")["enabled"])
        completed = self.run_work("complete", item["work_id"], "--operation-id", "cli-map-complete-001")
        self.assertEqual(completed["state"], "complete")
        self.assertEqual(completed["coordination"]["issue_status"], "waiting_binding")
        self.assertEqual(completed["check_status"], "unknown")
        self.run_work("transition-map-disable", "--operation-id", "cli-map-disable-001")
        self.assertFalse(self.run_work("transition-map-get")["enabled"])
        selected = self.run_work("get", item["work_id"])
        self.assertEqual(selected["coordination"]["send_status"], "paused")

    def test_first_native_work_survives_fresh_clone(self) -> None:
        scaffold = subprocess.run([sys.executable, self.scaffold_script(),
                                   "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(scaffold.returncode, 0, scaffold.stderr)
        self.assertFalse((self.root / ".codearbiter" / "open-tasks.md").exists())
        for slug in ("project", "tech-stack", "coding-standards", "security-controls", "code-map"):
            self.client.call("create", {"operation_id": "cli-knowledge-" + slug,
                "artifact_id": "CTX-" + slug.upper(), "kind": "knowledge",
                "slug": slug, "title": slug, "summary": "Initial knowledge document"})
        context = (self.root / ".codearbiter" / "CONTEXT.md").read_bytes()
        initialized = self.client.call("knowledge-initialize", {
            "operation_id": "cli-knowledge-initialize-001",
            "expected": {".codearbiter/CONTEXT.md": hashlib.sha256(context).hexdigest()}})
        project_id = initialized["project_id"]
        first = self.run_work("create", "--title", "Portable work", "--intent",
                              "Retain project identity", "--type", "fix",
                              "--operation-id", "cli-portable-work-001")
        project = self.root / ".codearbiter" / "work" / "project.json"
        self.assertTrue(project.is_file())
        self.assertEqual(first["project_id"], project_id)
        self.assertTrue((self.root / ".codearbiter" / ".gitattributes").is_file())
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True,
                       capture_output=True, text=True)
        protected = [first["path"], ".codearbiter/work/project.json",
                     ".codearbiter/work/provider.json", ".codearbiter/work/project-provider.json",
                     ".codearbiter/legacy/open-tasks.md", ".codearbiter/legacy/done-tasks.md"]
        attrs = subprocess.run(["git", "-C", str(self.root), "check-attr", "text", "--", *protected],
                               check=True, capture_output=True, text=True).stdout
        for path in protected:
            self.assertIn(f"{path}: text: unset", attrs)
        subprocess.run(["git", "-C", str(self.root), "add", "--",
                        ".codearbiter/.gitattributes", ".codearbiter/work/project.json", first["path"]],
                       check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit", "--quiet",
                        "-m", "Record first work"], check=True,
                       capture_output=True, text=True)
        with tempfile.TemporaryDirectory(prefix="ca-work-clone-") as directory:
            # macOS temp paths may start at /var, a link to /private/var.
            # Pass the real parent to the engine's strict root guard.
            clone = Path(directory).resolve(strict=True) / "clone"
            subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "--quiet", str(self.root), str(clone)],
                           check=True, capture_output=True, text=True)
            self.assertFalse((clone / ".codearbiter" / ".artifacts").exists())
            restored = _artifactlib.ArtifactClient(clone, self.installation).call(
                "work-get", {"work_id": first["work_id"]})
            self.assertEqual(restored["work_id"], first["work_id"])
            self.assertEqual(restored["title"], "Portable work")
            subprocess.run(["git", "-C", str(self.root), "rm", "--quiet", "--cached",
                            ".codearbiter/.gitattributes"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test",
                            "-c", "user.email=test@example.invalid", "commit", "--quiet",
                            "-m", "Remove work byte protection"], check=True,
                           capture_output=True, text=True)
            unprotected = Path(directory).resolve(strict=True) / "unprotected"
            subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "--quiet",
                            str(self.root), str(unprotected)], check=True,
                           capture_output=True, text=True)
            self.assertNotEqual((unprotected / first["path"]).read_bytes(),
                                (self.root / first["path"]).read_bytes())
            with self.assertRaises(_artifactlib.ArtifactError):
                _artifactlib.ArtifactClient(unprotected, self.installation).call(
                    "work-get", {"work_id": first["work_id"]})

    def test_two_clones_share_project_identity_before_either_creates_work(self) -> None:
        scaffold = subprocess.run([sys.executable, self.scaffold_script(),
                                   "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(scaffold.returncode, 0, scaffold.stderr)
        for slug in ("project", "tech-stack", "coding-standards", "security-controls", "code-map"):
            self.client.call("create", {"operation_id": "clone-knowledge-" + slug,
                "artifact_id": "CTX-" + slug.upper(), "kind": "knowledge",
                "slug": slug, "title": slug, "summary": "Initial knowledge document"})
        context = (self.root / ".codearbiter" / "CONTEXT.md").read_bytes()
        initialized = self.client.call("knowledge-initialize", {
            "operation_id": "clone-knowledge-initialize-001",
            "expected": {".codearbiter/CONTEXT.md": hashlib.sha256(context).hexdigest()}})
        self.assertFalse(list((self.root / ".codearbiter" / "work").glob("WORK-*.html")))
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--",
                        ".codearbiter/CONTEXT.md", ".codearbiter/.gitattributes",
                        ".codearbiter/context", ".codearbiter/work/project.json"],
                       check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit", "--quiet",
                        "-m", "Enroll native project without work"], check=True,
                       capture_output=True, text=True)
        with tempfile.TemporaryDirectory(prefix="ca-first-work-clones-") as directory:
            parent = Path(directory).resolve(strict=True)
            identities = []
            for index in (1, 2):
                clone = parent / f"clone-{index}"
                subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "--quiet",
                                str(self.root), str(clone)], check=True,
                               capture_output=True, text=True)
                child = _artifactlib.ArtifactClient(clone, self.installation)
                item = child.call("work-create", {"operation_id": f"clone-first-work-{index}",
                    "title": f"Independent work {index}", "intent": "Preserve one project",
                    "work_type": "feature"})
                identities.append((item["project_id"], item["work_id"]))
            self.assertEqual(identities[0][0], initialized["project_id"])
            self.assertEqual(identities[1][0], initialized["project_id"])
            self.assertNotEqual(identities[0][1], identities[1][1])

    def test_existing_scaffold_repairs_work_attributes_without_replacing_custom_rules(self) -> None:
        script = self.scaffold_script()
        scaffold = subprocess.run([sys.executable, script, "--root", str(self.root)],
                                  capture_output=True, text=True)
        self.assertEqual(scaffold.returncode, 0, scaffold.stderr)
        attrs = self.root / ".codearbiter" / ".gitattributes"
        original = attrs.read_bytes().replace(
            b"work/*.html -text\nwork/*.json -text\nlegacy/*.md -text\n", b"")
        original += b"custom/*.dat -text\n"
        attrs.write_bytes(original)
        for _ in range(2):
            repair = subprocess.run([sys.executable, script, "--root", str(self.root),
                                     "--repair-work-attributes"], capture_output=True, text=True)
            self.assertEqual(repair.returncode, 0, repair.stderr)
        repaired = attrs.read_bytes()
        self.assertTrue(repaired.startswith(original))
        self.assertEqual(repaired.count(b"work/*.html -text\n"), 1)
        self.assertEqual(repaired.count(b"work/*.json -text\n"), 1)
        self.assertEqual(repaired.count(b"legacy/*.md -text\n"), 1)
        conflicting = subprocess.run([sys.executable, script, "--root", str(self.root),
                                      "--passive", "--check", "--repair-work-attributes"],
                                     capture_output=True, text=True)
        self.assertNotEqual(conflicting.returncode, 0)
        self.assertEqual(attrs.read_bytes(), repaired)

    def test_local_journey_has_stable_identity_and_unknown_check(self) -> None:
        self.client.call("create", {"operation_id": "cli-spec-create-001", "kind": "spec",
                                    "artifact_id": "SPEC-CLI", "slug": "cli", "title": "CLI specification",
                                    "summary": "Attached result"})
        self.client.call("create", {"operation_id": "cli-plan-create-001", "kind": "plan",
                                    "artifact_id": "PLAN-CLI", "slug": "cli", "title": "CLI plan",
                                    "summary": "Attached steps", "spec_id": "SPEC-CLI"})
        first = self.run_work("create", "--title", "Same title", "--intent", "First outcome",
                              "--type", "fix", "--operation-id", "cli-work-create-001")
        replay = self.run_work("create", "--title", "Same title", "--intent", "First outcome",
                               "--type", "fix", "--operation-id", "cli-work-create-001")
        second = self.run_work("create", "--title", "Same title", "--intent", "Second outcome",
                               "--type", "fix", "--operation-id", "cli-work-create-002")
        self.assertEqual(first["work_id"], replay["work_id"])
        self.assertNotEqual(first["work_id"], second["work_id"])
        page = self.run_work("list", "--limit", "1")
        self.assertEqual((page["total"], len(page["entries"])), (2, 1))
        continued = self.run_work("list", "--offset", str(page["next_offset"]),
                                  "--limit", "1", "--membership-sha256", page["membership_sha256"])
        self.assertEqual((len(continued["entries"]), continued["next_offset"]), (1, None))
        work_id = first["work_id"]
        attached = self.run_work("attach", work_id, "--spec-id", "SPEC-CLI", "--plan-id", "PLAN-CLI",
                                 "--operation-id", "cli-work-attach-001")
        self.assertEqual((attached["spec_id"], attached["plan_id"]), ("SPEC-CLI", "PLAN-CLI"))
        self.run_work("start", work_id, "--operation-id", "cli-work-start-001")
        completed = self.run_work("complete", work_id, "--operation-id", "cli-work-complete-001")
        self.assertEqual((completed["state"], completed["check_status"]), ("complete", "unknown"))
        context = self.run_work("context", work_id, "--budget", "4096", "--path", "src/stage1.go",
                                "--knowledge-ref", "CTX-TECH-STACK#FACT-001")
        self.assertFalse(context["context_complete"])
        self.assertEqual(context["requested_paths"], ["src/stage1.go"])
        self.assertEqual(context["requested_knowledge_refs"], ["CTX-TECH-STACK#FACT-001"])
        self.assertEqual(context["knowledge_unresolved_references"], ["CTX-TECH-STACK#FACT-001"])
        self.assertEqual(context["spec"]["artifact_id"], "SPEC-CLI")
        self.assertEqual(context["plan"]["artifact_id"], "PLAN-CLI")
        self.assertEqual(self.run_work("get", work_id)["work_id"], work_id)
        self.run_work("reopen", work_id, "--operation-id", "cli-work-reopen-001")
        archived = self.run_work("archive", work_id, "--operation-id", "cli-work-archive-001")
        self.assertEqual((archived["work_id"], archived["state"]), (work_id, "archived"))
        self.assertIn("../plans/cli.html", (self.root / archived["path"]).read_text(encoding="utf-8"))

    def test_selected_view_is_inert_html_and_leaves_no_second_owner(self) -> None:
        self.client.call("create", {"operation_id": "view-cli-spec-001", "kind": "spec",
                                    "artifact_id": "SPEC-VIEW-CLI", "slug": "view-cli",
                                    "title": "Specification", "summary": "Outcome <safe>"})
        self.client.call("create", {"operation_id": "view-cli-plan-001", "kind": "plan",
                                    "artifact_id": "PLAN-VIEW-CLI", "slug": "view-cli",
                                    "title": "Plan", "summary": "Implementation path",
                                    "spec_id": "SPEC-VIEW-CLI"})
        work_item = self.run_work("create", "--title", "View selected work",
                                  "--intent", "One readable overview", "--type", "feature",
                                  "--spec-id", "SPEC-VIEW-CLI", "--plan-id", "PLAN-VIEW-CLI",
                                  "--operation-id", "view-cli-work-001")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(work.main(["view", work_item["work_id"]]), 0)
        page = output.getvalue()
        self.assertTrue(page.startswith("<!doctype html>"))
        for value in ("Outcome &lt;safe&gt;", "Local progress", "Checks", "Delivery",
                      "Tracker sync", "../../specs/view-cli.html", "../../plans/view-cli.html"):
            self.assertIn(value, page)
        self.assertNotIn('id="ca-artifact-model"', page)
        self.assertFalse((self.root / ".codearbiter" / "views").exists())
        self.assertEqual(self.run_work("get", work_item["work_id"])["state"], "queued")
        saved = self.run_work("view", work_item["work_id"], "--save")
        self.assertFalse(saved["canonical"])
        target = self.root / saved["view_path"]
        self.assertTrue(target.is_file())
        self.assertIn("../../specs/view-cli.html", target.read_text(encoding="utf-8"))
        self.run_work("complete", work_item["work_id"], "--operation-id", "view-cli-complete-001")
        self.run_work("view", work_item["work_id"], "--save")
        self.assertIn("COMPLETE locally", target.read_text(encoding="utf-8"))
        target.write_text("human content", encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(work.main(["view", work_item["work_id"], "--save"]), 1)
        self.assertIn("unrecognized content", json.loads(output.getvalue())["error"])
        self.assertEqual(target.read_text(encoding="utf-8"), "human content")

    def test_native_provider_cli_stages_portable_intent_without_sending(self) -> None:
        item = self.run_work("create", "--title", "Track one result", "--intent", "Stay local first",
                             "--type", "fix", "--operation-id", "provider-cli-create-001")
        config = self.run_work("provider-configure", "--repository", "arbiterForge/disposable",
                               "--credential-ref", "GH_TOKEN", "--operation-id", "provider-cli-configure-001")
        self.assertEqual(config["effect_timing"], "after_merge")
        self.assertEqual(self.run_work("provider-get")["binding_generation"], config["binding_generation"])
        staged = self.run_work("stage-sync", item["work_id"], "--operation-id", "provider-cli-stage-001")
        self.assertEqual(staged["provider_effect"]["status"], "pending")
        self.assertEqual(self.run_work("get", item["work_id"])["provider_effect"]["status"], "pending")

    def test_status_cli_stages_only_a_verified_issue_binding(self) -> None:
        item = self.run_work("create", "--title", "Bound result", "--intent", "One issue",
                             "--type", "fix", "--operation-id", "status-cli-create-001")
        config = self.run_work("provider-configure", "--repository", "arbiterForge/disposable",
                               "--credential-ref", "GH_TOKEN", "--timing", "immediate",
                               "--operation-id", "status-cli-configure-001")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(work.main(["stage-status", item["work_id"], "--state", "closed",
                                        "--operation-id", "status-cli-unbound-001"]), 1)
        self.assertEqual(json.loads(output.getvalue())["code"], "EFFECT_NOT_BOUND")
        staged = self.run_work("stage-sync", item["work_id"], "--operation-id", "status-cli-stage-create-001")
        claim = self.client.call("work-effect-claim", {"operation_id": "status-cli-claim-create-001",
            "work_id": item["work_id"], "binding_generation": config["binding_generation"],
            "attempt_id": "status-cli-attempt-001",
            "expected": {"revision": staged["revision"], "model_sha256": staged["model_sha256"]}})
        self.client.call("work-effect-record", {"operation_id": "status-cli-record-create-001",
            "work_id": item["work_id"], "binding_generation": config["binding_generation"],
            "attempt_id": "status-cli-attempt-001", "remote_issue_number": 7,
            "remote_issue_url": "https://github.com/arbiterForge/disposable/issues/7", "remote_state": "open",
            "expected": {"revision": claim["revision"], "model_sha256": claim["model_sha256"]}})
        status = self.run_work("stage-status", item["work_id"], "--state", "closed",
                               "--operation-id", "status-cli-stage-close-001")
        self.assertEqual(status["provider_effect"]["kind"], "status_update")
        self.assertEqual(status["provider_effect"]["desired_state"], "closed")
        self.assertEqual(status["provider_effect"]["remote_issue_number"], 7)

    def test_project_cli_stages_item_and_selected_option_without_sending(self) -> None:
        item = self.run_work("create", "--title", "Project result", "--intent", "One bound item",
                             "--type", "fix", "--operation-id", "project-cli-create-001")
        issue_config = self.run_work("provider-configure", "--repository", "arbiterForge/disposable",
                                     "--credential-ref", "GH_TOKEN", "--timing", "immediate",
                                     "--operation-id", "project-cli-issue-config-001")
        bound = self.client.call("work-effect-adopt", {
            "operation_id": "project-cli-issue-adopt-001", "work_id": item["work_id"],
            "binding_generation": issue_config["binding_generation"],
            "remote_issue_number": 7,
            "remote_issue_url": "https://github.com/arbiterForge/disposable/issues/7",
            "remote_state": "open",
            "expected": {"revision": item["revision"], "model_sha256": item["model_sha256"]}})
        self.assertEqual(bound["provider_effect"]["status"], "synchronized")
        from test_work_github import FakeProjectGithub
        import _workgithub
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(self.root), "remote", "add", "origin",
                        "https://github.com/arbiterForge/disposable.git"], check=True,
                       capture_output=True, text=True)
        transport = FakeProjectGithub()
        transport.work_id = item["work_id"]
        with mock.patch.object(_workgithub, "GithubTransport", return_value=transport), \
             mock.patch.dict(os.environ, {"GH_TOKEN": "fixture-token"}):
            discovered = self.run_work("project-discover", "--project-url",
                "https://github.com/users/SUaDtL/projects/1")
            self.assertEqual(discovered["project_node_id"], transport.project_id)
            config = self.run_work("project-configure", "--project-url",
                "https://github.com/users/SUaDtL/projects/1",
                "--operation-id", "project-cli-config-001")
        self.assertEqual(self.run_work("project-get")["binding_generation"], config["binding_generation"])
        staged = self.run_work("project-stage", item["work_id"],
                               "--operation-id", "project-cli-stage-001")
        self.assertEqual(staged["project_effect"]["status"], "pending")
        self.assertEqual(staged["provider_effect"]["remote_issue_number"], 7)
        claimed = self.client.call("work-project-claim", {
            "operation_id": "project-cli-claim-001", "work_id": item["work_id"],
            "binding_generation": config["binding_generation"],
            "attempt_id": "project-cli-attempt-001",
            "expected": {"revision": staged["revision"], "model_sha256": staged["model_sha256"]}})
        attached = self.client.call("work-project-record", {
            "operation_id": "project-cli-record-001", "work_id": item["work_id"],
            "binding_generation": config["binding_generation"],
            "attempt_id": "project-cli-attempt-001", "remote_item_id": "PVTI_fixture12345678",
            "expected": {"revision": claimed["revision"], "model_sha256": claimed["model_sha256"]}})
        transport.item_id = attached["project_effect"]["remote_item_id"]
        with mock.patch.object(_workgithub, "GithubTransport", return_value=transport), \
             mock.patch.dict(os.environ, {"GH_TOKEN": "fixture-token"}):
            fields = self.run_work("project-fields", item["work_id"])
            self.assertEqual(fields["fields"][0]["name"], "Status")
            observed = self.run_work("project-field-observe", item["work_id"],
                                     "--field-id", transport.field_id)
            self.assertIsNone(observed["option_id"])
            field = self.run_work("project-field-stage", item["work_id"],
                                  "--field-id", transport.field_id, "--option-id", "f75ad846",
                                  "--operation-id", "project-cli-field-stage-001")
            self.assertIsNone(self.run_work("project-field-observe", item["work_id"],
                                             "--field-id", transport.field_id)["option_id"])
        self.assertEqual(field["project_effect"]["kind"], "set_single_select")
        self.assertIsNone(field["project_effect"]["expected_remote_option_id"])
        self.assertEqual(field["project_effect"]["remote_item_id"],
                         attached["project_effect"]["remote_item_id"])
        self.assertEqual(transport.field_updates, 0)

    def test_project_view_pages_native_work_without_writing_a_second_owner(self) -> None:
        first = self.run_work("create", "--title", "Fix <input>", "--intent", "First result",
                              "--type", "fix", "--operation-id", "project-cli-create-001")
        self.run_work("create", "--title", "Second result", "--intent", "Next result",
                      "--type", "feature", "--operation-id", "project-cli-create-002")
        page = self.client.call("project-view", {"limit": 1})
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["next_offset"], 1)
        self.assertFalse(page["canonical"])
        self.assertFalse(page["content_snapshot"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(work.main(["project-view", "--limit", "1"]), 0)
        html = output.getvalue()
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("Local progress", html)
        self.assertIn("Checks", html)
        self.assertIn("More work remains", html)
        self.assertIn(f"work.py project-view --offset {page['next_offset']} "
                      f"--membership-sha256 {page['membership_sha256']}", html)
        self.assertNotIn('id="ca-artifact-model"', html)
        self.assertFalse((self.root / ".codearbiter" / "views").exists())
        self.assertEqual(self.run_work("get", first["work_id"])["state"], "queued")

    def test_cycle_view_uses_canonical_membership_and_keeps_checks_unknown(self) -> None:
        first = self.run_work("create", "--title", "Cycle <first>", "--intent", "First result",
                              "--type", "fix", "--cycle-id", "october-sprint",
                              "--operation-id", "cycle-cli-create-001")
        second = self.run_work("create", "--title", "Second result", "--intent", "Next result",
                               "--type", "feature", "--operation-id", "cycle-cli-create-002")
        grouped = self.run_work("set-cycle", second["work_id"], "--cycle-id", "october-sprint",
                                "--operation-id", "cycle-cli-assign-002")
        self.assertEqual(grouped["work_id"], second["work_id"])
        self.run_work("complete", second["work_id"], "--operation-id", "cycle-cli-complete-002")
        page = self.client.call("cycle-view", {"cycle_id": "october-sprint", "limit": 1})
        self.assertEqual((page["total"], page["next_offset"]), (2, 1))
        self.assertEqual((page["progress"]["complete"], page["checks"]["unknown"]), (1, 2))
        self.assertFalse(page["canonical"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(work.main(["cycle-view", "october-sprint", "--limit", "1"]), 0)
        html = output.getvalue()
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("Checks:", html)
        self.assertIn("2 unknown", html)
        self.assertIn("work.py cycle-view october-sprint --offset 1 --membership-sha256", html)
        self.assertNotIn("Cycle <first>", html)
        self.assertFalse((self.root / ".codearbiter" / "views").exists())
        self.assertEqual(self.run_work("get", first["work_id"])["cycle_id"], "october-sprint")
        cleared = self.run_work("set-cycle", first["work_id"], "--clear",
                                "--operation-id", "cycle-cli-clear-001")
        self.assertIsNone(cleared["cycle_id"])
        with contextlib.redirect_stdout(output := io.StringIO()):
            self.assertEqual(work.main(["cycle-view", "october-sprint", "--offset", "1",
                                        "--membership-sha256", page["membership_sha256"]]), 1)
        self.assertEqual(json.loads(output.getvalue())["code"], "STALE_CURSOR")

    def test_legacy_board_remains_owner_and_create_returns_stable_identity(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n- [ ] Older unkeyed task\n", encoding="utf-8")
        first = self.run_work("create", "--title", "Same title", "--intent", "Keep one owner",
                              "--type", "fix", "--origin", "DECOMP-1#WORK-1")
        replay = self.run_work("create", "--title", "Same title", "--intent", "Keep one owner",
                               "--type", "fix", "--origin", "DECOMP-1#WORK-1")
        second = self.run_work("create", "--title", "Same title", "--intent", "Other work",
                               "--type", "fix", "--origin", "DECOMP-1#WORK-2")
        self.assertEqual(first["work_id"], replay["work_id"])
        self.assertTrue(replay["reused"])
        self.assertNotEqual(first["work_id"], second["work_id"])
        self.assertEqual(self.run_work("get", first["work_id"])["intent"], "Keep one owner")
        page = self.run_work("list", "--limit", "1")
        self.assertEqual((page["total"], len(page["entries"])), (2, 1))
        self.assertEqual(page["unkeyed_count"], 1)
        continued = self.run_work("list", "--offset", str(page["next_offset"]),
                                  "--limit", "1", "--membership-sha256", page["membership_sha256"])
        self.assertEqual((len(continued["entries"]), continued["next_offset"]), (1, None))
        self.assertEqual(
            {entry["origin"] for entry in page["entries"] + continued["entries"]},
            {"DECOMP-1#WORK-1", "DECOMP-1#WORK-2"},
        )
        self.assertIn("(from DECOMP-1#WORK-1)", board.read_text(encoding="utf-8"))
        self.assertFalse((self.root / ".codearbiter" / "work").exists())

        self.assertFalse((self.root / ".codearbiter" / "work" / "project.json").exists())
        original = board.read_bytes()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["create", "--title", "Other source", "--intent", "Do not duplicate",
                              "--type", "fix", "--origin", "DECOMP-1#WORK-3",
                              "--operation-id", first["operation_id"]])
        self.assertEqual(code, 1)
        self.assertIn("different origin", json.loads(output.getvalue())["error"])
        self.assertEqual(board.read_bytes(), original)

    def test_legacy_context_reads_selected_work_with_budget(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        created = self.run_work("create", "--title", "Selected work", "--intent", "Keep context honest",
                                "--type", "fix", "--origin", "DECOMP#CONTEXT")
        context = self.run_work("context", created["work_id"], "--budget", "4096",
                                "--path", "src/stage1.go", "--knowledge-ref", "CTX-TECH-STACK#FACT-001")
        self.assertEqual(context["work"]["work_id"], created["work_id"])
        self.assertFalse(context["context_complete"])
        self.assertEqual(context["requested_paths"], ["src/stage1.go"])
        self.assertEqual(context["requested_knowledge_refs"], ["CTX-TECH-STACK#FACT-001"])
        self.assertTrue(any("does not join selected knowledge" in note for note in context["omitted"]))
        large = self.run_work("create", "--title", "Large work", "--intent", "x" * 3000,
                              "--type", "fix", "--origin", "DECOMP#LARGE")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["context", large["work_id"], "--budget", "1024"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output.getvalue())["code"], "RESPONSE_TOO_LARGE")

    def test_legacy_title_omits_date_before_origin_marker(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("- [~] demo.feat.0001 - Build parser (started 2026-10-30) "
                         "(from DECOMP#DATE)\n  - Desc: Parse safely\n", encoding="utf-8")
        selected = self.run_work("get", _worklib._id("DECOMP#DATE"))
        self.assertEqual(selected["title"], "Build parser")

    def test_selected_adoption_keeps_exact_board_and_old_writer_refuses(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Work\n- [ ] demo.feat.0001 - First row\n  - Desc: One\n", encoding="utf-8")
        archive = board.with_name("done-tasks.md")
        archive.write_text("# Done\n- [x] demo.feat.0002 - Archived (done 2026-10-30)\n", encoding="utf-8")
        preview = self.run_work("adopt-preview")
        self.assertEqual(preview["count"], 2)
        board.write_text(board.read_text(encoding="utf-8") + "- [ ] Later edit\n", encoding="utf-8")
        original, original_archive = board.read_bytes(), archive.read_bytes()
        adopted = self.run_work("adopt", "--operation-id", "adopt-cli-001")
        self.assertEqual(adopted["adopted_count"], 3)
        self.assertFalse(board.exists())
        self.assertFalse(archive.exists())
        self.assertEqual((self.root / ".codearbiter" / "legacy" / "open-tasks.md").read_bytes(), original)
        self.assertEqual((self.root / ".codearbiter" / "legacy" / "done-tasks.md").read_bytes(), original_archive)
        self.assertEqual(self.run_work("list")["total"], 3)
        replay = self.run_work("adopt", "--operation-id", "adopt-cli-001")
        self.assertEqual(replay["project_id"], adopted["project_id"])
        output = io.StringIO()
        errors = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = taskwrite.main(["start", "demo.feat.0001"], root=str(self.root))
        self.assertNotEqual(code, 0)
        self.assertIn("no board", errors.getvalue())
        self.assertFalse(board.exists())

    def test_selected_adoption_accepts_more_than_123_rows(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Work\n" + "".join(
            f"- [ ] demo.feat.{number:04d} - Task {number}\n"
            for number in range(1, 131)), encoding="utf-8")
        original = board.read_bytes()
        preview = self.run_work("adopt-preview")
        self.assertEqual(preview["count"], 130)
        adopted = self.run_work("adopt", "--operation-id", "adopt-large-board-001")
        self.assertEqual(adopted["adopted_count"], 130)
        self.assertEqual(self.run_work("list", "--limit", "1")["total"], 130)
        self.assertEqual((self.root / ".codearbiter/legacy/open-tasks.md").read_bytes(), original)
        self.assertFalse(board.exists())

    def test_selected_adoption_distinguishes_rows_with_shared_source_origin(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text(
            "- [ ] demo.feat.0001 - First shared row (from DECOMP#SHARED)\n"
            "- [ ] demo.feat.0002 - Second shared row (from DECOMP#SHARED)\n",
            encoding="utf-8",
        )
        preview = self.run_work("adopt-preview")
        self.assertEqual(preview["count"], 2)
        self.assertEqual({row["legacy_origin"] for row in preview["rows"]}, {"DECOMP#SHARED"})
        self.assertEqual(len({row["origin"] for row in preview["rows"]}), 2)
        self.assertEqual(len({row["work_id"] for row in preview["rows"]}), 2)
        adopted = self.run_work("adopt", "--operation-id", "adopt-shared-origin-001")
        self.assertEqual(adopted["adopted_count"], 2)
        for row in preview["rows"]:
            selected = self.run_work("context", row["work_id"])
            self.assertIn("(from DECOMP#SHARED)", selected["legacy_detail"]["text"])
            native = selected["work"]
            for preview_key, native_key in (
                    ("work_id", "work_id"), ("origin", "origin"), ("title", "title"),
                    ("intent", "intent"), ("work_type", "work_type"), ("state", "state"),
                    ("started_at", "started_at"), ("completed_at", "completed_at"),
                    ("spec_id", "spec_id"), ("plan_id", "plan_id")):
                self.assertEqual(native[native_key], row[preview_key], (preview_key, row, native))
            self.assertEqual(native["aliases"], [row["alias"]])

    def test_selected_adoption_bounds_long_unicode_title_without_losing_text(self) -> None:
        full_title = "é🙂" * 300
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text(f"- [ ] {full_title} (from DECOMP#LONG)\n", encoding="utf-8")
        preview = self.run_work("adopt-preview")
        row = preview["rows"][0]
        self.assertEqual(len(row["title"]), 240)
        self.assertEqual(row["intent"], full_title)
        adopted = self.run_work("adopt", "--operation-id", "adopt-long-unicode-001")
        self.assertEqual(adopted["adopted_count"], 1)
        selected = self.run_work("context", row["work_id"])
        self.assertEqual(selected["work"]["title"], full_title[:240])
        self.assertEqual(selected["work"]["intent"], full_title)
        self.assertIn(full_title, selected["legacy_detail"]["text"])

    def test_selected_adoption_preserves_long_title_description_and_explicit_id(self) -> None:
        full_title = "界" * 300
        explicit_id = "WORK-0123456789ABCDEF0123456789ABCDEF"
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text(
            f"- [~] demo.fix.0001 - {full_title} (started 2026-11-01) (from DECOMP#DESCRIBED)\n"
            "  - Desc: Existing rationale stays authoritative\n"
            "  - Work type: fix\n"
            f"  - Work ID: {explicit_id}\n"
            "  - Spec ID: SPEC-ADOPTION\n"
            "  - Plan ID: PLAN-ADOPTION\n",
            encoding="utf-8",
        )
        preview = _workadopt.preview(self.root)
        row = preview["rows"][0]
        self.assertEqual(row["work_id"], explicit_id)
        self.assertEqual(row["title"], full_title[:240])
        self.assertEqual(row["intent"], "Existing rationale stays authoritative")
        self.assertEqual(
            {key: row[key] for key in ("work_type", "state", "started_at", "spec_id", "plan_id")},
            {"work_type": "fix", "state": "active", "started_at": "2026-11-01",
             "spec_id": "SPEC-ADOPTION", "plan_id": "PLAN-ADOPTION"},
        )

    def test_selected_adoption_coalesces_exact_archive_crash_copy(self) -> None:
        block = "- [x] Archived crash copy (done 2026-11-02) (from DECOMP#ARCHIVE)"
        board = self.root / ".codearbiter" / "open-tasks.md"
        archive = board.with_name("done-tasks.md")
        board.parent.mkdir(parents=True)
        board.write_text(block + "\n", encoding="utf-8")
        archive.write_text(block + "\n", encoding="utf-8")
        original, original_archive = board.read_bytes(), archive.read_bytes()
        preview = self.run_work("adopt-preview")
        self.assertEqual(preview["count"], 1)
        self.assertEqual((preview["source_row_count"], preview["adopted_logical_count"],
                          preview["crash_copy_coalesced_count"]), (2, 1, 1))
        self.assertEqual((preview["rows"][0]["location"], preview["rows"][0]["state"]),
                         ("archive", "archived"))
        adopted = self.run_work("adopt", "--operation-id", "adopt-archive-copy-001")
        self.assertEqual((adopted["source_row_count"], adopted["adopted_count"],
                          adopted["crash_copy_coalesced_count"]), (2, 1, 1))
        self.assertEqual(adopted["legacy_open_sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(adopted["legacy_archive_sha256"], hashlib.sha256(original_archive).hexdigest())
        self.assertEqual((self.root / ".codearbiter/legacy/open-tasks.md").read_bytes(), original)
        self.assertEqual((self.root / ".codearbiter/legacy/done-tasks.md").read_bytes(), original_archive)

    def test_selected_adoption_distinguishes_shared_origin_across_boards(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        archive = board.with_name("done-tasks.md")
        board.parent.mkdir(parents=True)
        board.write_text("- [ ] Active sibling (from DECOMP#CROSS)\n", encoding="utf-8")
        archive.write_text("- [x] Archived sibling (done 2026-11-01) (from DECOMP#CROSS)\n",
                           encoding="utf-8")
        preview = self.run_work("adopt-preview")
        self.assertEqual(preview["count"], 2)
        self.assertEqual(len({row["origin"] for row in preview["rows"]}), 2)
        self.assertEqual(len({row["work_id"] for row in preview["rows"]}), 2)

    def test_selected_adoption_refuses_duplicate_block_and_oversized_description_with_source(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        block = "- [ ] Exact originless duplicate"
        board.write_text(block + "\n" + block + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"open-tasks\.md line 2.*duplicate"):
            _workadopt.preview(self.root)
        board.write_text("- [ ] Oversized description\n  - Desc: " + "x" * 4001 + "\n",
                         encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"open-tasks\.md line 1.*4,000"):
            _workadopt.preview(self.root)

    def test_adopted_task_details_remain_selected_and_readable(self) -> None:
        scaffold = subprocess.run([sys.executable, self.scaffold_script(),
                                   "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(scaffold.returncode, 0, scaffold.stderr)
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True, exist_ok=True)
        board.write_text("- [~] demo.feat.0001 - Café parser (from DECOMP#CAFE)\n"
                         "  - Desc: Parse safely\n"
                         "  - Done when: Café input has stable output\n"
                         "  - Boundaries: keep the old format\n"
                         "  - Rationale: preserve users' saved files\n"
                         "  - Long note: " + "é" * 3000 + "\n"
                         "  - Tail: final clue\n", encoding="utf-8")
        archive = board.with_name("done-tasks.md")
        archive.write_text("- [x] demo.feat.0002 - Archived item (from DECOMP#OLD)\n"
                           "  - Desc: Preserve history\n"
                           "  - Done when: archive is readable\n", encoding="utf-8")
        original, original_archive = board.read_bytes(), archive.read_bytes()
        self.run_work("adopt", "--operation-id", "adopt-detail-001")
        selected = self.run_work("context", _worklib._id("DECOMP#CAFE"))
        self.assertIn("Done when: Café input has stable output", selected["legacy_detail"]["text"])
        self.assertIn("Boundaries: keep the old format", selected["legacy_detail"]["text"])
        self.assertIn("Rationale: preserve users' saved files", selected["legacy_detail"]["text"])
        self.assertEqual(selected["legacy_detail"]["source"]["location"], "open")
        pages = [selected["legacy_detail"]["text"]]
        next_offset = selected["legacy_detail"]["next_offset"]
        while next_offset is not None:
            page = self.run_work("context", _worklib._id("DECOMP#CAFE"),
                                 "--legacy-offset", str(next_offset))["legacy_detail"]
            pages.append(page["text"])
            next_offset = page["next_offset"]
        self.assertIn("Tail: final clue", "".join(pages))
        self.assertEqual(len(pages), 2)
        old = self.run_work("context", _worklib._id("DECOMP#OLD"))
        self.assertIn("Done when: archive is readable", old["legacy_detail"]["text"])
        self.assertEqual(old["legacy_detail"]["source"]["location"], "archive")
        html = self.client.call("work-view", {"work_id": _worklib._id("DECOMP#CAFE")})["html"]
        self.assertIn("Café input has stable output", html)
        self.assertIn("keep the old format", html)
        self.assertEqual((self.root / ".codearbiter/legacy/open-tasks.md").read_bytes(), original)
        self.assertEqual((self.root / ".codearbiter/legacy/done-tasks.md").read_bytes(), original_archive)
        renamed = self.run_work("rename", _worklib._id("DECOMP#CAFE"), "--title", "Café parser v2",
                                "--operation-id", "adopt-detail-rename-001")
        self.assertEqual(renamed["title"], "Café parser v2")
        self.assertIn("Done when: Café input", self.run_work("context", renamed["work_id"])["legacy_detail"]["text"])
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--",
                        ".codearbiter/.gitattributes", ".codearbiter/work/project.json",
                        renamed["path"], ".codearbiter/legacy/open-tasks.md",
                        ".codearbiter/legacy/done-tasks.md"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "Adopt work"],
                       check=True, capture_output=True, text=True)
        with tempfile.TemporaryDirectory(prefix="ca-adopt-detail-clone-") as directory:
            clone = Path(directory).resolve(strict=True) / "clone"
            subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "--quiet", str(self.root), str(clone)],
                           check=True, capture_output=True, text=True)
            restored = _artifactlib.ArtifactClient(clone, self.installation).call(
                "work-context", {"work_id": renamed["work_id"]})
            self.assertIn("Boundaries: keep the old format", restored["legacy_detail"]["text"])
            saved = clone / ".codearbiter/legacy/open-tasks.md"
            saved.write_bytes(saved.read_bytes().replace(b"keep the old format", b"change the old format"))
            with self.assertRaises(_artifactlib.ArtifactError) as changed:
                _artifactlib.ArtifactClient(clone, self.installation).call(
                    "work-context", {"work_id": renamed["work_id"]})
            self.assertEqual(changed.exception.code, "STALE_LEGACY_SOURCE")

    def test_selected_adoption_preserves_trailing_origin_whitespace(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("- [ ] demo.feat.0001 - Build parser (from DECOMP#PARSER)  \n"
                         "  - Work origin: DECOMP#PARSER\n", encoding="utf-8")
        preview = self.run_work("adopt-preview")
        selected = preview["rows"][0]
        self.assertEqual(selected["title"], "Build parser (from DECOMP#PARSER)")
        adopted = self.run_work("adopt", "--operation-id", "adopt-whitespace-001")
        self.assertEqual(adopted["adopted_count"], 1)
        self.assertEqual(self.run_work("get", selected["work_id"])["title"], selected["title"])

    def test_direct_native_adoption_respects_legacy_writer_lock(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("- [ ] Locked row\n", encoding="utf-8")
        inventory = _workadopt.preview(self.root)
        request = {"operation_id": "adopt-locked-001",
                   "expected_board_sha256": inventory["boards"]["open"]["sha256"],
                   "expected_archive_sha256": None,
                   "rows": [{key: value for key, value in row.items() if key != "legacy_origin"}
                            for row in inventory["rows"]]}
        lock = acquire_lock(board)
        self.assertIsNotNone(lock)
        try:
            with self.assertRaises(_artifactlib.ArtifactError) as failure:
                self.client.call("work-adopt", request)
            self.assertEqual(failure.exception.code, "LEGACY_LOCK_TIMEOUT")
        finally:
            release_lock(lock)
        self.assertTrue(board.exists())

    def test_legacy_work_keeps_option_like_values_as_data(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        request = {"operation_id": "dash-values-001", "title": "-h",
                   "intent": "-MVP login.", "work_type": "fix", "origin": "-a#1"}
        created = _worklib.dispatch(str(self.root), "work-create", request)
        self.assertEqual((created["title"], created["intent"], created["origin"]),
                         ("-h", "-MVP login.", "-a#1"))
        started = _worklib.dispatch(str(self.root), "work-update", {
            "operation_id": "dash-values-start-001", "work_id": created["work_id"],
            "expected_board_sha256": created["board_sha256"], "action": "start",
        })
        self.assertEqual((started["work_id"], started["state"]),
                         (created["work_id"], "active"))

    def test_create_requires_a_replay_identity_and_origin_reuses_one_item(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["create", "--title", "Unbound", "--intent", "Uncertain response", "--type", "fix"])
        self.assertEqual(code, 1)
        self.assertIn("--operation-id or --origin", json.loads(output.getvalue())["error"])
        source = "checkpoint-2026-10-30#triage-1"
        self.assertEqual(self.run_work("origins", "--origin", source)["matches"], [])
        first = self.run_work("create", "--title", "Promoted", "--intent", "Same logical work",
                              "--type", "fix", "--origin", source)
        retried = self.run_work("create", "--title", "Promoted", "--intent", "Same logical work",
                                "--type", "fix", "--origin", source)
        self.assertEqual((first["work_id"], first["operation_id"]),
                         (retried["work_id"], retried["operation_id"]))
        self.assertEqual(self.run_work("list")["entries"][0]["origin"], source)
        self.assertEqual(self.run_work("origins", "--origin", source)["matches"][0]["work_id"], first["work_id"])
        changed = self.run_work("create", "--title", "Promoted again", "--intent", "Changed wording",
                                "--type", "fix", "--origin", source)
        self.assertEqual(changed["work_id"], first["work_id"])
        self.assertNotEqual(changed["operation_id"], first["operation_id"])
        self.assertTrue(changed["input_differs"])

    def test_legacy_origin_survives_board_archive_and_replay(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        first = self.run_work("create", "--title", "Archived work",
                              "--intent", "Keep identity through archive",
                              "--type", "chore", "--origin", "DECOMP-ARCHIVE#WORK-1")
        for argv in (["start", "ignored", "--from", first["origin"], "--date", "2026-10-29"],
                     ["done", "ignored", "--from", first["origin"], "--date", "2026-10-30"],
                     ["archive", "ignored", "--from", first["origin"]]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(taskwrite.main(argv, root=str(self.root)), 0)
        archived = self.run_work("get", first["work_id"])
        self.assertEqual(archived["state"], "archived")
        self.assertEqual(archived["work_id"], first["work_id"])
        self.assertEqual(self.run_work("origins", "--origin", first["origin"])["matches"][0]["state"], "archived")
        replay = self.run_work("create", "--title", "Archived work",
                               "--intent", "Keep identity through archive",
                               "--type", "chore", "--origin", first["origin"])
        self.assertEqual(replay["work_id"], first["work_id"])
        self.assertTrue(replay["reused"])
        self.assertEqual(board.read_text(encoding="utf-8").count("Archived work"), 0)
        with tempfile.TemporaryDirectory(prefix="ca-work-fresh-clone-") as clone:
            clone_state = Path(clone) / ".codearbiter"
            clone_state.mkdir()
            (clone_state / "open-tasks.md").write_text(
                board.read_text(encoding="utf-8"), encoding="utf-8")
            (clone_state / "done-tasks.md").write_text(
                (self.root / ".codearbiter" / "done-tasks.md").read_text(encoding="utf-8"),
                encoding="utf-8")
            selected = _worklib.dispatch(clone, "work-get", {"work_id": first["work_id"]})
            self.assertEqual(selected["state"], "archived")
            self.assertEqual(selected["work_id"], first["work_id"])

    def test_versioned_request_uses_legacy_owner_without_native_write(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        payload = {"schema": "codearbiter.work-request/0.1.0",
                   "operation": "work-create",
                   "request": {"operation_id": "legacy-json-001", "title": "JSON task",
                               "intent": "One board write", "work_type": "chore"}}
        def invoke(value):
            output = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(json.dumps(value))), contextlib.redirect_stdout(output):
                code = work.main(["--request", "-"])
            return code, json.loads(output.getvalue())
        code, first = invoke(payload)
        self.assertEqual(code, 0, first)
        code, replay = invoke(payload)
        self.assertEqual(code, 0, replay)
        self.assertEqual(first["work_id"], replay["work_id"])
        self.assertEqual(board.read_text(encoding="utf-8").count("JSON task"), 1)
        self.assertFalse((self.root / ".codearbiter" / "work").exists())
        code, refused = invoke({**payload, "request": {**payload["request"], "origin": ["bad"]}})
        self.assertEqual(code, 1)
        self.assertIn("origin must be text", refused["error"])
        code, refused = invoke({"schema": payload["schema"], "operation": "work-origins",
                                "request": {"origins": [["not a source key"]]}})
        self.assertEqual(code, 1)
        self.assertIn("invalid legacy origin query", refused["error"])

    def test_legacy_oversize_board_refuses_before_a_write(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        original = b"# Existing owner\n" + b"x" * (1 << 20)
        board.write_bytes(original)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["create", "--title", "Do not add", "--intent",
                              "Preserve bytes", "--type", "fix",
                              "--operation-id", "legacy-limit-001"])
        self.assertEqual(code, 1)
        self.assertIn("bounded read limit", json.loads(output.getvalue())["error"])
        self.assertEqual(board.read_bytes(), original)

    def test_legacy_owner_refuses_orphan_native_work_files(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        work_dir = board.parent / "work"
        work_dir.mkdir()
        (work_dir / ("WORK-" + "A" * 32 + ".html")).write_text("orphan", encoding="utf-8")
        original = board.read_bytes()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["create", "--title", "Do not add", "--intent",
                              "Keep one owner", "--type", "fix",
                              "--operation-id", "legacy-orphan-001"])
        self.assertEqual(code, 1)
        self.assertIn("both legacy and native", json.loads(output.getvalue())["error"])
        self.assertEqual(board.read_bytes(), original)

    def test_legacy_title_with_origin_words_does_not_strand_create(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        first = self.run_work("create", "--title", "Migrate (from paper)",
                              "--intent", "Keep literal title", "--type", "fix",
                              "--origin", "DECOMP#1")
        self.assertEqual(self.run_work("get", first["work_id"])["title"],
                         "Migrate (from paper)")
        self.assertEqual(self.run_work("create", "--title", "Migrate (from paper)",
                                      "--intent", "Keep literal title", "--type", "fix",
                                      "--origin", "DECOMP#1")["work_id"], first["work_id"])

    def test_legacy_json_request_refuses_unknown_field_before_write(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        original = board.read_bytes()
        payload = {"schema": "codearbiter.work-request/0.1.0", "operation": "work-create",
                   "request": {"operation_id": "legacy-typo-001", "title": "Do not add",
                               "intent": "Plan matters", "work_type": "fix",
                               "plan_idd": "PLAN-INTENDED"}}
        output = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(output):
            code = work.main(["--request", "-"])
        self.assertEqual(code, 1)
        self.assertIn("unknown", json.loads(output.getvalue())["error"])
        self.assertEqual(board.read_bytes(), original)

    def test_legacy_duplicate_identity_metadata_refuses_selected_read(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text(
            "# Existing owner\n\n## In-flight\n"
            "- [ ] Corrupt  (from DECOMP#BAD)\n"
            "  - Work origin: DECOMP#BAD\n"
            "  - Work ID: WORK-" + "A" * 32 + "\n"
            "  - Work ID: WORK-" + "B" * 32 + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate legacy Work ID"):
            _worklib.dispatch(str(self.root), "work-list", {"limit": 1})

    def _shared_origin_board(self, *rows: str) -> Path:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n" + "".join(rows), encoding="utf-8")
        return board

    def test_legacy_rows_sharing_an_origin_are_unkeyed_not_fatal(self) -> None:
        # #1080: a (from ...) tag records provenance, and older follow-ups share one.
        self._shared_origin_board(
            "- [ ] First follow-up  (from spec:shared)\n",
            "- [ ] Second follow-up  (from spec:shared)\n",
            "- [ ] Lone task  (from spec:lone)\n")
        page = _worklib.dispatch(str(self.root), "work-list", {"limit": 8})
        self.assertEqual(page["unkeyed_count"], 2)
        self.assertEqual([entry["origin"] for entry in page["entries"]], ["spec:lone"])
        self.assertEqual(page["entries"][0]["work_id"], _worklib._id("spec:lone"))

    def test_legacy_explicit_ids_sharing_an_origin_are_not_listed(self) -> None:
        # The board writer selects a row by origin, so a listed row in a shared
        # group could never be started, completed or renamed through work.py.
        ids = ("WORK-" + "C" * 32, "WORK-" + "D" * 32)
        self._shared_origin_board(*(
            f"- [ ] Follow-up {n}  (from spec:shared)\n"
            "  - Work origin: spec:shared\n"
            f"  - Work ID: {work_id}\n" for n, work_id in enumerate(ids)))
        page = _worklib.dispatch(str(self.root), "work-list", {"limit": 8})
        self.assertEqual((page["entries"], page["unkeyed_count"]), ([], 2))
        for work_id in ids:
            with self.assertRaisesRegex(ValueError, "unknown legacy work ID"):
                _worklib.dispatch(str(self.root), "work-get", {"work_id": work_id})

    def test_legacy_explicit_sibling_unkeys_the_whole_shared_group(self) -> None:
        # An explicit-ID sibling sharing the derived row's origin also fails closed,
        # so neither row's ID can resolve to the other.
        self._shared_origin_board(
            "- [ ] Original follow-up  (from spec:shared)\n",
            "- [ ] Later follow-up  (from spec:shared)\n"
            "  - Work origin: spec:shared\n"
            f"  - Work ID: {_worklib._id('spec:shared')}\n")
        page = _worklib.dispatch(str(self.root), "work-list", {"limit": 8})
        self.assertEqual((page["entries"], page["unkeyed_count"]), ([], 2))

    def test_legacy_distinct_archived_row_with_matching_fields_is_not_a_copy(self) -> None:
        # Same title and origin but a different completion date: a distinct row,
        # not an interrupted archive's copy, so the shared origin is ambiguous.
        board = self._shared_origin_board("- [x] Follow-up  (from spec:shared) (done 2026-10-01)\n")
        (board.parent / "done-tasks.md").write_text(
            "- [x] Follow-up  (from spec:shared) (done 2026-09-01)\n", encoding="utf-8")
        page = _worklib.dispatch(str(self.root), "work-list", {"limit": 8})
        self.assertEqual((page["total"], page["unkeyed_count"]), (0, 2))

    def test_legacy_ambiguous_origin_lookup_fails_closed(self) -> None:
        board = self._shared_origin_board(
            "- [ ] First follow-up  (from spec:shared)\n",
            "- [ ] Second follow-up  (from spec:shared)\n",
            "- [ ] Lone task  (from spec:lone)\n")
        # A shared origin is unreadable as one item, never absent (which would invite a duplicate).
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            _worklib.dispatch(str(self.root), "work-origins", {"origins": ["spec:shared"]})
        lone = _worklib.dispatch(str(self.root), "work-origins", {"origins": ["spec:lone"]})
        self.assertEqual(lone["matches"][0]["work_id"], _worklib._id("spec:lone"))
        original = board.read_bytes()
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            _worklib.dispatch(str(self.root), "work-create", {
                "operation_id": "op-ambiguous", "title": "Third", "intent": "Third",
                "work_type": "fix", "origin": "spec:shared"})
        self.assertEqual(board.read_bytes(), original)

    def test_legacy_origin_only_archive_copy_stays_one_item(self) -> None:
        board = self._shared_origin_board()
        for argv in (["add", "--from=spec:archived", "--desc=Archived follow-up", "--", "Archived follow-up"],
                     ["start", "ignored", "--from", "spec:archived", "--date", "2026-10-29"],
                     ["done", "ignored", "--from", "spec:archived", "--date", "2026-10-30"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(taskwrite.main(argv, root=str(self.root)), 0)
        before_archive = board.read_text(encoding="utf-8")
        self.assertNotIn("Work ID:", before_archive)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(taskwrite.main(["archive", "ignored", "--from", "spec:archived"],
                                            root=str(self.root)), 0)
        board.write_text(before_archive, encoding="utf-8")  # a crash after the archive copy
        page = _worklib.dispatch(str(self.root), "work-list", {"limit": 8})
        self.assertEqual((page["total"], page["unkeyed_count"]), (1, 0))
        selected = _worklib.dispatch(str(self.root), "work-get", {"work_id": _worklib._id("spec:archived")})
        self.assertTrue(selected.get("archive_pending"))

    def test_legacy_explicit_id_archive_copy_must_match_its_whole_block(self) -> None:
        board = self._shared_origin_board()
        created = _worklib.dispatch(str(self.root), "work-create", {
            "operation_id": "op-explicit-archive", "title": "Explicit follow-up",
            "intent": "Explicit follow-up", "work_type": "fix", "origin": "spec:explicit"})
        for argv in (["start", "ignored", "--from", "spec:explicit", "--date", "2026-10-29"],
                     ["done", "ignored", "--from", "spec:explicit", "--date", "2026-10-30"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(taskwrite.main(argv, root=str(self.root)), 0)
        before_archive = board.read_text(encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(taskwrite.main(["archive", "ignored", "--from", "spec:explicit"],
                                            root=str(self.root)), 0)
        board.write_text(before_archive, encoding="utf-8")  # a crash after the archive copy
        selected = _worklib.dispatch(str(self.root), "work-get", {"work_id": created["work_id"]})
        self.assertTrue(selected.get("archive_pending"))
        archive = board.parent / "done-tasks.md"
        archive.write_text(archive.read_text(encoding="utf-8").replace("2026-10-30", "2026-10-31"),
                           encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate legacy work ID"):
            _worklib.dispatch(str(self.root), "work-list", {"limit": 8})

    def test_legacy_work_updates_keep_unknown_check_and_exact_identity(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        first = self.run_work("create", "--title", "Same title",
                              "--intent", "Already performed", "--type", "fix",
                              "--origin", "DECOMP#COMPLETE")
        second = self.run_work("create", "--title", "Same title",
                               "--intent", "Later work", "--type", "fix",
                               "--origin", "DECOMP#OTHER")
        completed = self.run_work("complete", first["work_id"],
                                  "--operation-id", "legacy-complete-001")
        self.assertEqual((completed["state"], completed["check_status"]),
                         ("complete", "unknown"))
        self.assertIsNone(completed["started_at"])
        listed = self.run_work("list")["entries"]
        listed_completed = next(item for item in listed if item["work_id"] == first["work_id"])
        self.assertEqual(listed_completed["completed_at"], completed["completed_at"])
        self.assertEqual(self.run_work("get", second["work_id"])["state"], "queued")
        archived = self.run_work("archive", first["work_id"],
                                 "--operation-id", "legacy-archive-001")
        self.assertEqual(archived["state"], "archived")
        self.assertEqual(self.run_work("get", first["work_id"])["work_id"], first["work_id"])

    def test_legacy_common_update_verbs_preserve_work_identity(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        for action in ("rename", "attach", "reopen"):
            with self.subTest(action=action):
                created = self.run_work("create", "--title", "Original title",
                                        "--intent", "Keep this identity", "--type", "fix",
                                        "--origin", "DECOMP#" + action.upper())
                work_id = created["work_id"]
                if action == "rename":
                    changed = self.run_work("rename", work_id, "--title", "Revised title",
                                            "--operation-id", "legacy-rename-001")
                    self.assertEqual(changed["title"], "Revised title")
                elif action == "attach":
                    changed = self.run_work("attach", work_id, "--spec-id", "SPEC-LEGACY",
                                            "--plan-id", "PLAN-LEGACY",
                                            "--operation-id", "legacy-attach-001")
                    self.assertEqual((changed["spec_id"], changed["plan_id"]),
                                     ("SPEC-LEGACY", "PLAN-LEGACY"))
                else:
                    self.run_work("start", work_id, "--operation-id", "legacy-start-reopen-001")
                    self.run_work("complete", work_id, "--operation-id", "legacy-complete-reopen-001")
                    changed = self.run_work("reopen", work_id,
                                            "--operation-id", "legacy-reopen-001")
                    self.assertEqual((changed["state"], changed["check_status"]),
                                     ("active", "unknown"))
                    self.assertIsNone(changed["completed_at"])
                    self.assertEqual(changed["title"], "Original title")
                    self.assertEqual(self.run_work("get", work_id)["title"], "Original title")
                    self.assertEqual(board.read_text(encoding="utf-8").count("(started "), 1)
                self.assertEqual(changed["work_id"], work_id)
                self.assertEqual(self.run_work("get", work_id)["work_id"], work_id)

    def test_legacy_rename_refuses_a_second_origin_marker(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        created = self.run_work("create", "--title", "Original title", "--intent", "Keep one row",
                                "--type", "fix", "--origin", "DECOMP#SAFE")
        before = board.read_bytes()
        with self.assertRaises(ValueError):
            _worklib.dispatch(str(self.root), "work-update", {
                "operation_id": "legacy-unsafe-rename", "work_id": created["work_id"],
                "expected_board_sha256": created["board_sha256"], "action": "rename",
                "title": "Spoof (from DECOMP#OTHER)"})
        self.assertEqual(board.read_bytes(), before)

    def test_legacy_edit_writer_requires_selected_work_binding(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        created = self.run_work("create", "--title", "Original", "--intent", "Keep one row",
                                "--type", "fix", "--origin", "DECOMP#BOUND")
        before = board.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            code = taskwrite.main(["rename", created["work_id"], "--from=DECOMP#BOUND",
                                   "--title=Wrong caller"], root=str(self.root))
        self.assertNotEqual(code, 0)
        self.assertEqual(board.read_bytes(), before)
        self.run_work("create", "--title", "Other", "--intent", "Separate row",
                      "--type", "fix", "--origin", "DECOMP#OTHER")
        before = board.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            code = taskwrite.main(["rename", created["work_id"], "--from=DECOMP#OTHER",
                                   "--title=Wrong row"], root=str(self.root),
                                  expected_work_id=created["work_id"],
                                  expected_board_sha256=created["board_sha256"])
        self.assertNotEqual(code, 0)
        self.assertEqual(board.read_bytes(), before)

    def test_legacy_update_stale_snapshot_preserves_later_edit(self) -> None:
        board = self.root / ".codearbiter" / "open-tasks.md"
        board.parent.mkdir(parents=True)
        board.write_text("# Existing owner\n\n## In-flight\n", encoding="utf-8")
        first = self.run_work("create", "--title", "Work", "--intent", "CAS",
                              "--type", "fix", "--origin", "DECOMP#CAS")
        self.run_work("start", first["work_id"], "--operation-id", "legacy-start-001")
        current = board.read_bytes()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["complete", first["work_id"],
                              "--operation-id", "legacy-complete-stale",
                              "--expected-model-sha256", first["board_sha256"]])
        self.assertEqual(code, 1)
        refusal = json.loads(output.getvalue())
        self.assertEqual(refusal["code"], "REVISION_CONFLICT")
        self.assertIn("conflict", refusal["error"].lower())
        self.assertEqual(board.read_bytes(), current)

    def test_origin_retry_repairs_archived_work_attachment(self) -> None:
        self.client.call("create", {"operation_id": "cli-repair-spec-001", "kind": "spec",
                                    "artifact_id": "SPEC-REPAIR", "slug": "repair", "title": "Repair",
                                    "summary": "Outcome"})
        self.client.call("create", {"operation_id": "cli-repair-plan-001", "kind": "plan",
                                    "artifact_id": "PLAN-REPAIR", "slug": "repair", "title": "Repair plan",
                                    "summary": "Steps", "spec_id": "SPEC-REPAIR"})
        original = self.run_work("create", "--title", "Promoted", "--intent", "Attach after interruption",
                                 "--type", "fix", "--origin", "DECOMP-CLI#WORK-REPAIR")
        archived = self.run_work("archive", original["work_id"], "--operation-id", "cli-repair-archive-001")
        repaired = self.run_work("create", "--title", "Promoted", "--intent", "Attach after interruption",
                                 "--type", "fix", "--origin", "DECOMP-CLI#WORK-REPAIR",
                                 "--spec-id", "SPEC-REPAIR", "--plan-id", "PLAN-REPAIR")
        self.assertEqual(repaired["work_id"], original["work_id"])
        self.assertEqual((repaired["state"], repaired["check_status"]), ("archived", "unknown"))
        self.assertEqual((repaired["spec_id"], repaired["plan_id"]), ("SPEC-REPAIR", "PLAN-REPAIR"))
        self.assertEqual(repaired["revision"], archived["revision"] + 1)
        self.assertTrue(repaired["attachment_repaired"])
        replay = self.run_work("create", "--title", "Promoted", "--intent", "Attach after interruption",
                               "--type", "fix", "--origin", "DECOMP-CLI#WORK-REPAIR",
                               "--spec-id", "SPEC-REPAIR", "--plan-id", "PLAN-REPAIR")
        self.assertEqual(replay["model_sha256"], repaired["model_sha256"])

    def test_update_requires_replay_identity_to_preserve_later_edit(self) -> None:
        created = self.run_work("create", "--title", "Initial", "--intent", "Preserve later edit",
                                "--type", "fix", "--operation-id", "cli-update-create-001")
        work_id = created["work_id"]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = work.main(["rename", work_id, "--title", "First rename"])
        self.assertEqual(code, 1)
        self.assertIn("--operation-id", json.loads(output.getvalue())["error"])
        self.assertEqual(self.run_work("get", work_id)["title"], "Initial")
        expected = ("--expected-revision", str(created["revision"]),
                    "--expected-model-sha256", created["model_sha256"])
        first = self.run_work("rename", work_id, "--title", "First rename",
                              "--operation-id", "cli-update-rename-001", *expected)
        self.run_work("rename", work_id, "--title", "Later rename",
                      "--operation-id", "cli-update-rename-002")
        replay = self.run_work("rename", work_id, "--title", "First rename",
                               "--operation-id", "cli-update-rename-001", *expected)
        self.assertEqual(replay["model_sha256"], first["model_sha256"])
        self.assertEqual(self.run_work("get", work_id)["title"], "Later rename")

    def test_versioned_stdin_request_uses_only_native_work_operations(self) -> None:
        def invoke(payload: str) -> tuple[int, dict]:
            output = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(payload)), contextlib.redirect_stdout(output):
                code = work.main(["--request", "-"])
            return code, json.loads(output.getvalue())

        create = {"schema": "codearbiter.work-request/0.1.0", "operation": "work-create",
                  "request": {"operation_id": "cli-json-create-001", "title": "JSON work",
                              "intent": "One semantic call", "work_type": "fix"}}
        code, first = invoke(json.dumps(create))
        self.assertEqual(code, 0, first)
        code, replay = invoke(json.dumps(create))
        self.assertEqual(code, 0, replay)
        self.assertEqual(first["work_id"], replay["work_id"])
        code, selected = invoke(json.dumps({"schema": create["schema"], "operation": "work-get",
                                            "request": {"work_id": first["work_id"]}}))
        self.assertEqual(code, 0, selected)
        self.assertEqual(selected["title"], "JSON work")

        code, refused = invoke(json.dumps({"schema": create["schema"], "operation": "recover",
                                           "request": {}}))
        self.assertEqual(code, 1)
        self.assertIn("work operation", refused["error"])
        for internal in ("work-effect-claim", "work-effect-record", "work-effect-conflict", "work-effect-adopt"):
            code, refused = invoke(json.dumps({"schema": create["schema"], "operation": internal,
                                               "request": {}}))
            self.assertEqual(code, 1)
            self.assertIn("work operation", refused["error"])
        code, refused = invoke(json.dumps({"schema": create["schema"], "operation": [],
                                           "request": {}}))
        self.assertEqual(code, 1)
        self.assertIn("work operation", refused["error"])
        code, refused = invoke("x" * 65537)
        self.assertEqual(code, 1)
        self.assertIn("64 KiB", refused["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
