#!/usr/bin/env python3
"""Hermetic tests for RA-11 release-state classification."""

from __future__ import annotations

import importlib.util
import hashlib
import io
import json
import copy
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout


HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
MODULE_PATH = HERE / "check_command_route_release_state.py"
SPEC = importlib.util.spec_from_file_location("command_route_release_state", MODULE_PATH)
RELEASE_STATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RELEASE_STATE)


EXPECTED_TAG = "v2.17.0"
EXPECTED_COMMIT = "a" * 40


def evidence(**overrides):
    value = {
        "lookup": "available",
        "tagExists": True,
        "tagCommit": EXPECTED_COMMIT,
        "tagContainsRegistry": True,
        "tagRegistryMatches": True,
        "tagManifestVersion": "2.17.0",
        "release": {
            "draft": False,
            "tag_name": EXPECTED_TAG,
            "target_commitish": EXPECTED_COMMIT,
        },
    }
    value.update(overrides)
    return value


class ReleaseStateClassifierTest(unittest.TestCase):
    def classify(self, **overrides):
        return RELEASE_STATE.classify_release_state(
            expected_tag=EXPECTED_TAG,
            expected_version="2.17.0",
            evidence=evidence(**overrides),
        )

    def test_absent_tag_and_absent_release_is_a_planned_candidate(self):
        self.assertEqual(
            self.classify(
                lookup="missing",
                tagExists=False,
                tagCommit=None,
                tagContainsRegistry=False,
                tagRegistryMatches=False,
                tagManifestVersion=None,
                release=None,
            ),
            "planned",
        )

    def test_exact_non_draft_release_is_published(self):
        self.assertEqual(self.classify(), "published")

    def test_tag_without_a_release_is_not_publication(self):
        self.assertEqual(self.classify(lookup="missing", release=None), "tag-only")

    def test_draft_release_is_not_publication(self):
        release = dict(evidence()["release"], draft=True)
        self.assertEqual(self.classify(release=release), "draft")

    def test_api_unavailability_is_distinct_and_fail_closed(self):
        self.assertEqual(
            self.classify(lookup="unavailable", release=None),
            "api-unavailable",
        )

    def test_release_tag_mismatch_is_not_publication(self):
        release = dict(evidence()["release"], tag_name="v2.17.1")
        self.assertEqual(self.classify(release=release), "mismatch")

    def test_release_target_mismatch_is_not_publication(self):
        release = dict(evidence()["release"], target_commitish="b" * 40)
        self.assertEqual(self.classify(release=release), "mismatch")

    def test_tag_payload_mismatch_is_not_publication(self):
        for field, value in (
            ("tagContainsRegistry", False),
            ("tagRegistryMatches", False),
            ("tagManifestVersion", "2.17.1"),
        ):
            with self.subTest(field=field):
                self.assertEqual(self.classify(**{field: value}), "mismatch")


class DeclarationTest(unittest.TestCase):
    def metadata(self):
        return {
            "publishedWithoutMetadata": "2.16.0",
            "firstContainingRelease": "2.17.0",
        }

    def test_first_candidate_accepts_its_initial_manifest(self):
        declaration = RELEASE_STATE.validate_target_declaration(
            "claude", self.metadata(), "2.17.0", "v"
        )
        self.assertEqual(declaration.version, "2.17.0")
        self.assertEqual(declaration.tag, "v2.17.0")

    def test_later_manifest_does_not_rebase_the_first_release_or_force_a_bump(self):
        declaration = RELEASE_STATE.validate_target_declaration(
            "claude", self.metadata(), "2.18.0", "v"
        )
        self.assertEqual(declaration.version, "2.17.0")
        self.assertEqual(declaration.tag, "v2.17.0")

    def test_manifest_behind_the_declared_first_release_fails_closed(self):
        with self.assertRaisesRegex(RELEASE_STATE.ContractError, "behind"):
            RELEASE_STATE.validate_target_declaration(
                "claude", self.metadata(), "2.16.1", "v"
            )

    def test_public_compatibility_policy_names_both_payload_proofs(self):
        policy = (
            REPO / "core" / "surface" / "includes" / "command-compatibility.md"
        ).read_text(encoding="utf-8")
        normalized = " ".join(policy.split())
        self.assertIn("matching registry declaration", normalized)
        self.assertIn("matching payload version", normalized)


class ApiResponseTest(unittest.TestCase):
    def test_http_404_is_missing_while_transport_failure_is_unavailable(self):
        missing = "HTTP/2.0 404 Not Found\ncontent-type: application/json\n\n{}\n"
        self.assertEqual(RELEASE_STATE.parse_api_response(1, missing), ("missing", None))
        self.assertEqual(RELEASE_STATE.parse_api_response(1, ""), ("unavailable", None))

    def test_http_200_returns_release_json(self):
        response = (
            "HTTP/2.0 200 OK\ncontent-type: application/json\n\n"
            '{"draft":false,"tag_name":"v2.17.0","target_commitish":"' +
            EXPECTED_COMMIT + '"}\n'
        )
        lookup, release = RELEASE_STATE.parse_api_response(0, response)
        self.assertEqual(lookup, "available")
        self.assertEqual(release["tag_name"], EXPECTED_TAG)


class PrePublishReleaseListTest(unittest.TestCase):
    def classify(self, pages, *, exit_code=0):
        return RELEASE_STATE.classify_release_list(
            EXPECTED_TAG,
            exit_code,
            json.dumps(pages),
        )

    def test_an_authenticated_complete_empty_list_is_missing(self):
        self.assertEqual(
            self.classify([[]]),
            "missing",
        )

    def test_exact_non_draft_release_in_any_page_is_published(self):
        self.assertEqual(
            self.classify([
                [{"draft": False, "tag_name": "v2.16.0"}],
                [{"draft": False, "tag_name": EXPECTED_TAG}],
            ]),
            "published",
        )

    def test_an_exact_draft_is_detected_instead_of_hidden_as_missing(self):
        self.assertEqual(
            self.classify([[{"draft": True, "tag_name": EXPECTED_TAG}]]),
            "draft",
        )

    def test_api_failure_malformed_entries_and_duplicate_tags_fail_closed(self):
        cases = (
            (1, "[]", "api-unavailable"),
            (0, "not-json", "mismatch"),
            (0, json.dumps([{"draft": False, "tag_name": EXPECTED_TAG}]), "mismatch"),
            (0, json.dumps([[["not-a-release"]]]), "mismatch"),
            (0, json.dumps([[{"draft": "false", "tag_name": EXPECTED_TAG}]]), "mismatch"),
            (
                0,
                json.dumps([[
                    {"draft": False, "tag_name": EXPECTED_TAG},
                    {"draft": True, "tag_name": EXPECTED_TAG},
                ]]),
                "mismatch",
            ),
        )
        for exit_code, response, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(
                    RELEASE_STATE.classify_release_list(EXPECTED_TAG, exit_code, response),
                    expected,
                )


class ObserveIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name) / "repo"
        self.evidence_dir = Path(self.temporary.name) / "evidence"
        self.repo.mkdir()
        self.evidence_dir.mkdir()
        subprocess.run(["git", "init", "--quiet"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "test"], cwd=self.repo, check=True)
        subprocess.run(
            ["git", "config", "user.email", "test@example.invalid"],
            cwd=self.repo,
            check=True,
        )
        registry = {
            "schemaVersion": 1,
            "commands": json.loads((REPO / RELEASE_STATE.REGISTRY_PATH).read_bytes())["commands"],
            "compatibility": {
                "clockStarts": "confirmed-non-draft-github-release",
                "removalRequires": {
                    "minimumVersion": {"claude": "3.0.0", "codex": "1.0.0", "pi": "1.0.0"},
                    "decision": "separately-approved-named-removal",
                    "evidence": "fresh-exact-confirmed-non-draft-release",
                },
                "targets": {
                    "claude": {
                        "publishedWithoutMetadata": "2.16.0",
                        "firstContainingRelease": "2.17.0",
                    },
                    "codex": {
                        "publishedWithoutMetadata": "0.8.0",
                        "firstContainingRelease": "0.9.0",
                    },
                    "pi": {
                        "publishedWithoutMetadata": "0.9.0",
                        "firstContainingRelease": "0.10.0",
                    },
                },
            },
        }
        self._write("core/surface/command-routes.json", registry)
        self._write("plugins/ca/.claude-plugin/plugin.json", {"version": "2.17.0"})
        self._write("plugins/ca-codex/.codex-plugin/plugin.json", {"version": "0.9.0"})
        self._write("plugins/ca-pi/package.json", {"version": "0.10.0"})
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "--quiet", "-m", "candidate"], cwd=self.repo, check=True)
        self.commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        for target, tag in (
            ("claude", "v2.17.0"),
            ("codex", "ca-codex-v0.9.0"),
            ("pi", "ca-pi-v0.10.0"),
        ):
            subprocess.run(["git", "tag", tag], cwd=self.repo, check=True)
            self._write_response(target, tag)

    def _write(self, relative: str, document: dict):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document) + "\n", encoding="utf-8")

    def _write_response(self, target: str, tag: str):
        release = {
            "draft": False,
            "tag_name": tag,
            "target_commitish": self.commit,
        }
        response = (
            "HTTP/2.0 200 OK\ncontent-type: application/json\n\n"
            + json.dumps(release)
            + "\n"
        )
        (self.evidence_dir / f"{target}.http").write_text(response, encoding="utf-8")
        (self.evidence_dir / f"{target}.exit").write_text("0\n", encoding="utf-8")

    def observe(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = RELEASE_STATE.main(
                [
                    "observe",
                    "--repo",
                    str(self.repo),
                    "--evidence-dir",
                    str(self.evidence_dir),
                ]
            )
        return code, output.getvalue()

    def test_exact_tags_payloads_and_release_responses_pass_end_to_end(self):
        code, output = self.observe()
        self.assertEqual(code, 0, output)
        self.assertEqual(output.count(": published"), 3)

    def test_observer_refuses_missing_retirement_prerequisites_or_unknown_policy(self):
        path = self.repo / "core/surface/command-routes.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        valid = original["compatibility"]["removalRequires"]
        cases = ["minor-release-with-changelog-notice", {"minimumVersion": valid["minimumVersion"]}]
        for key in ("decision", "evidence"):
            missing = copy.deepcopy(valid)
            del missing[key]
            cases.append(missing)
        for target in ("claude", "codex", "pi"):
            wrong_floor = copy.deepcopy(valid)
            wrong_floor["minimumVersion"][target] = "0.0.0"
            cases.append(wrong_floor)
        cases.append(dict(valid, automaticApproval=True))
        for rule in cases:
            with self.subTest(rule=rule):
                changed = copy.deepcopy(original)
                changed["compatibility"]["removalRequires"] = rule
                path.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(RELEASE_STATE.ContractError, "removalRequires"):
                    RELEASE_STATE.load_declarations(self.repo)
        path.write_text(json.dumps(original), encoding="utf-8")
        self.assertEqual(len(RELEASE_STATE.load_declarations(self.repo)), 3)

    def test_tag_only_response_fails_the_aggregate_end_to_end(self):
        (self.evidence_dir / "claude.http").write_text(
            "HTTP/2.0 404 Not Found\ncontent-type: application/json\n\n{}\n",
            encoding="utf-8",
        )
        (self.evidence_dir / "claude.exit").write_text("1\n", encoding="utf-8")
        code, output = self.observe()
        self.assertEqual(code, 1)
        self.assertIn("claude: v2.17.0: tag-only", output)


class RetirementGateTest(unittest.TestCase):
    """A well-formed candidate and the declaration are not a retirement decision."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name).resolve()
        self.registry = json.loads((REPO / RELEASE_STATE.REGISTRY_PATH).read_bytes())
        self.versions = self.registry['compatibility']['removalRequires']['minimumVersion']
        for host, config in RELEASE_STATE.TARGETS.items():
            self.write_json(config['manifest'], {'version': self.versions[host]})

    def write_json(self, relative, value):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')

    def remove(self, alias):
        commands = self.registry['commands']
        previous = commands.pop(alias)
        owner = commands[previous['canonical']]
        owner['legacyRoutes'].remove(alias)
        owner['modes'].remove(previous['replacement'].split(' ', 1)[1])
        if not owner['modes']:
            del owner['modes']
        self.write_json(RELEASE_STATE.REGISTRY_PATH, self.registry)

    def assess(self, *args):
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            code = RELEASE_STATE.main(['declarations', '--repo', str(self.repo), *args])
        return code, errors.getvalue()

    def test_version_floor_and_policy_do_not_authorize_a_missing_alias(self):
        self.remove('watch')
        code, error = self.assess()
        self.assertNotEqual(code, 0, 'candidate silently dropped watch without a named decision')
        self.assertIn('watch', error)
        self.assertIn('decision', error)

    def prepare_history(self, *, notice='{{CMD:pr}} --watch', tag_version=None, alias=True):
        # Synthetic first-containing tags have the historical metadata shape,
        # not today's declaration. No test writes to the real repository.
        historical = copy.deepcopy(self.registry)
        policy = historical['compatibility']
        policy['removalRequires'] = 'separately-approved-major'
        if not alias:
            del historical['commands']['watch']
        for target, metadata in policy['targets'].items():
            metadata['retainThrough'] = '2.x' if target == 'claude' else '0.x'
            metadata['earliestRemoval'] = self.versions[target]
            version = metadata['firstContainingRelease']
            if target == 'codex' and tag_version:
                version = tag_version
            self.write_json(RELEASE_STATE.TARGETS[target]['manifest'], {'version': version})
        self.write_json(RELEASE_STATE.REGISTRY_PATH, historical)
        if notice is not None:
            path = self.repo / 'core/surface/commands/watch.md'
            path.parent.mkdir(parents=True)
            path.write_text('<!-- catalog-compatibility-notice:start -->\n'
                            f'> Compatibility route. Prefer `{notice}` for new usage.\n'
                            '<!-- catalog-compatibility-notice:end -->\n', encoding='utf-8')

        def git(*args):
            return RELEASE_STATE._git(self.repo, *args).stdout.strip()

        approved_spec = b"Fixture only: separately approved removal of watch.\n"
        (self.repo / 'core/approved.md').write_bytes(approved_spec)
        git('init', '--quiet')
        git('add', '--', 'core', 'plugins')
        git('-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
            'commit', '--quiet', '-m', 'first-containing payloads')
        commit = git('rev-parse', 'HEAD')
        self.refs = {}
        self.releases = []
        identities = []
        for number, (target, config) in enumerate(RELEASE_STATE.TARGETS.items(), 1):
            tag = config['tagPrefix'] + policy['targets'][target]['firstContainingRelease']
            git('tag', tag)
            self.refs['git/ref/tags/' + tag] = {
                'ref': 'refs/tags/' + tag, 'object': {'type': 'commit', 'sha': commit}}
            self.releases.append({'id': number, 'draft': False, 'tag_name': tag,
                                  'target_commitish': 'main'})
            identities.append(RELEASE_STATE.ReleaseIdentity(target, tag, commit, commit, number))
            self.write_json(config['manifest'], {'version': self.versions[target]})
        self.remove('watch')
        self.decision = RELEASE_STATE.RetirementDecision(
            'watch', git('rev-parse', 'HEAD:core/approved.md'), hashlib.sha256(approved_spec).hexdigest(),
            tuple(sorted(self.versions.items())), tuple(identities))
        self.initial = self.final = json.dumps([self.releases])

    def approved(self, *decisions):
        # This trusted, separately reviewed owner is empty in production.
        # A candidate file or a CLI flag cannot manufacture an approval.
        from major_readiness import command

        readings = iter((self.initial, self.final))

        def transport(argv, **kwargs):
            if argv[0] == 'git':
                return command(argv, **kwargs)
            endpoint = 'repos/arbiterForge/codeArbiter/'
            self.assertEqual(argv[:6], ['gh', 'api', '--hostname', 'github.com', '--method', 'GET'])
            if argv[6:-1] == ['--paginate', '--slurp']:
                self.assertEqual(argv[-1], endpoint + 'releases?per_page=100')
                response = next(readings)
                if response is None:
                    raise OSError('API unavailable')
                return response.encode('utf-8')
            self.assertEqual(len(argv), 7)
            self.assertTrue(argv[-1].startswith(endpoint + 'git/ref/tags/'))
            return json.dumps(self.refs[argv[-1].removeprefix(endpoint)]).encode('utf-8')

        errors = io.StringIO()
        with mock.patch.object(RELEASE_STATE, 'APPROVED_RETIREMENTS', decisions or (self.decision,)), \
             mock.patch('major_readiness.command', side_effect=transport), \
             redirect_stdout(io.StringIO()), redirect_stderr(errors):
            code = RELEASE_STATE.main(['retirement', '--repo', str(self.repo)])
        if code == 0:
            self.assertEqual(list(readings), [], 'qualification requires a fresh final API read')
        return code, errors.getvalue()

    def test_approved_named_removal_requires_complete_published_history(self):
        self.prepare_history()
        original = (self.repo / RELEASE_STATE.REGISTRY_PATH).read_bytes()
        self.assertEqual(self.approved(), (0, ''))
        self.assertEqual((self.repo / RELEASE_STATE.REGISTRY_PATH).read_bytes(), original)
        for key, value in (('draft', True), ('tag_name', 'ca-codex-v0.9.1'),
                           ('target_commitish', 'b' * 40), ('target_commitish', ' '),
                           ('id', 999), ('id', True)):
            with self.subTest(key=key, value=value):
                rows = copy.deepcopy(self.releases)
                rows[1][key] = value
                self.initial = json.dumps([rows])
                self.assertNotEqual(self.approved()[0], 0)
        for value in ([self.releases[:-1]], [self.releases + self.releases[:1]], [], {}, [[None]]):
            with self.subTest(value=value):
                self.initial = json.dumps(value)
                self.assertNotEqual(self.approved()[0], 0)
        for response in (None, 'not-json', self.final.replace('"draft": false', '"draft": true, "draft": false')):
            with self.subTest(response=response):
                self.initial = response
                self.assertNotEqual(self.approved()[0], 0)

    def test_approval_cannot_cover_other_routes_versions_or_duplicate_decisions(self):
        self.prepare_history()
        for other in ('cleanup', 'new-skill', '*'):
            with self.subTest(other=other):
                self.assertNotEqual(self.approved(self.decision._replace(route=other))[0], 0)
        self.assertNotEqual(self.approved(self.decision._replace(decision_sha256=''))[0], 0)
        self.assertNotEqual(self.approved(self.decision._replace(decision_sha256='c' * 64))[0], 0)
        self.assertNotEqual(self.approved(self.decision._replace(decision_blob='HEAD'))[0], 0)
        self.assertNotEqual(self.approved(self.decision._replace(versions=()))[0], 0)
        self.assertNotEqual(self.approved(self.decision, self.decision)[0], 0)
        self.registry['commands']['cleanup']['visibility'] = 'deprecated'
        self.write_json(RELEASE_STATE.REGISTRY_PATH, self.registry)
        self.assertIn('cleanup', self.approved()[1])
        self.registry['commands']['cleanup']['visibility'] = 'alias'
        self.remove('cleanup')
        code, error = self.approved()
        self.assertNotEqual(code, 0)
        self.assertIn('cleanup', error)

    def test_actual_payload_versions_must_meet_each_floor(self):
        self.prepare_history()
        for host, old in (('claude', '2.99.99'), ('codex', '0.99.99'), ('pi', '0.99.99')):
            with self.subTest(host=host):
                path = RELEASE_STATE.TARGETS[host]['manifest']
                self.write_json(path, {'version': old})
                versions = tuple(sorted(dict(self.versions, **{host: old}).items()))
                code, error = self.approved(self.decision._replace(versions=versions))
                self.assertNotEqual(code, 0)
                self.assertIn('floor', error)
                self.write_json(path, {'version': self.versions[host]})

    def test_tagged_notice_must_name_the_exact_replacement(self):
        self.prepare_history(notice='{{CMD:pr}} --cleanup')
        code, error = self.approved()
        self.assertNotEqual(code, 0)
        self.assertIn('notice', error)

    def test_missing_tagged_notice_cannot_be_replaced_by_candidate_prose(self):
        self.prepare_history(notice=None)
        path = self.repo / 'core/surface/commands/watch.md'
        path.parent.mkdir(parents=True)
        path.write_bytes((REPO / 'core/surface/commands/watch.md').read_bytes())
        code, error = self.approved()
        self.assertNotEqual(code, 0)
        self.assertIn('notice', error)

    def test_tagged_payload_must_contain_the_named_alias(self):
        self.prepare_history(alias=False)
        self.assertNotEqual(self.approved()[0], 0)

    def test_tagged_payload_must_match_the_declared_version(self):
        self.prepare_history(tag_version='0.9.1')
        self.assertNotEqual(self.approved()[0], 0)

    def test_finalization_requires_independent_unchanged_release_evidence(self):
        self.prepare_history()
        self.final = None
        self.assertNotEqual(self.approved()[0], 0)
        self.releases[-1]['id'] = 811
        self.final = json.dumps([self.releases])
        code, error = self.approved()
        self.assertNotEqual(code, 0)
        self.assertIn('changed', error)

    def test_retirement_refuses_remote_ref_drift_and_rechecks_candidate(self):
        self.prepare_history()
        remote = self.refs['git/ref/tags/ca-pi-v0.10.0']['object']
        old = remote['sha']
        remote['sha'] = 'f' * 40
        self.assertNotEqual(self.approved()[0], 0)
        remote['sha'] = old
        read = RELEASE_STATE._published_history

        def drift(*args):
            history = read(*args)
            self.write_json(RELEASE_STATE.TARGETS['pi']['manifest'], {'version': '1.0.1'})
            return history

        with mock.patch.object(RELEASE_STATE, '_published_history', side_effect=drift):
            code, error = self.approved()
        self.assertNotEqual(code, 0)
        self.assertIn('changed', error)

    def test_offline_checks_cannot_reuse_observation_as_retirement_authority(self):
        self.prepare_history()
        cached = self.repo / 'observed.json'
        cached.write_text(self.initial, encoding='utf-8')
        with mock.patch.object(RELEASE_STATE, 'APPROVED_RETIREMENTS', (self.decision,)), \
             mock.patch.object(RELEASE_STATE, '_github_read', side_effect=AssertionError):
            code, error = self.assess('--releases', str(cached), '--releases-exit', '0')
        self.assertNotEqual(code, 0)
        self.assertIn('retirement', error)
        with mock.patch.object(RELEASE_STATE, '_github_read', side_effect=AssertionError), \
             redirect_stderr(io.StringIO()):
            self.assertNotEqual(RELEASE_STATE.main([
                'retirement', '--repo', str(self.repo), '--releases', str(cached), '--releases-exit', '0',
            ]), 0)


class RecordedObservationTest(ObserveIntegrationTest):
    """R-04 / C-F04: the release workflow persists an actual observation.

    `record` classifies every declared first-containing Release from the
    draft-inclusive Release list plus local tag evidence, writes a durable
    record bound to the observing source, and never fails or undoes a
    publication: an unreadable API is recorded as unknown, not published.
    """

    SOURCE = "c" * 40

    def releases(self, **drafts):
        rows = []
        for target, tag in (("claude", "v2.17.0"), ("codex", "ca-codex-v0.9.0"),
                            ("pi", "ca-pi-v0.10.0")):
            if drafts.get(target) == "absent":
                continue
            rows.append({"id": len(rows) + 1, "tag_name": tag,
                         "draft": drafts.get(target) == "draft",
                         "target_commitish": drafts.get("commitish", self.commit)})
        return json.dumps([rows])

    def record(self, response, exit_code=0, visibility="draft-inclusive"):
        listing = Path(self.temporary.name) / "releases.json"
        listing.write_text(response, encoding="utf-8")
        output = Path(self.temporary.name) / "observation.json"
        if output.exists():
            output.unlink()
        printed = io.StringIO()
        with redirect_stdout(printed):
            code = RELEASE_STATE.main([
                "record", "--repo", str(self.repo), "--releases", str(listing),
                "--releases-exit", str(exit_code), "--releases-visibility", visibility,
                "--source", self.SOURCE,
                "--run-id", "77", "--output", str(output)])
        return code, json.loads(output.read_text(encoding="utf-8"))

    def states(self, document):
        return {row["target"]: row["state"] for row in document["observations"]}

    def test_record_git_reads_cannot_inherit_api_or_repository_authority(self):
        injected = {
            "GH_TOKEN": "fixture-only", "GITHUB_TOKEN": "fixture-only",
            "GIT_ASKPASS": "fixture-only", "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "fixture-only",
        }
        with (mock.patch.dict(os.environ, injected),
              mock.patch.object(RELEASE_STATE.subprocess, "run", wraps=subprocess.run) as run):
            code, doc = self.record(self.releases())
        self.assertEqual(code, 0)
        self.assertEqual(set(self.states(doc).values()), {"published"})
        self.assertTrue(run.call_args_list)
        for invocation in run.call_args_list:
            command, = invocation.args
            self.assertIsInstance(invocation.kwargs.get("env"), dict)
            self.assertFalse(injected.keys() & invocation.kwargs["env"].keys())
            self.assertTrue(Path(command[0]).is_absolute())
            self.assertEqual(command[1:3], ["--no-replace-objects", "--no-lazy-fetch"])

    def test_published_draft_tag_only_and_identity_are_recorded(self):
        code, document = self.record(self.releases(codex="draft", pi="absent"))
        self.assertEqual(code, 0)
        self.assertEqual(self.states(document),
                         {"claude": "published", "codex": "draft", "pi": "tag-only"})
        self.assertEqual(document["source_commit"], self.SOURCE)
        self.assertEqual(document["workflow_run"], "77")
        claude = document["observations"][0]
        self.assertEqual((claude["tag"], claude["tag_commit"], claude["release_id"]),
                         ("v2.17.0", self.commit, 1))

    def test_missing_tag_is_planned_and_api_failure_is_unknown_not_published(self):
        subprocess.run(["git", "tag", "-d", "ca-pi-v0.10.0"], cwd=self.repo, check=True,
                       capture_output=True)
        code, document = self.record(self.releases(pi="absent"))
        self.assertEqual(self.states(document)["pi"], "planned")
        code, document = self.record("", exit_code=1)
        self.assertEqual(code, 0, "observation failure must not fail or undo publication")
        self.assertEqual(set(self.states(document).values()), {"api-unavailable"})

    def test_public_list_cannot_prove_draft_absence(self):
        # Read-only observer credentials cannot establish a draft-inclusive
        # listing. An omitted draft must not become planned or tag-only.
        for tag_exists in (True, False):
            if not tag_exists:
                subprocess.run(["git", "tag", "-d", "ca-pi-v0.10.0"],
                               cwd=self.repo, check=True, capture_output=True)
            with self.subTest(tag_exists=tag_exists):
                document = RELEASE_STATE.record_observations(
                    self.repo, RELEASE_STATE.load_declarations(self.repo),
                    0, self.releases(pi="absent"), source=self.SOURCE,
                    run_id="77", observed_at="2026-11-13T00:00:00Z")
                self.assertEqual(self.states(document)["pi"], "api-unavailable")
                self.assertEqual(self.states(document)["claude"], "published")
        code, document = self.record(self.releases(pi="absent"), visibility="public")
        self.assertEqual(code, 0)
        self.assertEqual(document["release_visibility"], "public")
        self.assertEqual(self.states(document)["pi"], "api-unavailable")

    def test_identity_mismatch_is_not_publication(self):
        code, document = self.record(self.releases(commitish="d" * 40))
        self.assertEqual(set(self.states(document).values()), {"mismatch"})
        duplicate = json.dumps([[{"tag_name": "v2.17.0", "draft": False},
                                 {"tag_name": "v2.17.0", "draft": True}]])
        self.assertEqual(self.states(self.record(duplicate)[1])["claude"], "mismatch")

    def test_branch_named_target_commitish_is_not_identity_evidence(self):
        # The publisher creates Releases with target_commitish "main"; only a
        # SHA-shaped value can contradict the tag's own commit.
        code, document = self.record(self.releases(commitish="main"))
        self.assertEqual(set(self.states(document).values()), {"published"})
        self.assertEqual(RELEASE_STATE.classify_release_state(
            expected_tag=EXPECTED_TAG, expected_version="2.17.0",
            evidence=evidence(release={"draft": False, "tag_name": EXPECTED_TAG,
                                       "target_commitish": "main"})), "published")

    def test_site_observes_highest_stable_tag_without_moving_the_route_clock(self):
        self._write("plugins/ca/.claude-plugin/plugin.json", {"version": "3.0.0"})
        RELEASE_STATE._git(self.repo, "commit", "--quiet", "-am", "New current site release")
        RELEASE_STATE._git(self.repo, "tag", "v3.0.0")
        RELEASE_STATE._git(self.repo, "tag", "v4.0.0-rc.1")
        selected = RELEASE_STATE._git(self.repo, "rev-parse", "HEAD").stdout.strip()
        releases = json.loads(self.releases())
        releases[0].append({"id": 77, "tag_name": "v3.0.0", "draft": False, "target_commitish": selected})
        listing = Path(self.temporary.name) / "site-releases.json"
        listing.write_text(json.dumps(releases), encoding="utf-8")
        output = Path(self.temporary.name) / "site-observation.json"
        with redirect_stdout(io.StringIO()):
            code = RELEASE_STATE.main([
                "record", "--repo", str(self.repo), "--releases", str(listing), "--releases-exit", "0",
                "--source", selected, "--run-id", "41", "--ci-run-id", "32", "--output", str(output)])
        self.assertEqual(code, 0)
        document = json.loads(output.read_bytes())
        self.assertEqual(document["ci_run_id"], "32")
        clock, site = document["observations"][0], document["site_observations"][0]
        self.assertEqual((clock["target"], clock["tag"], clock["tag_commit"], clock["state"]),
                         ("claude", "v2.17.0", self.commit, "published"))
        self.assertEqual(site, {"target": "claude", "tag": "v3.0.0", "version": "3.0.0",
                               "tag_commit": selected, "state": "published", "release_id": 77, "release_draft": False})
        unavailable = RELEASE_STATE.record_site_observations(self.repo, 1, "", visibility="public")
        self.assertTrue(all(row["state"] == "api-unavailable" for row in unavailable))

    def test_control_plane_observes_historical_source_without_its_cli_or_route_policy(self):
        RELEASE_STATE._git(self.repo, "rm", "--", "core/surface/command-routes.json")
        legacy_cli = self.repo / ".github/scripts/check_command_route_release_state.py"
        legacy_cli.parent.mkdir(parents=True)
        legacy_cli.write_text('raise SystemExit("pre-transport CLI must not run")\n', encoding="utf8")
        RELEASE_STATE._git(self.repo, "add", "--", ".github")
        RELEASE_STATE._git(self.repo, "commit", "--quiet", "-m", "Historical source shape")
        source = RELEASE_STATE._git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.assertNotEqual(legacy_cli, MODULE_PATH)
        listing = Path(self.temporary.name) / "historical-releases.json"
        listing.write_text(self.releases(), encoding="utf8")
        output = Path(self.temporary.name) / "historical-observation.json"
        args = [
            "record", "--repo", str(self.repo), "--releases", str(listing), "--releases-exit", "0",
            "--source", source, "--run-id", "41", "--ci-run-id", "32", "--output", str(output),
        ]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(RELEASE_STATE.main(args), 0)
        document = json.loads(output.read_bytes())
        self.assertEqual((document["source_commit"], document["ci_run_id"], document["route_clock_status"]),
                         (source, "32", "declarations-unavailable"))
        self.assertEqual(document["observations"], [])
        self.assertEqual([(r["target"], r["tag_commit"], r["state"]) for r in document["site_observations"]],
                         [(target, self.commit, "published") for target in ("claude", "codex", "pi")])
        args[args.index(source)] = "d" * 40
        with self.assertRaises(SystemExit):
            RELEASE_STATE.main(args)
        self.assertEqual(json.loads(output.read_bytes()), document)

    def test_site_stable_metadata_tie_uses_first_git_refname(self):
        for version in ("3.0.0+z.2", "3.0.0+a.2"):
            self._write("plugins/ca/.claude-plugin/plugin.json", {"version": version})
            RELEASE_STATE._git(self.repo, "commit", "--quiet", "-am", version)
            RELEASE_STATE._git(self.repo, "tag", "v" + version)
        selected = RELEASE_STATE._git(self.repo, "rev-parse", "HEAD").stdout.strip()
        releases = json.dumps([[{"id": 99, "tag_name": "v3.0.0+a.2", "draft": False,
                                 "target_commitish": selected}]])
        rows = RELEASE_STATE.record_site_observations(self.repo, 0, releases, visibility="public")
        self.assertEqual((rows[0]["tag"], rows[0]["version"], rows[0]["tag_commit"], rows[0]["state"]),
                         ("v3.0.0+a.2", "3.0.0+a.2", selected, "published"))

    def test_repeat_observation_is_idempotent_and_grants_no_removal(self):
        first = self.record(self.releases())[1]
        second = self.record(self.releases())[1]
        first.pop("observed_at"); second.pop("observed_at")
        self.assertEqual(first, second)
        # Publication evidence never authorizes alias removal by itself.
        self.assertEqual(first["removal_authorization"], "not-evaluated")
        self.assertNotIn("removable", json.dumps(first))

    def test_policy_declarations_alone_never_produce_published_evidence(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(RELEASE_STATE.main(["declarations", "--repo", str(self.repo)]), 0)
        self.assertNotIn("published", output.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
