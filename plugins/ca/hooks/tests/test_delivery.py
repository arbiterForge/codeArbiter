"""Offline delivery contract, using actual Git refs and no network."""
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delivery


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.git = lambda *args: delivery.git(self.root, *args)
        self.git("init", "-q", "-b", "trunk")
        for key, value in (("user.name", "fixture"), ("user.email", "test@example.invalid"),
                           ("codearbiter.delivery", "local-only"), ("codearbiter.defaultBranch", "trunk"),
                           ("codearbiter.checks", "linux"), ("codearbiter.reviews", "peer")):
            self.git("config", "--local", key, value)
        self.git("commit", "--allow-empty", "-m", "baseline")
        self.git("switch", "-c", "topic")
        self.git("commit", "--allow-empty", "-m", "feature")
        self.candidate = delivery.local_candidate(self.root, "trunk", "topic")
        self.proof = {"candidate": self.candidate, "checks": {"linux": "PASS"}, "reviews": {"peer": "PASS"}}

    def test_first_default_ref_requires_explicit_creation_and_review(self):
        self.git("config", "--local", "codearbiter.defaultBranch", "initial")
        with self.assertRaises(ValueError):
            delivery.local_candidate(self.root, "initial", "topic")
        candidate = delivery.local_candidate(self.root, "initial", "topic", bootstrap=True)
        self.assertIsNone(candidate["before"])
        proof = dict(self.proof, candidate=candidate)
        with self.assertRaises(ValueError):
            delivery.integrate(self.root, candidate, proof, lambda *_: False)
        delivery.integrate(self.root, candidate, proof, lambda *_: True)
        self.assertEqual(self.git("rev-parse", "initial"), candidate["head"])
        with self.assertRaises(ValueError):
            delivery.local_candidate(self.root, "initial", "topic", bootstrap=True)

    def test_fast_forward(self):
        result = delivery.integrate(self.root, self.candidate, self.proof, lambda *_: True)
        self.assertEqual(self.git("rev-parse", "trunk"), self.candidate["head"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn(self.candidate["before"], Path(result["receipt"]).read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            delivery.integrate(self.root, self.candidate, self.proof, lambda *_: True)

    def test_refusal(self):
        for proof, consent in ((self.proof, False), (dict(self.proof, reviews={}), True),
                               (dict(self.proof, checks={"linux": "CANCELLED"}), True),
                               (dict(self.proof, checks={"other": "PASS"}), True)):
            with self.assertRaises(ValueError):
                delivery.integrate(self.root, self.candidate, proof, lambda *_: consent)
        def moved(*args):
            self.git("commit", "--allow-empty", "-m", "late")
            return True
        with self.assertRaises(ValueError):
            delivery.integrate(self.root, self.candidate, self.proof, moved)
        self.assertEqual(self.git("rev-parse", "trunk"), self.candidate["before"])

    def test_provider_binding(self):
        self.git("remote", "add", "origin", "git@forge.example:org/project.git")
        with self.assertRaises(ValueError):
            delivery.local_candidate(self.root, "trunk", "topic")
        result = delivery.resolve(self.root, "gitea", "origin", "forge.example", "org/project")
        self.assertEqual(result["merge_head_field"], "head_commit_id")
        self.git("remote", "set-url", "--push", "origin", "https://github.com/org/project.git")
        with self.assertRaises(ValueError):
            delivery.resolve(self.root, "gitea", "origin", "forge.example", "org/project")
        self.git("remote", "set-url", "origin", "https://github.com/org/project.git")
        result = delivery.resolve(self.root, "github", "origin", "github.com", "org/project")
        self.assertEqual(result["merge_method"], "PUT")
        self.assertFalse(result["merge_authorized"])

    def test_actions_require_the_current_trusted_run(self):
        head = self.candidate["head"]
        target = {"provider": "gitea", "api": "https://forge.example/api/v1/repos/org/project",
                  "repository": "org/project"}
        status = {"context": "check", "id": 2, "status": "success",
                  "target_url": "/org/project/actions/runs/3/jobs/4"}
        done = {"head_sha": head, "status": "completed", "conclusion": "success"}
        run = dict(done, id=3, path="test.yaml@refs/heads/topic", event="push")
        job = dict(done, id=4, name="test", runner_id=7, run_id=3)
        def send(method, url, data):
            if url.endswith("/jobs/4"):
                return job
            if url.endswith("/runs/3"):
                return run
            return [dict(status, id=1, status="pending"), status] if "page=1" in url else []
        client = delivery.Gitea(target, send)
        policy = {"check": {"runner_id": 7, "path": run["path"], "event": "push", "job": "test"}}
        self.assertEqual(client.statuses(head, policy)["check"], status)
        for row, key, value in ((job, "runner_id", 8), (run, "head_sha", "other"),
                                (job, "conclusion", "cancelled"), (status, "status", "pending")):
            original = row[key]
            row[key] = value
            with self.assertRaises(ValueError):
                client.statuses(head, policy)
            row[key] = original
        with self.assertRaises(ValueError):
            delivery.Gitea.https(target, "https://other.example", None, None)
        denied = delivery.Gitea.https(target, target["api"], None, lambda *_: False)
        with self.assertRaises(ValueError):
            denied.request("POST", "issues", {})

class IssueWorkflow(unittest.TestCase):
    def test_issue_readback_retry_and_close(self):
        target = {"provider": "gitea", "api": "https://forge.example/api/v1/repos/org/project"}
        rows, writes = [], []

        def send(method, url, data):
            if method == "GET":
                if "?" in url:
                    return rows if url.endswith("&page=1") else []
                return rows[0]
            writes.append(method)
            if method == "POST":
                rows.append(dict(data, state="open", number=7))
            else:
                rows[0].update(data)
            return rows[0]

        adapter = delivery.Gitea(target, send)
        for state in ("open", "open", "closed", "closed"):
            result = adapter.issue("WORK-7", "Title", "Details", state)
            self.assertEqual(result["state"], state)
        self.assertEqual(writes, ["POST", "PATCH"])
        rows.append(dict(rows[0], number=8))
        with self.assertRaises(ValueError):
            adapter.issue("WORK-7", "Title", "Details")
        self.assertEqual(writes, ["POST", "PATCH"])
