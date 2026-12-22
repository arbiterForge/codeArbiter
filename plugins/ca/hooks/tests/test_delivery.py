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
