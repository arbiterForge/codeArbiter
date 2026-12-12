#!/usr/bin/env python3
"""Contracts for the release-on-merge workflow (ADR-0040).

release.yml publishes each plugin independently when `ci` succeeds on a main
push, and .github/actions/publish-target is the one re-runnable publish path.
These tests parse the SHIPPED files so that re-coupling the plugins, dropping
a consumer-safety gate, or turning an advisory check back into a blocker turns
CI red.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import tempfile
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ci_impact import workflow_jobs  # noqa: E402

RELEASE = REPO / ".github/workflows/release.yml"
ACTION = REPO / ".github/actions/publish-target/action.yml"
RELEASE_JOBS = {"release-ca": "ca", "release-codex": "ca-codex",
                "release-pi": "ca-pi", "release-sandbox": "ca-sandbox"}


def git_for_windows_bash(git: str | None) -> Path | None:
    """Find the same installation's Bash for Git's normal Windows entrypoints."""
    if not git or not Path(git).is_absolute():
        return None
    # Derive the installation from the declared entrypoint. Resolving that
    # entrypoint first can discard a wrapper/link's installation location.
    executable = Path(git)
    if not executable.is_file():
        return None
    if executable.name.casefold() != "git.exe":
        return None
    parent = executable.parent
    if parent.name.casefold() == "cmd":
        installation = parent.parent
    elif parent.name.casefold() == "bin":
        installation = parent.parent
        if installation.name.casefold() in ("mingw32", "mingw64", "ucrt64"):
            installation = installation.parent
    elif (parent.name.casefold() == "git-core"
          and parent.parent.name.casefold() == "libexec"
          and parent.parent.parent.name.casefold() in ("mingw32", "mingw64", "ucrt64")):
        installation = parent.parent.parent.parent
    else:
        return None
    for directory in ("bin", "usr/bin"):
        candidate = installation / directory / "bash.exe"
        if candidate.is_file():
            return candidate.resolve(strict=True)
    return None


def real_bash() -> Path | None:
    if os.name == "nt":
        return git_for_windows_bash(shutil.which("git"))
    executable = shutil.which("bash")
    return Path(executable) if executable else None


class BashDiscoveryTest(unittest.TestCase):
    def test_internal_git_entrypoints_find_the_same_installations_bash(self):
        with tempfile.TemporaryDirectory() as raw:
            installation = Path(raw) / "Git"
            bash = installation / "bin/bash.exe"
            bash.parent.mkdir(parents=True)
            bash.write_bytes(b"inert discovery fixture; never executed")
            for architecture in ("mingw32", "mingw64", "ucrt64"):
                git = installation / architecture / "libexec/git-core/git.exe"
                git.parent.mkdir(parents=True)
                git.write_bytes(b"inert internal Git entrypoint; never executed")
                with self.subTest(architecture=architecture):
                    actual = git_for_windows_bash(str(git))
                    self.assertTrue(actual and actual.samefile(bash))

    def test_linked_git_entrypoint_keeps_its_declared_installation(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            installation = root / "Git"
            bash = installation / "bin/bash.exe"
            bash.parent.mkdir(parents=True)
            bash.write_bytes(b"inert discovery fixture; never executed")
            target = root / "actual-binary.exe"
            target.write_bytes(b"inert link target; never executed")
            git = installation / "cmd/git.exe"
            git.parent.mkdir()
            git.symlink_to(target)
            actual = git_for_windows_bash(str(git))
            self.assertTrue(actual and actual.samefile(bash))

    def test_git_entrypoints_share_the_same_installations_bash(self):
        with tempfile.TemporaryDirectory() as raw:
            installation = Path(raw) / "Git"
            bash = installation / "bin/bash.exe"
            bash.parent.mkdir(parents=True)
            bash.write_bytes(b"inert discovery fixture; never executed")
            for relative in ("cmd/git.exe", "bin/git.exe", "mingw64/bin/git.exe", "mingw32/bin/git.exe", "ucrt64/bin/git.exe"):
                git = installation / relative
                git.parent.mkdir(parents=True, exist_ok=True)
                git.write_bytes(b"inert Git entrypoint; never executed")
                with self.subTest(entrypoint=relative):
                    actual = git_for_windows_bash(str(git))
                    self.assertTrue(actual and actual.samefile(bash))

    def test_missing_or_unknown_installations_cannot_select_an_unrelated_bash(self):
        self.assertIsNone(git_for_windows_bash(None))
        self.assertIsNone(git_for_windows_bash("git.exe"))
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            unknown = root / "unrelated/git.exe"
            unknown.parent.mkdir()
            unknown.write_bytes(b"inert unknown entrypoint")
            (root / "bin").mkdir()
            (root / "bin/bash.exe").write_bytes(b"unrelated; never selected")
            self.assertIsNone(git_for_windows_bash(str(unknown)))
            known = root / "Git/cmd/git.exe"
            known.parent.mkdir(parents=True)
            known.write_bytes(b"inert known entrypoint without Bash")
            self.assertIsNone(git_for_windows_bash(str(known)))


def release_text() -> str:
    return RELEASE.read_text(encoding="utf-8")


def action_text() -> str:
    return ACTION.read_text(encoding="utf-8")


def jobs() -> dict[str, str]:
    return workflow_jobs(release_text())


def action_step(name_fragment: str) -> str:
    steps = re.split(r"(?m)^    - ", action_text().split("\n  steps:\n", 1)[1])
    matches = [step for step in steps if re.match(rf"name: [^\n]*{re.escape(name_fragment)}", step)]
    if len(matches) != 1:
        raise AssertionError(f"expected one action step named like {name_fragment!r}, got {len(matches)}")
    return matches[0]


def step_index(name_fragment: str) -> int:
    text = action_text()
    index = text.find(f"name: {name_fragment}")
    if index < 0:
        raise AssertionError(f"missing action step {name_fragment!r}")
    return index


class TriggerTest(unittest.TestCase):
    def test_releases_follow_successful_main_ci_and_manual_retry(self):
        text = release_text()
        self.assertIn('workflows: ["ci"]', text)
        self.assertIn("branches: [main]", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("options: [ca, ca-codex, ca-pi, ca-sandbox]", text)

    def test_preflight_requires_a_successful_same_repo_main_push(self):
        condition = jobs()["preflight"]
        for clause in ("github.event.workflow_run.conclusion == 'success'",
                       "github.event.workflow_run.event == 'push'",
                       "github.event.workflow_run.head_branch == 'main'",
                       "github.event.workflow_run.head_repository.full_name == github.repository"):
            self.assertIn(clause, condition)

    def test_dispatch_is_refused_off_the_default_branch(self):
        self.assertIn("(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main')",
                      jobs()["preflight"])

    def test_each_run_releases_its_own_commit_from_its_own_manifests(self):
        preflight = jobs()["preflight"]
        # Never skip because main moved on: a later merge may start no CI run.
        self.assertNotIn('SOURCE=""', preflight)
        self.assertIn('release_source.py select --event workflow_run', preflight)
        self.assertIn('--run-sha "$RUN_SHA" --run-id "$RUN_ID"', preflight)
        self.assertIn('git merge-base --is-ancestor "$SOURCE" HEAD', preflight)
        self.assertIn('git checkout --quiet --detach "$SOURCE"', preflight)

    def test_dispatch_uses_the_newest_main_commit_with_successful_ci(self):
        self.assertIn("branch=main&event=push&status=success&per_page=1", jobs()["preflight"])

    def test_selection_is_reported_and_bindable_to_an_approved_candidate(self):
        # R-02 / C-F02: the run names its exact source and build, and an
        # operator can require equality with the approved final candidate.
        preflight = jobs()["preflight"]
        self.assertIn("release_source.py report", preflight)
        self.assertIn('--summary "$GITHUB_STEP_SUMMARY"', preflight)
        self.assertIn('--expected-source "$EXPECTED_SOURCE" --expected-run "$EXPECTED_RUN"', preflight)
        self.assertLess(preflight.index("release_source.py report"),
                        preflight.index('git checkout --quiet --detach "$SOURCE"'))
        text = release_text()
        self.assertIn("expected-source:", text)
        self.assertIn("expected-ci-run:", text)
        self.assertNotIn("main's current head", text)
        self.assertNotIn("publishes main's CURRENT head", text)

    def test_hosted_targets_refuse_expired_ci_artifacts(self):
        preflight = jobs()["preflight"]
        self.assertIn('[ "$ARTIFACTS" != retained ]', preflight)
        self.assertIn('[ "$TARGET" != ca-sandbox ]', preflight)

    def test_each_release_job_rechecks_before_publishing(self):
        found = jobs()
        for job in RELEASE_JOBS:
            block = found[job]
            self.assertIn("id: recheck", block, job)
            self.assertIn("release_target.py eligible", block, job)
            self.assertRegex(block, r"uses: \./\.github/actions/publish-target\n\s+if: steps\.recheck\.outputs\.go == 'true'", job)

    def test_every_publisher_receives_the_selected_source_and_ci_run(self):
        for job, block in ((job, jobs()[job]) for job in RELEASE_JOBS):
            with self.subTest(job=job):
                publish = block.split("uses: ./.github/actions/publish-target", 1)[1]
                publish = publish.split("\n      - ", 1)[0]
                self.assertIn("source-commit: ${{ needs.preflight.outputs.source }}", publish)
                self.assertIn("ci-run-id: ${{ needs.preflight.outputs.ci-run-id }}", publish)

    def test_dispatch_requires_a_successful_ci_run_for_the_commit(self):
        preflight = jobs()["preflight"]
        self.assertIn("status=success", preflight)
        self.assertIn("release_source.py select --event workflow_dispatch", preflight)


def _source_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "release_source", Path(__file__).with_name("release_source.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OLD, NEW, HEAD = "1" * 40, "2" * 40, "3" * 40


def ci_artifacts(sha, *, expired=False):
    names = ("artifact-host-payloads-{}", "artifact-release-packages-{}")
    return [{"total_count": len(names), "artifacts": [
        {"name": name.format(sha), "expired": expired} for name in names]}]


class SourceSelectionTest(unittest.TestCase):
    """release_source.py: exact source/build selection and reporting (R-02)."""

    def setUp(self):
        self.rs = _source_module()

    def test_newer_failed_head_selects_the_older_successful_source_and_says_so(self):
        # The successful-run query excludes the failed head; the report must
        # state that the selection is not main's head.
        runs = {"workflow_runs": [{"head_sha": OLD, "id": 41, "conclusion": "success"}]}
        source, run, rule = self.rs.select("workflow_dispatch", runs=runs)
        self.assertEqual((source, run), (OLD, "41"))
        result = self.rs.report(source=source, ci_run_id=run, head=HEAD, ancestor=True,
                                artifacts=ci_artifacts(OLD), rule=rule)
        self.assertEqual(result["source-is-head"], "false")
        self.assertIn("not necessarily main's head", result["rule"])
        text = self.rs.summary(result, "o/r")
        self.assertIn(f"`{OLD}`", text)
        self.assertIn("actions/runs/41", text)

    def test_route_publication_is_observed_after_every_target_settles(self):
        # R-04 / C-F04: the compatibility clock gets actual observation
        # evidence, wired after all target jobs regardless of their outcome,
        # and the observer never mutates or gates publication.
        job = jobs()["route-publication-observation"]
        self.assertIn("needs: [preflight, release-ca, release-codex, release-pi, release-sandbox]", job)
        self.assertIn("always() && needs.preflight.result == 'success'", job)
        self.assertIn("check_command_route_release_state.py record", job)
        self.assertIn("--releases-exit \"$LIST_EXIT\"", job)
        self.assertIn("upload-artifact", job)
        self.assertNotIn("--method", job)
        self.assertNotIn("set -e", job.replace("set -uo pipefail", ""))
        for name in RELEASE_JOBS:
            self.assertNotIn("route-publication-observation", jobs()[name])

    def test_route_observation_token_only_reaches_the_api_request(self):
        job = jobs()["route-publication-observation"]
        steps = job.split("      - name: ")
        sensitive = [step for step in steps if "GH_TOKEN" in step or "github.token" in step]
        self.assertEqual(len(sensitive), 1)
        capture, = sensitive
        self.assertIn("gh api --paginate --slurp", capture)
        self.assertNotIn("rev-parse", capture)
        self.assertNotIn("check_command_route_release_state.py", capture)
        self.assertIn("|| LIST_EXIT=$?", capture)
        self.assertIn('>> "$GITHUB_OUTPUT"', capture)
        self.assertIn("LIST_EXIT: ${{ steps.route-releases.outputs.exit_code }}", job)
        self.assertLess(job.index("rev-parse --verify HEAD"), job.index("gh api --paginate"))
        self.assertLess(job.index("gh api --paginate"), job.index("check_command_route_release_state.py record"))

    def test_route_observer_uses_only_read_permission_and_declares_public_visibility(self):
        job = jobs()["route-publication-observation"]
        self.assertIn("contents: read", job)
        self.assertNotIn("contents: write", job)
        self.assertIn("--releases-visibility public", job)
        self.assertIn("ref: ${{ github.workflow_sha }}", job)
        self.assertIn("path: release-observer", job)
        self.assertIn("ref: ${{ needs.preflight.outputs.source }}", job)
        self.assertIn("path: release-source", job)
        self.assertIn("working-directory: release-observer", job)
        self.assertIn('--repo "$GITHUB_WORKSPACE/release-source"', job)
        self.assertIn("CI_RUN_ID: ${{ needs.preflight.outputs.ci-run-id }}", job)
        self.assertIn('--ci-run-id "$CI_RUN_ID"', job)

    def test_no_successful_ci_is_refused(self):
        with self.assertRaisesRegex(self.rs.SelectionError, "no successful push CI run"):
            self.rs.select("workflow_dispatch", runs={"workflow_runs": []})
        with self.assertRaises(self.rs.SelectionError):
            self.rs.select("workflow_dispatch", runs={"message": "Bad credentials"})

    def test_source_no_longer_on_main_is_refused(self):
        with self.assertRaisesRegex(self.rs.SelectionError, "not on main"):
            self.rs.report(source=OLD, ci_run_id="41", head=HEAD, ancestor=False,
                           artifacts=ci_artifacts(OLD))

    def test_expired_or_missing_artifacts_are_reported_not_hidden(self):
        expired = self.rs.report(source=OLD, ci_run_id="41", head=OLD, ancestor=True,
                                 artifacts=ci_artifacts(OLD, expired=True))
        self.assertEqual(expired["artifacts"], "expired")
        self.assertIn("fresh qualification", self.rs.summary(expired, "o/r"))
        missing = self.rs.report(source=OLD, ci_run_id="41", head=OLD, ancestor=True,
                                 artifacts=ci_artifacts(NEW))
        self.assertEqual(missing["artifacts"], "missing")
        unknown = [{"artifacts": [{"name": f"artifact-host-payloads-{OLD}"},
                                  {"name": f"artifact-release-packages-{OLD}"}]}]
        with self.assertRaisesRegex(self.rs.SelectionError, "expiry"):
            self.rs.artifact_state(unknown, OLD)

    def test_selection_that_differs_from_the_approved_candidate_is_refused(self):
        with self.assertRaisesRegex(self.rs.SelectionError, "approved source"):
            self.rs.report(source=NEW, ci_run_id="42", head=NEW, ancestor=True,
                           artifacts=ci_artifacts(NEW), expected_source=OLD)
        with self.assertRaisesRegex(self.rs.SelectionError, "approved build run"):
            self.rs.report(source=OLD, ci_run_id="43", head=NEW, ancestor=True,
                           artifacts=ci_artifacts(OLD), expected_source=OLD, expected_run="41")
        exact = self.rs.report(source=OLD, ci_run_id="41", head=NEW, ancestor=True,
                               artifacts=ci_artifacts(OLD), expected_source=OLD,
                               expected_run="41")
        self.assertEqual(exact["source"], OLD)

    def test_workflow_run_event_binds_its_own_run(self):
        self.assertEqual(self.rs.select("workflow_run", run_sha=NEW, run_id="9")[:2], (NEW, "9"))
        with self.assertRaises(self.rs.SelectionError):
            self.rs.select("workflow_run", run_sha="abc", run_id="9")


class IndependenceTest(unittest.TestCase):
    def test_every_release_job_depends_only_on_the_preflight(self):
        found = jobs()
        for job in RELEASE_JOBS:
            self.assertRegex(found[job], r"(?m)^    needs: preflight$", job)

    def test_each_release_job_gates_only_on_its_own_eligibility(self):
        found = jobs()
        for job, target in RELEASE_JOBS.items():
            condition = re.search(r"(?m)^    if: (.+)$", found[job]).group(1)
            self.assertEqual(condition, f"needs.preflight.outputs.{target} == 'true'", job)

    def test_one_targets_planning_error_does_not_block_the_others(self):
        found = jobs()
        preflight = found["preflight"]
        self.assertIn('ELIGIBLE=false; FAILED="$FAILED $TARGET"', preflight)
        self.assertIn('echo "failed=${FAILED# }" >> "$GITHUB_OUTPUT"', preflight)
        errors = found["eligibility-errors"]
        self.assertIn("if: needs.preflight.outputs.failed != ''", errors)
        self.assertIn("exit 1", errors)
        for job in RELEASE_JOBS:
            self.assertNotIn("eligibility-errors", found[job], job)

    def test_no_cohort_machinery_remains(self):
        for text in (release_text(), action_text()):
            self.assertNotIn("cohort-reconciliation", text)
            self.assertNotIn("allow_continuation=True", text)
            self.assertNotIn("cohort-marker", text)

    def test_each_release_job_serializes_only_with_itself(self):
        found = jobs()
        for job, target in RELEASE_JOBS.items():
            self.assertIn(f"group: release-{target},", found[job])
        self.assertNotRegex(release_text(), r"(?m)^concurrency:")

    def test_release_jobs_check_out_the_exact_planned_commit(self):
        found = jobs()
        for job in RELEASE_JOBS:
            self.assertIn("ref: ${{ needs.preflight.outputs.source }}", found[job])
            self.assertIn("persist-credentials: false", found[job])
            self.assertIn("uses: ./.github/actions/publish-target", found[job])


class PermissionTest(unittest.TestCase):
    def test_workflow_default_is_read_only(self):
        self.assertRegex(release_text(), r"(?m)^permissions:\n  contents: read$")

    def test_only_ca_is_marked_latest(self):
        found = jobs()
        self.assertIn('mark-latest: "true"', found["release-ca"])
        for job in ("release-codex", "release-pi", "release-sandbox"):
            self.assertNotIn('mark-latest: "true"', found[job])

    def test_codex_publishes_with_the_dedicated_distribution_app(self):
        codex = jobs()["release-codex"]
        self.assertIn("environment: codex-distribution", codex)
        self.assertIn("github-token: ${{ steps.codex-publisher.outputs.token }}", codex)
        self.assertIn("contents: read", codex)

    def test_pi_can_sign_npm_provenance(self):
        self.assertIn("id-token: write", jobs()["release-pi"])


class ConsumerSafetyGateTest(unittest.TestCase):
    def test_pi_publish_refuses_a_different_workflow_commit(self):
        guard = action_step("Require matching Pi npm provenance commit")
        self.assertIn("if: ${{ inputs.host == 'pi' && steps.pi.outputs.skip != 'true' }}", guard)
        self.assertLess(step_index("Select the exact Pi npm tarball"), step_index("Require matching Pi npm provenance commit"))
        self.assertLess(step_index("Require matching Pi npm provenance commit"),
                        step_index("Create and push the annotated tag"))
        publish = action_step("Publish @arbiterforge/ca-pi to npm")
        run = publish.split("      run: ", 1)[1]
        if run.startswith("'\""):
            script = run.splitlines()[0][1:-1]
        else:
            self.assertTrue(run.startswith("|\n"), "publish must have a shell body")
            script = "\n".join(
                line[8:] for line in run.splitlines()[1:] if line.startswith("        ")
            )
        bash = real_bash()
        self.assertTrue(bash and Path(bash).is_file(),
                        f"bash is required (selected Git: {shutil.which('git')!r})")
        script = "npm_mock() { printf '__NPM_CALLED__\\n'; }\n" + script
        base_env = {**os.environ, "NPM_CLI": "npm_mock", "TARBALL": "unused.tgz",
                    "SOURCE_COMMIT": "a" * 40}
        matched = subprocess.run([str(bash), "-c", script], env={**base_env, "GITHUB_SHA": "a" * 40},
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(matched.returncode, 0, matched.stderr)
        self.assertIn("__NPM_CALLED__", matched.stdout)
        mismatched = subprocess.run([str(bash), "-c", script], env={**base_env, "GITHUB_SHA": "b" * 40},
                                    capture_output=True, text=True, timeout=10)
        self.assertNotEqual(mismatched.returncode, 0,
                            "a moved main commit must stop before npm publish")
        self.assertNotIn("__NPM_CALLED__", mismatched.stdout)
        self.assertIn("SOURCE_COMMIT: ${{ inputs.source-commit }}", publish)

    def test_package_cohort_is_verified_before_anything_is_published(self):
        verify = action_step("Verify the CI package cohort")
        self.assertIn("verify-cohort", verify)
        self.assertIn('--workflow-sha "$SOURCE_COMMIT"', verify)
        self.assertLess(step_index("Verify the CI package cohort"),
                        step_index("Create and push the annotated tag"))

    def test_companion_manifest_must_agree(self):
        self.assertIn('[ "$COMPANION_VERSION" = "$VERSION" ]', action_step("Resolve version"))

    def test_changelog_section_is_required(self):
        notes = action_step("Extract the CHANGELOG section")
        self.assertIn("changelog-section", notes)
        self.assertIn("notes-match", notes)

    def test_tag_is_created_only_when_the_plan_says_so(self):
        self.assertIn("if: ${{ steps.plan.outputs.tag == 'create' }}",
                      action_step("Create and push the annotated tag"))

    def test_tag_is_read_back_against_the_release_commit(self):
        readback = action_step("Read back the tag")
        self.assertIn('[ "$TAG_SHA" = "$SOURCE_COMMIT" ]', readback)
        self.assertNotIn("if:", readback.split("run:")[0])

    def test_attached_package_reads_back_byte_identical(self):
        upload = action_step("Upload and read back the package asset")
        self.assertIn("sha256sum --check --strict", upload)

    def test_every_host_attaches_its_package_including_pi(self):
        # ca-pi's Release must carry the npm tarball its receipt names.
        upload = action_step("Upload and read back the package asset")
        condition = re.search(r"(?m)^      if: (.+)$", upload).group(1)
        for host in ("claude", "codex", "pi"):
            self.assertIn(f"inputs.host == '{host}'", condition, host)
        plan = action_step("Observe remote state and plan")
        self.assertIn("ASSET: ${{ steps.package.outputs.file }}", plan)
        self.assertNotIn("host != 'pi'", plan)

    def test_npm_readback_requires_the_ci_built_integrity(self):
        readback = action_step("Read back the npm publication")
        self.assertIn('state == "present"', readback)
        self.assertIn("classify_registry_lookup", readback)
        self.assertIn("verify_registry_authenticity", readback)
        self.assertIn("validate_publication_attestation", readback)
        self.assertIn("PI_RELEASE_WORKFLOWS", readback)
        self.assertIn("allow_continuation=False, source_workflows=lib.PI_RELEASE_WORKFLOWS", readback)
        self.assertNotIn("::warning::npm provenance", readback)
        self.assertNotIn("require_attestation=False", action_step("Select the exact Pi npm tarball"))

    def test_release_goes_public_only_after_every_channel(self):
        publish = step_index("Publish the Release")
        for earlier in ("Upload and read back the package asset",
                        "Publish the Claude marketplace channel",
                        "Publish the Codex marketplace channel",
                        "Read back the npm publication"):
            self.assertLess(step_index(earlier), publish, earlier)
        finish = action_step("Publish the Release")
        for binding in ("TAG: ${{ steps.v.outputs.tag }}", "SOURCE_COMMIT: ${{ inputs.source-commit }}",
                        "RELEASE_ID: ${{ steps.draft.outputs.release-id }}",
                        "EFFECTS: ${{ steps.plan.outputs.effects }}"):
            self.assertIn(binding, finish)
        self.assertIn('verify-release --tag "$TAG" --release-id "$RELEASE_ID"', finish)
        self.assertIn('[ "$STATE" = published ]', finish)
        self.assertLess(finish.index("observe_release draft"), finish.index("--method PATCH"))
        self.assertLess(finish.index("--method PATCH"), finish.index("observe_release published"))
        self.assertIn('ASSET_SHA256: ${{ steps.package.outputs.sha256 }}', finish)
        self.assertIn("PLAN_STATE: ${{ steps.plan.outputs.release }}",
                      action_step("Upload and read back the package asset"))

    def test_receipt_is_written_after_the_release_is_public(self):
        self.assertLess(step_index("Publish the Release"),
                        step_index("Attach the publication receipt"))
        self.assertNotIn('"published-and-read-back"', action_text())


class AdvisoryCheckTest(unittest.TestCase):
    def test_codex_ruleset_audit_warns_instead_of_blocking(self):
        audit = action_step("Audit Codex distribution rulesets")
        self.assertIn("continue-on-error: true", audit)
        self.assertIn("::warning::", audit)

    def test_pi_npm_provenance_is_blocking(self):
        readback = action_step("Read back the npm publication")
        self.assertIn("validate_publication_attestation", readback)
        self.assertNotIn("::warning::npm provenance", readback)

    def test_pre_tag_checks_are_required_through_the_shared_owner(self):
        # R-03 / D-GOV-PRETAG (B, 2026-11-12): declared pre-tag checks are a
        # REQUIRED gate. Intended contract change from the old advisory warn:
        # release planning now calls the same owner as required CI and a
        # failure keeps that target (only) from tagging.
        preflight = jobs()["preflight"]
        self.assertIn("check_auto_release_candidate.py --pre-tag-target \"$TARGET\"", preflight)
        self.assertNotIn("_releaselib.py run-pre-tag", preflight)
        self.assertNotIn("pre-tag advisory checks did not pass (not blocking)", preflight)
        gate = preflight[preflight.index("--pre-tag-target"):]
        self.assertIn('ELIGIBLE=false; FAILED="$FAILED $TARGET"', gate)
        # Pre-tag runs only before the version's tag exists (the same new-
        # version population the CI candidate check gates).
        self.assertIn('git rev-parse -q --verify "refs/tags/$PREFIX$VERSION"', preflight)
        self.assertLess(preflight.index("--pre-tag-target"),
                        preflight.index('echo "$TARGET=$ELIGIBLE" >> "$GITHUB_OUTPUT"'))
        ci = (REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("check_auto_release_candidate.py \\\n            --candidate \"$GITHUB_SHA\" --run-pre-tag", ci)

    def test_advisory_checks_stay_visible_and_are_not_relabelled_verified(self):
        codex = jobs()["release-codex"]
        self.assertIn("Codex candidate provenance check did not pass (not blocking)", codex)
        self.assertIn("(advisory)", codex)


class ChannelTest(unittest.TestCase):
    def test_codex_channel_uses_the_git_dist_tag_until_npm_resumes(self):
        channel = action_step("Publish the Codex marketplace channel")
        self.assertIn("--catalog-mode git", channel)
        self.assertNotIn("npm publish", action_text().replace("ca-pi to npm", ""))

    def test_claude_channel_is_published(self):
        self.assertIn("tools/promote-claude-marketplace.py",
                      action_step("Publish the Claude marketplace channel"))

    def test_pushing_steps_carry_the_publisher_token(self):
        for name in ("Create and push the annotated tag",
                     "Publish the Claude marketplace channel",
                     "Publish the Codex marketplace channel"):
            self.assertIn("GH_TOKEN: ${{ inputs.github-token }}", action_step(name), name)



def _literal_publication_bash(name: str, text: str | None = None, *, condition=None) -> str:
    """Extract one unchanged literal run block with exactly the expected guard."""
    lines = (action_text() if text is None else text).splitlines()
    starts = [i for i, line in enumerate(lines) if line == "    - name: " + name]
    if len(starts) != 1:
        raise AssertionError(f"expected one exact publication step {name!r}")
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("    - ")), len(lines))
    step = lines[start + 1:end]
    headers = [i for i, line in enumerate(step) if line == "      run: |"]
    if len(headers) != 1:
        raise AssertionError("expected one literal run: | block")
    prelude, body = step[:headers[0]], step[headers[0] + 1:]
    if condition:
        prelude.remove("      if: " + condition)
    if prelude.count("      shell: bash") != 1:
        raise AssertionError("expected explicit bash shell")
    for line in prelude:
        if line.strip() and not (line.startswith("        ") or
                re.fullmatch(r"      (?:id: .+|shell: bash|env:)", line)):
            raise AssertionError("unsupported publication step metadata")
    while body and (not body[-1].strip() or body[-1].startswith("    #")):
        body.pop()
    if any("\t" in line or (line.strip() and not line.startswith("        "))
           for line in body):
        raise AssertionError("unsupported literal run indentation")
    script = "\n".join(line[8:] if line.startswith("        ") else "" for line in body).rstrip() + "\n"
    if "${{" in script or not script.startswith("set -euo pipefail\n"):
        raise AssertionError("unsupported executable expression or shell preamble")
    return script


def _eligibility_bash(job: str) -> str:
    """The preflight loop and each job's own recheck run from their actual YAML."""
    step = "eligible" if job == "preflight" else "recheck"
    blocks = [block for block in jobs()[job].split("\n      - ")
              if "\n        id: " + step + "\n" in block]
    if len(blocks) != 1 or blocks[0].count("\n        run: |\n") != 1:
        raise AssertionError(f"expected one literal {job} {step} block")
    body = blocks[0].split("\n        run: |\n")[1].splitlines()
    while body and (not body[-1].strip() or body[-1].startswith("  #")):
        body.pop()
    if any("\t" in line or "${{" in line or (line.strip() and not line.startswith("          "))
           for line in body):
        raise AssertionError("unsupported eligibility shell")
    return "\n".join(line[10:] for line in body) + "\n"


# Isolated provider protocol. The production shell and planner decide the effects.
_PACKAGE_BYTES = b"qualified package\n"
_RECEIPT_PROVIDER = r'''
import json, os, sys
from pathlib import Path
sys.stdout.reconfigure(newline="\n")  # Ubuntu runner text, even under Git for Windows.
root = Path(os.environ["RECEIPT_FIXTURE"])
command, args = sys.argv[1], sys.argv[2:]
with (root / "calls.jsonl").open("a", encoding="utf-8") as stream:
    stream.write(json.dumps([command, *args]) + "\n")
meta = json.loads((root / "remote.json").read_text(encoding="utf-8"))
repo, rid = "fixture/qualification", "7"
receipt = root / "stored-receipt.json"
release = meta["release"]
endpoint = "repos/" + repo + "/releases/" + rid
def refuse():
    print("unexpected fixture provider operation", file=sys.stderr)
    raise SystemExit(93)
if os.environ.get("CHECK_TOKEN"):
    remote = command == "gh" or (command == "git" and args[0] in ("ls-remote", "push"))
    if remote != (os.environ.get("GH_TOKEN") == "fixture-api-value"):
        (root / "credential-mismatch").touch()
        refuse()
if command == "node" and len(args) == 2 and args[0] == "-p" and args[1].startswith("require('./plugins/"):
    print("1.2.3")
elif command == "git" and args[:1] == ["for-each-ref"] and args[-1] == "refs/tags":
    # Each unrelated manifest is older than its own last release.
    for prefix in ("v", "ca-codex-v", "ca-pi-v", "ca-sandbox-v"):
        if prefix + "1.2.3" != meta["tag"]:
            print("d" * 40 + "\trefs/tags/" + prefix + "9.0.0")
    print(meta["source"] + "\trefs/tags/" + meta["tag"])
elif command == "git" and args == ["rev-parse", "-q", "--verify", "refs/tags/" + meta["tag"]]:
    print(meta["source"])
elif command == "git" and args == ["remote", "get-url", "origin"]:
    print("https://fixture.invalid/repo")
elif command == "git" and args == ["ls-remote", "--tags", "origin", "refs/tags/" + meta["tag"], "refs/tags/" + meta["tag"] + "^{}"]:
    print(meta["source"] + "\trefs/tags/" + meta["tag"])
elif command != "gh":
    refuse()
elif args == ["auth", "setup-git"]:
    pass
elif args in (["api", "--paginate", "--slurp", "repos/" + repo + "/releases?per_page=100"],
              ["api", endpoint]):
    if receipt.exists():
        release["assets"].append({"name": "codearbiter-publication.json", "id": 13, "state": "uploaded"})
    if args == ["api", endpoint]:
        # Raw JSON is intentional. Constructing a dict would discard duplicate keys.
        raw = json.dumps(release)
        if meta.get("duplicate"):
            raw = "{" + meta["duplicate"] + ", " + raw[1:]
        print(raw)
    else:
        print(json.dumps([[release]]))
elif args == ["api", "--method", "POST", "repos/" + repo + "/releases",
              "-f", "tag_name=" + meta["tag"], "-f", "name=Example", "-F", "body=@notes.md",
              "-F", "draft=true", "-F", "prerelease=false"]:
    print(meta.get("created", json.dumps(release)))
elif args == ["api", "--method", "POST", "-H", "Content-Type: application/gzip",
              "--input", os.environ.get("ASSET_PATH"), "https://uploads.github.com/repos/" + repo +
              "/releases/7/assets?name=" + os.environ["ASSET_FILE"]]:
    if release["assets"] or Path(args[6]).resolve() != (root / "package").resolve():
        refuse()
    (root / "stored-package").write_bytes((root / "package").read_bytes())
    release["assets"] = [{"id": 12, "name": os.environ["ASSET_FILE"], "state": "uploaded"}]
    (root / "remote.json").write_text(json.dumps(meta), encoding="utf-8")
elif args == ["api", "--method", "PATCH", "-F", "draft=false", "-f",
             "make_latest=" + os.environ["MARK_LATEST"], endpoint]:
    release["draft"] = False
    release.update(meta.get("after", {}))
    if (root / "replace-on-patch").exists():
        (root / "stored-package").write_bytes((root / "replace-on-patch").read_bytes())
    if "after-duplicate" in meta:
        meta["duplicate"] = meta["after-duplicate"]
    if (root / "wrong-tag-after-patch").exists():
        release["tag_name"] = "other"
    (root / "remote.json").write_text(json.dumps(meta), encoding="utf-8")
elif args == ["api", "-H", "Accept: application/octet-stream", "repos/" + repo + "/releases/assets/12"]:
    sys.stdout.buffer.write((root / "stored-package").read_bytes())
elif args == ["api", "-H", "Accept: application/octet-stream", "repos/" + repo + "/releases/assets/13"]:
    sys.stdout.buffer.write(receipt.read_bytes())
elif len(args) == 8 and args[:5] == ["api", "--method", "POST", "-H", "Content-Type: application/json"] and args[5] == "--input" and args[7] == "https://uploads.github.com/repos/" + repo + "/releases/7/assets?name=codearbiter-publication.json":
    supplied = Path(args[6]).resolve()
    if not supplied.is_relative_to(root.resolve()):
        refuse()
    with receipt.open("xb") as stream:
        stream.write(supplied.read_bytes())
    if (root / "lose-upload-response").exists():
        raise SystemExit(57)
else:
    refuse()
'''


class ReceiptShellBoundaryTest(unittest.TestCase):
    """Run shipped Bash blocks, with real release CLI and closed fake providers.

    This does not execute GitHub's composite scheduler or qualify live publication,
    channel/npm services, authentication, or the hosted candidate.
    """

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.bash = real_bash()
        self.assertTrue(self.bash and self.bash.is_file(),
                        f"real Bash is required; do not skip qualification (selected Git: {shutil.which('git')!r})")

    def fixture(self, host):
        root = Path(tempfile.mkdtemp(prefix=host, dir=self.root))
        (root / "bin").mkdir()
        (root / ".github/scripts").mkdir(parents=True)
        (root / "core/pysrc").mkdir(parents=True)
        for path in (".github/scripts/release_target.py", ".github/scripts/_releaselib.py",
                     "core/pysrc/_releaselib.py"):
            shutil.copyfile(REPO / path, root / path)
        target = {"claude": "ca", "codex": "ca-codex", "pi": "ca-pi", "none": "ca-sandbox"}[host]
        package = {"claude": "codearbiter-ca-1.2.3.tar.gz", "codex": "codearbiter-ca-codex-1.2.3.tar.gz",
                   "pi": "arbiterforge-ca-pi-1.2.3.tgz", "none": "none"}[host]
        prefix = "v" if target == "ca" else target + "-v"
        tag = prefix + "1.2.3"
        digest = hashlib.sha256(_PACKAGE_BYTES).hexdigest() if host != "none" else ""
        if digest:
            (root / "stored-package").write_bytes(_PACKAGE_BYTES)
        meta = {"tag": tag, "source": "a" * 40, "release": {
            "id": 7, "tag_name": tag, "draft": False,
            "assets": [] if host == "none" else [{"id": 12, "name": package, "state": "uploaded", "digest": "sha256:" + digest}]}}
        (root / "remote.json").write_text(json.dumps(meta), encoding="utf-8")
        (root / "completed-effects.json").write_text(json.dumps({"tag": "a" * 40,
            "package": package, "channel": "already-published", "npm": "already-published"}), encoding="utf-8")
        provider = root / "provider.py"
        provider.write_text(_RECEIPT_PROVIDER, encoding="utf-8")
        interpreter = shlex.quote(Path(sys.executable).as_posix())
        python = interpreter + " -B -X utf8 "
        for name in ("gh", "git", "npm", "npx", "curl", "wget", "ssh", "scp", "node", "python3"):
            if name == "python3":
                # The real CLI reports text to Ubuntu Bash. Windows Python
                # otherwise leaves CR in shell variables. Keep errors fatal.
                script = "#!/bin/bash\nexec " + python + '"$@"\n'
                if os.name == "nt":
                    script = "#!/bin/bash\nset -o pipefail\n" + python + '"$@" | sed \'s/\\r$//\'\n'
                guard = ('if [[ -n "$CHECK_TOKEN" && -n "$GH_TOKEN" ]]; then '
                         'touch "$RECEIPT_FIXTURE/credential-mismatch"; exit 95; fi\n')
                script = script.replace("#!/bin/bash\n", "#!/bin/bash\n" + guard)
            else:
                script = "#!/bin/bash\nexec " + python + shlex.quote(provider.as_posix()) + " " + name + ' "$@"\n'
            executable = root / "bin" / name
            executable.write_text(script, encoding="utf-8", newline="\n")
            executable.chmod(0o700)
        essentials = {key: value for key, value in os.environ.items()
                      if key.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE"}}
        utility_dir = self.bash.parent.parent / "usr/bin" if os.name == "nt" else self.bash.parent
        essentials.update({"PATH": os.pathsep.join((str(root / "bin"), str(utility_dir))),
            "HOME": str(root), "USERPROFILE": str(root), "TEMP": str(root), "TMP": str(root),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "RECEIPT_FIXTURE": str(root),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "RECEIPT_BIN": ("/" + root.as_posix()[0].lower() + root.as_posix()[2:] + "/bin") if os.name == "nt" else str(root / "bin"),
            "GH_TOKEN": "fixture-api-value", "GITHUB_REPOSITORY": "fixture/qualification",
            "RUNNER_TEMP": root.as_posix(),
            "GITHUB_OUTPUT": (root / "output.txt").as_posix(), "TARGET": target, "HOST": "" if host == "none" else host,
            "VERSION": "1.2.3", "TAG": meta["tag"], "SOURCE_COMMIT": meta["source"],
            "ASSET": "" if host == "none" else package, "ASSET_SHA256": digest, "ASSET_FILE": package,
            "SOURCE": meta["source"], "DISPATCHED": "", "ARTIFACTS": "retained",
            "PREFIX": prefix, "MARK_LATEST": "true" if host == "claude" else "false",
            "RELEASE_ID": "7", "PACKAGE_FILE": "" if host == "none" else package,
            "PACKAGE_SHA256": digest,
            "CHANNEL_REF": "" if host in {"none", "pi"} else "c" * 40})
        return root, essentials

    def invoke(self, root, env, step, *, condition=None):
        script = (_eligibility_bash(step) if step in jobs()
                  else _literal_publication_bash(step, condition=condition))
        # Git for Windows' launcher may prepend its own executables. Establish
        # and prove the private POSIX search path before the unchanged body.
        bootstrap = ('PATH="$RECEIPT_BIN:/usr/bin:/bin"; export PATH\n'
                     'for tool in gh git node python3; do '
                     '[ "$(command -v "$tool")" = "$RECEIPT_BIN/$tool" ] || exit 94; done\n')
        return subprocess.run([str(self.bash), "--noprofile", "--norc", "-c", bootstrap + script],
                              cwd=root, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="strict", timeout=30)

    def observe(self, root, env):
        (root / "output.txt").write_text("", encoding="utf-8")
        result = self.invoke(root, env, "Observe remote state and plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = dict(line.split("=", 1) for line in (root / "output.txt").read_text().splitlines())
        env["PLAN_STATE"] = output["release"]
        env["MISSING"] = output["missing-assets"]
        env["EFFECTS"] = output["effects"]
        return output

    def calls(self, root):
        return [json.loads(line) for line in (root / "calls.jsonl").read_text().splitlines()]

    def posts(self, root):
        return [call for call in self.calls(root) if call[:4] == ["gh", "api", "--method", "POST"]]

    def writes(self, root):
        return [call for call in self.calls(root) if call[:3] == ["gh", "api", "--method"]]

    def assert_scheduled(self, root, env):
        job = next(key for key, value in RELEASE_JOBS.items() if value == env["TARGET"])
        recheck = jobs()[job].split("        id: recheck\n", 1)[1].split("        run:", 1)[0]
        self.assertIn("SOURCE: ${{ needs.preflight.outputs.source }}", recheck)
        self.assertIn("TARGET: " + env["TARGET"] + "\n", recheck)
        self.assertIn("PREFIX: " + env["PREFIX"] + "\n", recheck)
        env["MANIFEST"] = re.search(r"(?m)^          MANIFEST: (.+)$", recheck).group(1)
        for gate, key in (("preflight", env["TARGET"]), (job, "go")):
            with self.subTest(gate=gate):
                (root / "output.txt").write_text("", encoding="utf-8")
                result = self.invoke(root, env, gate)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = dict(line.split("=", 1) for line in (root / "output.txt").read_text().splitlines())
                if gate == "preflight":
                    self.assertEqual(output.pop("failed"), "", result.stdout)
                    self.assertTrue(all(output[other] == "false" for other in RELEASE_JOBS.values()
                                        if other != env["TARGET"]))
                self.assertEqual(output[key], "true", f"{gate} skipped exact-source readback")

    def package_readback(self, root, env):
        return self.invoke(root, env, "Upload and read back the package asset", condition=(
            "${{ inputs.host == 'claude' || inputs.host == 'codex' || inputs.host == 'pi' }}"))

    def test_complete_inventory_still_checks_bytes_and_receipt_without_writes(self):
        root, env = self.fixture("claude")
        # The Git channel owner has its own local bare-repository suite. Here
        # exercise the actual composite's choice of readback vs. promotion.
        (root / "tools").mkdir()
        (root / "tools/promote-claude-marketplace.py").write_text(
            'import json, sys\n'
            'if "--readback" not in sys.argv or "--push" in sys.argv: raise SystemExit(93)\n'
            'print(json.dumps({"marketplace_commit": "c" * 40}))\n', encoding="utf-8")
        env.update(COHORT_SHA256="d" * 64, GITHUB_RUN_ID="20", GITHUB_RUN_ATTEMPT="2")
        (root / "stored-receipt.json").write_text(json.dumps({
            "format": "codearbiter.target-publication/0.1.0", "target": "ca", "host": "claude",
            "tag": env["TAG"], "version": env["VERSION"], "source_commit": env["SOURCE"],
            "package_file": env["PACKAGE_FILE"], "package_sha256": env["PACKAGE_SHA256"],
            "channel": "ca-marketplace", "channel_ref": env["CHANNEL_REF"],
            "release_state": "published"}), encoding="utf-8")
        self.assert_scheduled(root, env)
        self.assertEqual(self.observe(root, env)["effects"], "")
        result = self.package_readback(root, env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((root / ("readback-" + env["ASSET"])).read_bytes(), _PACKAGE_BYTES)
        result = self.invoke(root, env, "Publish the Claude marketplace channel",
                             condition="${{ inputs.host == 'claude' }}")
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = dict(line.split("=", 1) for line in (root / "output.txt").read_text().splitlines())
        self.assertEqual(outputs["ref"], env["CHANNEL_REF"])
        env["CHANNEL_REF"] = outputs["ref"]
        for step in ("Publish the Release", "Attach the publication receipt"):
            result = self.invoke(root, env, step)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((root / "readback-receipt.json").read_bytes(),
                         (root / "stored-receipt.json").read_bytes())
        self.assertEqual(self.writes(root), [])
        # An unchanged listing and digest cannot substitute for a fresh download.
        (root / "stored-package").write_bytes(b"wrong package")
        self.assert_scheduled(root, env)
        self.assertEqual(self.observe(root, env)["effects"], "")
        result = self.package_readback(root, env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAILED", result.stdout)
        self.assertEqual(self.writes(root), [])

    def test_finish_refuses_stale_or_unplanned_drafts_before_patch(self):
        for case in ("receipt-only", "wrong tag", "wrong id", "moved ref", "malformed draft", "malformed id"):
            with self.subTest(case=case):
                root, env = self.fixture("none")
                remote = root / "remote.json"
                meta = json.loads(remote.read_text(encoding="utf-8"))
                if case != "receipt-only":
                    meta["release"]["draft"] = True
                    remote.write_text(json.dumps(meta), encoding="utf-8")
                self.assertEqual(self.observe(root, env)["effects"],
                                 "receipt" if case == "receipt-only" else "publish receipt")
                meta["release"]["draft"] = True
                if case == "wrong tag":
                    meta["release"]["tag_name"] = "other"
                if case == "wrong id":
                    meta["release"]["id"] = 8
                if case == "moved ref":
                    meta["source"] = "d" * 40
                if case == "malformed draft":
                    meta["release"]["draft"] = "true"
                if case == "malformed id":
                    meta["release"]["id"] = "7"
                remote.write_text(json.dumps(meta), encoding="utf-8")
                result = self.invoke(root, env, "Publish the Release")
                self.assertEqual(self.writes(root), [], result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("::error::", result.stdout)
                self.assertTrue(json.loads(remote.read_text())["release"]["draft"])

    def test_finish_publishes_only_the_planned_draft_and_verifies_the_result(self):
        for drift in (False, True):
            with self.subTest(drift=drift):
                root, env = self.fixture("none")
                remote = root / "remote.json"
                meta = json.loads(remote.read_text(encoding="utf-8"))
                meta["release"]["draft"] = True
                remote.write_text(json.dumps(meta), encoding="utf-8")
                self.assertEqual(self.observe(root, env)["effects"], "publish receipt")
                if drift:
                    (root / "wrong-tag-after-patch").touch()
                result = self.invoke(root, env, "Publish the Release")
                self.assertEqual(len(self.writes(root)), 1, result.stderr)
                self.assertEqual(self.writes(root)[0][3], "PATCH")
                self.assertEqual(result.returncode == 0, not drift, result.stderr)
                self.assertEqual("release-state=published" in (root / "output.txt").read_text(), not drift)

    def test_only_a_typed_draft_can_receive_the_verified_package(self):
        for case in ("created", "public", "duplicated", "wrong tag", "bad id"):
            with self.subTest(case=case):
                root, env = self.fixture("pi")
                remote = root / "remote.json"
                meta = json.loads(remote.read_text(encoding="utf-8"))
                meta["release"].update(draft=True, assets=[])
                if case == "public":
                    meta["release"]["draft"] = False
                if case == "duplicated":
                    meta["created"] = '{"id": 1, ' + json.dumps(meta["release"])[1:]
                if case == "wrong tag":
                    meta["release"]["tag_name"] = "v2"
                if case == "bad id":
                    meta["release"]["id"] = True
                remote.write_text(json.dumps(meta), encoding="utf-8")
                env.update(CHECK_TOKEN="yes", STATE="create", RELEASE_ID="", TITLE="Example")
                result = self.invoke(root, env, "Create the draft Release")
                self.assertEqual(result.returncode == 0, case == "created", result.stderr)
                self.assertEqual(len(self.posts(root)), 1)
                if case != "created":
                    self.assertFalse((root / "output.txt").exists())
                    continue
                self.assertEqual((root / "output.txt").read_text(), "release-id=7\n")
                env.update(RELEASE_ID="7", MISSING=env["ASSET_FILE"], PLAN_STATE="create",
                           ASSET_PATH=(root / "package").as_posix())
                (root / "package").write_bytes(_PACKAGE_BYTES)
                result = self.package_readback(root, env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((root / ("readback-" + env["ASSET_FILE"])).read_bytes(), _PACKAGE_BYTES)
                self.assertEqual(len(self.posts(root)), 2)
                replay = self.package_readback(root, env)
                self.assertNotEqual(replay.returncode, 0)
                self.assertEqual(len(self.posts(root)), 2)
                self.assertFalse((root / "credential-mismatch").exists())

    def test_moved_tag_never_receives_an_obsolete_publication_receipt(self):
        root, env = self.fixture("none")
        self.assertEqual(self.observe(root, env)["effects"], "receipt")
        remote = root / "remote.json"
        meta = json.loads(remote.read_text(encoding="utf-8"))
        meta["source"] = "d" * 40
        remote.write_text(json.dumps(meta), encoding="utf-8")
        result = self.invoke(root, env, "Attach the publication receipt")
        self.assertEqual(self.writes(root), [], result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_local_readers_do_not_receive_the_publisher_credential(self):
        for host in ("claude", "codex", "pi", "none"):
            with self.subTest(host=host):
                root, env = self.fixture(host)
                env["CHECK_TOKEN"] = "yes"
                self.assert_scheduled(root, env)
                self.observe(root, env)
                if host != "none":
                    result = self.package_readback(root, env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                for step in ("Publish the Release", "Attach the publication receipt"):
                    result = self.invoke(root, env, step)
                    self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((root / "credential-mismatch").exists())

    def test_finish_refuses_package_drift_before_or_after_patch(self):
        for when in ("before", "after"):
            for case in ("deleted", "wrong digest", "bad ID", "interrupted", "unknown state",
                         "wrong bytes without digest", "duplicate id", "duplicate draft", "duplicate tag"):
                with self.subTest(when=when, case=case):
                    root, env = self.fixture("pi")
                    remote = root / "remote.json"
                    meta = json.loads(remote.read_text(encoding="utf-8"))
                    meta["release"]["draft"] = True
                    remote.write_text(json.dumps(meta), encoding="utf-8")
                    self.assertIn("publish", self.observe(root, env)["effects"].split())
                    original, = meta["release"]["assets"]
                    asset = original.copy()
                    if case == "wrong digest":
                        asset["digest"] = "sha256:" + "b" * 64
                    elif case == "bad ID":
                        asset["id"] = True
                    elif case == "interrupted":
                        asset["state"] = "starter"
                    elif case == "unknown state":
                        del asset["state"]
                    elif case == "wrong bytes without digest":
                        asset.pop("digest")
                        (root / ("stored-package" if when == "before" else "replace-on-patch")).write_bytes(b"drift")
                    elif case.startswith("duplicate "):
                        meta["duplicate" if when == "before" else "after-duplicate"] = {
                            "duplicate id": '"id": 11', "duplicate draft": '"draft": ' + (
                                "false" if when == "before" else "true"), "duplicate tag": '"tag_name": "v2"'}[case]
                    update = {"assets": [] if case == "deleted" else [asset]}
                    if when == "before":
                        meta["release"].update(update)
                    else:
                        meta["after"] = update
                    remote.write_text(json.dumps(meta), encoding="utf-8")
                    result = self.invoke(root, env, "Publish the Release")
                    self.assertEqual([op[3] for op in self.writes(root)], [] if when == "before" else ["PATCH"])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn("release-state=published", (root / "output.txt").read_text())

    def test_digestless_package_is_read_back_by_id_on_both_sides_of_patch(self):
        root, env = self.fixture("codex")
        remote = root / "remote.json"
        meta = json.loads(remote.read_text(encoding="utf-8"))
        meta["release"]["draft"] = True
        meta["release"]["assets"][0].pop("digest")
        remote.write_text(json.dumps(meta), encoding="utf-8")
        self.observe(root, env)
        result = self.invoke(root, env, "Publish the Release")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([op[-1] for op in self.calls(root)
                          if "Accept: application/octet-stream" in op or "PATCH" in op], [
            "repos/fixture/qualification/releases/assets/12",
            "repos/fixture/qualification/releases/7",
            "repos/fixture/qualification/releases/assets/12"])

    def test_stale_plan_refuses_package_or_receipt_upload_before_post(self):
        for package in (True, False):
            with self.subTest(package=package):
                root, env = self.fixture("claude")
                remote = root / "remote.json"
                meta = json.loads(remote.read_text(encoding="utf-8"))
                if package:
                    meta["release"]["assets"] = []
                    remote.write_text(json.dumps(meta), encoding="utf-8")
                    env["ASSET_PATH"] = (root / "stored-package").as_posix()
                self.observe(root, env)
                meta["release"]["draft"] = True
                remote.write_text(json.dumps(meta), encoding="utf-8")
                result = (self.package_readback(root, env) if package else
                          self.invoke(root, env, "Attach the publication receipt"))
                self.assertEqual(self.writes(root), [], result.stderr)
                self.assertNotEqual(result.returncode, 0)

    def test_duplicate_receipt_fields_cannot_hide_a_conflicting_publication(self):
        root, env = self.fixture("pi")
        self.observe(root, env)
        step = "Attach the publication receipt"
        self.assertEqual(self.invoke(root, env, step).returncode, 0)
        receipt = root / "stored-receipt.json"
        original = receipt.read_text()
        self.observe(root, env)
        for key in ("source_commit", "package_sha256"):
            with self.subTest(key=key):
                receipt.write_text('{"' + key + '": "other",' + original[1:], encoding="utf-8")
                result = self.invoke(root, env, step)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("duplicate", result.stderr)
                self.assertEqual(len(self.writes(root)), 1)

    def test_missing_receipt_is_uploaded_once_and_replay_only_reads(self):
        for host in ("claude", "codex", "pi", "none"):
            with self.subTest(host=host):
                root, env = self.fixture(host)
                completed = (root / "completed-effects.json").read_bytes()
                plan = self.observe(root, env)
                self.assertEqual((plan["tag"], plan["release"], plan["effects"]), ("present", "published", "receipt"))
                self.assertEqual(plan["missing-assets"], "codearbiter-publication.json")
                attached = self.invoke(root, env, "Attach the publication receipt")
                self.assertEqual(attached.returncode, 0, attached.stderr)
                receipt = (root / "stored-receipt.json").read_bytes()
                observed = json.loads(receipt)
                self.assertEqual((observed["target"], observed["source_commit"], observed["release_state"]),
                                 (env["TARGET"], "a" * 40, "published"))
                self.assertEqual(observed["package_sha256"], env["PACKAGE_SHA256"] or "none")
                expected_channel = {"claude": "ca-marketplace", "codex": "ca-codex-marketplace",
                                    "pi": "npm:@arbiterforge/ca-pi@1.2.3", "none": "none"}[host]
                self.assertEqual(observed["channel"], expected_channel)
                self.assertEqual(len(self.posts(root)), 1)
                self.assertEqual(self.observe(root, env)["effects"], "")
                repeated = self.invoke(root, env, "Attach the publication receipt")
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                self.assertEqual(len(self.posts(root)), 1)
                self.assertEqual((root / "stored-receipt.json").read_bytes(), receipt)
                self.assertEqual((root / "completed-effects.json").read_bytes(), completed)

    def test_same_named_wrong_receipt_is_downloaded_and_refused_without_overwrite(self):
        for host in ("claude", "codex", "pi", "none"):
            with self.subTest(host=host):
                root, env = self.fixture(host)
                channel = {"claude": "ca-marketplace", "codex": "ca-codex-marketplace",
                           "pi": "npm:@arbiterforge/ca-pi@1.2.3", "none": "none"}[host]
                wrong = (json.dumps({"format": "codearbiter.target-publication/0.1.0",
                    "target": env["TARGET"], "host": env["HOST"] or "none", "tag": env["TAG"],
                    "version": env["VERSION"], "source_commit": "d" * 40,
                    "package_file": env["PACKAGE_FILE"] or "none",
                    "package_sha256": env["PACKAGE_SHA256"] or "none", "channel": channel,
                    "channel_ref": env["CHANNEL_REF"] or "none", "release_state": "published"}) + "\n").encode()
                (root / "stored-receipt.json").write_bytes(wrong)
                self.assert_scheduled(root, env)
                self.assertEqual(self.observe(root, env)["effects"], "")
                refused = self.invoke(root, env, "Attach the publication receipt")
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("conflicting receipt is never replaced", refused.stderr)
                self.assertIn("source_commit=", refused.stderr)
                self.assertEqual(self.writes(root), [])
                self.assertEqual((root / "stored-receipt.json").read_bytes(), wrong)
                self.assertEqual((root / "readback-receipt.json").read_bytes(), wrong)

    def test_uploaded_receipt_with_lost_response_is_observed_before_retry(self):
        root, env = self.fixture("claude")
        self.assertEqual(self.observe(root, env)["effects"], "receipt")
        (root / "lose-upload-response").touch()
        lost = self.invoke(root, env, "Attach the publication receipt")
        self.assertEqual(lost.returncode, 57, lost.stderr)
        self.assertEqual(len(self.posts(root)), 1)
        self.assertEqual(self.observe(root, env)["effects"], "")
        recovered = self.invoke(root, env, "Attach the publication receipt")
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertEqual(len(self.posts(root)), 1)

    def test_literal_extraction_refuses_missing_duplicate_and_unsupported_shapes(self):
        text = action_text()
        name = "Attach the publication receipt"
        for malformed in (text.replace("    - name: " + name, "    - name: absent"),
                          text + "\n    - name: " + name + "\n",
                          text.replace("      run: |", "      run: >"),
                          text.replace("      shell: bash", "      shell: sh"),
                          text.replace("    - name: " + name, "    - name: " + name + "\n      if: always()"),
                          text.replace("        case \"$HOST\"", "\tcase \"$HOST\"")):
            with self.subTest(shape=malformed[-100:]):
                with self.assertRaises(AssertionError):
                    _literal_publication_bash(name, malformed)


if __name__ == "__main__":
    unittest.main()
