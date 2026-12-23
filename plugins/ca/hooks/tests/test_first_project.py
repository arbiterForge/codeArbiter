"""Regression checks for first-session behavior. Uses only disposable repositories."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HOOKS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOOKS))
import _bashguardlib as guard
import _scopelib as scope
from _sensitivelib import SECRET_RE


class FirstProject(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        subprocess.run(["git", "init", "-q", "-b", "trunk"], cwd=self.root, check=True)

    def test_scopes(self):
        for check, names in (
            (scope.is_ci_path, ".gitea/workflows/x.yml .forgejo/workflows/x.yaml .woodpecker.yml .drone.yml"),
            (scope.is_deploy_path, "compose.yaml src/Containerfile foo.service ansible/main.yml"),
            (scope.is_migration_path, "schema.sql"),
        ):
            for name in names.split():
                with self.subTest(name=name):
                    self.assertTrue(check(name, str(self.root)))
                    self.assertFalse(check("docs/example.md", str(self.root)))

    def test_manifests(self):
        for name in ("requirements.lock requirements-dev.lock uv.lock poetry.lock Pipfile Cargo.lock "
                     "go.sum pom.xml build.gradle Gemfile composer.json a.csproj requirements-dev.txt").split():
            self.assertTrue(scope.is_dependency_path("sub/" + name), name)
        self.assertFalse(scope.is_dependency_path("docs/notpackage.json"))

    def test_commit_arguments(self):
        for sep in ("\n", "\r\n", "; ", " && "):
            cmd = sep.join(["git commit -m 'first'", "git log", "git status --untracked-files=all"])
            args = guard.COMMIT_RE.search(cmd).group("args")
            self.assertEqual([], guard.commit_pathspecs(args))
        self.assertIn("two", guard.COMMIT_RE.search("git commit -m 'one\ntwo'").group("args"))

    def test_quoted_search(self):
        self.assertNotIn("git add", guard._read_only_rg_pattern_view("grep -rn 'git add -A' ."))
        cmd = "grep -rn 'text' . && git add -A"
        self.assertEqual(cmd, guard._read_only_rg_pattern_view(cmd))

    def test_sensitive_shapes(self):
        self.assertTrue(SECRET_RE.search("PASSWORD=" + "fixture" * 3))
        self.assertTrue(SECRET_RE.search("-----BEGIN " + "OPENSSH PRIVATE KEY-----"))
        self.assertFalse(SECRET_RE.search("PASSWORD=" + "${FROM_ENV}"))

    def test_history_scope(self):
        from unittest.mock import patch
        subprocess.run(["git", "config", "codearbiter.protectedBranch", "trunk"], cwd=self.root, check=True)
        with patch.object(guard, "block", side_effect=SystemExit(2)):
            with self.assertRaises(SystemExit):
                guard._check_history("git merge topic", self.root)
            guard._check_history("git merge-base HEAD topic", self.root)
            guard._check_history("git branch --list", self.root)
            guard._check_history("git reset -- file", self.root)
            subprocess.run(["git", "switch", "-c", "topic"], cwd=self.root, check=True, capture_output=True)
            guard._check_history("git merge trunk", self.root)

    def test_declaration_diagnostics(self):
        import doctor
        from unittest.mock import patch
        cad = self.root / ".codearbiter"
        cad.mkdir()
        (cad / "CONTEXT.md").write_bytes(b"---\narbiter: enabled\n---\n")
        with patch.object(doctor, "warn") as warnings:
            doctor.check_declarations(str(self.root))
        self.assertIn("allowed-licenses", str(warnings.call_args_list))
        self.assertEqual([p.name for p in cad.iterdir()], ["CONTEXT.md"])

    def test_preflight(self):
        import _firstproject
        _firstproject.require_git(self.root)
        with self.assertRaisesRegex(ValueError, "helpers"):
            _firstproject.require_html(self.root, self.root / "hooks" / "init-codearbiter.py")

    def test_direct_decision(self):
        directory = self.root / ".codearbiter" / "decisions"
        directory.mkdir(parents=True)
        (directory.parent / "CONTEXT.md").write_bytes(b"---\narbiter: enabled\n---\n")
        (directory / "0001-format.md").write_bytes(b"# Format\n")
        log = directory / "decision-log.md"
        import json
        attempted = subprocess.run(
            [sys.executable, str(HOOKS / "pre-write.py")], cwd=self.root,
            input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(log),
                              "content": "First choice"}}).encode(), capture_output=True,
            env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root), CLAUDE_PLUGIN_ROOT=str(HOOKS.parent)))
        self.assertEqual(attempted.returncode, 2)
        self.assertIn(b"append-decision.py", attempted.stderr)
        self.assertFalse(log.exists())

        def record(choice):
            return subprocess.run([sys.executable, str(HOOKS / "append-decision.py"),
                                   "--adr", "0001-format", "--decider", "tester", "--choice", choice,
                                   "--basis", "interoperability"], cwd=self.root, capture_output=True)
        self.assertEqual(record("JSON").returncode, 0)
        before = log.read_bytes()
        self.assertIn(b"DECISION-0001", before)
        self.assertNotEqual(record("second\n## DECISION-0002").returncode, 0)
        self.assertEqual(log.read_bytes(), before)
        self.assertEqual(record("UTF-8").returncode, 0)
        self.assertTrue(log.read_bytes().startswith(before))
        self.assertIn(b"DECISION-0002", log.read_bytes())
        self.assertFalse((directory / "adr-lifecycle.jsonl").exists())

    def test_triage(self):
        cad = self.root / ".codearbiter"
        cad.mkdir()
        (cad / "CONTEXT.md").write_text("---\narbiter: enabled\n---\n", encoding="utf-8")
        subprocess.run(["git", "config", "user.email", "author@example.invalid"], cwd=self.root, check=True)
        for lane in ("small", "full"):
            subprocess.run([sys.executable, str(HOOKS / "append-triage.py"), "--lane", lane,
                            "--scope", "one outcome", "--basis", "reviewed"], cwd=self.root, check=True)
        rows = (cad / "triage.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(rows))
        self.assertIn("Z] | BY: author@example.invalid | LANE: full", rows[1])

    def test_readiness(self):
        import _readiness as r
        docs = {}
        for group in r.GROUPS.values():
            for owner, keys in group.items():
                for key in keys:
                    item = dict(title=key, basis="user-reported", statement="Confirmed choice")
                    if key in r.COMMANDS:
                        purpose = "other" if key in ("audit", "coverage") else key
                        item.update(type="command", command=dict(purpose=purpose, argv=["fixture"], cwd="."))
                    docs.setdefault(owner, []).append(item)
        self.assertFalse(r.inventory(docs.get, "all")["missing"])
        for owner, rows in docs.items():
            for row in rows:
                row["basis"] = "unknown"
                self.assertEqual([row["title"]], [m["key"] for m in r.inventory(docs.get, "all")["missing"]])
                row["basis"] = "user-reported"
        docs["tech-stack"].append(docs["tech-stack"][0])
        self.assertEqual("conflict", r.inventory(docs.get, "all")["missing"][0]["reason"])

    def test_decision_capture_and_drift(self):
        import _readiness as ready
        import json
        cad = self.root / ".codearbiter"
        cad.mkdir()
        for owner, keys in ready.GROUPS["setup"].items():
            path = self.root / ready.LEGACY_PATHS[owner]
            prefix = "---\narbiter: enabled\n---\n" if owner == "project" else ""
            path.write_text(prefix + "".join(f"- {k} [user-reported]: Fixture {k}\n" for k in keys),
                            encoding="utf-8")
        def check(request=False):
            return ready.review(self.root, lambda name: ready.legacy_records(self.root, name),
                                "setup", request=request)
        def reply(code):
            return subprocess.run([sys.executable, str(HOOKS / "prompt-submit.py")],
                                  input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "test",
                                                    "cwd": str(self.root), "prompt": code}),
                                  env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)},
                                  cwd=self.root, text=True, capture_output=True, check=True)
        first = check(True)
        self.assertFalse(first["confirmed"])
        reply(first["reply"])
        self.assertTrue(check()["confirmed"])
        policy = self.root / ready.LEGACY_PATHS["security-controls"]
        policy.write_text(policy.read_text(encoding="utf-8").replace("Fixture allowed-licenses", "MIT"),
                          encoding="utf-8")
        reply(first["reply"])
        self.assertEqual(check()["unconfirmed"], ["allowed-licenses"])
        request = check(True)
        policy.write_text(policy.read_text(encoding="utf-8").replace("MIT", "ISC"), encoding="utf-8")
        reply(request["reply"])
        self.assertFalse(check()["confirmed"])
        reply(check(True)["reply"])
        self.assertTrue(check()["confirmed"])
        self.assertFalse(check()["execution_authorized"])

    def test_questions_reconcile_only_owned_rows(self):
        import _readiness as ready
        cad = self.root / ".codearbiter"
        cad.mkdir()
        (cad / "CONTEXT.md").write_bytes(b"---\narbiter: enabled\n---\n")
        file = cad / "open-questions.md"
        human = b"# Open questions\r\n- [CONFIRM-14] User question\r\n"
        file.write_bytes(human)
        status = {"phase": "setup", "missing": [{"key": "allowed-licenses"}], "unconfirmed": []}
        ready.sync_questions(self.root, status)
        before = file.read_bytes()
        self.assertEqual(before.count(b"CONFIRM-"), 2)
        ready.sync_questions(self.root, status)
        self.assertEqual(file.read_bytes(), before)
        ready.sync_questions(self.root, dict(status, missing=[]))
        self.assertEqual(file.read_bytes(), human)
        ready.sync_questions(self.root, status)
        self.assertEqual(file.read_bytes(), before)
        file.write_bytes(before.replace(b"Confirm allowed", b"Human edit to allowed"))
        with self.assertRaises(ValueError):
            ready.sync_questions(self.root, status)
        self.assertIn(b"Human edit", file.read_bytes())

    def test_question_lock_uses_the_same_root_as_the_file(self):
        import _readiness as ready
        cad = self.root / ".codearbiter"
        cad.mkdir()
        (cad / "CONTEXT.md").write_bytes(b"---\narbiter: enabled\n---\n")
        questions = cad / "open-questions.md"
        questions.write_bytes(b"# Open questions\n")
        with tempfile.TemporaryDirectory() as parent:
            alias = Path(parent) / "alias"
            try:
                alias.symlink_to(self.root, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"directory symlink unavailable: {error}")
            status = {"phase": "setup", "missing": [{"key": "allowed-licenses"}], "unconfirmed": []}
            ready.sync_questions(alias, status)
            ready.sync_questions(self.root, status)
            self.assertEqual(questions.read_bytes().count(b"Confirm allowed-licenses"), 1)

    def test_configured_branch(self):
        subprocess.run(["git", "config", "codearbiter.protectedBranch", "trunk"], cwd=self.root, check=True)
        for branch in ("trunk", "MAIN", "master"):
            self.assertTrue(guard.is_protected_branch(branch, self.root))
        self.assertFalse(guard.is_protected_branch("topic", self.root))

    def test_event_does_not_touch_history(self):
        from unittest.mock import patch
        import _hooklib
        cad = self.root / ".codearbiter"
        cad.mkdir()
        log = cad / "gate-events.log"
        log.write_bytes(b"prior\n")
        with patch.object(_hooklib, "project_root", return_value=str(self.root)):
            _hooklib._log_gate_event("BLOCK", "fixture", "test")
        self.assertEqual(log.read_bytes(), b"prior\n")
        logs = list((self.root / ".git" / "codearbiter-events").glob("*/gate-events.log"))
        self.assertEqual(1, len(logs))
        self.assertIn("fixture", logs[0].read_text(encoding="utf-8"))

    def test_inline_budget(self):
        import runpy
        prompt = runpy.run_path(str(HOOKS / "prompt-submit.py"))
        for mode in ("arbiter", "ops", "dangerous"):
            output = prompt["_inline_rules"]("plugin", mode, "文" * 2000)
            self.assertLessEqual(len(output.encode("utf-8")), 1798)
            self.assertTrue(output.endswith(prompt["_modelib"].PERSONA_SENTINEL))

    def test_staged_dependency(self):
        import _readiness
        (self.root / "uv.lock").write_bytes(b"")
        subprocess.run(["git", "add", "uv.lock"], cwd=self.root, check=True)
        self.assertEqual(["uv.lock"], _readiness.staged_dependencies(self.root))

    def test_batch(self):
        from _adrlifecyclewrite import append_batch
        repo = self.root
        decisions = repo / ".codearbiter" / "decisions"
        decisions.mkdir(parents=True)
        rows = []
        for n in ("0001", "0002", "0003"):
            stem = n + "-choice"
            (decisions / (stem + ".md")).write_text(
                "---\nstatus: accepted\ndate: 2026-12-22\ntitle: Choice\ndecided-by: User\nsupersedes: none\n---\n"
                f"# ADR-{n} - Choice\n\n## Status\nAccepted\n\n## Context\nFixture\n\n## Decision\nUse an index.\n",
                encoding="utf-8")
            rows.append(dict(adr=stem, obligations=[dict(id=stem + ".1", section="Decision", text="Use an index.")]))
        subprocess.run(["git", "add", ".codearbiter/decisions"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "baseline"], cwd=repo, check=True)
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo).decode().strip()
        ledger = decisions / "adr-lifecycle.jsonl"
        with self.assertRaises(ValueError):
            append_batch(repo, head, rows + rows[:1], "reviewer")
        self.assertFalse(ledger.exists())
        self.assertEqual(len(append_batch(repo, head, rows, "reviewer")), 3)
        self.assertEqual(len(ledger.read_bytes().splitlines()), 3)
        with self.assertRaises(ValueError):
            append_batch(repo, head, rows, "reviewer")
        self.assertEqual(len(ledger.read_bytes().splitlines()), 3)

    def test_dormant_session(self):
        home = self.root / "home"
        home.mkdir()
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root), CLAUDE_PLUGIN_ROOT=str(HOOKS.parent),
                   HOME=str(home), USERPROFILE=str(home))
        subprocess.run([sys.executable, str(HOOKS / "session-start.py")], cwd=self.root,
                       input=b'{"session_id":"fixture"}', env=env, check=True)
        self.assertFalse((self.root / ".codearbiter").exists())

class FollowUp(unittest.TestCase):
    def test_repeated_notice(self):
        import contextlib
        import io
        import runpy
        from types import SimpleNamespace
        module = runpy.run_path(str(HOOKS / "prompt-submit.py"))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            module["_emit_notice"](SimpleNamespace(name="claude"), "文" * 2500)
        self.assertLess(len(output.getvalue().encode()), 1800)
        self.assertIn(module["_modelib"].PERSONA_SENTINEL, output.getvalue())

    def test_unborn_scan_and_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            def scan():
                return subprocess.run([sys.executable, str(HOOKS / "git-enforce.py"), "scan-staged"],
                                      cwd=root, capture_output=True)
            subprocess.run(["git", "init", "-q", "-b", "feature/bootstrap"], cwd=root, check=True)
            self.assertNotEqual(scan().returncode, 0)
            subprocess.run([sys.executable, str(HOOKS / "init-codearbiter.py"), "--format", "markdown",
                            "--root", str(root)], cwd=root, capture_output=True, check=True)
            header = (root / ".codearbiter/overrides.log").read_text(encoding="utf-8")
            self.assertIn("BY: <git user.email>", header)
            note = root / "README.md"
            note.write_text("A baseline\n")
            subprocess.run(["git", "add", "README.md"], cwd=root, check=True)
            self.assertEqual(scan().returncode, 0)
            note.write_text('password = "synthetic-test"\n')
            subprocess.run(["git", "add", "README.md"], cwd=root, check=True)
            self.assertNotEqual(scan().returncode, 0)
