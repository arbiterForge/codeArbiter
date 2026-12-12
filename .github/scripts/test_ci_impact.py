#!/usr/bin/env python3
"""Unit tests for the fail-safe CI impact planner.

Run: python .github/scripts/test_ci_impact.py

The planner is intentionally stdlib-only.  These tests keep its classification
contract deterministic and, most importantly, prove that an unrecognised file
selects the broad validation lane instead of silently predicting a skip.
"""
import ast
import importlib.util
import json
import fnmatch
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock
from pathlib import Path
from test_hook_ci_partition import reviewed_python_source_event_guards, reviewed_impact_source_event_guards, impact_source_roles
from test_hook_ci_partition import reviewed_statusline_source_event_guards


REPO_ROOT = Path(__file__).resolve().parents[2]


def _supported_pi_hosts() -> tuple[str, ...]:
    """The reviewed Pi host window, so the CI matrix pin follows each promotion."""
    spec = importlib.util.spec_from_file_location(
        "pi_host_locks_for_ci_impact", REPO_ROOT / ".github" / "scripts" / "pi_host_locks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return tuple(module.SUPPORTED)


_TOOL = REPO_ROOT / "tools" / "ci-impact.py"
_DESCRIPTORS_TOOL = REPO_ROOT / "tools" / "host_descriptors.py"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
CODEX_DESKTOP_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "codex-desktop-candidate.yml"
ACTIONLINT_CONFIG = REPO_ROOT / ".github" / "actionlint.yaml"
DOCS_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docs.yml"
# Deploy is an allowlist of trusted events on main, never a pull_request denylist.
ALLOWLISTED_DEPLOY_IF = ("if: contains(fromJSON('[\"push\",\"workflow_run\",\"workflow_dispatch\"]'), "
                         "github.event_name) && github.ref == 'refs/heads/main'")
GITLEAKS_CONFIG = REPO_ROOT / ".gitleaks.toml"
# The one audit threshold every dependency graph in this repo is gated at.
NPM_AUDIT_GATE = "npm audit --omit=dev --audit-level=high"
# Issue #434: the tools graphs declare zero production dependencies, so the
# `--omit=dev` gate above audits an empty graph there. This one covers the build
# toolchain that actually exists - the dev dependencies that produce farm.js,
# sandbox.js, and the ca-pi extension bundles. Same threshold, by contract.
NPM_AUDIT_DEV_GATE = (
    "npm audit --include=dev --json | python3 ../../../.github/scripts/npm_audit_gate.py "
    "--exceptions ../../../site/audit-exceptions.json --scope full --audit-level=high"
)
# The site graph's form of NPM_AUDIT_GATE: same scope and threshold, but the JSON
# report is judged by npm_audit_gate.py, which admits only a GHSA recorded in
# site/audit-exceptions.json with a dated backstop. Every other HIGH+ still fails.
SITE_AUDIT_GATE = (
    "npm audit --omit=dev --json | python ../.github/scripts/npm_audit_gate.py "
    "--exceptions audit-exceptions.json --scope production --audit-level=high"
)
PI_PROMOTION_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pi-promotion.yml"
PI_TEST_DIR = REPO_ROOT / "plugins" / "ca-pi" / "tools" / "test"
PI_PLATFORM_CONTRACT = REPO_ROOT / ".github" / "scripts" / "test_pi_platform_contract.py"
SANDBOX_LAYERS_TOOL = REPO_ROOT / ".github" / "scripts" / "check_sandbox_docker_layers.py"

# Issue #406: a ca-sandbox suite that spins REAL containers used to carry its
# own private `dockerAvailable()` probe and degrade to `describe.skip` when the
# probe failed - on the REQUIRED CI job too.  The only sanctioned spelling is
# now the shared `dockerGate("<layer>")` helper, which fails hard in required
# mode and records an execution sentinel.  These two shapes are what a
# re-introduced private self-skip looks like.
_PRIVATE_DOCKER_PROBE = re.compile(
    r"(?m)^\s*(?:(?:async\s+)?function\s+dockerAvailable\b"
    r"|const\s+\w+\s*=\s*(?:HAS_DOCKER|dockerAvailable\(\))\s*\?)"
)
# A `docker info` PROBE, as an executed shell command - not the word "docker
# info" inside a YAML comment, which is all the job used to contain.
_DOCKER_PREFLIGHT = re.compile(r"(?m)^\s+(?:if\s+!\s+)?docker info\b")

# `needs.<id>.result` and `needs['<id>'].result` are the two spellings GitHub
# accepts; the aggregate gate uses both depending on whether the job id has a
# hyphen in it.
_NEEDS_RESULT = re.compile(r"needs(?:\.([A-Za-z0-9_-]+)|\['([^']+)'\])\.result")
_JOB_TIMEOUT = re.compile(r"(?m)^    timeout-minutes: (\d+)$")
# GitHub-hosted runners hard-stop a job at 6 hours; a repository-defined bound
# is only meaningful well under that.
HOSTED_JOB_MAXIMUM_MINUTES = 360

# A Pi Vitest file is HOST-DEPENDENT when it compares the *live* process
# platform against a literal.  Two shapes matter and both make a lane on the
# wrong OS unable to attest the file:
#   test.skipIf(process.platform !== "win32")(...)   - the whole test never runs
#   process.platform === "win32" ? "junction" : "dir" - a different OS primitive
# Deliberately NOT matched: an *injected* platform (`buildChildEnv({ platform:
# "win32", ... })`) or one merely forwarded into a pure function
# (`platform: process.platform`).  Those exercise the same code on every host,
# which is exactly what makes them safe to run once on the canonical lane.
_LIVE_PLATFORM_SELECTOR = re.compile(r"(?:process|os)\.platform\s*(?:===|!==)")
# The three-OS fan-out that makes a job able to attest a host-dependent file.
_PLATFORM_MATRIX = "os: [ubuntu-latest, windows-latest, macos-latest]"
# Vitest declaration heads, with their modifier chain (`.skipIf`, `.each`, ...).
_TEST_DECLARATION = re.compile(
    r"(?m)^\s*(?P<kind>describe|test|it)(?P<modifier>(?:\.[A-Za-z]+)*)\s*(?=[(`])"
)
# Modifiers that disable tests unconditionally - at *static* time, with no host
# predicate to satisfy.  `.only` belongs here because it silently disables every
# sibling in the file.  A committed suite carrying any of these is "assigned" to
# a required job while contributing no verdict (issue #405, one level down).
# `.fails` is deliberately absent: it still executes the body and asserts it
# throws, so it is a real verdict.
_STATICALLY_DISABLED = frozenset({"skip", "todo", "only"})


def workflow_jobs(text: str) -> dict[str, str]:
    """Split a workflow's top-level `jobs:` mapping into {job id: raw block}.

    Deliberately textual, like the rest of this repo's workflow contracts - the
    scripts stay stdlib-only, so there is no YAML parser to lean on.
    """
    lines = text.splitlines(keepends=True)
    try:
        start = next(index for index, line in enumerate(lines) if line.rstrip() == "jobs:")
    except StopIteration:
        return {}
    jobs: dict[str, str] = {}
    current: str | None = None
    body: list[str] = []
    for line in lines[start + 1:]:
        header = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if header is not None:
            if current is not None:
                jobs[current] = "".join(body)
            current, body = header.group(1), [line]
        elif current is not None:
            body.append(line)
    if current is not None:
        jobs[current] = "".join(body)
    return jobs


def reviewed_cold_event_guards(block: str) -> set[str]:
    """Only the reviewed producer alternatives may omit merge-group evidence.

    The original non-push cold execution remains required for merge groups.
    Match each exact predicate to its one owning step; copying it onto another
    test step cannot create an event-gating exemption.
    """
    push = ("github.event_name == 'push' && (github.ref == 'refs/heads/main' || "
            "github.ref == 'refs/heads/major/state-contracts') && "
            "hashFiles('.github/integration-candidate.json') != ''")
    expected = {
        "Cold-execute the complete exact-package claude workflow": "${{ !cancelled() && !(" + push + ") }}",
        "Observe the original exact-package claude workflow": "${{ !cancelled() && " + push + " }}",
        "Emit installed Claude qualification report": (
            "github.event_name == 'push' && (github.ref == 'refs/heads/main' || "
            "github.ref == 'refs/heads/major/state-contracts') "
            "&& steps.cold_claude_observed.outcome == 'success' "
            "&& hashFiles('.github/integration-candidate.json') != ''"),
    }
    steps = re.split(r"(?m)^      - name: ", block)[1:]
    all_conditions = re.findall(r"(?m)^\s+if: ([^\n]+)$", block)
    for name, predicate in expected.items():
        matches = [step for step in steps if step.splitlines()[0] == name]
        if (len(matches) != 1
                or re.findall(r"(?m)^        if: ([^\n]+)$", matches[0]) != [predicate]
                or all_conditions.count(predicate) != 1):
            raise ValueError("cold producer event predicate is missing, changed or reused")
    return set(expected.values())


def reviewed_vitest_source_event_guards(block: str, job_id: str) -> set[str]:
    """Only the three original source-report emitters can omit PR/queue reports."""
    roles = {
        "coverage-union-pi": ("Pi", "pi", " && matrix.os == 'windows-latest'"),
        "ca-sandbox-tools": ("Sandbox", "sandbox", ""),
        "tools": ("Farm", "farm", ""),
    }
    if job_id not in roles or not block.startswith("  " + job_id + ":"):
        raise ValueError("unknown Vitest source-report owner")
    title, key, matrix = roles[job_id]
    predicate = ("${{ !cancelled()" + matrix + " && github.event_name == 'push' "
                 "&& (github.ref == 'refs/heads/main' || github.ref == 'refs/heads/major/state-contracts') "
                 "&& hashFiles('.github/integration-candidate.json') != '' "
                 "&& steps." + key + "_tools_observed.outcome == 'success' "
                 "&& steps." + key + "_source_upload.outcome == 'success' }}")
    matches = [step for step in re.split(r"(?m)^      - name: ", block)[1:]
               if step.splitlines()[0] == "Emit original " + title + " source qualification report"]
    conditions = re.findall(r"(?m)^\s+if: ([^\n]+)$", block)
    if (len(matches) != 1 or re.findall(r"(?m)^        if: ([^\n]+)$", matches[0]) != [predicate]
            or conditions.count(predicate) != 1):
        raise ValueError("Vitest source-report predicate missing, changed or reused")
    return {predicate}


def reviewed_mapped_work_event_guards(block: str) -> set[str]:
    """Only named mapped-input/report steps may omit merge-group execution.

    The actual original conformance invocation stays unconditional and unique;
    moving or copying one producer predicate onto it never earns an exemption.
    """
    if not block.startswith('  artifact-native-bridges:'):
        raise ValueError('unknown mapped-work source-report owner')
    push = ("matrix.expected_platform == 'windows/amd64' && github.event_name == 'push' "
            "&& (github.ref == 'refs/heads/main' || github.ref == 'refs/heads/major/state-contracts') "
            "&& hashFiles('.github/integration-candidate.json') != ''")
    expected = {
        'Prepare mapped-work source-test inputs': push,
        'Upload mapped-work source-test inputs': push + " && steps.mapped_work_source_prepare.outcome == 'success'",
        'Emit original mapped-work source qualification report': (
            "${{ !cancelled() && " + push + " && steps.mapped_work_original.outcome == 'success' "
            "&& steps.mapped_work_source_upload.outcome == 'success' }}"),
    }
    steps = re.split(r'(?m)^      - name: ', block)[1:]
    conditions = re.findall(r'(?m)^\s+if: ([^\n]+)$', block)
    for name, predicate in expected.items():
        found = [step for step in steps if step.splitlines()[0] == name]
        if (len(found) != 1 or re.findall(r'(?m)^        if: ([^\n]+)$', found[0]) != [predicate]
                or conditions.count(predicate) != 1 or 'continue-on-error:' in found[0]):
            raise ValueError('mapped-work producer predicate missing, changed, reused or suppressed')
    original = [step for step in steps if step.splitlines()[0] ==
                'Test host-owned bridges, reply capture and cross-kind conformance']
    required = [
        '.github/scripts/test_artifact_approval_adapter.py',
        '.github/scripts/test_artifact_prerequisite_adapter.py',
        '.github/scripts/test_artifact_reconciliation_adapter.py',
        '.github/scripts/test_replylib.py', '.github/scripts/test_literal_python_reads.py',
        '--interpreter-env', 'ARTIFACT_CONFORMANCE_PYTHON',
        '.github/scripts/test_artifact_conformance.py',
    ]
    if (len(original) != 1 or re.search(r'(?m)^        if:', original[0])
            or 'continue-on-error:' in original[0] or bridge_suite_arguments(block) != required
            or block.count('test_artifact_conformance.py') != 1):
        raise ValueError('original mapped conformance invocation is conditional, changed or repeated')
    return set(expected.values())


def reviewed_program_source_event_guards(block: str) -> set[str]:
    """Only the two original Program integrity uploads omit merge-group handling."""
    push = ("matrix.os == 'windows-latest' && github.event_name == 'push' && "
            "(github.ref == 'refs/heads/main' || github.ref == 'refs/heads/major/state-contracts') && "
            "hashFiles('.github/integration-candidate.json') != ''")
    predicate = "${{ " + push + " && steps.program_integrity_observed.outcome == 'success' }}"
    names = ("Upload program integrity source-test inputs", "Retain original program integrity observation")
    steps = re.split(r"(?m)^      - name: ", block)[1:]
    for name in names:
        matches = [step for step in steps if step.splitlines()[0] == name]
        if len(matches) != 1 or re.findall(r"(?m)^        if: ([^\n]+)$", matches[0]) != [predicate]:
            raise ValueError("Program integrity upload is missing or its original predicate changed")
    if re.findall(r"(?m)^\s+if: ([^\n]+)$", block).count(predicate) != len(names):
        raise ValueError("Program integrity upload predicate is reused")
    original = [step for step in steps if step.splitlines()[0] ==
                "Test partial-program integrity and historical applicability"]
    if (len(original) != 1 or re.search(r"(?m)^        (?:if|continue-on-error):", original[0])
            or "OBSERVE_PROGRAM_INTEGRITY: ${{ " + push + " }}" not in original[0]
            or "          else\n            python .github/scripts/test_state_contracts_integration.py\n          fi\n"
            not in original[0]):
        raise ValueError("Program integrity original merge-group test is conditional or missing")
    return {predicate}


def reviewed_sdk_source_event_guards(ci: str, block: str) -> set[str]:
    """Exempt only the exact authenticated SDK report role, never its suite."""
    if (not block.startswith("  ca-pi-checks:\n")
            or workflow_jobs(ci).get("ca-pi-checks") != block):
        raise ValueError("unknown SDK source-report owner")
    owner = SdkFooterSourceWorkflowTests()
    owner.assert_sdk_route(ci)
    role = owner._SOURCE_ROLES["Emit original Pi SDK footer source qualification report"]
    predicate = re.findall(r"(?m)^        if: ([^\n]+)$", role)
    conditions = re.findall(r"(?m)^\s+if: ([^\n]+)$", block)
    if len(predicate) != 1 or conditions.count(predicate[0]) != 1:
        raise ValueError("SDK report predicate is missing, changed or reused")
    return set(predicate)


def candidate_suite_invocation_contract(source: str) -> None:
    """Read the actual once-only command/environment flow, never a spelling hint."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    def same(node, expression):
        return ast.dump(node, include_attributes=False) == ast.dump(
            ast.parse(expression, mode='eval').body, include_attributes=False)
    def named_assignment(node, name):
        return (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name)
    methods = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)
               and node.name == 'test_adversarial_native_candidate_suites_run_as_one_snapshot']
    require(len(methods) == 1, 'one owning candidate-suite method required')
    method = methods[0]
    environments = [node for node in ast.walk(method) if named_assignment(node, 'environment')]
    require(len(environments) == 1 and same(environments[0].value,
        'dict(os.environ, ARTIFACT_TEST_INSTALLATION=str(INSTALLATION))'), 'candidate installation environment changed')
    children = [node for node in method.body if isinstance(node, ast.FunctionDef) and node.name == 'run']
    require(len(children) == 1, 'one original per-suite child runner required')
    child = children[0]
    require([type(node) for node in child.body] == [ast.Expr, ast.Assign, ast.Assign, ast.If, ast.Try],
            'candidate child dispatch structure changed')
    command, invocation, selected, attempted = child.body[1:]
    require(named_assignment(command, 'command') and same(command.value,
        '[sys.executable, str(REPO / ".github/scripts" / script)]'), 'original candidate argv changed')
    require(named_assignment(invocation, 'invocation') and same(invocation.value,
        'nullcontext((command, environment))'), 'unobserved suites must retain original environment')
    expected_if = ast.parse('''if script == "test_work_github.py" and ("MAJOR_MAPPED_WORK_SOURCE" in environment or "MAJOR_MAPPED_WORK_OBSERVATION" in environment):
    from mapped_work_observation import conformance_invocation
    invocation = conformance_invocation(REPO, script, sys.executable, environment)
''').body[0]
    require(ast.dump(selected, include_attributes=False) == ast.dump(expected_if, include_attributes=False),
            'mapped observer must occupy only its exact opt-in original child slot')
    require(len(attempted.body) == 1 and isinstance(attempted.body[0], ast.With),
            'candidate child must run inside its selected invocation context')
    entered = attempted.body[0]
    require(len(entered.items) == 1 and same(entered.items[0].context_expr, 'invocation')
            and isinstance(entered.items[0].optional_vars, ast.Tuple)
            and [item.id if isinstance(item, ast.Name) else None
                 for item in entered.items[0].optional_vars.elts] == ['command', 'child_environment']
            and len(entered.body) == 1
            and isinstance(entered.body[0], ast.Return), 'selected command/environment must be forwarded together')
    require(same(entered.body[0].value,
        'subprocess.run(command, cwd=REPO, env=child_environment, capture_output=True, text=True, '
        'encoding="utf-8", errors="replace", check=False, timeout=SUITE_TIMEOUT_SECONDS)'),
        'candidate process argv/environment/deadline/result contract changed')
    calls = [node for node in ast.walk(method) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
             and node.func.value.id == 'subprocess' and node.func.attr == 'run']
    require(len(calls) == 1, 'candidate suite process must be launched exactly once')
    require(len(attempted.handlers) == 1 and same(attempted.handlers[0].type, 'subprocess.TimeoutExpired')
            and attempted.handlers[0].name == 'expired', 'candidate timeout must remain a closed failure')
    returns = [node.value for node in ast.walk(attempted.handlers[0]) if isinstance(node, ast.Return)]
    require(len(returns) == 1 and isinstance(returns[0], ast.Call)
            and same(returns[0].func, 'subprocess.CompletedProcess') and len(returns[0].args) == 4
            and same(returns[0].args[0], 'command') and same(returns[0].args[1], '-1'),
            'candidate timeout cannot become successful completion')


class MappedConformanceReaderControls(unittest.TestCase):
    def test_mapped_producer_roles_cannot_gate_or_change_the_original_suite(self):
        block = workflow_jobs(CI_WORKFLOW.read_text(encoding='utf-8'))['artifact-native-bridges']
        guards = reviewed_mapped_work_event_guards(block)
        self.assertEqual(len(guards), 3)
        prepare = next(x for x in guards if x.startswith('matrix.') and 'steps.' not in x)
        original = '      - name: Test host-owned bridges, reply capture and cross-kind conformance\n'
        mutations = {
            'wrong owner': block.replace('  artifact-native-bridges:', '  unreviewed-job:', 1),
            'wrong platform': block.replace("if: " + prepare, "if: " + prepare.replace("windows/amd64", "linux/amd64"), 1),
            'wrong event': block.replace("github.event_name == 'push'", "github.event_name == 'pull_request'", 1),
            'lost source success': block.replace(" && steps.mapped_work_source_prepare.outcome == 'success'", '', 1),
            'renamed producer': block.replace('Prepare mapped-work source-test inputs', 'Unreviewed preparation', 1),
            'reused producer predicate': block + '\n      - name: Foreign test\n        if: ' + prepare + '\n        run: python test.py\n',
            'gated original': block.replace(original, original + '        if: false\n', 1),
            'gated original with reviewed predicate': block.replace(original, original + '        if: ' + prepare + '\n', 1),
            'suppressed original': block.replace(original, original + '        continue-on-error: true\n', 1),
            'missing original suite': block.replace('          .github/scripts/test_artifact_conformance.py\n', '', 1),
            'duplicated original suite': block + '\n      - name: Duplicate\n        run: python .github/scripts/test_artifact_conformance.py\n',
        }
        for label, changed in mutations.items():
            with self.subTest(mutation=label):
                self.assertNotEqual(changed, block)
                with self.assertRaises(ValueError): reviewed_mapped_work_event_guards(changed)

    def test_candidate_child_reader_preserves_environment_slot_deadline_and_refusal(self):
        source = (REPO_ROOT / '.github/scripts/test_artifact_conformance.py').read_text(encoding='utf-8')
        candidate_suite_invocation_contract(source)
        mutations = {
            'wrong installed candidate': source.replace('ARTIFACT_TEST_INSTALLATION=str(INSTALLATION)', 'ARTIFACT_TEST_INSTALLATION="foreign"', 1),
            'lost default environment': source.replace('nullcontext((command, environment))', 'nullcontext((command, {}))', 1),
            'wrong original interpreter': source.replace('[sys.executable, str(REPO / ".github/scripts" / script)]', '["python", str(REPO / ".github/scripts" / script)]', 1),
            'widened observer script': source.replace('if script == "test_work_github.py" and', 'if script != "test_work_github.py" and', 1),
            'unmatched observer trigger': source.replace('or "MAJOR_MAPPED_WORK_OBSERVATION" in environment', 'and "MAJOR_MAPPED_WORK_OBSERVATION" in environment', 1),
            'wrong observer environment': source.replace('conformance_invocation(REPO, script, sys.executable, environment)', 'conformance_invocation(REPO, script, sys.executable, os.environ)', 1),
            'lost private child environment': source.replace('env=child_environment', 'env=environment', 1),
            'suppressed command failure': source.replace('command, cwd=REPO, env=child_environment', 'command, cwd=REPO, env=os.environ', 1),
            'unbounded child': source.replace('timeout=SUITE_TIMEOUT_SECONDS', 'timeout=None', 1),
            'successful timeout': source.replace('command, -1, partial[0]', 'command, 0, partial[0]', 1),
        }
        for label, changed in mutations.items():
            with self.subTest(mutation=label):
                self.assertNotEqual(changed, source)
                with self.assertRaises(ValueError): candidate_suite_invocation_contract(changed)


def checkout_fetch_depth(job: str) -> str | None:
    """Return the checkout step's structured ``with.fetch-depth`` value.

    A comment mentioning ``fetch-depth: 0`` is not workflow configuration and
    must not satisfy the full-history contract.
    """
    lines = job.splitlines()
    try:
        checkout = next(
            index
            for index, line in enumerate(lines)
            if re.match(r"^      - uses: actions/checkout@", line)
        )
    except StopIteration:
        return None

    end = next(
        (index for index in range(checkout + 1, len(lines)) if lines[index].startswith("      - ")),
        len(lines),
    )
    step = lines[checkout:end]
    try:
        with_index = next(
            index for index, line in enumerate(step) if re.match(r"^        with:\s*$", line)
        )
    except StopIteration:
        return None
    for line in step[with_index + 1:]:
        match = re.match(r"^          fetch-depth:\s*([^\s#]+)", line)
        if match is not None:
            return match.group(1)
    return None


def run_step_index(job: str, command: str) -> int:
    """Return the line index of an executable one-line run step."""
    return next(
        (
            index
            for index, line in enumerate(job.splitlines())
            if line.strip() == f"run: {command}"
        ),
        -1,
    )


def docs_coverage_step_index(job: str) -> int:
    """Recognize the original coverage invocation and its exact observation wrapper."""
    direct = run_step_index(job, "npm run coverage")
    if direct >= 0:
        return direct
    from test_hook_ci_partition import step_blocks

    expected = "\n".join((
        '      - name: Test with coverage',
        '        id: docs-source-tests',
        '        env:',
        '          DOCS_SOURCE_OBSERVE: ${{ steps.docs-source-mode.outputs.active == \'true\' && '
        'github.event_name == \'push\' && contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), github.ref) }}',
        '        run: |',
        '          if [ "$DOCS_SOURCE_OBSERVE" = true ]; then',
        '            python -B ../.github/scripts/site_vitest_observation.py observe --repo .. \\',
        '              --source-payload "$RUNNER_TEMP/docs-site-source/source-inputs" \\',
        '              --raw-results "$RUNNER_TEMP/docs-site-source/primary-vitest.json" \\',
        '              --output "$RUNNER_TEMP/docs-site-source/observation.json"',
        '          else',
        '            npm run coverage',
        '          fi',
    ))
    matching = [step for step in step_blocks(job) if step.rstrip() == expected]
    if len(matching) != 1:
        return -1
    return job[:job.index(expected)].count("\n")


def push_trigger_paths(workflow: str) -> list[str]:
    """Quoted globs under the workflow's `on.push.paths:` block.

    Textual like every other contract here.  The block ends at the first line
    that is not a `      - "<glob>"` entry, which is what makes this sensitive
    to a deleted path rather than merely to the block's existence.
    """
    match = re.search(
        r'(?ms)^  push:\n(?:.*?)^    paths:\n(?P<body>(?:      (?:- "[^"\n]+"[^\n]*|#[^\n]*)\n)+)',
        workflow,
    )
    if match is None:
        return []
    return _globs(match.group("body"), '"')


def paths_filter(ci: str, name: str) -> list[str]:
    """Single-quoted globs under one `filters:` entry of the changes job."""
    match = re.search(
        rf"(?ms)^            {re.escape(name)}:\n"
        rf"(?P<body>(?:              (?:- '[^'\n]+'[^\n]*|#[^\n]*)\n)+)",
        ci,
    )
    if match is None:
        return []
    return _globs(match.group("body"), "'")


def _globs(body: str, quote: str) -> list[str]:
    """Quoted list entries in a YAML block, ignoring interleaved comments.

    The value is read out of the quotes rather than by stripping the line,
    because an entry may carry a TRAILING comment - `- "plugins/ca/**" # the
    reference is generated from the plugin` is a real line in docs.yml, and
    stripping quotes off that returns the comment along with the glob.
    """
    found: list[str] = []
    for line in body.splitlines():
        entry = re.match(rf"-\s*{re.escape(quote)}([^{re.escape(quote)}]*){re.escape(quote)}",
                         line.strip())
        if entry is not None:
            found.append(entry.group(1))
    return found


def npm_audit_invocations(workflow: str) -> list[str]:
    """Every `npm audit ...` command line in a workflow, whitespace-normalised."""
    return [
        " ".join(match.group("command").split())
        for match in re.finditer(
            r"(?m)^\s*(?:-\s+)?(?P<command>(?:run: )?npm audit[^\n]*)$", workflow
        )
    ]


def event_trigger_paths(workflow: str, event: str) -> list[str]:
    """Double-quoted globs under `on.<event>.paths` of a workflow."""
    match = re.search(
        rf'(?ms)^  {re.escape(event)}:\n(?:.*?)^    paths:\n'
        rf'(?P<body>(?:      (?:- "[^"\n]+"[^\n]*|#[^\n]*)\n)+)',
        workflow,
    )
    if match is None:
        return []
    return _globs(match.group("body"), '"')


def npm_step_directories(workflow: str):
    """Bind each actual step to its override or owning job default."""
    for job_id, body in workflow_jobs(workflow).items():
        default = re.search(
            r"(?m)^    defaults:\n      run:\n        working-directory: (?P<dir>\S+)", body)
        for step in re.findall(r"(?ms)^      - .*?(?=^      - |\Z)", body):
            override = re.search(r"(?m)^        working-directory: (?P<dir>\S+)", step)
            selected = override or default
            yield job_id, selected.group("dir") if selected else ".", step


def npm_install_jobs(workflow: str) -> dict[str, str]:
    """Every job that runs `npm ci`, mapped to the directory it installs into.

    Derived from the workflow rather than listed by hand: a hardcoded job list
    is exactly how a newly added graph slips in unaudited, which is the defect
    #403 was. A step override takes precedence over the job default. Refuse
    multiple distinct install graphs rather than losing one in this mapping.
    """
    installs: dict[str, str] = {}
    for job_id, directory, step in npm_step_directories(workflow):
        if not re.search(r"(?m)^\s*(?:-\s+)?(?:run: )?npm ci\b", step):
            continue
        if job_id in installs and installs[job_id] != directory:
            raise ValueError("multiple npm install graphs in job: " + job_id)
        installs[job_id] = directory
    return installs


def unaudited_npm_graphs(workflow: str) -> list[str]:
    """Every `npm ci` job whose dependency graph no job in `workflow` audits.

    A job may skip the audit itself - what it may NOT do is install a graph
    nothing audits.  `ca-pi-tools` and docs.yml's `build` are both in that
    first category today: they run `npm ci` with no audit step, and are benign
    only because `ca-pi-checks` and `site-check` audit the very same
    directory.  Deriving the rule this way keeps that fact CHECKED instead of
    asserted in a comment, and makes a brand-new graph fail on arrival.
    """
    installs = npm_install_jobs(workflow)
    audited = {
        directory
        for _, directory, step in npm_step_directories(workflow)
        if f"run: {NPM_AUDIT_GATE}" in step
        # The accepted-advisory form is the site graph's alone.
        or (directory == "site" and f"run: {SITE_AUDIT_GATE}" in step)
    }
    return [
        f"{job_id} installs {directory}, which nothing audits"
        for job_id, directory in sorted(installs.items())
        if directory not in audited
    ]


def _fold_keys(value: object, collisions: list[str]) -> object:
    """Lower-case every mapping key, the way gitleaks' own config reader does.

    gitleaks loads this file through viper, whose key lookup is case-
    INSENSITIVE.  Measured against the pinned image: `Paths = ['''.''']`
    reports `scanned ~0 bytes` exactly as `paths` does, `RegexTarget` rebinds
    the waiver exactly as `regexTarget` does, and `DISABLEDRULES` deletes a
    rule exactly as `disabledRules` does.  Every ban below is therefore
    written against folded keys, so a capitalisation cannot walk past it.

    A fold COLLISION (`paths` and `Paths` in one table) is reported rather
    than silently resolved: which spelling the scanner would honour is not
    something this contract should guess at.
    """
    if isinstance(value, dict):
        folded: dict[str, object] = {}
        for key, item in value.items():
            lowered = key.lower()
            if lowered in folded:
                collisions.append(lowered)
            folded[lowered] = _fold_keys(item, collisions)
        return folded
    if isinstance(value, list):
        return [_fold_keys(item, collisions) for item in value]
    return value


def parse_gitleaks_config(config: str) -> tuple[dict, list[str]]:
    """The gitleaks config as gitleaks itself reads it - PARSED, keys folded.

    Reading this file as text was the defect this function exists to end.  A
    regex has to guess at TOML's spellings and it guessed wrong eleven times:
    an indented key, an indented table header, a basic string instead of a
    literal one, a `]` inside a value, a capitalised key.  Every one of those
    was measured GUARD-GREEN while the pinned scanner swallowed a planted
    high-entropy key.  TOML has exactly one meaning per document, so the
    contract now reads that meaning instead of the characters around it.

    Returns the folded document and any key-fold collisions.  Raises
    `tomllib.TOMLDecodeError` on input gitleaks itself could not load.
    """
    collisions: list[str] = []
    document = _fold_keys(tomllib.loads(config), collisions)
    assert isinstance(document, dict)
    return document, collisions


def gitleaks_allowlist_blocks(config: str) -> list[dict]:
    """Every `[[allowlists]]` table in the gitleaks config, keys case-folded."""
    document, _ = parse_gitleaks_config(config)
    blocks = document.get("allowlists") or []
    return [block for block in blocks if isinstance(block, dict)]


def gitleaks_allowlist_regexes(config: str) -> list[str]:
    """Every value inside an allowlist table's `regexes`.

    These are the PARSED values, so the single-entry, multi-line-array,
    embedded-newline, and alternate-quoting spellings all reduce to the same
    list - a waiver cannot hide from the narrowness contract by reformatting.
    The embedded-newline case is real: the one multi-line secret this repo
    waives is a PEM block whose detected value spans five source lines.
    """
    found: list[str] = []
    for block in gitleaks_allowlist_blocks(config):
        entries = block.get("regexes")
        if isinstance(entries, str):
            entries = [entries]
        if isinstance(entries, list):
            found += [entry for entry in entries if isinstance(entry, str)]
    return found


# The characters that would let an anchored waiver match more than the single
# fixed value it spells out.  `\` is in the set because an escape sequence is a
# pattern. The only exception, below, is one complete literal quote; active
# patterns and early quote exits remain forbidden.
_REGEX_METACHARACTERS = frozenset(".*+?()[]{}|^$\\")
# `\A<body>\z` - Go RE2's spelling of "the WHOLE target is exactly <body>".
_ANCHORED_WAIVER = re.compile(r"(?s)\A\\A(?P<body>.*)\\z\Z")
# Keys that un-scan a file or a commit rather than waiving one value.
_UNSCANNING_KEYS = ("paths", "commits", "stopwords")
# The only keys a waiver in this file may carry.  DEFAULT-DENY: gitleaks keeps
# adding allowlist knobs, and the next one to widen the haystack must fail this
# contract on the day it is typed, not on the day someone remembers to ban it.
_ALLOWED_ALLOWLIST_KEYS = frozenset({"description", "regexes"})
# `[extend]` selects which rules run.  This file only ever SUBTRACTS fixture
# values from the default ruleset, so `useDefault` is the only key it may set:
# `disabledRules` deletes a rule outright, and `path`/`url` pull in allowlists
# that are not in this file and therefore not covered by anything below.
_ALLOWED_EXTEND_KEYS = frozenset({"usedefault"})


def gitleaks_waiver_violations(config: str) -> list[str]:
    """Every way `config`'s allowlist could waive more than one fixed value.

    Empty means the allowlist is narrow.  Kept a pure function of the config
    text so the contract can be exercised against adversarial configs that are
    never written to disk.

    Each rejected shape below was MEASURED against the pinned scanner image,
    scanning this repo's tracked tree with a high-entropy key planted in
    `plugins/ca/tools/.env.example` (the shipped config reports `leaks found: 1`
    there; every shape below returns it to `no leaks found`):

    * `paths` / `commits` un-scan a whole file or commit rather than waiving a
      value, leaving a permanent blind spot.  `stopwords` is the same class.
    * `regexTarget = "line"` widens the haystack to the entire source line, and
      `regexTarget = "match"` to the rule's whole match text - so a short common
      substring like `API_KEY` waives every line or match containing it.
    * an UNANCHORED literal is the deeper bug, and the reason constraining
      `regexTarget` alone is NOT sufficient: gitleaks tests allowlist regexes
      with Go's `FindString`, a SUBSTRING search, so even against the default
      (secret) target the literal `sk-` waives every secret beginning `sk-`.

    Anchoring is what actually buys narrowness: `\\A<literal>\\z` matches only
    when the ENTIRE detected secret is that exact fixture value.

    The checks run against the PARSED document, not the config text.  Reading
    it as text is what let eleven measured shapes through - see
    test_a_broad_secret_scan_waiver_is_rejected_by_the_narrowness_contract for
    each one and the evidence it swallowed a planted key.
    """
    try:
        document, collisions = parse_gitleaks_config(config)
    except tomllib.TOMLDecodeError as error:
        # Not "narrow" - unreadable.  gitleaks exits FTL on the same input, so
        # reporting no violations here would call a config that cannot scan
        # anything a config that scans everything.
        return [f"the config is not parseable TOML ({error}), so gitleaks cannot load it"]

    problems: list[str] = []
    for key in sorted(set(collisions)):
        problems.append(
            f"`{key}` is spelled two ways in one table; gitleaks reads keys "
            "case-insensitively, so which one applies is unknowable from the file"
        )
    extend = document.get("extend")
    if isinstance(extend, dict):
        for key in sorted(set(extend) - _ALLOWED_EXTEND_KEYS):
            problems.append(
                f"`[extend] {key}` changes which rules run instead of waiving one value; "
                "`useDefault` is the only key this config may set there"
            )
    if document.get("rules"):
        problems.append(
            "a `[[rules]]` block re-declares the ruleset - one whose id matches a default "
            "rule REPLACES it - and this file only ever subtracts fixture values"
        )
    for position, block in enumerate(document.get("allowlists") or [], start=1):
        if not isinstance(block, dict):
            problems.append(f"allowlist #{position} is not a table")
            continue
        description = block.get("description")
        head = str(description).strip().splitlines()[0] if str(description).strip() else ""
        head = head or f"#{position}"
        for key in _UNSCANNING_KEYS:
            if key in block:
                problems.append(
                    f"`{key}` un-scans whole files or commits instead of waiving a value"
                )
        if "regextarget" in block:
            problems.append(
                f"`regexTarget = {block['regextarget']!r}` binds the waiver to surrounding "
                "source text rather than to the detected secret"
            )
        unmodelled = set(block) - _ALLOWED_ALLOWLIST_KEYS - {"regextarget"} - set(_UNSCANNING_KEYS)
        for key in sorted(unmodelled):
            problems.append(
                f"allowlist block at {head!r} sets `{key}`, which this contract cannot "
                "reason about; a waiver may carry only `description` and `regexes`"
            )
        if not str(description or "").strip():
            problems.append(f"allowlist block at {head!r} carries no rationale")
        entries = block.get("regexes")
        if isinstance(entries, str):
            entries = [entries]
        if not isinstance(entries, list) or not entries:
            problems.append(f"allowlist block at {head!r} names no value, so it is unbounded")
            continue
        for literal in entries:
            if not isinstance(literal, str):
                problems.append(
                    f"allowlist block at {head!r} waives {literal!r}, which is not a string"
                )
                continue
            anchored = _ANCHORED_WAIVER.match(literal)
            if anchored is None:
                problems.append(
                    f"{literal!r} is not anchored `\\A...\\z`; gitleaks matches allowlist "
                    "regexes as substrings, so it waives anything merely containing it"
                )
                continue
            body = anchored.group("body")
            # A whole RE2 quote is still ONE exact value, including punctuation.
            # Refuse any earlier quote terminator: no regex may follow it.
            if body.startswith(r"\Q") and body.endswith(r"\E") and r"\E" not in body[2:-2]:
                continue
            stray = sorted(set(body) & _REGEX_METACHARACTERS)
            if stray:
                problems.append(
                    f"{literal!r} carries regex metacharacter(s) {''.join(stray)!r}; "
                    "a waiver must spell out one fixed value"
                )
    return problems


def aggregate_needs(ci: str) -> list[str]:
    """Job ids listed in ci-passed's `needs:` block."""
    aggregate = workflow_jobs(ci).get("ci-passed", "")
    match = re.search(r"(?ms)^    needs:\s*\n(?P<body>(?:      - [A-Za-z0-9_-]+\n)+)", aggregate)
    if match is None:
        return []
    return [line.strip()[2:].strip() for line in match.group("body").splitlines()]


def aggregate_required_results(ci: str) -> list[str]:
    """Job ids whose result the ci-passed gate actually enforces."""
    aggregate = workflow_jobs(ci).get("ci-passed", "")
    match = re.search(r'(?m)^\s+required_results="(?P<body>[^"\n]*)"\s*$', aggregate)
    if match is None:
        return []
    return [first or second for first, second in _NEEDS_RESULT.findall(match.group("body"))]


def unassigned_pi_test_files(ci: str, committed: set[str]) -> set[str]:
    """Committed ca-pi Vitest files no *required* merge-gate job executes.

    A bare `npm test` in a required Pi job covers the whole suite; a filtered
    `npm test -- test/a.test.ts ...` covers only the files it names.  Anything
    left over is a file that can regress with every required check green
    (issue #405).
    """
    jobs = workflow_jobs(ci)
    covered: set[str] = set()
    for job_id in aggregate_required_results(ci):
        if not job_id.startswith("ca-pi"):
            continue
        for match in re.finditer(r"(?m)^\s+run: npm test(?P<rest>[^\n]*)$", jobs.get(job_id, "")):
            rest = match.group("rest").strip()
            if not rest:
                covered |= set(committed)
                continue
            covered |= {
                token.rsplit("/", 1)[-1] for token in rest.split() if token.endswith(".test.ts")
            }
    return set(committed) - covered


def platform_sensitive_pi_test_files() -> set[str]:
    """Committed ca-pi Vitest files whose behaviour is selected by the live OS.

    File-granular assignment (``unassigned_pi_test_files`` above) proves every
    suite runs *somewhere*.  It cannot prove the suite runs where its own
    platform gate opens: a ``test.skipIf(process.platform !== "win32")`` case is
    reported as "assigned" by a Linux-only lane that skips it.  This is the
    second half of the #405 contract.
    """
    return {
        path.name
        for path in PI_TEST_DIR.glob("*.test.ts")
        if _LIVE_PLATFORM_SELECTOR.search(path.read_text(encoding="utf-8"))
    }


def platform_contract_vitest_files() -> set[str]:
    """Vitest files ``test_pi_platform_contract.py`` re-runs inside a matrix cell.

    Read out of the script rather than duplicated here, so moving a file between
    its fixture groups cannot silently desynchronise this contract.
    """
    source = PI_PLATFORM_CONTRACT.read_text(encoding="utf-8")
    return {
        name.rsplit("/", 1)[-1]
        for name in re.findall(r'"(test/[A-Za-z0-9._-]+\.test\.ts)"', source)
    }


def os_matrix_pi_test_files(ci: str, committed: set[str]) -> set[str]:
    """Vitest files a required Pi job executes on *every* supported OS.

    Only a job that fans out over ``_PLATFORM_MATRIX`` counts: a job pinned to
    one runner can never execute the other hosts' gated cases.
    """
    jobs = workflow_jobs(ci)
    covered: set[str] = set()
    for job_id in aggregate_required_results(ci):
        block = jobs.get(job_id, "")
        if not job_id.startswith("ca-pi") or _PLATFORM_MATRIX not in block:
            continue
        for match in re.finditer(r"(?m)^\s+run: npm test(?P<rest>[^\n]*)$", block):
            rest = match.group("rest").strip()
            if not rest:
                covered |= set(committed)
                continue
            covered |= {
                token.rsplit("/", 1)[-1] for token in rest.split() if token.endswith(".test.ts")
            }
        if "test_pi_platform_contract.py" in block:
            covered |= platform_contract_vitest_files()
    return covered


def statically_disabled_pi_tests() -> dict[str, list[str]]:
    """{file: [disabled declarations]} for `.skip` / `.todo` / `.only`.

    These disable a case with no host predicate to satisfy, so the file stays
    "assigned" to a required job while contributing nothing.  A genuine platform
    gate must use ``.skipIf`` / ``.runIf``, which the OS-matrix contract above
    then holds to running somewhere the gate opens.
    """
    disabled: dict[str, list[str]] = {}
    for path in sorted(PI_TEST_DIR.glob("*.test.ts")):
        found = [
            f"{match.group('kind')}{match.group('modifier')}"
            for match in _TEST_DECLARATION.finditer(path.read_text(encoding="utf-8"))
            if _STATICALLY_DISABLED & set(match.group("modifier").split(".")[1:])
        ]
        if found:
            disabled[path.name] = found
    return disabled


_spec = importlib.util.spec_from_file_location("ci_impact", _TOOL)
module = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = module
_spec.loader.exec_module(module)


def sandbox_layers_module():
    """The ca-sandbox docker-layer sentinel verifier, loaded by path."""
    spec = importlib.util.spec_from_file_location(
        "check_sandbox_docker_layers_ci_impact", SANDBOX_LAYERS_TOOL
    )
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def privately_gated_sandbox_suites() -> dict[str, list[str]]:
    """ca-sandbox test files that still hand-roll their own docker self-skip."""
    layers = sandbox_layers_module()
    offenders: dict[str, list[str]] = {}
    for path in layers.sandbox_test_files(REPO_ROOT):
        found = [
            match.group(0).strip()
            for match in _PRIVATE_DOCKER_PROBE.finditer(path.read_text(encoding="utf-8"))
        ]
        if found:
            offenders[path.relative_to(REPO_ROOT).as_posix()] = found
    return offenders


def hosts():
    spec = importlib.util.spec_from_file_location("host_descriptors_ci_impact", _DESCRIPTORS_TOOL)
    descriptors = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = descriptors
    spec.loader.exec_module(descriptors)
    return descriptors.load_host_descriptors(str(REPO_ROOT))


def map_document():
    return {
        "schema": 1,
        "checks": [
            {
                "id": "broad-lane",
                "lane": "CHECK",
                "scope": "REPO",
                "contract": "Broad validation",
            },
            {
                "id": "pi-adapter",
                "lane": "CHECK",
                "scope": "PI",
                "contract": "Adapter contract",
            },
            {
                "id": "pi-latest",
                "lane": "WATCH",
                "scope": "PI",
                "contract": "Upstream compatibility",
            },
            {
                "id": "ca-surface",
                "lane": "CHECK",
                "scope": "CA",
                "contract": "Generated surface",
            },
            {
                "id": "codex-surface",
                "lane": "CHECK",
                "scope": "CDX",
                "contract": "Generated surface",
            },
            {
                "id": "pi-surface",
                "lane": "CHECK",
                "scope": "PI",
                "contract": "Generated surface",
            },
        ],
        "edges": [
            {"glob": "plugins/ca-pi/**", "checks": ["pi-adapter", "pi-latest"]},
            {"glob": "core/pysrc/**", "checks": ["broad-lane"]},
            {
                "kind": "descriptor_surface",
                "source_prefix": "core/surface/",
                "checks": {
                    "claude": "ca-surface",
                    "codex": "codex-surface",
                    "pi": "pi-surface",
                },
            },
        ],
    }


def valid_map():
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "impact-map.json"
        path.write_text(json.dumps(map_document()), encoding="utf-8")
        return module.load_map(path)


class NpmWorkingDirectoryTest(unittest.TestCase):
    def workflow(self, steps, default="site"):
        return ("jobs:\n  fixture:\n    defaults:\n      run:\n"
                f"        working-directory: {default}\n    steps:\n" + steps)

    def test_install_step_overrides_job_default(self):
        text = self.workflow("      - run: npm ci --ignore-scripts\n"
                             "        working-directory: plugins/ca-sandbox/tools\n")
        self.assertEqual(npm_install_jobs(text), {"fixture": "plugins/ca-sandbox/tools"})

    def test_audit_step_cannot_cover_a_different_installed_graph(self):
        text = self.workflow("      - run: npm ci --ignore-scripts\n"
                             "        working-directory: plugins/ca-sandbox/tools\n"
                             f"      - run: {NPM_AUDIT_GATE}\n")
        self.assertEqual(unaudited_npm_graphs(text), [
            "fixture installs plugins/ca-sandbox/tools, which nothing audits"])
        text += (f"      - run: {NPM_AUDIT_GATE}\n"
                 "        working-directory: plugins/ca-sandbox/tools\n")
        self.assertEqual(unaudited_npm_graphs(text), [])

    def test_multiple_install_graphs_cannot_be_silently_collapsed(self):
        text = self.workflow("      - run: npm ci --ignore-scripts\n"
                             "      - run: npm ci --ignore-scripts\n"
                             "        working-directory: plugins/ca-sandbox/tools\n")
        with self.assertRaises(ValueError):
            npm_install_jobs(text)


class CheckNameTest(unittest.TestCase):
    def test_render_check_name_uses_the_fixed_tag_grammar(self):
        check = module.Check(
            id="pi-adapter",
            lane="CHECK",
            scope="PI",
            contract="Adapter contract",
            dimensions=("os: Windows", "runtime: Pi 0.80.5"),
        )
        self.assertEqual(
            module.render_check_name(check),
            "[CHECK] | [PI  ] | Adapter contract  <os: Windows · runtime: Pi 0.80.5>",
        )


class EvaluationTest(unittest.TestCase):
    def test_unknown_path_expands_to_the_broad_lane(self):
        result = module.evaluate(
            valid_map(), ["unclassified/new-file.txt"], hosts=()
        )
        self.assertTrue(result.fallback)
        self.assertEqual(result.reason, "unmapped path: unclassified/new-file.txt")
        self.assertEqual([check.id for check in result.selected], ["broad-lane"])

    def test_pi_plugin_change_selects_adapter_and_advisory_contracts(self):
        result = module.evaluate(
            valid_map(), ["plugins/ca-pi/tools/src/index.ts"], hosts=()
        )
        self.assertFalse(result.fallback)
        self.assertEqual(
            [check.id for check in result.selected], ["pi-adapter", "pi-latest"]
        )

    def test_multiple_paths_have_a_deterministic_deduplicated_selection(self):
        result = module.evaluate(
            valid_map(),
            ["plugins/ca-pi/tools/src/index.ts", "plugins/ca-pi/extensions/a.ts"],
            hosts=(),
        )
        self.assertEqual(
            [check.id for check in result.selected], ["pi-adapter", "pi-latest"]
        )


class ReviewedColdEventGuardTest(unittest.TestCase):
    def block(self):
        return workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))["artifact-package-cold"]

    def test_only_actual_three_owned_producer_predicates_are_allowed(self):
        self.assertEqual(len(reviewed_cold_event_guards(self.block())), 3)

    def test_changing_original_merge_group_path_refuses(self):
        block = self.block().replace("!cancelled() && !(github.event_name", "!cancelled() && (github.event_name", 1)
        with self.assertRaisesRegex(ValueError, "predicate"):
            reviewed_cold_event_guards(block)

    def test_copying_a_producer_predicate_to_job_level_refuses(self):
        block = self.block()
        predicate = next(value for value in reviewed_cold_event_guards(block)
                         if value.startswith("${{ !cancelled() && github.event_name"))
        changed, count = re.subn(r"(?m)^    if: [^\n]+$", "    if: " + predicate, block, count=1)
        self.assertEqual(count, 1)
        with self.assertRaisesRegex(ValueError, "predicate"):
            reviewed_cold_event_guards(changed)

    def test_copying_a_producer_predicate_to_another_test_step_refuses(self):
        block = self.block()
        predicate = next(value for value in reviewed_cold_event_guards(block) if value.startswith("github.event_name"))
        block += "      - name: unrelated required test\n        if: " + predicate + "\n        run: python required.py\n"
        with self.assertRaisesRegex(ValueError, "predicate"):
            reviewed_cold_event_guards(block)


class MapValidationTest(unittest.TestCase):
    def load(self, document):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "impact-map.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            return module.load_map(path)

    def test_rejects_duplicate_check_ids(self):
        document = map_document()
        document["checks"].append(document["checks"][0].copy())
        with self.assertRaisesRegex(module.ImpactMapError, "duplicate check id"):
            self.load(document)

    def test_rejects_unknown_edge_target(self):
        document = map_document()
        document["edges"][0]["checks"] = ["missing"]
        with self.assertRaisesRegex(module.ImpactMapError, "unknown check"):
            self.load(document)

    def test_rejects_missing_broad_lane(self):
        document = map_document()
        document["checks"] = document["checks"][1:]
        with self.assertRaisesRegex(module.ImpactMapError, "broad-lane"):
            self.load(document)


class DescriptorSurfaceTest(unittest.TestCase):
    def test_codex_host_note_selects_only_codex_surface_contract(self):
        result = module.evaluate(
            valid_map(), ["core/surface/includes/codex-host-notes.md"], hosts()
        )
        self.assertFalse(result.fallback)
        self.assertEqual([check.id for check in result.selected], ["codex-surface"])

    def test_shared_surface_template_selects_every_host_surface_contract(self):
        result = module.evaluate(
            valid_map(), ["core/surface/arbiter.md"], hosts()
        )
        self.assertFalse(result.fallback)
        self.assertEqual(
            {check.scope for check in result.selected}, {"CA", "CDX", "PI"}
        )



class ReviewedPythonSourceEventGuardTest(unittest.TestCase):
    def block(self):
        return workflow_jobs(CI_WORKFLOW.read_text(encoding='utf8'))['hooks']

    def test_exact_metadata_role_is_the_only_event_exemption(self):
        guards=reviewed_python_source_event_guards(self.block())
        self.assertEqual(len(guards),1)
        self.assertIn("github.event_name == 'push'",next(iter(guards)))
        self.assertIn("steps.python_source_upload.outcome == 'success'",next(iter(guards)))

    def test_unknown_metadata_name_or_reused_test_predicate_cannot_get_exemption(self):
        block=self.block();predicate=next(iter(reviewed_python_source_event_guards(block)))
        for changed in (
            block.replace('Emit original Python source qualification report','Emit unrelated report',1),
            block+'      - name: ordinary test\n        if: '+predicate+'\n        run: python unreviewed.py\n',
            block.replace("github.event_name == 'push'", "github.event_name == 'pull_request'",1),
        ):
            with self.subTest(change=changed[-120:]),self.assertRaises(ValueError):
                reviewed_python_source_event_guards(changed)


_SANDBOX_OBSERVER_ARGV = [
    "python3", "-B", "../../../.github/scripts/major_qualification_report.py", "observe-vitest",
    "--repo", "../../..", "--execution-cwd", "plugins/ca-sandbox/tools",
    "--source-payload", "$RUNNER_TEMP/sandbox-source-inputs",
    "--raw-results", "$RUNNER_TEMP/ca-sandbox-vitest.json",
    "--output", "$RUNNER_TEMP/sandbox-vitest-observation.json", "--",
    "npm", "test", "--", "--reporter=default", "--reporter=github-actions", "--reporter=json",
    "--coverage", "--outputFile.json=$RUNNER_TEMP/ca-sandbox-vitest.json",
]


class WorkflowContractTest(unittest.TestCase):
    def test_pi_failure_diagnostics_survive_the_failed_owning_step(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        for helper in ('_windows_rpc_timeout.py', '_windows_dbgeng.py'):
            self.assertIn('.github/scripts/' + helper, paths_filter(ci, 'ca-pi'))
        job = workflow_jobs(ci)['ca-pi-tools']
        for name in ('Test real package RPC activation and aliases',
                     'Test cross-platform paths, encoding, cancellation, process trees, prune, and generation'):
            step = job.split('- name: ' + name, 1)[1].split('- name:', 1)[0]
            self.assertIn('CA_PI_RPC_DIAGNOSTICS_DIR: ${{ runner.temp }}/ca-pi-rpc-diagnostics', step)
            self.assertNotIn('continue-on-error:', step)
        upload = job.split('- name: Retain sanitized RPC failure phases', 1)[1]
        self.assertIn('if: always()', upload)
        self.assertIn('actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9', upload)
        self.assertIn('/ca-pi-rpc-diagnostics/rpc-shutdown-*.json', upload)
        self.assertIn('/ca-pi-rpc-diagnostics/rpc-native-exit-*.json', upload)
        self.assertIn('if-no-files-found: ignore', upload)
        self.assertNotIn('continue-on-error:', upload)

    def test_required_tag_immutability_job_requires_recorded_publications(self):
        # A missing receipt must block the required merge gate, not first surface
        # after merge when the next automatic release reaches strict preflight.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("tag-immutability", aggregate_needs(ci))
        self.assertIn("tag-immutability", aggregate_required_results(ci))
        job = workflow_jobs(ci)["tag-immutability"]
        invocation = re.search(
            r"(?m)^        run: >-\n(?P<command>(?:          [^\n]+\n)+)", job
        )
        self.assertIsNotNone(invocation, "the required live tag audit has no run command")
        argv = shlex.split(
            " ".join(line.strip() for line in invocation.group("command").splitlines()),
            comments=True,
        )
        self.assertEqual(argv[:2], ["python", ".github/scripts/check_tag_immutability.py"])
        self.assertNotIn(
            "--require-recorded", argv,
            "ADR-0040: an unrecorded newly published tag warns; a moved or "
            "deleted recorded tag still blocks merge",
        )

    def test_surface_job_fetches_complete_release_tag_history(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        job = workflow_jobs(ci)["surface"]
        checkout = job.split("actions/checkout@", 1)[1].split("- uses:", 1)[0]
        self.assertIn("fetch-depth: 0", checkout)
        self.assertIn("fetch-tags: true", checkout)

    def test_codex_static_candidate_verifier_is_required_without_desktop_receipts(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        watched = {
            ".github/scripts/verify_codex_static_candidate.py",
            ".github/scripts/verify_codex_candidate_provenance.py",
            ".github/scripts/test_codex_candidate_provenance.py",
        }
        self.assertTrue(watched.issubset(set(paths_filter(ci, "ca-codex"))))
        self.assertTrue(watched.issubset(set(paths_filter(ci, "codex-resources"))))
        self.assertTrue(watched.issubset(set(push_trigger_paths(ci))))
        job = workflow_jobs(ci)["codex-candidate-provenance"]
        self.assertIn("github.event_name == 'pull_request'", job)
        self.assertIn("github.event_name == 'merge_group'", job)
        self.assertIn("needs.changes.outputs.ca-codex == 'true'", job)
        self.assertIn("contents: read", job)
        self.assertIn("fetch-depth: 0", job)
        self.assertIn("path: trusted", job)
        self.assertIn(
            "github.event.pull_request.base.sha || github.event.merge_group.base_sha", job
        )
        self.assertIn("git -C trusted worktree add --detach ../candidate", job)
        self.assertIn(
            "python3 trusted/.github/scripts/verify_codex_static_candidate.py", job
        )
        self.assertNotIn(
            "python3 trusted/.github/scripts/verify_codex_candidate_provenance.py", job
        )
        self.assertIn("--repo candidate", job)
        self.assertNotIn(
            "python .github/scripts/test_codex_candidate_provenance.py", job
        )
        self.assertNotIn("actions: read", job)
        self.assertNotIn("--receipt", job)
        self.assertNotIn("--allow-missing-receipt", job)
        self.assertNotIn("codex-desktop-candidate", job)
        self.assertIn("--final-ref \"$HEAD_SHA\"", job)
        self.assertIn("github.event.pull_request.head.sha || github.event.merge_group.head_sha", job)
        self.assertIn("codex-candidate-provenance", aggregate_needs(ci))
        self.assertIn("codex-candidate-provenance", aggregate_required_results(ci))

    def test_active_workflows_have_no_desktop_or_self_hosted_release_path(self):
        self.assertFalse(CODEX_DESKTOP_WORKFLOW.exists())
        for workflow_path in sorted((REPO_ROOT / ".github/workflows").glob("*.yml")):
            workflow = workflow_path.read_text(encoding="utf-8")
            with self.subTest(workflow=workflow_path.name):
                self.assertNotRegex(workflow, r"(?m)^\s*runs-on:\s*\[self-hosted")
                self.assertNotIn("codex-desktop-ephemeral", workflow)
                self.assertNotIn("environment: codex-desktop-candidate", workflow)

    def test_codex_resource_changes_reach_an_exact_required_lane(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        watched = {
            ".github/fixtures/codex-skill-resources/**",
            ".github/scripts/check_codex_skill_resources.py",
            ".github/scripts/check_codex_static_package.py",
            ".github/scripts/test_codex_skill_resources.py",
            ".github/scripts/test_codex_static_package.py",
            ".github/scripts/test_codex_static_candidate.py",
            ".github/scripts/verify_codex_static_candidate.py",
            ".github/scripts/verify_codex_candidate_provenance.py",
            ".github/scripts/test_codex_candidate_provenance.py",
            "plugins/ca-codex/**",
            "docs/reports/codex-skill-resource-resolution.md",
            "docs/reports/evidence/codex-skill-resource-resolution/**",
            ".github/workflows/ci.yml",
        }
        self.assertTrue(watched.issubset(set(paths_filter(ci, "codex-resources"))))
        self.assertTrue(watched.issubset(set(push_trigger_paths(ci))))
        job = workflow_jobs(ci)["codex-resource-contract"]
        self.assertIn("needs.changes.outputs.codex-resources == 'true'", job)
        self.assertIn("run: python .github/scripts/test_codex_skill_resources.py", job)
        self.assertIn("run: python .github/scripts/test_codex_static_package.py", job)
        self.assertIn("run: python .github/scripts/test_codex_static_candidate.py", job)
        self.assertIn(
            "git archive --format=zip --output=ca-codex-static.zip HEAD -- plugins/ca-codex",
            job,
        )
        self.assertIn(
            "python .github/scripts/check_codex_static_package.py --candidate-package ca-codex-static.zip",
            job,
        )
        self.assertIn("run: python .github/scripts/test_codex_candidate_provenance.py", job)
        self.assertIn(
            "run: python .github/scripts/check_codex_skill_resources.py --fixtures-only", job
        )
        self.assertIn("--candidate-contract-only", job)
        self.assertIn("--candidate-package plugins/ca-codex", job)
        self.assertIn("codex-resource-contract", aggregate_needs(ci))
        self.assertIn("codex-resource-contract", aggregate_required_results(ci))

    def test_required_codex_host_lane_runs_the_host_checker_regression_suite(self):
        """The fail-closed installed-host test must block, not merely advise."""
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        required = aggregate_required_results(ci)
        self.assertIn("codex-host", required)
        self.assertIn(
            "run: python3 .github/scripts/test_check_codex_host.py",
            workflow_jobs(ci)["codex-host"],
        )
        self.assertNotIn(
            "run: python3 .github/scripts/test_check_codex_host.py",
            workflow_jobs(ci)["codex-host-latest"],
        )

    def test_actionlint_has_no_self_hosted_runner_exception(self):
        config = ACTIONLINT_CONFIG.read_text(encoding="utf-8")
        self.assertNotRegex(config, r"(?m)^self-hosted-runner:\s*$")
        self.assertNotIn("codex-desktop-ephemeral", config)
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn(".github/actionlint.yaml", push_trigger_paths(ci))
        self.assertIn(".github/actionlint.yaml", paths_filter(ci, "impact"))

    def test_every_third_party_action_is_pinned_to_a_commit_sha(self):
        """A `uses:` on a movable tag re-points under us.

        `@v4` and `@main` are branch/tag refs the upstream owner can move at any
        time, so a compromised or merely careless upstream silently changes what
        runs against this repo's checkout with write-capable tokens in scope.
        The repo pins every action by SHA, but nothing asserted it — the
        convention was held up by dependabot plus human review, and a
        hand-edited `@v7` would have passed CI. Local `./...` composites are
        exempt: they are this repo's own tracked files.
        """
        floating = []
        for workflow in sorted((REPO_ROOT / ".github/workflows").glob("*.yml")):
            for number, line in enumerate(workflow.read_text(encoding="utf-8").splitlines(), 1):
                match = re.search(r"^\s*(?:-\s*)?uses:\s*(\S+)", line)
                if match is None:
                    continue
                ref = match.group(1)
                if ref.startswith("./"):
                    continue
                # `- uses: security-extended` inside a `config: |` literal is a
                # CodeQL query-suite entry, not an Actions reference. An Actions
                # `uses:` always names owner/repo; a bare word never does.
                if "/" not in ref:
                    continue
                if re.search(r"@[0-9a-f]{40}$", ref):
                    continue
                floating.append(f"{workflow.name}:{number}: {ref}")
        self.assertEqual(
            floating, [],
            "every third-party `uses:` must pin a 40-hex commit SHA, never a movable tag",
        )

    def test_every_plugin_tools_install_disables_lifecycle_scripts(self):
        """A bare `npm ci` lets any dependency run arbitrary code at install time.

        It matters most where the dev graph's OUTPUT is the product. The
        `plugins/*/tools` trees build the committed `farm.js`, `sandbox.js`,
        and ca-pi extension bundles, so a build-time compromise lands inside a
        reviewed artifact - the blast radius `tech-stack.md`'s CVE gate is
        written about, and the reason those trees are audited dev-inclusive.

        `ca-pi-checks` already passed `--ignore-scripts`; the two jobs that
        actually emit committed bundles did not, and nothing asserted it. The
        convention was held up by whoever wrote the newest job last.

        `site/` is deliberately out of scope: its build output is a static site
        republished from source on every deploy, not a committed artifact, and
        it is excluded from the dev-inclusive audit gate for the same reason.

        Derived from the workflow rather than listed by hand, for exactly the
        reason `npm_install_jobs` is: a hardcoded list is how the next tree
        slips in unguarded.
        """
        scripted = []
        for path in sorted((REPO_ROOT / ".github/workflows").glob("*.yml")):
            workflow = path.read_text(encoding="utf-8")
            jobs = workflow_jobs(workflow)
            for job_id, directory in sorted(npm_install_jobs(workflow).items()):
                if not directory.startswith("plugins/"):
                    continue
                for line in re.findall(r"(?m)^.*\bnpm ci\b.*$", jobs[job_id]):
                    if "--ignore-scripts" not in line:
                        scripted.append(f"{path.name}: {job_id} ({directory}): {line.strip()}")
        self.assertEqual(
            scripted, [],
            "every `npm ci` installing a plugins/*/tools graph must pass --ignore-scripts",
        )

    def test_ci_runs_impact_planner_without_replacing_existing_job_conditions(self):
        ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn(
            "ci-${{ github.workflow }}-${{ github.event_name }}-"
            "${{ github.event_name == 'pull_request' && "
            "github.event.pull_request.number || github.run_id }}",
            ci,
        )
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", ci)
        self.assertIn("id: impact", ci)
        self.assertIn("python tools/ci-impact.py", ci)
        self.assertIn("list-files: none", ci)
        # P-01: the integration branch push selects every domain.
        self.assertIn("impact: ${{ steps.filter.outputs.impact == 'true' || "
                      "(github.event_name == 'push' && github.ref == 'refs/heads/major/state-contracts') }}", ci)
        self.assertIn("needs.changes.outputs.impact == 'true'", ci)
        self.assertIn("needs.changes.outputs.ca-pi == 'true'", ci)

    def test_npm_publishlib_is_gated_on_the_ca_pi_impact_filter(self):
        """A PR touching only .github/scripts/_npm_publishlib.py must trigger the
        job that runs test_pi_package.py — its own regression tests. Absent
        this, an edit to the release-time cold-execution-receipt verifier
        could merge without its own test suite ever executing (the coverage
        gap that let 4b437153 silently break every release from main)."""
        ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        ca_pi_filter = paths_filter(ci, "ca-pi")
        self.assertIn(".github/scripts/_npm_publishlib.py", ca_pi_filter)
        self.assertIn(".github/scripts/test_pi_package.py", ca_pi_filter)

    def test_ci_uses_the_typed_check_name_schema_for_every_owned_job(self):
        ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        expected = (
            "[CHECK] | [REPO] | Impact selection",
            "[CHECK] | [REPO] | Impact planner contract",
            "[CHECK] | [CORE] | Host descriptor contract",
            "[CHECK] | [CA  ] | Farm dispatcher contract",
            "[CHECK] | [SBX ] | Sandbox driver contract",
            "[CHECK] | [PI  ] | Host-independent adapter contract",
            "[CHECK] | [PI  ] | Adapter contract  <os: ${{ matrix.os }} · runtime: Pi ${{ matrix.pi-version }}>",
            "[WATCH] | [PI  ] | Upstream compatibility  <runtime: npm latest>",
            "[CHECK] | [PI  ] | Security analysis  <language: JavaScript/TypeScript>",
            "[CHECK] | [CORE] | Hook contract  <os: ${{ matrix.os }} · partition: ${{ matrix.partition }}>",
            "[GATE ] | [CA  ] | Payload version",
            "[GATE ] | [SBX ] | Payload version",
            "[GATE ] | [CDX ] | Payload version",
            "[GATE ] | [PI  ] | Payload version",
            "[CHECK] | [CA  ] | Reference graph",
            "[CHECK] | [CA  ] | Documentation consistency",
            "[CHECK] | [SBX ] | Reference graph",
            "[CHECK] | [REPO] | Manifest contract",
            "[CHECK] | [REPO] | License consistency",
            "[CHECK] | [CORE] | Generated surface",
            "[CHECK] | [CDX ] | Reference graph",
            "[CHECK] | [REPO] | Secret scan",
            "[GATE ] | [REPO] | Merge readiness",
        )
        for name in expected:
            self.assertIn(f'name: "{name}"', ci)

    def test_sandbox_retains_original_named_results_without_filtering_console_run(self):
        job = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))["ca-sandbox-tools"]
        test_step = job.split("- name: Test (Docker required - a missing daemon fails the run)", 1)[1].split("      - ", 1)[0]
        self.assertEqual(test_step.count("major_qualification_report.py observe-vitest"), 1)
        self.assertEqual(job.count("-- npm test -- --reporter=default"), 1, "the owning Sandbox suite must execute exactly once")
        tokens = shlex.split(" ".join(line.strip() for line in test_step.split("run: >-\n", 1)[1].splitlines()))
        separator = tokens.index("--")
        self.assertEqual(tokens[separator + 1:], [
            "npm", "test", "--", "--reporter=default", "--reporter=github-actions", "--reporter=json",
            "--coverage", "--outputFile.json=$RUNNER_TEMP/ca-sandbox-vitest.json",
        ], "reporters may add transport, never a file/name filter or error suppression")
        self.assertIn("--source-payload", tokens[:separator])
        self.assertNotIn("continue-on-error:", test_step)
        self.assertNotIn("if:", test_step)

    def test_sandbox_uploads_source_bound_original_json_and_requires_presence(self):
        job = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))["ca-sandbox-tools"]
        steps = re.split(r"(?m)^      - ", job)[1:]
        uploads = [step for step in steps if step.startswith("name: Preserve original Sandbox named test results\n")]
        self.assertEqual(len(uploads), 1, "one original named-result upload required")
        upload = uploads[0]
        for value in (
            "if: always()", "uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            "name: sandbox-vitest-${{ github.sha }}-${{ github.run_id }}-${{ github.run_attempt }}",
            "path: ${{ runner.temp }}/ca-sandbox-vitest.json", "if-no-files-found: error",
            "retention-days: 14", "include-hidden-files: false", "overwrite: false",
        ):
            self.assertIn(value, upload)
        self.assertNotIn("continue-on-error:", upload)
        self.assertNotIn("permissions:", upload)
        self.assertGreater(job.index("name: Preserve original Sandbox named test results"),
                           job.index("name: Fail if a committed ca-sandbox artifact is stale"))

    def test_sandbox_result_transport_guards_reject_incomplete_or_weakened_wiring(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        # Exercise the real owning guards against deliberate directive drift.
        for old, new, guard in (
            ("--reporter=json", "", self.test_sandbox_retains_original_named_results_without_filtering_console_run),
            ("--coverage", "", self.test_sandbox_retains_original_named_results_without_filtering_console_run),
            ("--reporter=default", "", self.test_sandbox_retains_original_named_results_without_filtering_console_run),
            ("--reporter=github-actions", "", self.test_sandbox_retains_original_named_results_without_filtering_console_run),
            ("--outputFile.json=", "dephash.test.ts --outputFile.json=", self.test_sandbox_retains_original_named_results_without_filtering_console_run),
            ("if-no-files-found: error", "if-no-files-found: ignore", self.test_sandbox_uploads_source_bound_original_json_and_requires_presence),
        ):
            with self.subTest(drift=old), tempfile.TemporaryDirectory(prefix="ca-sandbox-transport-wiring-") as tmp:
                path = Path(tmp) / "ci.yml"
                # Mutate only the selected owning job, never another upload.
                job = workflow_jobs(ci)["ca-sandbox-tools"]
                self.assertIn(old, job)
                path.write_text(ci.replace(job, job.replace(old, new, 1), 1), encoding="utf-8")
                with mock.patch.dict(globals(), {"CI_WORKFLOW": path}), self.assertRaises(AssertionError):
                    guard()

    def test_the_required_sandbox_job_fails_when_docker_is_unavailable(self):
        # #406: the original full required suite is now observed, never replayed.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("ca-sandbox-tools", aggregate_required_results(ci))
        job = workflow_jobs(ci)["ca-sandbox-tools"]
        def assert_job(block):
            steps = list(re.finditer(r"(?ms)^      - name: (?P<name>[^\n]+)\n(?P<body>.*?)(?=^      - |\Z)", block))
            matches = [step for step in steps if step["name"] == "Test (Docker required - a missing daemon fails the run)"]
            self.assertEqual(len(matches), 1, "one owned original Sandbox suite step required")
            suite_step = matches[0]
            body = suite_step["body"]
            self.assertEqual(body.count("run: >-\n"), 1, "owned folded original invocation required")
            tokens = shlex.split(" ".join(line.strip() for line in body.split("run: >-\n", 1)[1].splitlines()))
            self.assertEqual(tokens, _SANDBOX_OBSERVER_ARGV, "the one complete original argv must not be filtered or suppressed")
            self.assertEqual(block.count("npm test"), 1, "duplicate or missing original suite invocation")
            self.assertNotIn("continue-on-error:", body)
            self.assertNotIn("if:", body, "the original required suite cannot be skipped")
            suite = suite_step.start()
            probe = _DOCKER_PREFLIGHT.search(block)
            self.assertIsNotNone(probe, "the sandbox job runs no docker info preflight")
            self.assertLess(probe.start(), suite, "Docker preflight must run BEFORE the original suite")
            self.assertIn("exit 1", block[probe.start():suite], "unavailable daemon must fail the job")
            self.assertIn('CA_SANDBOX_REQUIRE_DOCKER: "1"', block, "required Docker mode cannot silently skip")
            return suite_step, steps
        suite, steps = assert_job(job)
        preflight = next(step for step in steps if step["name"] == "Docker preflight (REQUIRED prerequisite - fail, never skip)")
        mutations = {
            "missing-suite": job.replace(suite[0], "", 1),
            "duplicate-suite": job + suite[0],
            "filtered-suite": job.replace("-- npm test --", "-- npm test -- cli.test.ts", 1),
            "suppressed-suite": job.replace('--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json"', '--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json" || true', 1),
            "skipped-suite": job.replace('id: sandbox_tools_observed', 'id: sandbox_tools_observed\n        if: false', 1),
            "late-preflight": job.replace(preflight[0], "", 1) + preflight[0],
            "daemon-not-required": job.replace('CA_SANDBOX_REQUIRE_DOCKER: "1"', 'CA_SANDBOX_REQUIRE_DOCKER: "0"', 1),
            "probe-does-not-fail": job.replace(preflight[0], preflight[0].replace("exit 1", "echo unavailable"), 1),
        }
        for label, changed in mutations.items():
            with self.subTest(mutation=label), self.assertRaises(AssertionError): assert_job(changed)

    def test_the_required_sandbox_job_asserts_a_real_container_execution_sentinel(self):
        # The sentinel is meaningful only after the exact original suite exists.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        job = workflow_jobs(ci)["ca-sandbox-tools"]
        def assert_job(block):
            steps = list(re.finditer(r"(?ms)^      - name: (?P<name>[^\n]+)\n(?P<body>.*?)(?=^      - |\Z)", block))
            matches = [step for step in steps if step["name"] == "Test (Docker required - a missing daemon fails the run)"]
            self.assertEqual(len(matches), 1, "one owned original Sandbox suite step required")
            suite_step = matches[0]
            body = suite_step["body"]
            self.assertEqual(body.count("run: >-\n"), 1, "owned folded original invocation required")
            tokens = shlex.split(" ".join(line.strip() for line in body.split("run: >-\n", 1)[1].splitlines()))
            self.assertEqual(tokens, _SANDBOX_OBSERVER_ARGV, "the one complete original argv must not be filtered or suppressed")
            self.assertEqual(block.count("npm test"), 1, "duplicate or missing original suite invocation")
            self.assertNotIn("continue-on-error:", body)
            self.assertNotIn("if:", body, "the original required suite cannot be skipped")
            suite = suite_step.start()
            self.assertIn("CA_SANDBOX_DOCKER_SENTINEL", block, "suite must record the execution sentinel")
            self.assertRegex(block, r"(?m)^      CA_SANDBOX_DOCKER_SENTINEL: ", "sentinel environment binding required")
            matches = [step for step in steps if step["name"] == "Assert every real-container layer executed"]
            self.assertEqual(len(matches), 1, "one original sentinel verifier required")
            verifier = matches[0]
            self.assertIn('run: python3 .github/scripts/check_sandbox_docker_layers.py --sentinel "$CA_SANDBOX_DOCKER_SENTINEL"', verifier["body"])
            self.assertNotIn("continue-on-error:", verifier["body"])
            self.assertNotIn("if:", verifier["body"])
            self.assertNotIn("|| true", verifier["body"])
            self.assertGreater(verifier.start(), suite, "sentinel must be asserted AFTER the original suite")
            return suite_step, verifier
        suite, verifier = assert_job(job)
        mutations = {
            "missing-suite": job.replace(suite[0], "", 1),
            "duplicate-suite": job + suite[0],
            "filtered-suite": job.replace("-- npm test --", "-- npm test -- cli.test.ts", 1),
            "suppressed-suite": job.replace('--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json"', '--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json" || true', 1),
            "early-verifier": job.replace(verifier[0], "", 1).replace(suite[0], verifier[0] + suite[0], 1),
            "missing-verifier": job.replace(verifier[0], "", 1),
            "skipped-verifier": job.replace(verifier[0], verifier[0].replace("        run:", "        if: false\n        run:"), 1),
            "echo-verifier": job.replace(verifier[0], verifier[0].replace("run: python3", "run: echo python3"), 1),
        }
        for label, changed in mutations.items():
            with self.subTest(mutation=label), self.assertRaises(AssertionError): assert_job(changed)

    def test_every_real_container_sandbox_suite_routes_through_the_shared_docker_gate(self):
        # The contract above is only worth as much as the gate's reach: a suite
        # keeping its own `dockerAvailable()` + `describe.skip` pair opts itself
        # back out of required mode AND contributes no sentinel line, which is
        # exactly the #406 hole one file at a time.
        self.assertEqual(
            privately_gated_sandbox_suites(),
            {},
            "ca-sandbox suites still self-skipping outside the shared docker gate",
        )
        layers = sandbox_layers_module().declared_layers(REPO_ROOT)
        self.assertTrue(layers, "no dockerGate() layers found - the scan is wrong")
        # The containment guarantees the sandbox actually advertises. Each is a
        # real-container suite, so each must be a sentinel-bearing layer.
        for required in ("isolation", "lifecycle", "network", "run"):
            self.assertIn(
                required,
                layers,
                f"the {required!r} real-container layer is not behind the shared docker gate",
            )

    def test_every_committed_pi_test_file_runs_in_a_required_merge_gate_job(self):
        # Issue #405: the six-cell matrix named 6 of the 23 committed Vitest
        # files, so a PR could regress policy/plan-mode/dispatch/background-jobs/
        # windows-supervisor with every required check green.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        committed = {path.name for path in PI_TEST_DIR.glob("*.test.ts")}
        self.assertTrue(committed, "no ca-pi Vitest files found - the glob is wrong")
        self.assertEqual(
            sorted(unassigned_pi_test_files(ci, committed)),
            [],
            "committed ca-pi test files that no required merge-gate job executes",
        )

    def test_the_pi_suite_partition_contract_fails_when_the_full_suite_run_is_removed(self):
        # AC-2 of #405: the contract above must BITE, not merely pass because
        # one job happens to run everything.  Neutering the unfiltered run has
        # to leave test files unassigned.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        committed = {path.name for path in PI_TEST_DIR.glob("*.test.ts")}
        jobs = workflow_jobs(ci)
        mutated, neutered_jobs = ci, []
        for job_id in aggregate_required_results(ci):
            if not job_id.startswith("ca-pi"):
                continue
            block = jobs[job_id]
            neutered = re.sub(r"(?m)^(\s+)run: npm test$", r"\1run: echo npm test", block)
            if neutered != block:
                mutated = mutated.replace(block, neutered, 1)
                neutered_jobs.append(job_id)
        self.assertNotEqual(
            neutered_jobs, [], "no required ca-pi job runs the unfiltered `npm test` suite"
        )
        self.assertTrue(
            unassigned_pi_test_files(mutated, committed),
            "removing the full-suite run left every Pi test file still assigned",
        )

    def test_every_platform_gated_pi_test_file_runs_on_every_supported_os(self):
        # Issue #405, second half / issue #390 AC-2.  File-granular assignment
        # is blind to a test's own platform gate: a Linux-only lane reports
        # activation.test.ts as "assigned" while
        # `test.skipIf(process.platform !== "win32")` at line 388 silently skips
        # the only case that reads the fixed user-global update cache.  Any file
        # that branches on the LIVE platform must therefore run in a job that
        # fans out over all three operating systems, or its Windows/macOS branch
        # is attested by nothing.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        committed = {path.name for path in PI_TEST_DIR.glob("*.test.ts")}
        sensitive = platform_sensitive_pi_test_files()
        self.assertTrue(sensitive, "no platform-gated Pi test files found - the scan is wrong")
        self.assertLessEqual(
            sensitive,
            committed,
            "the platform scan drifted off the committed Vitest set",
        )
        self.assertEqual(
            sorted(sensitive - os_matrix_pi_test_files(ci, committed)),
            [],
            "Pi test files that branch on the live platform but run on one OS only",
        )

    def test_the_platform_gate_contract_binds_to_the_three_os_fan_out(self):
        # The contract above must BITE on each way it can be broken.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        committed = {path.name for path in PI_TEST_DIR.glob("*.test.ts")}
        covered = os_matrix_pi_test_files(ci, committed)
        self.assertTrue(covered, "no required Pi job fans out over the OS matrix")
        # (a) A host-INDEPENDENT suite is not credited with OS coverage, so a
        #     future win32-gated test added to one would be caught.
        self.assertNotIn("policy.test.ts", covered)
        self.assertNotIn("policy.test.ts", platform_sensitive_pi_test_files())
        # (b) Collapsing the fan-out to a single runner uncovers everything.
        collapsed = ci.replace(_PLATFORM_MATRIX, "os: [ubuntu-latest]", 1)
        self.assertEqual(os_matrix_pi_test_files(collapsed, committed), set())
        # (c) Dropping one file from the matrix step uncovers exactly that file.
        without = ci.replace(" test/activation.test.ts", "", 1)
        self.assertEqual(
            covered - os_matrix_pi_test_files(without, committed), {"activation.test.ts"}
        )

    def test_no_committed_pi_test_is_disabled_by_a_static_skip_todo_or_only(self):
        # Issue #405, the "assigned but inert" hole: `npm test` makes every file
        # a required gate, but a `test.skip` / `test.todo` inside one - or a
        # single `test.only`, which mutes every sibling - keeps the board green
        # with no verdict behind it.  A platform gate must be expressed as
        # `.skipIf` / `.runIf` so the OS-matrix contract above can hold it.
        self.assertEqual(
            statically_disabled_pi_tests(),
            {},
            "ca-pi Vitest declarations disabled with no host predicate to satisfy",
        )

    def test_host_independent_pi_job_is_registered_in_both_needs_and_required_results(self):
        # Issue #390 CRITICAL: `ci-passed` enforces jobs through TWO
        # independent registrations - the `needs:` list (which makes it wait)
        # and the `required_results` string (which makes it care).  Adding a
        # job to one and not the other silently drops the verdict and nothing
        # else in CI notices.  This asserts both exist AND that they agree for
        # every job, with exactly one sanctioned exception: the advisory
        # ca-pi-latest canary is intentionally awaited but not enforced.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("ca-pi-checks", sorted(workflow_jobs(ci)))
        needs = aggregate_needs(ci)
        required = aggregate_required_results(ci)
        self.assertIn("ca-pi-checks", needs, "ci-passed.needs is missing ca-pi-checks")
        self.assertIn(
            "ca-pi-checks", required, "ci-passed.required_results is missing ca-pi-checks"
        )
        # The sanctioned advisory set. Each entry is awaited so the run settles
        # and a hang is visible, but never enforced:
        #   ca-pi-latest        - the upstream Pi canary (#381).
        #   codex-host-latest   - #408 AC-4. The required codex-host lane PINS the
        #                         supported window, so by construction it cannot
        #                         report that upstream moved. This one installs
        #                         @latest and reports drift. An upstream release
        #                         must not be able to block a merge here.
        #   coverage-union*     - #521 / DECISION-0031. The coverage GATE is
        #                         orchestrator-run (`tdd` Phase 5); these jobs
        #                         PRODUCE the figure it quotes and gate nothing.
        #                         Enforcing them would let a Windows runner flake
        #                         (#535 is live) block a merge on a number no
        #                         check consumes - the precise trade the decision
        #                         rejected when it weighed Available.
        # Adding to this list is a deliberate contract change, not a fix for a
        # red build: anything here can fail silently forever.
        self.assertEqual(
            sorted(set(needs) - set(required)),
            ["ca-pi-latest", "codex-host-latest", "coverage-union",
             "coverage-union-merge", "coverage-union-pi", "coverage-union-pi-merge"],
            "awaited but unenforced jobs (only the advisory Pi canary and the "
            "#521 coverage-union jobs may appear here)",
        )
        self.assertEqual(
            sorted(set(required) - set(needs)),
            [],
            "enforced jobs the aggregate never waits for",
        )

    def test_host_independent_pi_checks_run_once_outside_the_platform_matrix(self):
        # Issue #390: every one of these consumes neither matrix.os nor
        # matrix.pi-version, so platform cells must not repeat these verdicts.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        self.assertIn("ca-pi-checks", sorted(jobs))
        canonical, matrix = jobs["ca-pi-checks"], jobs["ca-pi-tools"]
        self.assertNotIn("strategy:", canonical, "the canonical Pi job must not fan out")
        self.assertIn("runs-on: ubuntu-latest", canonical)
        for token in (
            "run: python tools/build-host-packages.py --check",
            "run: npm run typecheck",
            "run: npm run build",
            "run: python .github/scripts/test_pi_security.py",
            "run: python .github/scripts/test_pi_parity.py",
            "run: python .github/scripts/pi_benchmark.py --samples 100",
        ):
            with self.subTest(token=token):
                self.assertIn(token, canonical, f"ca-pi-checks must own `{token}`")
                self.assertNotIn(token, matrix, f"ca-pi-tools still repeats `{token}` per cell")
        # Everything whose verdict genuinely depends on the installed Pi
        # version or the host OS stays in the supported-host matrix.
        for token in (
            "os: [ubuntu-latest, windows-latest, macos-latest]",
            "pi-version: ${{ fromJSON(needs.changes.outputs.pi-versions) }}",
            "pi_host_locks.py install --version ${{ matrix.pi-version }}",
            "run: npm test -- test/package.test.ts",
            "run: python .github/scripts/test_pi_package.py --rpc-commands",
            "--pi-version ${{ matrix.pi-version }}",
        ):
            with self.subTest(token=token):
                self.assertIn(token, matrix, f"ca-pi-tools must keep `{token}`")

    def test_pi_ci_consumers_share_the_existing_policy_outputs(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        self.assertIn("pi-versions: ${{ steps.pi-policy.outputs.versions }}", jobs["changes"])
        self.assertIn("pi-last-verified: ${{ steps.pi-policy.outputs.last-verified }}", jobs["changes"])
        self.assertIn("pi-version: ${{ fromJSON(needs.changes.outputs.pi-versions) }}", jobs["ca-pi-tools"])
        self.assertIn(
            'pi_host_locks.py install --version ${{ needs.changes.outputs.pi-last-verified }} '
            '--prefix "$RUNNER_TEMP/pi-host-${{ needs.changes.outputs.pi-last-verified }}"',
            jobs["coverage-union-pi"],
        )
        for path in (".github/pi-promotion-targets.json", ".github/scripts/pi_promotion.py",
                     "plugins/ca-pi/tools/src/compatibility.ts"):
            with self.subTest(path=path):
                self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for pattern in paths_filter(ci, "ca-pi")))

    def test_pi_policy_output_step_resolves_current_and_prospective_source(self):
        changes = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))["changes"]
        step = re.search(
            r"(?m)^        id: pi-policy\n        shell: python\n        run: \|\n"
            r"(?P<body>(?:          [^\n]*\n)+)", changes,
        )
        self.assertIsNotNone(step, "CI has no output step reading the canonical Pi support policy")
        script = "\n".join(line[10:] for line in step.group("body").splitlines())
        descriptor_path = Path(".github/pi-promotion-targets.json")
        descriptor = json.loads((REPO_ROOT / descriptor_path).read_text(encoding="utf-8"))
        source_path = Path(descriptor["policy"]["compatibility_source"])
        source = (REPO_ROOT / source_path).read_text(encoding="utf-8")
        pattern = re.compile(descriptor["policy"]["supported_versions_pattern"])
        major, minor, patch = map(int, _supported_pi_hosts()[-1].split("."))
        prospective = f"{major}.{minor}.{patch + 1}"
        cases = (_supported_pi_hosts(), (prospective,), (_supported_pi_hosts()[-1], prospective), ("invalid",))
        for versions in cases:
            with self.subTest(versions=versions), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                for path in (descriptor_path, Path(".github/scripts/pi_promotion.py"), source_path):
                    destination = root / path
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes((REPO_ROOT / path).read_bytes())
                (root / source_path).write_text(
                    pattern.sub(lambda _: f"new Set({json.dumps(versions)})", source), encoding="utf-8",
                )
                output = root / "job-output"
                result = subprocess.run(
                    [sys.executable, "-c", script], cwd=root, capture_output=True, text=True, check=False,
                    env={**os.environ, "GITHUB_OUTPUT": str(output)},
                )
                if versions == ("invalid",):
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("promotion-error:", result.stderr)
                    self.assertFalse(output.exists() and output.read_text(encoding="utf-8").strip())
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    values = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
                    self.assertEqual(json.loads(values["versions"]), list(versions))
                    self.assertEqual(values["last-verified"], versions[-1])

    def test_every_pi_ci_and_promotion_job_declares_a_bounded_timeout(self):
        # Issue #399: a wedged npm install or leaked process otherwise holds a
        # hosted runner until GitHub's platform maximum.
        missing: list[str] = []
        unbounded: list[str] = []
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        candidates = [
            (".github/workflows/ci.yml", job_id, block)
            for job_id, block in workflow_jobs(ci).items()
            if "[PI  ]" in block
        ]
        promotion = PI_PROMOTION_WORKFLOW.read_text(encoding="utf-8")
        candidates += [
            (".github/workflows/pi-promotion.yml", job_id, block)
            for job_id, block in workflow_jobs(promotion).items()
        ]
        self.assertGreaterEqual(len(candidates), 8, "the Pi job scan found too few jobs")
        for workflow, job_id, block in candidates:
            declared = _JOB_TIMEOUT.search(block)
            if declared is None:
                missing.append(f"{workflow}:{job_id}")
                continue
            if not 0 < int(declared.group(1)) < HOSTED_JOB_MAXIMUM_MINUTES:
                unbounded.append(f"{workflow}:{job_id}={declared.group(1)}")
        self.assertEqual(missing, [], "Pi jobs with no timeout-minutes")
        self.assertEqual(unbounded, [], "Pi job timeouts at or above the hosted maximum")

    def test_pi_upstream_canary_concludes_advisory_rather_than_failed(self):
        # Issue #381: the WATCH lane reports upstream incompatibility; that is
        # its signal, not its failure.  Expected incompatibility is absorbed at
        # STEP level so the check concludes green, while a break in the canary
        # HARNESS still turns it red - which is why there is no job-level
        # continue-on-error to swallow it.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        canary = workflow_jobs(ci)["ca-pi-latest"]
        self.assertIsNone(
            re.search(r"(?m)^    continue-on-error: true$", canary),
            "job-level continue-on-error hides canary harness failures",
        )
        for probe in ("id: admission", "id: platform-contract"):
            self.assertIn(probe, canary, f"the canary must address its probe step: {probe}")
        self.assertEqual(
            len(re.findall(r"(?m)^        continue-on-error: true$", canary)),
            2,
            "exactly the two upstream-compatibility probes absorb their own failure",
        )
        # The harness (toolchain + latest-Pi install) must NOT be absorbed.
        harness = re.search(
            r"(?ms)^      - name: Install reviewed toolchain and external latest Pi.*?(?=^      - name: )",
            canary,
        )
        self.assertIsNotNone(harness, "canary harness install step is missing")
        self.assertNotIn("continue-on-error", harness.group(0))
        self.assertIn("if: always()", canary, "the advisory receipt must always publish")
        self.assertIn("GITHUB_STEP_SUMMARY", canary, "the advisory verdict must be visible")
        # And the aggregate gate stays independent of the advisory result.
        self.assertNotIn("ca-pi-latest", aggregate_required_results(ci))

    def test_codex_parity_fixture_edits_reach_their_own_test(self):
        # Issue #384: `.github/scripts/test_codex_parity_fixture.py` runs inside
        # the path-scoped `hooks` job, but neither the push trigger nor the
        # `hooks` filter listed the generator it tests.  A PR editing only
        # tools/codex-parity-fixture.py therefore skipped its own test, and the
        # merged push started no workflow at all.  Three registrations must
        # agree: push trigger, `hooks` filter, and the test invocation.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        generator = "tools/codex-parity-fixture.py"
        push = push_trigger_paths(ci)
        self.assertIn(
            "tools/sync-core.py", push, "the push-trigger scan drifted off the real block"
        )
        self.assertIn(generator, push, "a push of the fixture generator starts no CI run")
        hooks = paths_filter(ci, "hooks")
        self.assertIn(
            ".github/scripts/**", hooks, "the hooks-filter scan drifted off the real block"
        )
        self.assertIn(
            generator, hooks, "a PR touching only the fixture generator skips the hooks job"
        )
        self.assertIn(
            "run: python .github/scripts/test_codex_parity_fixture.py",
            workflow_jobs(ci)["hooks"],
            "the hooks job no longer runs the fixture generator's own test",
        )

    def test_the_version_gates_ask_payload_scope_not_the_whole_plugin_directory(self):
        """Issue #435 AC-3, workflow half — and issue #530's relocation of it.

        `test_payload_scope.py` pins the RULE; this pins that the gates actually
        USE it. A version gate that quietly reverts to `git diff -- plugins/ca`
        would pass every test in that file while reinstating the tax.

        #530 moved the decision out of inline shell and into
        `payload_version_gate.py`, so the scope call is now one layer down. Both
        halves are asserted: the job must invoke the gate script, and the gate
        script must be the thing that consults payload_scope. Asserting only the
        first would let the gate stop scoping without any test noticing."""
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        for job_id, plugin in (("version-bump", "plugins/ca"),
                               ("version-bump-sandbox", "plugins/ca-sandbox"),
                               ("version-bump-codex", "plugins/ca-codex")):
            with self.subTest(job=job_id):
                body = jobs[job_id]
                self.assertIn(
                    f"payload_version_gate.py --plugin {plugin}",
                    body,
                    f"{job_id} no longer runs the payload-version gate",
                )
                self.assertNotIn(
                    f'git diff --quiet "origin/$BASE"...HEAD -- {plugin};',
                    body,
                    f"{job_id} reverted to the wholesale pre-#435 scope",
                )
                # #530: the tag lookup is no longer what decides publication.
                # A gate that reinstates it inline is back to the original bug.
                self.assertNotIn(
                    "refs/tags/",
                    body,
                    f"{job_id} keys publication on a git tag again (issue #530)",
                )

        gate_src = (REPO_ROOT / ".github" / "scripts" / "payload_version_gate.py").read_text(
            encoding="utf-8")
        self.assertIn("payload_scope.payload_changed", gate_src,
                      "the version gate stopped asking payload_scope what shipped")

        # ca-pi's gate lives in build-host-packages.py rather than inline shell,
        # so the same exclusion is asserted at its source.
        guard = (REPO_ROOT / "tools" / "build-host-packages.py").read_text(encoding="utf-8")
        self.assertIn('":(exclude)plugins/ca-pi/tools"', guard)

    def test_the_coverage_union_actually_merges_more_than_one_host(self):
        """Issue #521 / DECISION-0031.

        The union is the whole point: a single-host report scores the other
        platform's arm as permanently uncovered. A job that quietly lost its
        second host, or stopped merging, would still be green and still print a
        coverage number — just the wrong one, under a name claiming otherwise.
        """
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        # Every platform-forked tree per tech-stack.md gets a pair (#537).
        pairs = (
            ("coverage-union", "coverage-union-merge", "coverage-blob-ca-os-*"),
            ("coverage-union-pi", "coverage-union-pi-merge", "coverage-blob-ca-pi-os-*"),
        )
        for cell_job, merge_job, artifact_glob in pairs:
            with self.subTest(tree=cell_job):
                self.assertIn(cell_job, jobs)
                self.assertIn(merge_job, jobs)

                cells = jobs[cell_job]
                for host in ("ubuntu-latest", "windows-latest"):
                    self.assertIn(host, cells, f"{cell_job} no longer measures on {host}")
                # A blob is what `--merge-reports` can recombine; a summary is not.
                self.assertIn("--reporter=blob", cells,
                              f"{cell_job} stopped emitting mergeable reports")
                self.assertIn("--coverage", cells)

                merge = jobs[merge_job]
                self.assertIn("--merge-reports", merge, f"{merge_job} stopped merging")
                self.assertIn(artifact_glob, merge,
                              f"{merge_job} no longer collects its host blobs")

        # The two pairs must not collect each other's artifacts, and the naive
        # names DID: `coverage-blob-ca-*` matches `coverage-blob-ca-pi-ubuntu-latest`,
        # so on any PR touching both trees the ca merge job would have absorbed
        # Pi's blobs and reported a meaningless cross-tree union under ca's name —
        # silently, and with a plausible number. Hence the `-os-` terminator.
        #
        # Checked by actually globbing each pattern against the other's real
        # artifact names rather than by eyeballing the strings.
        names = {}
        patterns = {}
        for cell_job, merge_job, _ in pairs:
            found = re.search(r"name:\s*(coverage-blob-\S*?)\$\{\{\s*matrix\.os", jobs[cell_job])
            self.assertIsNotNone(found, f"{cell_job} has no coverage-blob artifact name")
            names[cell_job] = [found.group(1) + host for host in ("ubuntu-latest", "windows-latest")]
            pat = re.search(r"pattern:\s*(coverage-blob-\S+)", jobs[merge_job])
            self.assertIsNotNone(pat, f"{merge_job} has no download pattern")
            patterns[merge_job] = pat.group(1)

        for cell_job, merge_job, _ in pairs:
            for other_cell, other_merge, _ in pairs:
                if other_cell == cell_job:
                    continue
                for foreign in names[other_cell]:
                    self.assertFalse(
                        fnmatch.fnmatch(foreign, patterns[merge_job]),
                        f"{merge_job}'s pattern {patterns[merge_job]!r} also matches "
                        f"{foreign!r} from {other_cell} — the two trees' unions would merge",
                    )
            for own in names[cell_job]:
                self.assertTrue(
                    fnmatch.fnmatch(own, patterns[merge_job]),
                    f"{merge_job}'s pattern does not match its own artifact {own!r}",
                )

    def test_cross_host_coverage_identity_is_verified_before_union(self):
        """Absolute runner paths must not turn a union into two disjoint trees."""
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        for producer, consumer in (
            ("coverage-union", "coverage-union-merge"),
            ("coverage-union-pi", "coverage-union-pi-merge"),
        ):
            with self.subTest(producer=producer):
                self.assertRegex(jobs[producer], r"coverage_union\.py\s+prepare",
                                 "host coverage lacks source-bound canonical identities")
                self.assertRegex(jobs[consumer], r"coverage_union\.py\s+verify",
                                 "merge accepts unverified cross-host coverage identities")
                self.assertLess(jobs[consumer].index("coverage_union.py"),
                                jobs[consumer].index("--merge-reports"))
                self.assertIn("--check", jobs[producer],
                              "pre-test provenance is not rechecked after execution")
                merge_command = next(line for line in jobs[consumer].splitlines()
                                     if "npx vitest --merge-reports" in line)
                verified_output = re.search(r"coverage_union\.py verify[^\n]*--output\s+(\S+)",
                                            jobs[consumer]).group(1)
                self.assertEqual(re.search(r"--merge-reports\s+(\S+)", merge_command).group(1),
                                 verified_output, "Vitest must consume the verified copies")
                producer_body = jobs[producer]
                prepare_index = producer_body.index("coverage_union.py prepare")
                run_index = producer_body.index("npx vitest run")
                check_index = producer_body.index("coverage_union.py prepare --check")
                upload_index = producer_body.index("actions/upload-artifact@")
                self.assertLess(prepare_index, run_index)
                self.assertLess(run_index, check_index)
                self.assertLess(check_index, upload_index)
                self.assertNotIn("|| true", merge_command,
                                 "invalid coverage must not look like a successful merge")
                self.assertIn("shell: bash", jobs[consumer],
                              "explicit bash enables pipefail for the report pipeline")
        self.assertIn("test_coverage_union.py", jobs["ca-pi-checks"],
                      "coverage identity regression needs a required test lane")
        for lane in ("ca", "ca-pi"):
            for path in (".github/scripts/coverage_union.py",
                         ".github/scripts/test_coverage_union.py"):
                self.assertTrue(any(fnmatch.fnmatch(path, pattern) for pattern in
                                    paths_filter(CI_WORKFLOW.read_text(encoding="utf-8"), lane)),
                                f"{path} alone skips {lane} coverage validation")

    def test_the_coverage_union_artifact_path_is_not_a_hidden_directory(self):
        """The union silently merged NOTHING for every run after it shipped.

        `actions/upload-artifact` defaults to `include-hidden-files: false`, so
        vitest's default `.vitest-reports/` uploaded zero files and the merge job
        reported `blobs merged: 0` while still passing — an advisory job that
        looks healthy and measures nothing is worse than an absent one.

        Asserted structurally rather than by the directory's name: any hidden
        upload path is acceptable ONLY with the flag that makes it work.
        """
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        for job_id in ("coverage-union", "coverage-union-merge",
                       "coverage-union-pi", "coverage-union-pi-merge"):
            body = jobs[job_id]
            for match in re.finditer(r"path:\s*(\S+)", body):
                target = match.group(1)
                hidden = any(part.startswith(".") and part not in (".", "..")
                             for part in target.replace("\\", "/").split("/"))
                if hidden:
                    self.assertIn(
                        "include-hidden-files: true", body,
                        f"{job_id} uploads the hidden path {target} without "
                        "include-hidden-files, so it uploads nothing",
                    )

    def test_the_coverage_union_is_advisory_not_a_required_check(self):
        """DECISION-0031 weighed Available and made this explicitly non-blocking.

        The coverage gate is orchestrator-run; these jobs only produce a figure.
        Enforcing them would let a Windows runner flake block a merge on a
        number no check consumes.
        """
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        required = aggregate_required_results(ci)
        for job in ("coverage-union", "coverage-union-merge",
                    "coverage-union-pi", "coverage-union-pi-merge"):
            self.assertNotIn(
                job, required,
                f"{job} became a required check - see DECISION-0031; it gates nothing",
            )

    def test_every_declared_shipped_artifact_has_a_staleness_gate(self):
        """Issues #377 / #407: a committed bundle that nothing rebuild-checks rots.

        Derived from payload_scope's declaration rather than a hardcoded list, so
        adding a third shipped artifact fails HERE until its gate exists, instead
        of shipping unchecked. That declaration is already the thing the payload
        gate keys on, so the two cannot disagree about what ships."""
        sys.path.insert(0, str(REPO_ROOT / ".github" / "scripts"))
        import payload_scope

        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        for plugin, artifacts in payload_scope.SHIPPED_TOOLS_ARTIFACTS.items():
            for artifact in artifacts:
                name = artifact.rsplit("/", 1)[-1]
                with self.subTest(artifact=artifact):
                    self.assertIn(
                        f'git diff --quiet -- "$artifact"' if name != "farm.js" else "git diff --quiet -- farm.js",
                        ci,
                        f"{artifact} has no staleness gate in ci.yml",
                    )
                    self.assertIn(
                        name, ci, f"{name} is never named in ci.yml, so nothing rebuild-checks it"
                    )

    def test_every_npm_audit_gate_fails_the_build_on_a_high_advisory(self):
        # Issue #403: site/package-lock.json - the ONLY graph in this repo that
        # declares production dependencies (astro, starlight, markdown-remark) -
        # was audited by nothing, and #400's three HIGH advisories all lived
        # there.
        #
        # Issue #434 closed the other half.  `--omit=dev` on the three tools
        # graphs audits an EMPTY graph: each declares zero production
        # dependencies, so that gate saw nothing at any threshold.  Every
        # package in those trees is a dev dependency, and they are the ones that
        # build farm.js, sandbox.js, and the ca-pi extension bundles - committed,
        # shipped artifacts.  GHSA-r28c-9q8g-f849 (postcss, HIGH) sat in
        # plugins/ca/tools reported as zero vulnerabilities by the omit-dev gate
        # against both the vulnerable AND the fixed lockfile; it surfaced only
        # because dependabot happened to file the bump.
        #
        # So each tools graph now carries TWO audits: the durability gate for
        # the day it takes on a runtime dependency, and the dev-inclusive gate
        # that covers the toolchain actually present.  ONE THRESHOLD across all
        # of them - that is the invariant this asserts.
        invocations: list[tuple[str, str]] = []
        for workflow in (CI_WORKFLOW, DOCS_WORKFLOW):
            invocations += [
                (workflow.name, command)
                for command in npm_audit_invocations(workflow.read_text(encoding="utf-8"))
            ]
        self.assertEqual(
            sorted(command for _, command in invocations),
            sorted(
                # farm, sandbox, ca-pi: production-durability gate ...
                [f"run: {NPM_AUDIT_GATE}"] * 3
                # ... plus the dev-inclusive gate that covers the real toolchain
                + [f"run: {NPM_AUDIT_DEV_GATE}"] * 3
                # site: the graph with production dependencies, audited by
                # docs.yml and independently by the artifact browser job.
                + [f"run: {SITE_AUDIT_GATE}"] * 2
            ),
            "expected production and dev-inclusive audits on each tools graph, "
            "plus production audits in both site jobs",
        )
        for name, command in invocations:
            with self.subTest(workflow=name, command=command):
                self.assertRegex(
                    command,
                    r"--audit-level=high$",
                    "every audit gate in the repo must use the SAME threshold",
                )

    def test_every_approved_tool_graph_retains_a_plain_production_audit(self):
        workflow = CI_WORKFLOW.read_text(encoding="utf-8")
        owners = {"plugins/ca/tools": "tools", "plugins/ca-sandbox/tools": "ca-sandbox-tools",
                  "plugins/ca-pi/tools": "ca-pi-checks"}
        audits = [(job, directory, command)
                  for job, directory, step in npm_step_directories(workflow)
                  for command in npm_audit_invocations(step)]
        for directory, job in owners.items():
            with self.subTest(directory=directory):
                self.assertCountEqual(
                    [(owner, command) for owner, cwd, command in audits if cwd == directory],
                    [(job, f"run: {NPM_AUDIT_GATE}"), (job, f"run: {NPM_AUDIT_DEV_GATE}")],
                )

    def test_every_npm_audit_step_exposes_http_diagnostics(self):
        # Main CI 33822155490 hid the original bulk-request failure behind
        # npm's retired quick-endpoint fallback. Keep status/timing visible
        # without enabling verbose/silly request-body or config diagnostics.
        audited_steps = 0
        for workflow in (CI_WORKFLOW, DOCS_WORKFLOW):
            steps = re.split(r"(?m)^      - ", workflow.read_text(encoding="utf-8"))
            for step in steps:
                if not npm_audit_invocations(step):
                    continue
                audited_steps += 1
                with self.subTest(workflow=workflow.name, step=step.splitlines()[0]):
                    self.assertRegex(
                        step,
                        r"(?m)^        env:\n          NPM_CONFIG_LOGLEVEL: http$",
                        "audit HTTP status/timing must survive a fallback failure",
                    )
        self.assertEqual(audited_steps, 8)

    def test_each_plugin_tools_graph_is_audited_with_dev_dependencies_included(self):
        """Issue #434 AC-1: a HIGH advisory in a `plugins/*/tools` DEV dependency
        must fail CI.

        Asserted per job rather than by counting lines, so a dev gate that is
        deleted from one graph - or a fourth tools graph added without one -
        fails here rather than passing on an unchanged total."""
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        installs = npm_install_jobs(ci)
        tools_graphs = {
            job_id: directory
            for job_id, directory in installs.items()
            if re.fullmatch(r"plugins/[^/]+/tools", directory)
        }
        self.assertTrue(tools_graphs, "no plugins/*/tools graph found in ci.yml")
        # Every tools graph must be dev-audited by SOME job (ca-pi-tools installs
        # the same directory ca-pi-checks audits, exactly as the omit-dev rule
        # above already allows).
        dev_audited = {
            directory
            for _, directory, step in npm_step_directories(ci)
            if f"run: {NPM_AUDIT_DEV_GATE}" in step
        }
        for job_id, directory in sorted(tools_graphs.items()):
            with self.subTest(job=job_id, directory=directory):
                self.assertIn(
                    directory,
                    dev_audited,
                    f"{job_id} installs {directory}, whose dev dependencies build a "
                    f"committed artifact, but nothing audits them",
                )
        # EVERY GRAPH THIS REPO INSTALLS IS AUDITED SOMEWHERE.  This used to
        # iterate the hardcoded triple ("tools", "ca-sandbox-tools",
        # "ca-pi-checks") under a comment claiming "every job that installs a
        # lockfile must also audit it" - a claim three job names cannot make.
        # It was already false: `ca-pi-tools` is a required gate that runs
        # `npm ci` and never audits, and so does docs.yml's `build`.  Both are
        # benign only because a SIBLING job audits the same lockfile, and
        # nothing checked that.  So the list is now DERIVED and the rule is the
        # one that actually matters: a job may skip the audit only when another
        # job in the same workflow audits the very directory it installs.  A
        # genuinely new graph has no such sibling and fails here on arrival -
        # which is precisely what did not happen when site/package-lock.json
        # went unguarded through #400 and #403.
        for workflow in (CI_WORKFLOW, DOCS_WORKFLOW):
            with self.subTest(workflow=workflow.name):
                text = workflow.read_text(encoding="utf-8")
                self.assertTrue(
                    npm_install_jobs(text), f"{workflow.name} installs no lockfile at all"
                )
                self.assertEqual(
                    [],
                    unaudited_npm_graphs(text),
                    "a job installs a dependency graph nothing in this workflow audits",
                )
        # And the rule BITES.  A derived check that merely happens to be
        # satisfied is indistinguishable from one that checks nothing, so put
        # the diff it exists to stop in front of it: a new job installing a
        # graph no sibling audits.  This is the shape #403 shipped as.
        newcomer = CI_WORKFLOW.read_text(encoding="utf-8") + (
            "\n  brand-new-graph:\n"
            "    name: newcomer\n"
            "    runs-on: ubuntu-latest\n"
            "    defaults:\n"
            "      run:\n"
            "        working-directory: plugins/ca-brand-new/tools\n"
            "    steps:\n"
            "      - run: npm ci\n"
        )
        self.assertTrue(
            unaudited_npm_graphs(newcomer),
            "a job installing an entirely new graph is accepted without an audit",
        )

    def test_docs_workflow_gates_the_site_dependency_graph_before_publishing(self):
        # Issue #403: site-check ran npm ci/typecheck/test and build ran
        # build/link-audit, but nothing ever audited site/package-lock.json - a
        # known-vulnerable production dependency could build and deploy to
        # GitHub Pages with the whole workflow green.
        docs = DOCS_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(docs)
        self.assertIn("site-check", sorted(jobs))
        site_check = jobs["site-check"]
        self.assertIn("run: npm ci", site_check)
        self.assertIn(f"run: {SITE_AUDIT_GATE}", site_check)
        # The audit is only a gate if the publish step waits on the job that
        # runs it.  `deploy` needs BOTH build and site-check today; assert the
        # site-check edge specifically so dropping it is caught.
        deploy = jobs["deploy"]
        self.assertRegex(
            deploy,
            r"(?m)^    needs: \[[^\]]*\bsite-check\b[^\]]*\]",
            "deploy no longer waits on the audited site-check job",
        )

    def test_the_docs_workflow_runs_on_changes_to_the_docs_workflow(self):
        # The SAME defect class this branch exists to fix, one file over.
        # docs.yml triggered on `site/**` and `plugins/ca/**` only, so it never
        # ran on itself: the audit step added above did NOT execute in this
        # PR's own CI - there was no `Site |` check among the 37 that reported.
        # A PR that deletes the audit step, breaks the deploy edge, or drops a
        # permission touches docs.yml and nothing else, which is exactly the
        # diff its own jobs could not see.  #384 and the .gitleaks.toml gap are
        # the same bug; a workflow that gates something must be reachable by a
        # change to itself.
        docs = DOCS_WORKFLOW.read_text(encoding="utf-8")
        for event in ("push", "pull_request"):
            with self.subTest(event=event):
                paths = event_trigger_paths(docs, event)
                self.assertIn(
                    "site/**", paths, f"the {event} trigger scan drifted off the real block"
                )
                self.assertIn(
                    ".github/workflows/docs.yml",
                    paths,
                    f"a {event} touching only docs.yml never runs docs.yml",
                )

    def test_docs_pull_request_selection_covers_every_push_input(self):
        # R-05 / C-F05: the voice gate's two rule implementations selected
        # push builds only, so a PR changing just the rule skipped the gate
        # that enforces it.  Validation inputs are one set for both events;
        # deliberate event differences live in event/branch admission and the
        # deploy condition, never in which inputs validate.
        docs = DOCS_WORKFLOW.read_text(encoding="utf-8")
        owned_inputs = {
            ".github/scripts/check_site_voice.py", "core/pysrc/_sloplib.py",
            ".github/scripts/site_playwright_observation.py",
            ".github/scripts/test_site_playwright_observation.py",
            ".github/scripts/major_readiness.py",
            ".github/scripts/major_qualification_report.py",
            ".github/scripts/major_native_observation.py",
            ".github/scripts/test_major_native_observation.py",
            ".github/scripts/mapped_work_observation.py",
            ".github/scripts/test_artifact_conformance.py",
            "tools/go_test_parallel.py",
            ".github/scripts/test_go_test_parallel.py",
            ".github/scripts/pages_readiness.py",
            ".github/scripts/docs_release_publication.py",
            ".github/scripts/test_docs_release_publication.py",
            ".github/scripts/_boundedproc.py",
            ".github/scripts/_contextverificationlib.py",
            ".github/scripts/_immutable_git_blobs.py",
            ".github/scripts/ci20_native_binding.py",
            "core/pysrc/_gitexec.py",
            ".github/major-qualification-policy.json",
            ".github/major-test-selections.json",
            ".github/integration-candidate.json",
            "docs/state-contracts-major/**",
        }

        def assert_selection(source):
            push = set(event_trigger_paths(source, "push"))
            pull_request = set(event_trigger_paths(source, "pull_request"))
            for event, paths in (("push", push), ("pull_request", pull_request)):
                for owned in sorted(owned_inputs):
                    self.assertIn(owned, paths, f"{event} touching only {owned} skips its owning Docs gate")
            self.assertEqual(push, pull_request)

        assert_selection(docs)
        for owned in sorted(owned_inputs):
            line = '      - "' + owned + '"\n'
            self.assertEqual(docs.count(line), 2)
            first = docs.index(line)
            positions = (first, docs.index(line, first + len(line)))
            for occurrence, position in enumerate(positions):
                candidate = docs[:position] + docs[position + len(line):]
                self.assertEqual(candidate.count(line), 1)
                with self.subTest(missing_input=owned, event=("push", "pull_request")[occurrence]), self.assertRaises(AssertionError):
                    assert_selection(candidate)
            with self.subTest(missing_input=owned, event="both"), self.assertRaises(AssertionError):
                assert_selection(docs.replace(line, ""))

    def test_docs_validation_triggers_never_grant_deploy(self):
        docs = DOCS_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(docs)
        self.assertIn(
            "if: contains(fromJSON('[\"push\",\"workflow_run\",\"workflow_dispatch\"]'), "
            "github.event_name) && github.ref == 'refs/heads/main'", jobs["deploy"])
        self.assertRegex(docs, r"(?m)^permissions:\n  contents: read$")
        # Validate the full exact authority before allowing either named deploy role.
        SiteBrowserPublicationWorkflowTest._assert_workflow_authority(self, jobs)
        for name, body in jobs.items():
            if name not in ("deploy", "deploy-qualified"):
                self.assertNotIn("pages: write", body, name)
                self.assertNotIn("id-token: write", body, name)

        qualified = jobs["deploy-qualified"]
        variants = {
            "unknown privileged job": dict(jobs, **{"deploy-unreviewed": qualified}),
            "wrong main boundary": dict(jobs, **{"deploy-qualified": qualified.replace(
                "refs/heads/main", "refs/heads/major/state-contracts", 1)}),
            "wrong event boundary": dict(jobs, **{"deploy-qualified": qualified.replace(
                "github.event_name == 'workflow_dispatch'", "github.event_name == 'pull_request'", 1)}),
            "wrong dependency": dict(jobs, **{"deploy-qualified": qualified.replace(
                "needs: qualified-pages", "needs: build", 1)}),
            "unpinned deploy action": dict(jobs, **{"deploy-qualified": qualified.replace(
                "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346", "actions/deploy-pages@main", 1)}),
            "executable deploy step": dict(jobs, **{"deploy-qualified": qualified + "\n      - run: npm run deploy\n"}),
        }
        for name, candidate in variants.items():
            with self.subTest(mutation=name), self.assertRaises(AssertionError):
                SiteBrowserPublicationWorkflowTest._assert_workflow_authority(self, candidate)

    def test_docs_release_applicability_inputs_trigger_full_history_builds(self):
        docs = DOCS_WORKFLOW.read_text(encoding="utf-8")
        required_inputs = {
            ".github/published-tags.json",
            ".codearbiter/release-targets.md",
        }
        for event in ("push", "pull_request"):
            with self.subTest(event=event):
                self.assertTrue(
                    required_inputs.issubset(set(event_trigger_paths(docs, event))),
                    f"{event} can leave published release applicability stale",
                )

        jobs = workflow_jobs(docs)
        for job_name in ("site-check", "build"):
            with self.subTest(job=job_name):
                self.assertEqual(
                    checkout_fetch_depth(jobs[job_name]),
                    "0",
                    f"{job_name} cannot inspect historical release manifests",
                )

        site_check = jobs["site-check"]
        generate = run_step_index(site_check, "npm run gen")
        typecheck = run_step_index(site_check, "npm run typecheck")
        tests = docs_coverage_step_index(site_check)
        self.assertGreaterEqual(generate, 0, "site-check never generates applicability")
        self.assertGreater(typecheck, generate, "site-check typechecks before generation")
        self.assertGreater(tests, generate, "site-check tests before generation")

    def test_ci_runs_a_pinned_read_only_secret_scan_wired_into_the_merge_gate(self):
        # Issue #404: the repository had NO independent secret scanner - only a
        # manual staged-diff sweep and the cooperative local H-10b hook, neither
        # of which a bot, a fork, or a direct push ever runs.  The hosted
        # backstop must be pinned (no floating tag can be swapped under us),
        # read-only, and enforced by the aggregate gate.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        self.assertIn("secret-scan", sorted(jobs), "ci.yml has no secret-scan job")
        job = jobs["secret-scan"]
        self.assertIn('name: "[CHECK] | [REPO] | Secret scan"', job)
        # Pinned by image digest, not by a mutable tag.
        self.assertRegex(
            job,
            r"ghcr\.io/gitleaks/gitleaks@sha256:[0-9a-f]{64}",
            "the scanner image is not pinned by digest",
        )
        self.assertNotRegex(
            job,
            r"ghcr\.io/gitleaks/gitleaks:[^@\s]",
            "a floating image tag defeats the pin",
        )
        # Read-only: the repository is mounted `:ro` and the scanner gets no
        # network, so a supply-chain compromise of the image cannot rewrite the
        # tree it is auditing or exfiltrate what it finds.
        self.assertIn(":/repo:ro", job, "the scanned tree is not mounted read-only")
        self.assertIn("--network none", job, "the scanner is not network-isolated")
        self.assertIn("--redact", job, "a finding would print the credential in public logs")
        self.assertIn("--exit-code 1", job, "a finding would not fail the job")
        self.assertIn("--config /repo/.gitleaks.toml", job)
        # ACTIONABLE WITHOUT LEAKING.  `--redact` alone prints only
        # `leaks found: N` - no file, no line, no rule id - so a red job tells a
        # maintainer nothing and the only way to triage it is to re-run the
        # scanner unredacted.  Measured against the pinned image: adding
        # `--verbose` prints `File:`/`Line:`/`RuleID:`/`Fingerprint:` (and
        # `Commit:` in git mode) while still printing `Secret: REDACTED`.  Every
        # scan step must carry BOTH, so neither mode is a dead end.
        scan_steps = [step for step in job.split("\n      - name: ") if '"$GITLEAKS_IMAGE"' in step]
        self.assertEqual(
            len(scan_steps), 2, "expected exactly the tree scan and the commit-range scan"
        )
        for step in scan_steps:
            with self.subTest(step=step.splitlines()[0]):
                self.assertIn("--redact", step, "this scan would print credentials in public logs")
                self.assertIn(
                    "--verbose",
                    step,
                    "a failing scan would print only `leaks found: N` - no file, line, or rule",
                )
        # Enforced through BOTH aggregate registrations (the #390 contract).
        self.assertIn("secret-scan", aggregate_needs(ci), "ci-passed.needs omits secret-scan")
        self.assertIn(
            "secret-scan",
            aggregate_required_results(ci),
            "ci-passed.required_results omits secret-scan",
        )

    def test_the_secret_scan_allowlist_stays_narrow_and_value_scoped(self):
        # A broad ignore defeats the whole job, and in gitleaks the broad ignore
        # is `paths`: a global `paths = [...]` entry does not waive a finding,
        # it drops the file from the scan entirely.  Measured against the pinned
        # image - a config whose sole waiver was
        # `paths = ['''^test_hooklib\\.py$''']` (condition = "AND", plus a regex
        # matching nothing) reported `scanned ~189 bytes` and missed a freshly
        # planted an AWS credential assignment in that file. So every
        # waiver here must be a VALUE waiver naming one fixed adversarial
        # literal, which leaves every file fully scanned.
        self.assertTrue(GITLEAKS_CONFIG.is_file(), "no .gitleaks.toml in the repo root")
        config = GITLEAKS_CONFIG.read_text(encoding="utf-8")
        document, collisions = parse_gitleaks_config(config)
        self.assertEqual([], collisions, "a key is spelled two ways in one table")
        # Read from the PARSE, not from the text: `assertIn("useDefault = true")`
        # is satisfied by that string appearing in a comment and defeated by a
        # different spacing, and neither has anything to do with what gitleaks
        # loads.
        self.assertIs(
            document.get("extend", {}).get("usedefault"),
            True,
            "the config must extend the default ruleset",
        )
        blocks = gitleaks_allowlist_blocks(config)
        self.assertEqual(
            len(blocks),
            len(re.findall(r"(?m)^\s*\[\[\s*allowlists\s*\]\]\s*$", config)),
            # Text and parse must agree on how many waivers exist.  They can
            # disagree: `allowlists = [{...}]` is a valid TOML array-of-tables
            # that a header count cannot see - and, measured against the pinned
            # image, one gitleaks silently IGNORES.  A waiver the scanner does
            # not honour and the reader believes in is its own kind of hole.
            "the allowlist block count disagrees with the table headers in the file",
        )
        self.assertTrue(blocks, "no allowlist blocks found")
        regexes = gitleaks_allowlist_regexes(config)
        self.assertTrue(regexes, "the allowlist waives no concrete value")
        # NARROWNESS ITSELF.  Being a fixed literal is NOT enough - that was the
        # hole in the first version of this contract.  gitleaks substring-matches
        # allowlist regexes, so the fixed literal `sk-` waives every secret that
        # starts with it, and `regexTarget = "line"` makes any short literal a
        # substring test against every scanned line.  Each waiver must be
        # `\A<literal>\z`, true only when the WHOLE detected secret is that exact
        # fixture value.  The adversarial shapes this rejects - and the measured
        # evidence that each one really does swallow a planted credential - are
        # in test_a_broad_secret_scan_waiver_is_rejected_by_the_narrowness_contract.
        self.assertEqual(
            gitleaks_waiver_violations(config),
            [],
            "the allowlist can waive more than the fixture values it names",
        )
        # The two credential-shaped-but-benign payload files the audit named are
        # covered by the literals they carry, and named in the rationale so a
        # reviewer can check the claim.
        self.assertIn("plugins/ca/hooks/secret-detection-corpus.json", config)
        self.assertIn("plugins/ca/tools/.env.example", config)
        corpus = json.loads(
            (REPO_ROOT / "plugins/ca/hooks/secret-detection-corpus.json").read_text(
                encoding="utf-8"
            )
        )
        # Every waiver is `\A<value>\z`; compare on the anchored body so what is
        # being checked is "this exact value", not "something resembling it".
        waived = {_ANCHORED_WAIVER.match(literal).group("body") for literal in regexes}
        self.assertTrue(
            {literal for literal in waived if any(literal in row for row in corpus["must_match"])},
            "no corpus literal is waived - the rationale claims otherwise",
        )
        self.assertIn(
            "sk-REPLACE_ME",
            waived,
            "the .env.example placeholder is not the waived value, so the file is waived by "
            "something broader",
        )

    def test_exact_quoted_secret_waivers_remain_single_values(self):
        for value in ["fixture.with(punctuation)", "line one\nline two", ".*[]{}|^$", r"literal\Qtext"]:
            with self.subTest(value=value):
                pattern = r"\A\Q" + value + r"\E\z"
                config = "[[allowlists]]\ndescription = 'test-only literal'\nregexes = ['''" + pattern + "''']\n"
                self.assertEqual(gitleaks_waiver_violations(config), [])

    def test_quoted_secret_waivers_cannot_leave_the_literal_scope(self):
        patterns = [r"\Qfixture\E", r"\A\Qfixture\E", r"\Qfixture\E\z",
                    r"\A\Qfixture\E.*\z", r"\A\Qfixture\E.*\Qother\E\z",
                    r"\A\Qfixture\E|other\Qx\E\z", r"\A\Qfixture\E(?i)\Qx\E\z",
                    r"\A\Qfixture\E\z.*", r"(?i)\A\Qfixture\E\z",
                    r"\A\Qfixture\E[\s\S]*\Q\E\z", r"\Afixture.*\z", r"\A\Qfixture\z"]
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                config = "[[allowlists]]\ndescription = 'test-only literal'\nregexes = ['''" + pattern + "''']\n"
                self.assertTrue(gitleaks_waiver_violations(config))

    def test_quoted_literal_does_not_allow_path_or_target_waivers(self):
        for field in ["paths = ['fixtures/']", "commits = ['abc']", "stopwords = ['fixture']",
                      "regexTarget = 'match'", "regexTarget = 'line'", "condition = 'OR'"]:
            with self.subTest(field=field):
                config = "[[allowlists]]\ndescription = 'test-only literal'\nregexes = ['''\\A\\Qfixture(x)\\E\\z''']\n" + field
                self.assertTrue(gitleaks_waiver_violations(config))

    def test_historical_redaction_fixture_waiver_is_exact_source_text(self):
        import hashlib
        config = GITLEAKS_CONFIG.read_text(encoding="utf-8")
        patterns = [p for p in gitleaks_allowlist_regexes(config) if p.startswith(r"\A\Q")]
        self.assertEqual(len(patterns), 1)
        pattern = patterns[0]
        self.assertTrue(pattern.endswith(r"\E\z"))
        value = pattern[4:-4]
        self.assertNotIn(r"\E", value)
        self.assertEqual(len(value.encode("utf-8")), 103)
        self.assertEqual(hashlib.sha256(value.encode("utf-8")).hexdigest(),
                         "0636fae38f63fc5e488ed81d916994bd086c5aea4f323ed1b912fa0f0697c1df")
        self.assertIn("c4280147cffa1a7a8ba73ebe1b8b1bbf5f2a1e44", config)

    def test_a_broad_secret_scan_waiver_is_rejected_by_the_narrowness_contract(self):
        # A contract only means something if it FAILS on the diffs it exists to
        # stop.  Every adversarial config below was measured against the pinned
        # scanner image over this repo's tracked tree, with a high-entropy key
        # planted in plugins/ca/tools/.env.example.  The shipped config reports
        # `leaks found: 1` there; each shape below returns it to `no leaks
        # found`, i.e. each one really does swallow a live credential.
        quote = "'" * 3
        shipped = GITLEAKS_CONFIG.read_text(encoding="utf-8")
        self.assertEqual(
            gitleaks_waiver_violations(shipped), [], "the shipped allowlist is not narrow"
        )

        def waiver(body: str, *, target: str | None = None) -> str:
            block = ["", "[[allowlists]]", 'description = "adversarial"']
            if target is not None:
                block.append(f'regexTarget = "{target}"')
            block.append(f"regexes = [{quote}{body}{quote}]")
            return shipped + "\n".join(block) + "\n"

        # 1. `regexTarget = "line"`: the haystack becomes the whole source line,
        #    so a short literal is a substring test against every scanned line.
        #    This is the shape that passed the first version of this contract.
        self.assertTrue(
            [p for p in gitleaks_waiver_violations(waiver("API_KEY", target="line")) if "regexTarget" in p],
            "a line-targeted waiver is accepted - it matches against the entire source line",
        )
        # Anchoring does not rescue a `line` target either: the anchors would
        # then bind to the whole line rather than to the secret.
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(waiver(r"\AAPI_KEY\z", target="line"))
                if "regexTarget" in p
            ],
            "an anchored line-targeted waiver is accepted",
        )
        # 2. `regexTarget = "match"` is no better - measured: `API_KEY` is a
        #    substring of the rule's own match text (`FARM_API_KEY=<secret>`).
        self.assertTrue(
            [p for p in gitleaks_waiver_violations(waiver("API_KEY", target="match")) if "regexTarget" in p],
            "a match-targeted waiver is accepted",
        )
        # 3. The deeper bug, and the reason constraining `regexTarget` ALONE is
        #    insufficient: with the target omitted (the detected secret) an
        #    unanchored literal is still a SUBSTRING search.  Measured: `sk-`
        #    waives the planted key outright.
        self.assertTrue(
            [p for p in gitleaks_waiver_violations(waiver("sk-")) if "not anchored" in p],
            "an unanchored waiver is accepted - it waives every secret containing it",
        )
        # 4. A pattern smuggled inside the anchors.
        self.assertTrue(
            [p for p in gitleaks_waiver_violations(waiver(r"\Ask-.*\z")) if "metacharacter" in p],
            "a wildcard waiver is accepted",
        )
        # 5. The blind-spot directives: these un-scan a whole file or commit.
        for directive in ("paths", "commits", "stopwords"):
            with self.subTest(directive=directive):
                blinded = shipped + f"\n[[allowlists]]\n{directive} = [{quote}x{quote}]\n"
                self.assertTrue(
                    [p for p in gitleaks_waiver_violations(blinded) if directive in p],
                    f"a `{directive}` waiver is accepted - it un-scans whole files",
                )
        # 6. A waiver with no rationale, and one with no value at all.
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    shipped + f"\n[[allowlists]]\nregexes = [{quote}\\Ax\\z{quote}]\n"
                )
                if "no rationale" in p
            ],
            "a waiver with no description is accepted",
        )
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    shipped + '\n[[allowlists]]\ndescription = "x"\n'
                )
                if "names no value" in p
            ],
            "a waiver naming no value is accepted",
        )

        # ---- SPELLING BYPASSES OF THE CONTRACT ITSELF -----------------------
        # Everything above bypasses the RULES.  Every shape below bypassed the
        # CONTRACT: each was measured GUARD-GREEN against the first version of
        # this file while the pinned image reported `no leaks found` (exit 0)
        # over a tree carrying a freshly planted high-entropy key that the
        # shipped config reports as `leaks found: 1` (exit 1).  They are one
        # defect with eleven faces - the contract read the config as TEXT, and
        # TOML (plus viper's case-insensitive key lookup) admits far more
        # spellings than a regex anticipates.  The contract now PARSES.
        def block(*lines: str) -> str:
            return shipped + "\n[[allowlists]]\n" + "\n".join(lines) + "\n"

        # 7. An INDENTED `regexes` key.  `  regexes = [...]` is valid TOML; the
        #    extractor was anchored at column 0 so it pulled ZERO literals from
        #    this block, while the `"regexes = [" in block` substring test still
        #    reported the block as bounded.  Zero literals, zero violations.
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    block('description = "adversarial"', f"  regexes = [{quote}sk-{quote}]")
                )
                if "not anchored" in p
            ],
            "an indented `regexes` key hides its literals from the contract",
        )
        # 8. `disabledRules` under `[extend]` turns the highest-value rule off
        #    outright.  Asserting `useDefault = true` is present says nothing
        #    about what sits beside it.  Only `useDefault` may live there.
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    shipped.replace(
                        "useDefault = true",
                        'useDefault = true\ndisabledRules = ["generic-api-key"]',
                        1,
                    )
                )
                if "disabledrules" in p.lower()
            ],
            "`[extend] disabledRules` is accepted - it deletes the rule outright",
        )
        # 9. A SINGLE-QUOTED `regexTarget`.  The ban matched double quotes only.
        #    Measured: `regexTarget = 'match'` plus a whole-match-anchored,
        #    metacharacter-free literal clears every other check and swallows
        #    the planted key.
        #
        #    The value below is a LOW-ENTROPY stand-in, deliberately.  The
        #    measurement used a real high-entropy key, but this assertion is a
        #    pure function of the config TEXT - `regexTarget` is rejected on
        #    sight, whatever it is paired with - so the entropy buys the test
        #    nothing and costs it a finding.  Committing the measured key here
        #    made the secret-scan job red on its own contract, which is the job
        #    working: a credential-shaped literal in a tracked file is exactly
        #    what it exists to catch, and the answer to that is to stop
        #    committing one, never to widen the allowlist around it.
        planted = "FARM_API_KEY=sk-NOT-A-REAL-KEY"
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    block(
                        'description = "adversarial"',
                        "regexTarget = 'match'",
                        f"regexes = [{quote}\\A{planted}\\z{quote}]",
                    )
                )
                if "regexTarget" in p
            ],
            "a single-quoted `regexTarget` evades the ban",
        )
        # 10. Any TOML string spelling other than `'''...'''`.  The literal
        #     extractor matched triple-quoted strings only, so a basic or a
        #     single-quoted literal string yielded ZERO literals to check.
        for spelling in ('regexes = ["sk-"]', "regexes = ['sk-']"):
            with self.subTest(spelling=spelling):
                self.assertTrue(
                    [
                        p
                        for p in gitleaks_waiver_violations(
                            block('description = "adversarial"', spelling)
                        )
                        if "not anchored" in p
                    ],
                    "a waiver spelled with other quotes hides from the contract",
                )
        # 11. An INDENTED `[[allowlists]]` header.  The block scan was anchored
        #     at column 0, so an indented block - and every waiver in it - was
        #     invisible to every per-block check at once.
        first_header = re.search(r"(?m)^\[\[allowlists\]\]$", shipped)
        self.assertIsNotNone(first_header, "the shipped config has no allowlist header")
        indented = (
            shipped[: first_header.start()]
            + f'  [[allowlists]]\n  description = "adversarial"\n  regexes = [{quote}sk-{quote}]\n\n'
            + shipped[first_header.start() :]
        )
        self.assertTrue(
            [p for p in gitleaks_waiver_violations(indented) if "not anchored" in p],
            "an indented `[[allowlists]]` header hides a whole block",
        )
        # 12. CASE-VARIED KEYS.  gitleaks reads its config through viper, whose
        #     key lookup is case-INSENSITIVE, while every ban here was
        #     case-sensitive.  Measured: `Paths = ['''.''']` reported
        #     `scanned ~0 bytes` - the entire repository went unread - with the
        #     guard green.
        for line, needle in (
            (f"Paths = [{quote}.{quote}]", "paths"),
            ('RegexTarget = "match"', "regexTarget"),
        ):
            with self.subTest(line=line):
                self.assertTrue(
                    [
                        p
                        for p in gitleaks_waiver_violations(
                            block(
                                'description = "adversarial"',
                                line,
                                f"regexes = [{quote}\\Aunused\\z{quote}]",
                            )
                        )
                        if needle in p
                    ],
                    "a case-varied key evades the ban that names it",
                )
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    shipped.replace(
                        "useDefault = true",
                        'useDefault = true\nDISABLEDRULES = ["generic-api-key"]',
                        1,
                    )
                )
                if "disabledrules" in p.lower()
            ],
            "a case-varied `disabledRules` evades the ban",
        )
        # 13. A `]` INSIDE a literal.  The array capture was non-greedy to the
        #     first `]`, so one waiver containing a bracket truncated the scan
        #     and every later literal in the same array went unchecked.
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    block(
                        'description = "adversarial"',
                        f"regexes = [{quote}\\Ax]y\\z{quote}, {quote}sk-{quote}]",
                    )
                )
                if "not anchored" in p
            ],
            "a `]` in one waiver hides every later waiver in the same array",
        )
        # 14. A `[[rules]]` BLOCK.  The contract only ever looked at
        #     `[[allowlists]]`.  Measured: re-declaring the id `generic-api-key`
        #     with a never-matching regex REPLACES the default rule, and the
        #     planted key goes unreported.  This file subtracts fixture values
        #     from the default ruleset; it declares no rules of its own.
        self.assertTrue(
            [
                p
                for p in gitleaks_waiver_violations(
                    shipped
                    + '\n[[rules]]\nid = "generic-api-key"\ndescription = "adversarial"\n'
                    + f"regex = {quote}zzzzz-never-matches-zzzzz{quote}\n"
                )
                if "rules" in p
            ],
            "a `[[rules]]` block is accepted - it can replace a default rule",
        )
        # 15. A config gitleaks cannot load is not a passing config.  The
        #     contract must not silently report "narrow" on TOML it failed to
        #     read; the scanner exits FTL on the same input.
        self.assertTrue(
            [p for p in gitleaks_waiver_violations("regexes = [") if "TOML" in p],
            "an unparseable config is reported as narrow",
        )

    def test_secret_scan_config_edits_reach_the_guard_that_constrains_them(self):
        # The narrowness contract above lives in THIS file, which runs only in
        # the path-scoped `ci-impact` job.  `.gitleaks.toml` matched no filter
        # and no push trigger, so a PR whose ONLY change was to widen the
        # allowlist skipped the single job that guards it - the same defect
        # class as #384, which this branch fixes for the parity fixture.
        # `.github/workflows/docs.yml` had the identical gap: it is guarded by
        # test_docs_workflow_gates_the_site_dependency_graph_before_publishing
        # (issue #403 AC-3), and a PR deleting the site audit step touches only
        # docs.yml - exactly the diff the guard could not see.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        impact = paths_filter(ci, "impact")
        self.assertIn(
            "tools/ci-impact.py", impact, "the impact-filter scan drifted off the real block"
        )
        push = push_trigger_paths(ci)
        self.assertIn(
            "tools/sync-core.py", push, "the push-trigger scan drifted off the real block"
        )
        for guarded in (".gitleaks.toml", ".github/workflows/docs.yml"):
            with self.subTest(path=guarded):
                self.assertIn(
                    guarded, impact, "a PR touching only this file skips its own contract test"
                )
                self.assertIn(guarded, push, "a push of this file starts no CI run")

    def test_active_knowledge_and_selector_reach_policy_conformance(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        scopes = {"push": push_trigger_paths(ci),
                  "hooks": paths_filter(ci, "hooks"),
                  "impact": paths_filter(ci, "impact")}
        for name, paths in scopes.items():
            for subject in (".codearbiter/context/**", ".codearbiter/CONTEXT.md"):
                with self.subTest(scope=name, subject=subject):
                    self.assertIn(subject, paths,
                                  "an active HTML fact/policy or format-selector edit must run its conformance owner")

    def test_gate_command_subjects_reach_the_guard_that_constrains_them(self):
        # Issue #507, same defect class as the test above and as #384/#403/#404.
        # GateCommandTest lives in THIS file, which runs only in the path-scoped
        # `ci-impact` job. Its two subjects are the gate prose and the file that
        # prose points at - and neither matched a filter, so a PR whose ONLY
        # change was deleting the coverage section from tech-stack.md, or
        # rewording the phrase the guard keys on, skipped the single job that
        # would have caught it. The guard was green on the PR that introduced it
        # purely because that PR also edited this file.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        impact = paths_filter(ci, "impact")
        push = push_trigger_paths(ci)
        self.assertIn(
            "tools/ci-impact.py", impact, "the impact-filter scan drifted off the real block"
        )
        for guarded in (
            ".codearbiter/tech-stack.md",
            "plugins/ca/skills/**",
            "plugins/ca/agents/**",
            "core/surface/skills/**",
            "core/surface/agents/**",
        ):
            with self.subTest(path=guarded):
                self.assertIn(
                    guarded, impact, "a PR touching only this path skips its own contract test"
                )
        # The prose side is already covered for pushes by `plugins/ca/**` and
        # `core/**`; tech-stack.md is under neither and needs its own entry.
        self.assertIn(
            ".codearbiter/tech-stack.md", push, "a push of this file starts no CI run"
        )

    def test_the_allowlist_guard_also_runs_unconditionally_in_the_secret_scan_job(self):
        # Belt AND braces.  A path filter is a promise that has already been
        # broken twice in this repo (#384, and the .gitleaks.toml gap above), so
        # registering the config with the filter is necessary but not durable -
        # a later edit can drop it again.  The `secret-scan` job carries no
        # `needs: changes` gate, so hosting the narrowness contract there makes
        # it unskippable: any PR that reaches CI at all re-proves the allowlist
        # before the scan is allowed to trust it.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        job = workflow_jobs(ci)["secret-scan"]
        # Job-level keys sit at four spaces; a step's own `if:` is deeper, so
        # this reads the job's own gating and not the range step's event guard.
        self.assertNotRegex(job, r"(?m)^    needs:", "the secret scan became path-scoped")
        self.assertNotRegex(job, r"(?m)^    if:", "the secret scan became conditional")
        for guard in (
            "test_the_secret_scan_allowlist_stays_narrow_and_value_scoped",
            "test_a_broad_secret_scan_waiver_is_rejected_by_the_narrowness_contract",
        ):
            with self.subTest(guard=guard):
                self.assertIn(
                    f"test_ci_impact.WorkflowContractTest.{guard}",
                    job,
                    "the always-on job does not re-prove its own allowlist",
                )

    def test_the_secret_scan_covers_the_pull_requests_commit_range(self):
        # Issue #404 AC-1 asks for a scan over the relevant commit RANGE.  A
        # `gitleaks dir` scan of the merge-result tree cannot meet it, and the
        # gap is not theoretical - measured on a scratch repo, a credential
        # added in one commit and deleted in the next left the tree scan
        # reporting `no leaks found` (exit 0) while `gitleaks git --log-opts
        # <base>..HEAD` reported it with its file, line, rule, and commit sha
        # (exit 1).  This repository allows merge and rebase merges as well as
        # squash, so those commits reach main's history verbatim.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        job = workflow_jobs(ci)["secret-scan"]
        # The `git` subcommand (as opposed to `dir`) is what reads history.
        self.assertRegex(
            job, r"(?m)^\s+git \. \\$", "the secret scan never inspects commit history"
        )
        self.assertIn("--log-opts", job, "the history scan is not scoped to the PR's range")
        # History is only there to scan if the checkout actually fetched it.
        self.assertRegex(
            job, r"(?m)^          fetch-depth: 0$", "a shallow checkout leaves no range to scan"
        )
        # The range scan is a pull_request concern - it is the only event with a
        # base to diff against, and PR checks are main's enforcement point.
        self.assertIn(
            "if: github.event_name == 'pull_request'",
            job,
            "the range scan is not scoped to the event that has a base to diff against",
        )

    def test_recovery_checks_have_required_native_cells_and_independent_exit_statuses(self):
        from test_hook_ci_partition import validate_recovery
        workflow = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(workflow)
        recovery = jobs["workflow-recovery"]
        self.assertIn("os: [ubuntu-latest, windows-latest, macos-latest]", recovery)
        self.assertIn("fail-fast: false", recovery)
        self.assertIn("timeout-minutes: 15", recovery)
        self.assertNotIn("continue-on-error", recovery)
        # Only the upload resolver may use a block. The original suites must
        # still execute as the separately accounted commands in the guard.
        self.assertEqual(validate_recovery(workflow), {"commands": 5, "native_setup": 1, "cells": 3})
        for script in ("test_workflow_recovery.py", "test_workflow_recovery_cli.py",
                       "test_workflow_recovery_hosts.py", "test_workflow_recovery_generator.py",
                       "test_review_resubmission.py"):
            self.assertEqual(recovery.count("run: python .github/scripts/" + script + "\n"), 1)
        self.assertIn("      - workflow-recovery\n", jobs["ci-passed"])
        self.assertIn("${{ needs['workflow-recovery'].result }}", jobs["ci-passed"])

    def test_documentation_contract_is_always_required_by_merge_readiness(self):
        ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("  documentation-contract:\n", ci)
        self.assertIn('name: "[CHECK] | [REPO] | Documentation contract"', ci)
        document_job = workflow_jobs(ci)["documentation-contract"]
        native_setup = "actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5"
        self.assertIn(native_setup, document_job)
        self.assertIn('go-version: "1.27.1"', document_job)
        self.assertLess(document_job.index(native_setup), document_job.index("run: python3 .github/scripts/check_docs_contract.py"))
        aggregate = ci.split("  ci-passed:\n", 1)[1]
        self.assertIn("      - documentation-contract\n", aggregate)
        self.assertIn("${{ needs['documentation-contract'].result }}", aggregate)

    def test_auto_release_candidate_is_checked_before_merge_and_required(self):
        """A merge-ready tree must also be a viable automatic release candidate.

        This is intentionally a live repository-state check, not another parser
        assertion about release.yml: run 35487972575 proved that all existing
        contract tests could pass while the automatic release preflight rejected
        the exact same commit immediately after merge.
        """
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        job = jobs["auto-release-candidate"]
        self.assertIn('name: "[GATE ] | [RELEASE] | Candidate readiness"', job)
        self.assertIn("fetch-depth: 0", job)
        self.assertIn("fetch-tags: true", job)
        self.assertIn("check_auto_release_candidate.py", job)
        self.assertNotRegex(job, r"(?m)^    if:", "release readiness became optional")
        self.assertIn("auto-release-candidate", aggregate_required_results(ci))
        aggregate = ci.split("  ci-passed:\n", 1)[1]
        self.assertIn("      - auto-release-candidate\n", aggregate)
        self.assertIn("${{ needs['auto-release-candidate'].result }}", aggregate)
        self.assertIn(
            'if [ "$release_candidate_result" != success ]; then', aggregate
        )
        self.assertIn("release candidate readiness did not succeed", aggregate)

    def test_a_new_push_cannot_cancel_the_main_run_that_triggers_release(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        concurrency = ci.split("\nconcurrency:\n", 1)[1].split("\njobs:\n", 1)[0]
        self.assertIn(
            "group: ci-${{ github.workflow }}-${{ github.event_name }}-"
            "${{ github.event_name == 'pull_request' && "
            "github.event.pull_request.number || github.run_id }}",
            concurrency,
        )
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", concurrency)
        self.assertNotIn("cancel-in-progress: true", concurrency)

    def test_ci_reports_under_the_merge_group_event_that_tests_the_real_base(self):
        # Issue #383.  main's ONLY required context is this workflow's
        # `[GATE ] | [REPO] | Merge readiness` aggregate, and the live
        # protection response carries `required_status_checks.strict=false`.
        # A green aggregate computed against an OLDER base is therefore enough
        # to merge, so two individually green pull requests can interact after
        # one of them lands while the second keeps a valid required check from
        # its stale merge base.  The ruling was a merge queue, which
        # synthesises and tests the exact prospective merge commit - strictly
        # stronger than mere up-to-dateness, because it catches interactions
        # that currency alone does not.
        #
        # SEQUENCING, and the reason this contract exists in the repository
        # rather than in the settings UI: a queue whose required context never
        # reports under `merge_group` stalls EVERY queued merge, with nothing
        # able to satisfy the gate.  The trigger has to be live on main first.
        # This test is what keeps it there once it is.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        triggers = ci.split("\njobs:\n", 1)[0]
        self.assertRegex(
            triggers,
            r"(?m)^  merge_group:\n    types: \[checks_requested\]$",
            "ci.yml never runs on merge_group, so an enabled merge queue would "
            "have nothing to satisfy the required merge-readiness context",
        )

    def test_program_integrity_report_guard_cannot_exempt_another_step(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        block = workflow_jobs(ci)["program-integrity"]
        predicate, = reviewed_program_source_event_guards(block)
        mutations = (
            block.replace("        if: " + predicate, "        if: false", 1),
            block.replace("        id: program_integrity_observed",
                          "        if: " + predicate + "\n        id: program_integrity_observed", 1),
            block.replace("            python .github/scripts/test_state_contracts_integration.py",
                          "            true", 1),
        )
        for changed in mutations:
            with self.subTest(changed=changed != block), self.assertRaises(ValueError):
                reviewed_program_source_event_guards(changed)

    def test_every_enforced_job_is_reachable_and_correctly_based_in_a_merge_group(self):
        # Issue #383, the half of it a trigger alone does NOT fix.  `ci-passed`
        # accepts `skipped` as success - that is exactly what ADR-0007 path
        # scoping needs - so an enforced job gated to `github.event_name ==
        # 'pull_request'` does not turn a merge group red.  It silently drops
        # its verdict and the aggregate still reports green on the merge commit,
        # which is a WEAKER gate than the stale-base one this issue set out to
        # replace.  The four payload-version guards are the sharpest case:
        # whether a bump is required is a question about the BASE, so they are
        # precisely the jobs a merge queue exists to re-run.
        #
        # The second scan catches the subtler shape.  A job that RUNS but reads
        # its base out of a pull_request-only context is worse than one that
        # skips: `github.base_ref` and `github.event.pull_request.*` are both
        # EMPTY under merge_group, so the guard would compare against nothing
        # and conclude green having verified nothing.
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        enforced = aggregate_required_results(ci)
        self.assertIn("version-bump", enforced, "the aggregate scan found no payload guard")
        unreachable: list[str] = []
        misbased: list[str] = []
        for job_id in enforced:
            block = jobs.get(job_id, "")
            cold_guards = reviewed_cold_event_guards(block) if job_id == "artifact-package-cold" else set()
            source_guards = (reviewed_python_source_event_guards(block) | reviewed_statusline_source_event_guards(block)
                             if job_id == "hooks" else set())
            impact_guards = reviewed_impact_source_event_guards(block) if job_id == "ci-impact" else set()
            vitest_guards = reviewed_vitest_source_event_guards(block, job_id) if job_id in ("coverage-union-pi", "ca-sandbox-tools", "tools") else set()
            mapped_guards = reviewed_mapped_work_event_guards(block) if job_id == "artifact-native-bridges" else set()
            sdk_guards = reviewed_sdk_source_event_guards(ci, block) if job_id == "ca-pi-checks" else set()
            program_guards = reviewed_program_source_event_guards(block) if job_id == "program-integrity" else set()
            reviewed_guards = (cold_guards | source_guards | impact_guards | vitest_guards |
                               mapped_guards | sdk_guards | program_guards)
            # Job-level AND step-level conditions: a step gated to
            # pull_request drops its evidence just as quietly as a job does,
            # and the secret scan's commit-range step is one of those.
            for condition in re.findall(r"(?m)^\s+if: (?P<test>[^\n]+)$", block):
                # Publication-authority evidence cannot run for PR/queue
                # events. The named-outcomes check below independently keeps
                # the original tests and their retained observation unconditional.
                if (job_id == 'artifact-native-build' and condition ==
                        "github.event_name == 'push' && github.ref == 'refs/heads/main' && matrix.expected_platform == 'windows/amd64' && hashFiles('.github/integration-candidate.json') != ''"):
                    report_step = block.split('- name: Emit named major qualification report', 1)[1].split('- name:', 1)[0]
                    self.assertIn('if: ' + condition, report_step)
                    continue
                if condition in reviewed_guards:
                    continue
                if "github.event_name" not in condition:
                    continue
                if "merge_group" not in condition:
                    unreachable.append(f"{job_id}: if: {condition}")
            for expression in re.findall(r"\$\{\{(?P<body>[^}]*)\}\}", block):
                if (
                    "github.base_ref" not in expression
                    and "github.event.pull_request." not in expression
                ):
                    continue
                if "github.event.merge_group." not in expression:
                    misbased.append(f"{job_id}: ${{{{{expression}}}}}")
        self.assertEqual(
            unreachable,
            [],
            "enforced jobs a merge queue would silently skip while ci-passed reports green",
        )
        self.assertEqual(
            misbased,
            [],
            "enforced jobs whose base context is empty under merge_group",
        )


class ReceiptCommandTest(unittest.TestCase):
    def test_core_artifact_change_writes_exact_required_receipt(self):
        changed = "core/artifacts/internal/operations/protocol.go"
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "impact.json"
            summary = Path(temporary) / "summary.md"
            self.assertEqual(module.main([
                "--map", str(REPO_ROOT / ".github/ci-impact-map.json"),
                "--hosts", str(REPO_ROOT / "core/hosts.json"),
                "--changed-files", changed,
                "--output", str(output),
                "--summary", str(summary),
            ]), 0)
            receipt = json.loads(output.read_text(encoding="utf-8"))
            self.assertFalse(receipt["fallback"])
            self.assertEqual(receipt["matched_paths"], [changed])
            self.assertEqual([check["id"] for check in receipt["selected"]], [
                "artifact-engine", "artifact-browser", "artifact-package-cold",
            ])
            self.assertTrue(all(
                check["reason"] == f"matched path: {changed}"
                for check in receipt["selected"]
            ))
            self.assertIn("## CI impact receipt", summary.read_text(encoding="utf-8"))

    def test_cli_writes_deterministic_json_and_a_markdown_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            output = temporary_path / "impact.json"
            summary = temporary_path / "summary.md"
            rc = module.main(
                [
                    "--map",
                    str(REPO_ROOT / ".github/ci-impact-map.json"),
                    "--hosts",
                    str(REPO_ROOT / "core/hosts.json"),
                    "--changed-files",
                    "plugins/ca-pi/tools/src/extension.ts",
                    "--output",
                    str(output),
                    "--summary",
                    str(summary),
                ]
            )
            self.assertEqual(rc, 0)
            receipt = json.loads(output.read_text(encoding="utf-8"))
            self.assertFalse(receipt["fallback"])
            self.assertEqual(
                [check["id"] for check in receipt["selected"]],
                # `pi-checks` is the canonical host-independent job added by
                # issue #390.  A Pi payload edit now predicts all three Pi
                # contracts plus artifact surface closure; omitting either
                # class under-reports the required jobs a reviewer must wait on.
                ["artifact-engine", "artifact-package-cold", "pi-adapter",
                 "pi-checks", "pi-latest"],
            )
            self.assertEqual(
                receipt["predicted_not_selected"],
                ["ca-surface", "codex-surface", "pi-surface", "artifact-browser",
                 "hooks"],
            )
            self.assertEqual(
                receipt["selected"][2]["reproduce"],
                "python .github/scripts/test_pi_platform_contract.py --pi-version 0.80.10",
            )
            self.assertEqual(
                receipt["selected"][3]["reproduce"],
                "npm --prefix plugins/ca-pi/tools test",
            )
            self.assertEqual(
                receipt["selected"][0]["reason"],
                "matched path: plugins/ca-pi/tools/src/extension.ts",
            )
            markdown = summary.read_text(encoding="utf-8")
            self.assertIn("## CI impact receipt", markdown)
            self.assertIn("Predicted not selected", markdown)
            self.assertIn("advisory", markdown)

    def test_a_malformed_map_falls_back_to_broad_validation_without_failing(self):
        # main()'s documented fail-safe contract (tools/ci-impact.py ~422-448):
        # any planner error (ImpactMapError/OSError/ValueError) degrades to the
        # broad-lane receipt rather than propagating, and the exit code stays 0
        # so a planner bug can never fail-closed the merge gate itself.
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            malformed_map = temporary_path / "impact-map.json"
            malformed_map.write_text("not valid json", encoding="utf-8")
            output = temporary_path / "impact.json"
            summary = temporary_path / "summary.md"
            rc = module.main(
                [
                    "--map",
                    str(malformed_map),
                    "--hosts",
                    str(REPO_ROOT / "core/hosts.json"),
                    "--changed-files",
                    "plugins/ca-pi/tools/src/extension.ts",
                    "--output",
                    str(output),
                    "--summary",
                    str(summary),
                ]
            )
            self.assertEqual(rc, 0)
            receipt = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(receipt["fallback"])
            self.assertEqual(
                [check["id"] for check in receipt["selected"]],
                ["broad-lane"],
            )
            self.assertTrue(receipt["reason"].startswith("planner error:"))
            markdown = summary.read_text(encoding="utf-8")
            self.assertIn("## CI impact receipt", markdown)




class ChangedPathTransportTest(unittest.TestCase):
    """Changed paths travel as data, without an exec-sized argument or environment."""

    def _receipt(self, root, *arguments):
        output, summary = root / "impact.json", root / "summary.md"
        command = [sys.executable, "-B", str(_TOOL),
                   "--map", str(REPO_ROOT / ".github/ci-impact-map.json"),
                   "--hosts", str(REPO_ROOT / "core/hosts.json"),
                   "--output", str(output), "--summary", str(summary), *arguments]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(output.read_text(encoding="utf-8"))

    def test_large_path_file_is_lossless_without_large_exec_strings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = ["core/artifacts/" + str(i).zfill(5) + "x" * 90 + ".go"
                     for i in range(1500)]
            paths += ["core/artifacts/quote' space\" unicode-λ.go",
                      "core/artifacts/line\nbreak.go"]
            source = root / "paths.json"
            source.write_text(json.dumps(paths, ensure_ascii=False), encoding="utf-8")
            self.assertGreater(source.stat().st_size, 148885)
            receipt = self._receipt(root, "--changed-files-file", str(source))
            self.assertFalse(receipt["fallback"])
            self.assertEqual(receipt["matched_paths"], sorted(paths))
            self.assertEqual({item["id"] for item in receipt["selected"]},
                             {"artifact-engine", "artifact-browser", "artifact-package-cold"})
            # Exercise the exact workflow input mode too, including the large Git
            # stdout-to-Python boundary; the path list never becomes an exec input.
            repo = root / "repo"
            repo.mkdir()
            _, main, _, _, main_paths, _ = self._history(repo)
            head = self._commit(repo, {**main_paths, **dict.fromkeys(paths, b"large\n")}, main)
            receipt = self._event_receipt(root, repo,
                {"repository": {"default_branch": "main"}, "before": main},
                "push", "refs/heads/main", head)
            self.assertFalse(receipt["fallback"])
            self.assertEqual(receipt["matched_paths"], sorted(paths))

    def test_bad_path_file_falls_back_without_partial_selection(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "paths.json"
            for contents in ('{}', '["core/artifacts/good.go", 42]', '["../escape"]',
                             '["core/artifacts/nul\\u0000.go"]', 'not json'):
                with self.subTest(contents=contents):
                    source.write_text(contents, encoding="utf-8")
                    receipt = self._receipt(root, "--changed-files-file", str(source))
                    self.assertTrue(receipt["fallback"])
                    self.assertEqual(receipt["matched_paths"], [])
            receipt = self._receipt(root, "--changed-files-file", str(root / "missing"))
            self.assertTrue(receipt["fallback"])

    def _git(self, root, *arguments, data=None):
        result = subprocess.run(["git", "--no-lazy-fetch", "-C", str(root), *arguments],
                                input=data, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result.stdout.decode("utf-8").strip()

    def _history(self, root):
        self._git(root, "init", "--quiet", "--initial-branch=main")
        self._git(root, "config", "user.name", "Transport fixture")
        self._git(root, "config", "user.email", "fixture@example.invalid")
        self._git(root, "config", "core.autocrlf", "false")
        # Index-only fixture: Git for Windows otherwise silently ignores quote names.
        self._git(root, "config", "core.protectNTFS", "false")
        base_paths = {"core/artifacts/base.go": b"base\n",
                      "core/artifacts/old 'λ.go": b"rename\n"}
        base = self._commit(root, base_paths)
        main_paths = dict(base_paths, **{"core/artifacts/main-only.go": b"main\n"})
        main = self._commit(root, main_paths, base)
        feature_paths = {"core/artifacts/base.go": b"changed\n",
                         "core/artifacts/new \"λ\n.go": b"rename\n",
                         "core/artifacts/feature.go": b"feature\n"}
        feature = self._commit(root, feature_paths, base)
        self._git(root, "update-ref", "refs/heads/main", main)
        self._git(root, "update-ref", "refs/remotes/origin/main", main)
        self._git(root, "update-ref", "refs/heads/feature", feature)
        return base, main, feature, base_paths, main_paths, feature_paths

    def _commit(self, root, files, parent=None):
        self._git(root, "read-tree", "--empty")
        entries = bytearray()
        blobs = {}
        for path, contents in files.items():
            if contents not in blobs:
                blobs[contents] = self._git(root, "hash-object", "-w", "--stdin", data=contents)
            blob = blobs[contents]
            entries.extend(("100644 " + blob + "\t" + path + "\0").encode("utf-8"))
        self._git(root, "update-index", "-z", "--index-info", data=bytes(entries))
        tree = self._git(root, "write-tree")
        return self._git(root, "commit-tree", tree, *(["-p", parent] if parent else []),
                         data=b"transport fixture\n")

    def _event_receipt(self, root, repository, event, name, ref, sha):
        source = root / "event.json"
        source.write_text(json.dumps(event), encoding="utf-8")
        return self._receipt(root, "--github-event", str(source), "--event-name", name,
                             "--ref", ref, "--sha", sha, "--repository", str(repository))

    def test_event_ranges_preserve_pr_push_major_queue_and_initial_semantics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "repo"
            repo.mkdir()
            base, main, feature, base_paths, main_paths, feature_paths = self._history(repo)
            repository = {"default_branch": "main"}
            changed = sorted(set(base_paths) | set(feature_paths))
            cases = [
                ("pull_request", {"pull_request": {"base": {"sha": main},
                    "head": {"sha": feature}}}, "refs/pull/1/merge", feature, changed),
                ("push", {"before": base}, "refs/heads/main", main,
                    ["core/artifacts/main-only.go"]),
                # Non-default pushes compare merge base, NOT before/main tip.
                ("push", {"before": feature}, "refs/heads/feature", feature, changed),
                ("merge_group", {"merge_group": {"base_sha": base, "head_sha": feature}},
                    "refs/heads/gh-readonly-queue/main/test", feature, changed),
                ("push", {"before": "0" * 40}, "refs/heads/main", main, sorted(main_paths)),
                ("push", {"before": "0" * 40}, "refs/heads/feature", feature, changed),
                ("push", {}, "refs/heads/main", main, ["core/artifacts/main-only.go"]),
            ]
            for name, event, ref, sha, expected in cases:
                with self.subTest(name=name, ref=ref, before=event.get("before")):
                    event["repository"] = repository
                    receipt = self._event_receipt(root, repo, event, name, ref, sha)
                    self.assertFalse(receipt["fallback"], receipt["reason"])
                    self.assertEqual(receipt["matched_paths"], expected)
            # The pinned action directly compares trees when histories are unrelated.
            orphan_paths = {"core/artifacts/unrelated.go": b"orphan\n"}
            orphan = self._commit(repo, orphan_paths)
            receipt = self._event_receipt(root, repo,
                {"repository": repository, "before": base}, "push",
                "refs/heads/unrelated", orphan)
            self.assertFalse(receipt["fallback"])
            self.assertEqual(receipt["matched_paths"], sorted(set(main_paths) | set(orphan_paths)))

    def test_unknown_event_or_unavailable_revision_broadens_without_fetch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "repo"
            repo.mkdir()
            base, main, feature, *_ = self._history(repo)
            for name, event, sha in [
                ("workflow_dispatch", {}, main),
                ("pull_request", {"pull_request": {"base": [], "head": None}}, main),
                ("merge_group", {"merge_group": []}, main),
                ("push", {"repository": {"default_branch": "main"},
                          "before": "f" * 40}, main),
                ("push", {"repository": {"default_branch": "--upload-pack=bad"},
                          "before": base}, feature),
                ("merge_group", {"merge_group": {"base_sha": "-bad", "head_sha": main}}, main),
            ]:
                with self.subTest(name=name, event=event):
                    receipt = self._event_receipt(root, repo, event, name,
                                                 "refs/heads/main", sha)
                    self.assertTrue(receipt["fallback"])
                    self.assertEqual(receipt["matched_paths"], [])

    def test_workflow_never_exports_changed_paths_into_exec_environment_or_script(self):
        changes = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))["changes"]
        self.assertNotIn("CHANGED_FILES", changes)
        self.assertNotIn("steps.filter.outputs.all_files", changes)
        self.assertIn("list-files: none", changes)
        self.assertIn('--github-event "$GITHUB_EVENT_PATH"', changes)
        self.assertIn("fetch-depth: 0", changes)
        self.assertNotIn("--changed-files ", changes)


class NoOrphanedSuiteTest(unittest.TestCase):
    """Every test suite in .github/scripts must actually RUN somewhere.

    `test_public_pi_docs.py` existed, asserted a real contract, and was invoked
    by no workflow at all - so it had never executed on a merge gate, and the
    counts it guards drifted by one on all three plugins without a word. Four
    more suites were in the same state, each guarding a script CI itself depends
    on (pi_promotion, check_sandbox_docker_layers, check_license_consistency,
    _planfilelib).

    A suite nobody runs is not a gate, it is a file. This is the guard that keeps
    the next one from going quiet the same way.

    A suite counts as reachable if a workflow names it, OR if another script in
    this directory invokes it - several Pi suites run only through
    `verify_pi_support.py` and `test_pi_platform_contract.py`, which is a
    deliberate composition rather than an oversight."""

    #: Suites that legitimately run nowhere, with the reason. Empty by design -
    #: an entry here is a documented exemption, not a place to park a new orphan.
    EXEMPT: dict = {}

    @staticmethod
    def _strip_comments(text: str) -> str:
        """Drop whole-line `#` comments.

        A suite named in PROSE is not a suite that runs. The first version of
        this guard counted any occurrence, so the comment block documenting the
        wiring - and then this class's own docstring - made un-wired suites look
        reachable. Both were caught by mutation, which is the only reason this
        distinction is here."""
        return "\n".join(line for line in text.splitlines()
                          if not line.lstrip().startswith("#"))

    def _corpus(self):
        workflows = "\n".join(
            self._strip_comments(p.read_text(encoding="utf-8"))
            for p in (REPO_ROOT / ".github" / "workflows").glob("*.yml"))
        # This module is excluded from the sibling corpus on purpose: it is the
        # one file guaranteed to name every suite it discusses, so counting it
        # would let this guard vouch for orphans by describing them.
        # Comments are stripped from the SIBLING corpus for the same reason they
        # are stripped from the workflows: a suite named in prose is not a suite
        # that runs. Until #530 this half counted comments, so a script that
        # merely MENTIONED its own test file vouched for it - and #530's new
        # suite was genuinely un-wired while reading as reachable via one line of
        # its subject's documentation. Exactly the vacuity this method's
        # docstring describes, surviving on the half nobody had mutated.
        scripts = "\n".join(
            self._strip_comments(p.read_text(encoding="utf-8"))
            for p in (REPO_ROOT / ".github" / "scripts").glob("*.py")
            if p.name != "test_ci_impact.py")
        return workflows, scripts

    def test_every_suite_is_reachable(self):
        workflows, scripts = self._corpus()
        orphans = []
        for path in sorted((REPO_ROOT / ".github" / "scripts").glob("test_*.py")):
            name = path.name
            if name in self.EXEMPT:
                continue
            # An INVOCATION, not a mention. Matching bare presence was the
            # first cut and it was vacuous: the comment documenting these
            # very steps names each file, so deleting the `run:` line left
            # the suite looking reachable via its own explanatory prose.
            # Caught by mutation - un-wiring test_planfilelib.py did not
            # turn the first version red.
            invocation = re.compile(
                r"(?:\s|['\"])\.github/scripts/" + re.escape(name))
            if invocation.search(workflows):
                continue
            # Or invoked by a sibling script, excluding its own source:
            # several Pi suites run only through verify_pi_support.py and
            # test_pi_platform_contract.py, which is composition rather
            # than oversight.
            # Stripped on BOTH sides: `scripts` is comment-free, so subtracting
            # the raw source would match nothing and leave the suite vouching
            # for itself.
            others = scripts.replace(
                self._strip_comments(path.read_text(encoding="utf-8")), "")
            if name in others or name[:-3] in others:
                continue
            orphans.append(name)
        self.assertEqual(
            orphans, [],
            "these suites are invoked by no workflow and no sibling script, so "
            "they never run: " + ", ".join(orphans))


class DebugSuiteRegistrationTest(unittest.TestCase):
    """T-032: each debug suite has a selected, fail-closed CI execution."""

    def test_debug_suites_run_in_selected_jobs(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        assignments = {
            "test_debug_handoff.py": "artifact-native-bridges",
            "test_debug_workflow.py": "hooks",
            "test_debug_helper_invocation.py": "hooks",
            "test_debug_package.py": "hooks",
            "test_debug_qualification.py": "hooks",
        }
        for suite, job_id in assignments.items():
            with self.subTest(suite=suite):
                self.assertTrue((REPO_ROOT / ".github/scripts" / suite).is_file())
                command = f".github/scripts/test_ci_impact.py', '--run-debug-suite', '.github/scripts/{suite}'" if job_id == "artifact-native-bridges" else f"python .github/scripts/test_ci_impact.py --run-debug-suite .github/scripts/{suite}"
                self.assertEqual(jobs[job_id].count(command), 1)
                self.assertNotIn("continue-on-error: true", jobs[job_id])
        self.assertIn("[os.environ['ARTIFACT_CONFORMANCE_PYTHON'], "
                      "'.github/scripts/test_ci_impact.py', '--run-debug-suite', "
                      "'.github/scripts/test_debug_handoff.py']", jobs["artifact-native-bridges"])
        self.assertIn("matrix.partition == 'all' || matrix.partition == 'contracts'", jobs["hooks"])
        self.assertIn('python-version: "3.x"', jobs["hooks"])

    def test_locked_debug_observation_precedes_nested_compatibility_checkouts(self):
        workflow = CI_WORKFLOW.read_text(encoding="utf-8")
        bridges = workflow_jobs(workflow)["artifact-native-bridges"]
        names = re.findall(r"^      - name: (.+)$", bridges, re.M)
        required = (
            "Verify tested candidate bytes, source and native toolchain",
            "Prepare locked debug reference source inputs",
            "Test debug handoff model against the locked reference interpreter",
            "Check out the fixed pre-assistive compatibility source",
            "Check out the schema 0.3.2 integration-base compatibility source",
            "Check out the fixed pre-cycle work compatibility source",
            "Verify old work client refuses upgraded work and keeps later edits",
            "Recheck native candidate after bridge and conformance tests",
        )
        for name in required:
            self.assertEqual(names.count(name), 1, name)
        positions = [names.index(name) for name in required]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(positions[1] + 1, positions[2])

    def test_debug_inputs_reach_the_jobs_that_execute_them(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        hooks = paths_filter(ci, "hooks")
        artifacts = paths_filter(ci, "artifacts")
        for path in ("core/pysrc/_debughandofflib.py",
                     "core/surface/skills/debug/SKILL.md",
                     ".github/fixtures/debug/cases.json",
                     "plugins/ca/hooks/_debughandofflib.py",
                     "plugins/ca-codex/hooks/_debughandofflib.py",
                     "plugins/ca-pi/hooks/_debughandofflib.py"):
            with self.subTest(path=path):
                self.assertTrue(any(fnmatch.fnmatch(path, pattern) for pattern in hooks), path)
                self.assertTrue(any(fnmatch.fnmatch(path, pattern) for pattern in artifacts), path)
        for path in (".github/scripts/test_debug_workflow.py",
                     ".github/scripts/test_debug_helper_invocation.py",
                     ".github/scripts/test_debug_package.py",
                     ".github/scripts/test_debug_qualification.py"):
            with self.subTest(path=path):
                self.assertTrue(any(fnmatch.fnmatch(path, pattern) for pattern in hooks), path)
        self.assertTrue(any(fnmatch.fnmatch(".github/scripts/test_debug_handoff.py", pattern)
                            for pattern in artifacts))
        self.assertTrue(any(fnmatch.fnmatch("tools/build-debug-handoff.py", pattern)
                            for pattern in artifacts))
        docs_only = "docs/proposals/debug-correctness/PLAN.md"
        self.assertFalse(any(fnmatch.fnmatch(docs_only, pattern)
                             for pattern in hooks + artifacts))

    def test_debug_impact_receipt_keeps_broad_and_native_checks(self):
        impact_map = module.load_map(REPO_ROOT / ".github/ci-impact-map.json")
        debug_paths = (
            ".github/fixtures/debug/cases.json",
            ".github/scripts/test_debug_handoff.py",
            "tools/build-debug-handoff.py",
            "plugins/ca/hooks/_debughandofflib.py",
            "plugins/ca-codex/hooks/_debughandofflib.py",
            "plugins/ca-pi/hooks/_debughandofflib.py",
        )
        for path in debug_paths:
            with self.subTest(path=path):
                result = module.evaluate(impact_map, [path], hosts=())
                selected = {check.id for check in result.selected}
                self.assertFalse(result.fallback, path)
                self.assertTrue({"broad-lane", "artifact-engine"} <= selected, path)
                if path.startswith("plugins/ca-pi/"):
                    self.assertTrue({"pi-adapter", "pi-checks", "pi-latest"} <= selected)
        ordinary_pi = module.evaluate(
            impact_map, ["plugins/ca-pi/tools/src/extension.ts"], hosts=())
        self.assertEqual({check.id for check in ordinary_pi.selected},
                         {"pi-adapter", "pi-checks", "pi-latest", "artifact-engine",
                          "artifact-package-cold"})
        docs_only = module.evaluate(
            impact_map, ["docs/proposals/debug-correctness/PLAN.md"], hosts=())
        self.assertEqual({check.id for check in docs_only.selected}, {"broad-lane"})

    def test_debug_suite_runner_rejects_missing_zero_and_failed_suites(self):
        path = Path("test_debug_sample.py")
        with mock.patch.object(Path, "is_file", return_value=False):
            self.assertNotEqual(run_debug_suite(path), 0)
        with mock.patch.object(Path, "is_file", return_value=True):
            with mock.patch.object(unittest.defaultTestLoader, "discover",
                                   return_value=unittest.TestSuite()):
                self.assertNotEqual(run_debug_suite(path), 0)
            failed = unittest.TestSuite([unittest.FunctionTestCase(
                lambda: self.fail("expected runner failure"))])
            with mock.patch.object(unittest.defaultTestLoader, "discover", return_value=failed):
                self.assertNotEqual(run_debug_suite(path), 0)
            passed = unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])
            with mock.patch.object(unittest.defaultTestLoader, "discover", return_value=passed):
                self.assertEqual(run_debug_suite(path), 0)

    def test_debug_suite_runner_requires_a_real_pass_when_cases_are_skipped(self):
        class Skipped(unittest.TestCase):
            @unittest.skip("platform unavailable")
            def test_skip(self):
                self.fail("unreachable")

        class Passed(unittest.TestCase):
            def test_pass(self):
                self.assertTrue(True)

        class ExpectedFailure(unittest.TestCase):
            @unittest.expectedFailure
            def test_expected_failure(self):
                self.fail("known failure")

        path = Path("test_debug_sample.py")
        cases = (
            ([Skipped], 2),
            ([ExpectedFailure], 2),
            ([Skipped, Passed], 0),
        )
        with mock.patch.object(Path, "is_file", return_value=True):
            for classes, expected in cases:
                with self.subTest(classes=classes):
                    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(
                        test_class) for test_class in classes)
                    with mock.patch.object(unittest.defaultTestLoader, "discover",
                                           return_value=suite):
                        self.assertEqual(run_debug_suite(path), expected)


def run_debug_suite(path: Path) -> int:
    """Run an entire named suite, rejecting missing and empty collections."""
    if not path.is_file():
        print(f"missing debug suite: {path}", file=sys.stderr)
        return 2
    suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name)
    if suite.countTestCases() == 0:
        print(f"zero debug tests collected: {path}", file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    passed = (result.testsRun - len(result.skipped) - len(result.failures)
              - len(result.errors) - len(result.expectedFailures)
              - len(result.unexpectedSuccesses))
    if passed <= 0:
        print(f"no passing debug tests: {path}", file=sys.stderr)
        return 2
    return 0

class GateCommandTest(unittest.TestCase):
    """A gate that reads its command from tech-stack.md needs that command to exist.

    Issue #507: `tdd` Phase 5 and `refactor` Phase 2/6 instructed "run the
    coverage command from tech-stack.md", and tech-stack.md contained the word
    "coverage" zero times.  Both skills forbid guessing the command, so every
    run reached the phase, found nothing to run, and passed through on a gap.
    A BLOCK gate that cannot execute is worse than an absent one: it reads as
    satisfied in every lane, which is the same failure shape as #501's suites
    that ran on nothing and #506's assertion that agreed with the bug.

    Enforced from THIS repo's own tech-stack.md, which is correct even though
    the skills ship to other projects: the file is project state, so this
    asserts that codeArbiter satisfies the contract its own gates impose.
    """

    # token -> proof tech-stack.md DEFINES it, not merely discusses it. This map
    # is checked in BOTH directions below: a token demanded by gate prose with no
    # entry here fails, and an entry here with no demander fails. A one-directional
    # map is how a guard rots into decoration - the first cut of this test carried
    # a `typecheck` entry that matched no prose and therefore asserted nothing,
    # while the live `test` demander was absent from the map entirely.
    DEFINITIONS = {
        # `coverage` is the only entry backed by RESOLUTION as well as text:
        # test_every_npm_script_named_by_tech_stack_actually_exists proves the
        # named script exists in the named manifest. The other two are text
        # patterns, and that asymmetry is deliberate rather than an oversight -
        # neither names an npm script there is anything to resolve against.
        "coverage": re.compile(r"(?m)^\s*npm\b.*\brun coverage\b"),
        # Structural, and checked in Python rather than by regex - see
        # _section_has_executable_line. A 90-character pattern here grew three
        # false-failure modes (`python3`, a backtick inside a comment, a
        # ```bash fence) while protecting the one token that needs it least: a
        # missing test command is loud, because every lane runs it. A guard that
        # fires falsely on a legitimate edit teaches people to weaken the guard.
        "test": None,
        # `dependency-reviewer` reads this one. It was found by the
        # no-dead-entry check below on the first run, which is the point of
        # checking both directions - a one-way map had no way to notice.
        "audit": re.compile(r"npm audit\b[^\n]*--audit-level=high"),
    }

    DEMAND = re.compile(
        r"\b([a-z][a-z-]*)(?: command from `tech-stack\.md`|"
        r", coverage, and lint\s+commands in `[^`]*tech-stack\.md`)")

    # `site/` is a tested TypeScript tree with no coverage command (issue #514).
    # Named here so the gap is a reviewed decision rather than a scoping accident,
    # and asserted to be a real tree below - a stale exemption must fail, not
    # silently widen the hole it was cut for.
    # Empty since #514 / DECISION-0032 put `site/` inside the gate. An entry
    # here is a tested tree whose coverage gate cannot run, so it must cite the
    # decision that put it there - not an issue number, which reads as "someone
    # will get to it" and outlives everyone who would.
    COVERAGE_EXEMPT: frozenset[str] = frozenset()

    @staticmethod
    def _section(text, heading):
        """The body of one `## <heading>` section, stopping at the next H2."""
        found = re.search(rf"(?ms)^## {re.escape(heading)}\b(.*?)(?=^## |\Z)", text)
        return found.group(1) if found else ""

    @staticmethod
    def _section_has_executable_line(section):
        """A fenced block containing something that would actually run.

        Blank lines, comments and a bare `:` do not count - replacing the whole
        section body with `:` was a live evasion. Deliberately not a regex: the
        regex version could not tell `python` from `python3`, tripped on a
        backtick inside a comment, and required the fence be tagged exactly
        ```sh. All three were false failures on legitimate edits.
        """
        for fence in re.findall(r"(?ms)^```[a-z]*\n(.*?)^```", section):
            for line in fence.splitlines():
                stripped = line.strip()
                if stripped and stripped != ":" and not stripped.startswith("#"):
                    return True
        return False

    def _defines(self, token, tech_stack):
        """Does tech-stack.md define `token`? Regex where one fits, structure where not."""
        if token in ("test", "audit"):
            from project_knowledge import active_records
            records = active_records("tech-stack")
            if records is not None:
                if token == "audit":
                    return any(record.get("type") == "command"
                               and record["command"]["argv"][0] == "npm"
                               and "audit" in record["command"]["argv"]
                               and "--audit-level=high" in record["command"]["argv"]
                               for record in records)
                return any(record.get("type") == "command"
                           and record["command"]["purpose"] == "test"
                           and record["command"]["argv"][0] != ":"
                           for record in records)
        proof = self.DEFINITIONS[token]
        if proof is not None:
            return proof.search(tech_stack) is not None
        return self._section_has_executable_line(self._section(tech_stack, token.capitalize()))

    def _gate_docs(self):
        """Skills AND agents. `coverage-auditor` reads the same command a skill does."""
        root = REPO_ROOT / "plugins" / "ca"
        return sorted([*root.glob("skills/*/SKILL.md"), *root.glob("agents/*.md")])

    def _demanded(self):
        found: dict[str, set[str]] = {}
        for path in self._gate_docs():
            label = path.parent.name if path.name == "SKILL.md" else path.stem
            for token in self.DEMAND.findall(path.read_text(encoding="utf-8")):
                found.setdefault(token, set()).add(label)
        return found

    def test_every_gate_command_read_from_tech_stack_is_defined_there(self):
        from project_knowledge import context_text
        tech_stack = context_text("tech-stack", commands_only=True)
        missing = []
        for token, who in sorted(self._demanded().items()):
            names = ", ".join(sorted(who))
            if token not in self.DEFINITIONS:
                missing.append(
                    f"{token}: demanded by {names}, but this test has no definition "
                    f"check for it - add one to DEFINITIONS rather than leaving it unguarded")
            elif not self._defines(token, tech_stack):
                missing.append(
                    f"{token}: demanded by {names}, but .codearbiter/tech-stack.md "
                    f"defines no such command")
        self.assertEqual(
            missing, [],
            "a gate cannot run a command its tech-stack.md never defines: " + "; ".join(missing))

    def test_no_definition_check_is_dead(self):
        """An entry matching no prose asserts nothing while looking like protection."""
        dead = sorted(set(self.DEFINITIONS) - set(self._demanded()))
        self.assertEqual(
            dead, [],
            "these DEFINITIONS entries have no demander, so they guard nothing - either "
            "the prose was reworded (fix DEMAND) or the entry is stale (delete it): "
            + ", ".join(dead))

    # `--prefix X` and `--prefix=X` are both valid, and `run` may precede or
    # follow the flag. The first cut matched only `npm --prefix X run Y`, so
    # `npm run coverage --prefix plugins/ca/tools` - a working invocation -
    # parsed to nothing and the check passed vacuously.
    NPM_LINE = re.compile(r"(?m)^\s*npm\b[^\n]*")
    NPM_PREFIX = re.compile(r"--prefix[= ]\s*(\S+)")
    NPM_RUN = re.compile(r"\brun\s+([\w:-]+)")

    def _npm_invocations(self, tech_stack):
        """Every `(prefix, script)` tech-stack.md names, in any argument order."""
        found = set()
        for line in self.NPM_LINE.findall(tech_stack):
            prefix = self.NPM_PREFIX.search(line)
            script = self.NPM_RUN.search(line)
            if prefix and script:
                found.add((prefix.group(1).rstrip("/"), script.group(1)))
        return found

    def test_every_npm_script_named_by_tech_stack_actually_exists(self):
        """The command must RESOLVE, not merely appear.

        Checking that tech-stack.md mentions `npm --prefix X run Y` proves only
        that the prose is self-consistent. Deleting `Y` from `X/package.json`
        leaves the gate pointing at nothing while every text assertion still
        passes - #507 reachable straight through the fix for #507.
        """
        from project_knowledge import context_text
        tech_stack = context_text("tech-stack", commands_only=True)
        pairs = self._npm_invocations(tech_stack)
        # Non-vacuity, and scoped to `coverage` specifically. A bare `assertTrue(pairs)`
        # is satisfied by the unrelated `build` and `typecheck` invocations in the same
        # file, so every coverage line could be rewritten into a form the parser misses
        # while this still passed - saying less than its message claimed.
        self.assertTrue(
            {prefix for prefix, script in pairs if script == "coverage"},
            "no `npm ... run coverage` invocation parsed out of tech-stack.md; either the "
            "file stopped naming one or the parser drifted off its phrasing")
        broken = []
        for prefix, script in sorted(pairs):
            manifest = REPO_ROOT / prefix / "package.json"
            if not manifest.exists():
                broken.append(f"{prefix}/package.json does not exist (named for `run {script}`)")
                continue
            scripts = json.loads(manifest.read_text(encoding="utf-8")).get("scripts", {})
            if script not in scripts:
                broken.append(f"{prefix}/package.json defines no `{script}` script")
        self.assertEqual(
            broken, [],
            "tech-stack.md names npm scripts that do not exist: " + "; ".join(broken))

    def _tested_trees(self, root=REPO_ROOT):
        """Every tree in the repo that runs tests, keyed off `test`, NOT off `coverage`.

        Keying off `coverage` derived the obligation from the very thing being
        enforced: deleting a tree's `coverage` script deleted the requirement to
        document it, so a tree could drop out of the gate silently. Keying off
        `test` states the actual rule - a tree that runs tests owes a coverage
        command - and cannot be satisfied by removing the subject.

        Repo-wide, not `plugins/*/tools`: `site/` is a tested TypeScript tree too,
        and a completeness check scoped past a quarter of the filesystem it claims
        to derive from is not complete.
        """
        trees = {}
        for manifest in sorted(root.rglob("package.json")):
            relative = manifest.relative_to(root).as_posix()
            if "node_modules" in relative or ".claude/worktrees/" in relative:
                continue
            try:
                scripts = json.loads(manifest.read_text(encoding="utf-8")).get("scripts", {})
            except json.JSONDecodeError:
                continue
            if "test" in scripts:
                trees[manifest.parent.relative_to(root).as_posix()] = scripts
        return trees

    def test_every_tested_tree_has_its_coverage_command_documented(self):
        """Completeness, driven by the filesystem rather than by the prose."""
        from project_knowledge import context_text
        tech_stack = context_text("tech-stack", commands_only=True)
        documented = {prefix for prefix, script in self._npm_invocations(tech_stack) if script == "coverage"}
        undocumented = [
            tree for tree in sorted(self._tested_trees())
            if tree not in documented and tree not in self.COVERAGE_EXEMPT
        ]
        self.assertEqual(
            undocumented, [],
            "these trees run tests but tech-stack.md names no coverage command for them, so "
            "tdd Phase 5 and refactor Phase 2/6 cannot run there: " + ", ".join(undocumented))

    def test_no_tracked_source_file_contains_a_raw_nul_byte(self):
        """Issue #536: a raw NUL makes ripgrep treat a source file as BINARY.

        `farm.ts` carried one inside `parts.join("<NUL>")` — written as the
        literal character instead of the `\\0` escape. It behaved correctly, and
        git diffed it normally (git's binary sniff reads only the first 8000
        bytes and the NUL sat well past that), so nothing caught it. But every
        content search across the repo silently skipped the largest source file
        in it, returning "binary file matches" instead of results.

        A search tool that quietly excludes a file is worse than one that errors:
        the answer looks complete. Cheap to prevent, invisible once reintroduced.
        """
        # Driven from `git ls-files`, not an rglob: the claim is about TRACKED
        # sources, and a filesystem walk also picks up gitignored build output —
        # an untracked `site/coverage/` was present the first time this ran. A
        # generated artifact carrying a NUL would then fail this test with a
        # message blaming a source file, which is a worse failure than the one it
        # exists to catch.
        #
        # EVERY tracked file, with no pathspec. A first cut listed five trees and
        # left 335 tracked files of the same extensions unscanned — `.codearbiter/`,
        # `docs/`, the workflows themselves — while the failure message claimed
        # "tracked source files" without qualification. A NUL breaks ripgrep
        # wherever it lands, so the scope should match the claim rather than the
        # other way round. The extension allowlist below is what keeps genuinely
        # binary files out.
        listed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=REPO_ROOT, capture_output=True, timeout=120,
        )
        self.assertEqual(listed.returncode, 0, "git ls-files failed, so nothing was scanned")
        offenders = []
        scanned = 0
        for entry in listed.stdout.split(b"\0"):
            if not entry:
                continue
            rel = entry.decode("utf-8", "surrogateescape")
            if not rel.endswith((".ts", ".js", ".mjs", ".py", ".md", ".json", ".yml", ".sh")):
                continue
            path = REPO_ROOT / rel
            try:
                content = path.read_bytes()
            except OSError:
                continue
            scanned += 1
            if b"\x00" in content:
                offenders.append(rel)

        # A pathspec that matches nothing passes this test vacuously forever. The
        # repo has hundreds of files under those roots; 100 is a floor no real
        # state falls below and a typo'd pathspec cannot clear.
        # `git ls-files` exits 0 on a pathspec that matches NOTHING, so the
        # returncode check above cannot catch a typo — measured. This floor is
        # what actually does the work.
        self.assertGreater(
            scanned, 500,
            f"only {scanned} tracked files were scanned - the pathspec matched almost "
            "nothing, so a clean result here proves nothing")
        self.assertEqual(
            sorted(offenders), [],
            "these tracked source files contain a raw NUL byte, so ripgrep treats them as "
            "binary and skips them in every content search - use the \\0 escape instead: "
            + ", ".join(sorted(offenders)),
        )

    def test_no_coverage_exemption_is_stale(self):
        """An exemption for a tree that no longer exists silently widens the hole."""
        trees = set(self._tested_trees())
        stale = sorted(self.COVERAGE_EXEMPT - trees)
        self.assertEqual(
            stale, [],
            "these COVERAGE_EXEMPT entries name no tested tree, so they exempt nothing and "
            "hide the next one that matches the name: " + ", ".join(stale))

    def test_tested_trees_ignores_a_linked_worktree(self):
        """Issue #676: a worktree is a second checkout of the SAME repo, not a
        separate project. `_tested_trees()` walked `REPO_ROOT.rglob("package.json")`
        excluding only `node_modules`, so a linked worktree under
        `.claude/worktrees/` got double-counted as untested trees lacking a
        documented coverage command - a green suite that depends on the
        developer's local worktree state.
        """
        # A shared branch name in a contributor checkout collides across runs.
        # Exercise real Git worktree metadata entirely inside this fixture.
        with tempfile.TemporaryDirectory(prefix="tested-trees-") as folder:
            root = Path(folder).resolve()
            manifest = root / "site" / "package.json"
            manifest.parent.mkdir()
            manifest.write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
            env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR", "ComSpec", "PATHEXT",
                                                      "TMP", "TEMP", "TMPDIR") if key in os.environ}
            env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

            def git(*args):
                subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, env=env)

            git("init", "--quiet")
            git("add", "--", "site/package.json")
            git("-c", "user.name=Coverage fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "--quiet", "-m", "Add tested package")
            worktree = root / ".claude" / "worktrees" / "linked"
            git("worktree", "add", "--quiet", "--detach", str(worktree), "HEAD")
            self.assertTrue((worktree / ".git").is_file())
            self.assertEqual((worktree / "site" / "package.json").read_bytes(), manifest.read_bytes())
            self.assertEqual(self._tested_trees(root), {"site": {"test": "node --test"}})


class SiteCoverageEvidenceTest(unittest.TestCase):
    def _job(self):
        return workflow_jobs(DOCS_WORKFLOW.read_text(encoding="utf-8"))["site-check"]

    def _script(self, step_id):
        match = re.search(
            rf"(?m)^        id: {step_id}\n        shell: python\n        run: \|\n"
            r"(?P<body>(?:          [^\n]*\n)+)", self._job(),
        )
        self.assertIsNotNone(match, f"missing executable {step_id} step")
        return "\n".join(line[10:] for line in match.group("body").splitlines())

    def _execute(self, script, site, temp):
        import contextlib
        import io
        previous = Path.cwd()
        try:
            os.chdir(site)
            with mock.patch.dict(os.environ, {"RUNNER_TEMP": str(temp),
                                             "GITHUB_SHA": "a" * 40,
                                             "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
                                             "RUNNER_OS": "Linux"}), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch("subprocess.check_output", side_effect=lambda args, **kw:
                               "v22.19.0\n" if args[0] == "node" else "a" * 40 + "\n"):
                exec(compile(script, "docs.yml", "exec"), {})
        finally:
            os.chdir(previous)

    def _fixture(self, root):
        site, temp = root / "site", root / "runner-temp"
        site.mkdir()
        temp.mkdir()
        for relative in ("scripts/model.ts", "scripts/model.test.ts", "test/render.test.ts",
                         "package.json", "package-lock.json", "vitest.config.ts"):
            path = site / relative
            path.parent.mkdir(exist_ok=True)
            path.write_text(relative, encoding="utf-8")
        return site, temp

    def _report(self, site):
        report = site / "coverage/coverage-summary.json"
        report.parent.mkdir(exist_ok=True)
        totals = {metric: {"total": 100, "covered": 75, "skipped": 0, "pct": 75}
                  for metric in ("lines", "branches", "functions", "statements")}
        report.write_text(json.dumps({"total": totals}), encoding="utf-8")
        return totals

    def test_existing_suite_runs_once_with_coverage_and_retains_its_report(self):
        job = self._job()
        self.assertEqual(re.findall(r"(?m)^ +(?:run: )?(npm (?:test|run coverage))$", job),
                         ["npm run coverage"])
        coverage = docs_coverage_step_index(job)
        self.assertGreaterEqual(coverage, 0, "original Docs coverage invocation is missing or changed")
        scripts = json.loads((REPO_ROOT / "site/package.json").read_text(encoding="utf-8"))["scripts"]
        self.assertEqual(scripts["coverage"].replace("vitest run --coverage", "vitest run"), scripts["test"])
        self.assertEqual(scripts["precoverage"], scripts["pretest"])
        config = (REPO_ROOT / "site/vitest.config.ts").read_text(encoding="utf-8")
        self.assertRegex(config, r'reporter:\s*\[[^\]]*"json-summary"')
        self.assertIn('include: ["scripts/**/*.ts"]', config)
        self.assertIn('exclude: ["scripts/**/*.test.ts"]', config)
        self.assertNotRegex(config, r"(?m)^\s*thresholds:")
        self.assertLess(job[:job.index("id: coverage-source")].count("\n"), coverage)
        self.assertLess(coverage, job[:job.index("id: coverage-summary")].count("\n"))
        artifact = next((step for step in job.split("\n      - ")
                         if "name: site-coverage-${{ github.sha }}" in step), "")
        self.assertIn("uses: actions/upload-artifact@", artifact)
        self.assertIn("if: ${{ !cancelled() }}", artifact)
        self.assertIn("path: ${{ runner.temp }}/site-coverage", artifact)
        self.assertIn("retention-days: 5", artifact)

    def test_retained_totals_are_bound_to_actual_inputs_and_report_bytes(self):
        import hashlib
        with tempfile.TemporaryDirectory() as raw:
            site, temp = self._fixture(Path(raw))
            self._execute(self._script("coverage-source"), site, temp)
            totals = self._report(site)
            self._execute(self._script("coverage-summary"), site, temp)
            evidence = temp / "site-coverage"
            source = json.loads((evidence / "source.json").read_text(encoding="utf-8"))
            self.assertEqual(source["checkout_sha"], "a" * 40)
            self.assertEqual(source["runner_os"], "Linux")
            self.assertEqual(source["inputs"]["scripts/model.ts"],
                             hashlib.sha256(b"scripts/model.ts").hexdigest())
            self.assertEqual(source["totals"], totals)
            self.assertEqual(source["coverage_summary_sha256"],
                             hashlib.sha256((evidence / "coverage-summary.json").read_bytes()).hexdigest())
            self.assertEqual((evidence / "coverage-summary.json").read_bytes(),
                             (site / "coverage/coverage-summary.json").read_bytes())

    def test_missing_or_nonnumeric_required_metric_cannot_be_published_as_complete(self):
        for invalid in ("missing-report", "missing-branches", "nonnumeric-branches"):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as raw:
                site, temp = self._fixture(Path(raw))
                self._execute(self._script("coverage-source"), site, temp)
                totals = self._report(site)
                report = site / "coverage/coverage-summary.json"
                if invalid == "missing-report":
                    report.unlink()
                else:
                    if invalid == "missing-branches":
                        del totals["branches"]
                    else:
                        totals["branches"]["pct"] = "Unknown"
                    report.write_text(json.dumps({"total": totals}), encoding="utf-8")
                with self.assertRaises((SystemExit, FileNotFoundError)):
                    self._execute(self._script("coverage-summary"), site, temp)
                self.assertFalse((temp / "site-coverage/coverage-summary.json").exists())

    def test_python_bytecode_cache_is_not_a_coverage_input(self):
        import py_compile
        with tempfile.TemporaryDirectory() as raw:
            site, temp = self._fixture(Path(raw))
            helper = site / "scripts/helper.py"
            helper.write_text("value = 1\n", encoding="utf-8")
            self._execute(self._script("coverage-source"), site, temp)
            cache = Path(py_compile.compile(str(helper), doraise=True))
            self.assertTrue(cache.is_file())
            totals = self._report(site)
            self._execute(self._script("coverage-summary"), site, temp)
            source = json.loads((temp / "site-coverage/source.json").read_text(encoding="utf-8"))
            self.assertIn("scripts/helper.py", source["inputs"])
            self.assertNotIn(cache.relative_to(site).as_posix(), source["inputs"])
            self.assertEqual(source["totals"], totals)

    def test_changed_added_or_removed_measured_input_invalidates_source_binding(self):
        for change in ("edit", "add", "remove", "add-cache-source"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as raw:
                site, temp = self._fixture(Path(raw))
                self._execute(self._script("coverage-source"), site, temp)
                self._report(site)
                if change == "remove":
                    (site / "scripts/model.ts").unlink()
                elif change == "add-cache-source":
                    cache = site / "scripts/__pycache__"
                    cache.mkdir()
                    (cache / "new.ts").write_text("changed", encoding="utf-8")
                else:
                    (site / "scripts" / ("new.ts" if change == "add" else "model.ts")).write_text(
                        "changed", encoding="utf-8")
                with self.assertRaisesRegex(SystemExit, "coverage inputs changed"):
                    self._execute(self._script("coverage-summary"), site, temp)
                self.assertFalse((temp / "site-coverage/coverage-summary.json").exists())


class SiteBrowserDependencyContractTest(unittest.TestCase):
    """AC-01/05/06: reviewed browser tooling, local compute and proof boundaries."""

    def test_browser_source_states_runner_chrome_evidence_boundary(self):
        source = (REPO_ROOT / "site/test/browser/publication.spec.ts").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?i)pinned\s+Chromium(?:\s+runtime)?")
        for boundary in ("Chrome-only", "already-built site on loopback",
                         "GitHub runner image", "No exact hosted Chrome version"):
            self.assertIn(boundary, source)
        self.assertRegex(source, r"(?i)runner-(?:provided|maintained) Chrome")

    def test_browser_dependency_graph_is_exact_and_registry_bound(self):
        manifest = json.loads((REPO_ROOT / "site/package.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["devDependencies"].get("@playwright/test"), "1.63.0")
        lock = json.loads((REPO_ROOT / "site/package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["packages"][""]["devDependencies"]["@playwright/test"], "1.63.0")
        for name, dependency in (("@playwright/test", "playwright"),
                                 ("playwright", "playwright-core"),
                                 ("playwright-core", None)):
            with self.subTest(package=name):
                package = lock["packages"].get(f"node_modules/{name}")
                self.assertIsNotNone(package, f"missing reviewed package: {name}")
                self.assertEqual(package["version"], "1.63.0")
                self.assertEqual(package["license"], "Apache-2.0")
                self.assertTrue(package["dev"])
                self.assertTrue(package["resolved"].startswith("https://registry.npmjs.org/"))
                self.assertRegex(package["integrity"], r"^sha512-[A-Za-z0-9+/]+={0,2}$")
                self.assertFalse(package.get("hasInstallScript", False))
                self.assertEqual(package.get("dependencies", {}),
                                 {dependency: "1.63.0"} if dependency else {})

    def test_browser_configuration_uses_owned_production_loopback_and_installed_chrome(self):
        path = REPO_ROOT / "site/playwright.config.ts"
        self.assertTrue(path.is_file(), "missing production-browser configuration")
        config = path.read_text(encoding="utf-8")
        self.assertIn('testDir: "./test/browser"', config)
        self.assertIn('baseURL: "http://127.0.0.1:4322"', config)
        self.assertIn('command: "npm run preview -- --host 127.0.0.1 --port 4322"', config)
        self.assertIn('url: "http://127.0.0.1:4322"', config)
        self.assertIn("reuseExistingServer: false", config)
        self.assertEqual(re.findall(r'browserName:\s*"([^"]+)"', config), ["chromium"])
        self.assertIn('process.env.GITHUB_ACTIONS === "true"', config)
        self.assertRegex(config, r'(?m)^      channel: "chrome",$')
        self.assertIn('trace: hostedCI ? "retain-on-failure" : "off"', config)
        self.assertNotRegex(config, r"(?:exec|spawn|install)\s*\(")
        for boundary in ("already-built production output", "Chrome-only",
                         "GitHub runner image", "npm lockfile does not authenticate browser bytes",
                         "No browser download", "installed Chrome", "No exact hosted Chrome version"):
            self.assertIn(boundary, config)


class SiteBrowserPublicationWorkflowTest(unittest.TestCase):
    """AC-05/06: the browser verdict blocks publication without local setup or PR writes."""

    # These roles grant no general command/condition exception. Match the
    # reviewed complete step before projecting the single original browser run.
    _PROGRAM_ROLES = {'Identify program qualification mode': '      - name: Identify program qualification mode\n'
                                            '        id: program-mode\n'
                                            '        run: echo "active=${{ '
                                            "hashFiles('.github/integration-candidate.json') != '' "
                                            '}}" >> "$GITHUB_OUTPUT"',
     'Browser publication gate': '      - name: Browser publication gate\n'
                                 '        id: browser-gate\n'
                                 '        env:\n'
                                 '          DOCS_PROGRAM_OBSERVE: ${{ '
                                 "steps.program-mode.outputs.active == 'true' && github.event_name == "
                                 "'push' && "
                                 'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                 'github.ref) }}\n'
                                 '        run: |\n'
                                 '          if [ "$DOCS_PROGRAM_OBSERVE" = true ]; then\n'
                                 '            python -B '
                                 '../.github/scripts/site_playwright_observation.py observe --repo .. '
                                 '\\\n'
                                 '              --browser-binary /opt/google/chrome/chrome \\\n'
                                 '              --output "$RUNNER_TEMP/docs-browser-observation.json"\n'
                                 '          else\n'
                                 '            npm run test:browser\n'
                                 '          fi',
     'Emit Docs qualification report': '      - name: Emit Docs qualification report\n'
                                       '        id: docs-report\n'
                                       "        if: steps.program-mode.outputs.active == 'true' && "
                                       "github.event_name == 'push' && "
                                       'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                       'github.ref)\n'
                                       '        env:\n'
                                       '          GH_TOKEN: ${{ github.token }}\n'
                                       '        run: >-\n'
                                       '          python -B '
                                       '../.github/scripts/site_playwright_observation.py emit --repo '
                                       '..\n'
                                       '          --observation '
                                       '"$RUNNER_TEMP/docs-browser-observation.json"\n'
                                       '          --output "$RUNNER_TEMP/docs-qualification.json"',
     'Upload Docs qualification report': '      - name: Upload Docs qualification report\n'
                                         "        if: steps.docs-report.outcome == 'success'\n"
                                         '        uses: '
                                         'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n'
                                         '        with:\n'
                                         '          name: major-docs-qualification-${{ '
                                         'steps.docs-report.outputs.job_id }}\n'
                                         '          path: ${{ runner.temp }}/docs-qualification.json\n'
                                         '          if-no-files-found: error\n'
                                         '          retention-days: 14\n'
                                         '          overwrite: false',
     'Retain Docs qualification diagnostics': '      - name: Retain Docs qualification diagnostics\n'
                                               '        if: ${{ !cancelled() && '
                                               "steps.browser-gate.outcome == 'success' && "
                                               "steps.program-mode.outputs.active == 'true' && "
                                               "github.event_name == 'push' && "
                                               'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                               'github.ref) }}\n'
                                               '        uses: '
                                               'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n'
                                               '        with:\n'
                                               '          name: site-qualification-diagnostics\n'
                                               '          path: |\n'
                                               '            ${{ runner.temp '
                                               '}}/docs-browser-observation.json\n'
                                               '            ${{ runner.temp '
                                               '}}/docs-qualification.json.refusal.json\n'
                                               '          if-no-files-found: error\n'
                                               '          retention-days: 5\n'
                                               '          overwrite: false'}
    _COMPONENT_ROLES = {'Validate component capture contract': '      - name: Validate component capture contract\n'
                                            '        run: python -B '
                                            '../.github/scripts/test_site_component_observation.py',
     'Prepare original component source-test inputs': '      - name: Prepare original component source-test '
                                                      'inputs\n'
                                                      '        id: component-source\n'
                                                      '        if: steps.program-mode.outputs.active == '
                                                      "'true' && github.event_name == 'push' && "
                                                      'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                                      'github.ref)\n'
                                                      '        run: >-\n'
                                                      '          python -B '
                                                      '../.github/scripts/site_component_observation.py '
                                                      'prepare-source --repo ..\n'
                                                      '          --output '
                                                      '"$RUNNER_TEMP/component-source-inputs"',
     'Browser component acceptance': '      - name: Browser component acceptance\n'
                                     '        id: component-gate\n'
                                     '        env:\n'
                                     '          COMPONENT_PROGRAM_OBSERVE: ${{ '
                                     "steps.program-mode.outputs.active == 'true' && github.event_name == "
                                     "'push' && "
                                     'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                     'github.ref) }}\n'
                                     '        run: |\n'
                                     '          if [ "$COMPONENT_PROGRAM_OBSERVE" = true ]; then\n'
                                     '            python -B '
                                     '../.github/scripts/site_component_observation.py observe --repo .. '
                                     '\\\n'
                                     '              --source-payload "$RUNNER_TEMP/component-source-inputs" '
                                     '\\\n'
                                     '              --browser-binary /opt/google/chrome/chrome \\\n'
                                     '              --output "$RUNNER_TEMP/component-observation.json"\n'
                                     '          else\n'
                                     '            npm run test:components\n'
                                     '          fi',
     'Upload original component source-test inputs': '      - name: Upload original component source-test '
                                                     'inputs\n'
                                                     '        if: steps.component-source.outcome == '
                                                     "'success' && steps.component-gate.outcome == "
                                                     "'success' && steps.program-mode.outputs.active == "
                                                     "'true' && github.event_name == 'push' && "
                                                     'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                                     'github.ref)\n'
                                                     '        uses: '
                                                     'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n'
                                                     '        with:\n'
                                                     '          name: major-source-inputs-site-components\n'
                                                     '          path: ${{ runner.temp '
                                                     '}}/component-source-inputs/\n'
                                                     '          include-hidden-files: true\n'
                                                     '          if-no-files-found: error\n'
                                                     '          retention-days: 14\n'
                                                     '          overwrite: false',
     'Emit component source-test qualification report': '      - name: Emit component source-test '
                                                        'qualification report\n'
                                                        '        id: component-report\n'
                                                        '        if: steps.component-source.outcome == '
                                                        "'success' && steps.component-gate.outcome == "
                                                        "'success' && steps.program-mode.outputs.active == "
                                                        "'true' && github.event_name == 'push' && "
                                                        'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                                        'github.ref)\n'
                                                        '        env:\n'
                                                        '          GH_TOKEN: ${{ github.token }}\n'
                                                        '        run: >-\n'
                                                        '          python -B '
                                                        '../.github/scripts/site_component_observation.py '
                                                        'emit --repo ..\n'
                                                        '          --observation '
                                                        '"$RUNNER_TEMP/component-observation.json"\n'
                                                        '          --output '
                                                        '"$RUNNER_TEMP/component-qualification.json"',
     'Upload component source-test qualification report': '      - name: Upload component source-test '
                                                          'qualification report\n'
                                                          '        if: steps.component-report.outcome == '
                                                          "'success' && steps.program-mode.outputs.active "
                                                          "== 'true' && github.event_name == 'push' && "
                                                          'contains(fromJSON(\'["refs/heads/main","refs/heads/major/state-contracts"]\'), '
                                                          'github.ref)\n'
                                                          '        uses: '
                                                          'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n'
                                                          '        with:\n'
                                                          '          name: '
                                                          'major-docs-component-qualification-${{ '
                                                          'steps.component-report.outputs.job_id }}\n'
                                                          '          path: ${{ runner.temp '
                                                          '}}/component-qualification.json\n'
                                                          '          if-no-files-found: error\n'
                                                          '          retention-days: 14\n'
                                                          '          overwrite: false'}
    _PROGRAM_ROLES = {**_PROGRAM_ROLES, **_COMPONENT_ROLES}
    _SETUP_ROLES = ['      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n'
     '        with:\n'
     '          submodules: recursive\n'
     '          fetch-depth: 0\n'
     '          persist-credentials: false',
     '      - uses: actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1\n'
     '        with:\n'
     '          node-version: 22.23.4\n'
     '          cache: npm\n'
     '          cache-dependency-path: site/package-lock.json',
     '      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0\n'
     '        with:\n'
     '          python-version: "3.14"']
    _QUALIFIED_BUILD_IF = "    if: github.event_name != 'workflow_dispatch' || inputs.qualified_core_run_id == ''"
    _ORIGINAL_COMMANDS = ["npm ci", "npm run build", "npm run link-audit",
                          "google-chrome --version", "npm run test:components", "npm run test:browser"]

    _RELEASE_READBACK_NAME = "Read the original release publication observation"
    _RELEASE_READBACK = (
        f"      - name: {_RELEASE_READBACK_NAME}\n"
        "        if: github.event_name == 'workflow_run' && github.ref == 'refs/heads/main'\n"
        "        env:\n"
        "          GH_TOKEN: ${{ github.token }}\n"
        "        run: >-\n"
        "          python -B ../.github/scripts/docs_release_publication.py\n"
        '          --event "$GITHUB_EVENT_PATH" --repo ..\n'
        '          --output "$RUNNER_TEMP/route-publication-observation.json"'
    )
    _RELEASE_OBSERVATION_ENV = (
        "          CODEARBITER_PUBLICATION_OBSERVATION: ${{ runner.temp }}/route-publication-observation.json"
    )
    _RELEASE_BUILD_COMMENT = " # prebuild regenerates the reference from plugins/ca/**"

    def _assert_release_readback(self, job: str, consumer: str, run: str, prerequisite: str) -> None:
        from test_hook_ci_partition import step_blocks

        roles = SiteBrowserPublicationWorkflowTest
        header = job.split("    steps:\n", 1)[0]
        self.assertEqual(re.findall(r"(?m)^    defaults:\n(?:      [^\n]+\n|        [^\n]+\n)+", header),
                         ["    defaults:\n      run:\n        working-directory: site\n"])
        steps = step_blocks(job)
        publications = [i for i, step in enumerate(steps)
                        if step.startswith(f"      - name: {roles._RELEASE_READBACK_NAME}\n")]
        consumers = [i for i, step in enumerate(steps) if step.startswith(f"      - name: {consumer}\n")]
        self.assertEqual(len(publications), 1, "expected one original release observation reader")
        self.assertEqual(len(consumers), 1, "expected one publication observation consumer")
        read_index, consumer_index = publications[0], consumers[0]
        self.assertGreater(read_index, 0, "readback must follow the existing prerequisite")
        self.assertEqual(steps[read_index - 1].splitlines()[0], f"      - name: {prerequisite}")
        self.assertEqual(consumer_index, read_index + 1, "only the immediately following command consumes the observation")
        self.assertEqual(steps[read_index].rstrip(), roles._RELEASE_READBACK, "closed original release observation role differs")
        expected_consumer = (
            f"      - name: {consumer}\n"
            f"        run: {run}\n"
            "        env:\n"
            f"{roles._RELEASE_OBSERVATION_ENV}"
        )
        consumer_step = steps[consumer_index].rstrip()
        if consumer == "Build":
            consumer_step = consumer_step.replace(roles._RELEASE_BUILD_COMMENT, "", 1)
        self.assertEqual(consumer_step, expected_consumer,
                         "publication data belongs to the original tokenless consumer")
        self.assertEqual(re.findall(r"(?m)^[ \t]+CODEARBITER_PUBLICATION_OBSERVATION:.*$", job),
                         [roles._RELEASE_OBSERVATION_ENV], "only the reviewed generator or build receives publication data")

    def _build_commands(self, build: str) -> list[str]:
        from test_hook_ci_partition import step_blocks, command
        commands = []
        for step in step_blocks(build):
            match = re.match(r"      - name: ([^\n]+)\n", step)
            name = match.group(1) if match else None
            if name == self._RELEASE_READBACK_NAME:
                self.assertEqual(step.rstrip(), self._RELEASE_READBACK,
                                 "closed release observation role changed")
                continue
            if name in self._PROGRAM_ROLES:
                self.assertEqual(step.rstrip(), self._PROGRAM_ROLES[name],
                                 "closed Docs role changed")
                if name == "Browser publication gate":
                    commands.append("npm run test:browser")
                elif name == "Browser component acceptance":
                    commands.append("npm run test:components")
                continue
            try:
                run = command(step)
            except ValueError:
                self.fail("unsupported workflow command scalar")
            if run is not None:
                commands.append(run)
        return commands

    def _assert_workflow_authority(self, jobs) -> None:
        readonly = "    permissions:\n      contents: read\n      actions: read\n"
        privileged = "    permissions:\n      contents: read\n      pages: write\n      id-token: write\n"
        for job_id, job in jobs.items():
            if job_id in ("build", "qualified-pages", "site-check"):
                expected = readonly
            elif job_id in ("deploy", "deploy-qualified"):
                expected = privileged
            else:
                expected = ""
            actual = re.findall(r"(?m)^    permissions:\n(?:      [^\n]+\n)+", job)
            self.assertEqual(actual, [expected] if expected else [],
                             "only exact reviewed job roles may declare permissions")
            self.assertNotIn("secrets.", job)
        from test_hook_ci_partition import step_blocks

        roles = SiteBrowserPublicationWorkflowTest
        site_check = jobs["site-check"]
        roles._assert_release_readback(self, site_check, "Generate release applicability", "npm run gen",
                                       "Audit (CVE gate - fail on HIGH)")
        roles._assert_release_readback(self, jobs["build"], "Build", "npm run build", "Install deps")
        checkout, = [step for step in step_blocks(site_check) if "actions/checkout@" in step]
        self.assertEqual(re.findall(r"(?m)^          persist-credentials: (.+)$", checkout), ["false"])
        emit, = [step for step in step_blocks(site_check)
                 if step.startswith("      - name: Emit original Docs source-test qualification\n")]
        self.assertIn("github.event_name == 'push'", emit)
        self.assertIn("success() && steps.docs-source-mode.outputs.active == 'true'", emit)
        self.assertEqual(re.findall(r"(?m)^\s+(?:GH_TOKEN|GITHUB_TOKEN):.*$", site_check),
                         ["          GH_TOKEN: ${{ github.token }}"] * 2,
                         "only the original release reader and source-test emitter may receive a token")
        self.assertEqual(len(re.findall(r"\$\{\{\s*github\.token\s*\}\}", site_check)), 2)
        self.assertIn("        env:\n          GH_TOKEN: ${{ github.token }}\n", emit)
        qualified = jobs["deploy-qualified"]
        self.assertRegex(qualified, r"(?m)^    needs: qualified-pages$")
        self.assertIn("    if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && inputs.qualified_core_run_id != ''\n", qualified)
        self.assertEqual(len(re.findall(r"(?m)^    if:", qualified)), 1)
        self.assertNotRegex(qualified, r"(?m)^\s+(?:- )?(?:run|continue-on-error):")
        self.assertNotIn("checkout@", qualified)
        self.assertEqual(re.findall(r"(?m)^        uses: ([^ #\n]+)", qualified),
                         ["actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346"])

    def _assert_build_control_flow(self, build: str) -> None:
        """Permit only bounded diagnostic uploads to run after a failed browser gate."""
        self._assert_release_readback(build, "Build", "npm run build", "Install deps")
        control = r"(?m)^\s+(?:- )?(?:if|continue-on-error):"
        self.assertNotRegex(build, r"(?m)^\s+(?:- )?continue-on-error:")
        parts = re.split(r"(?m)(?=^      - )", build)
        self.assertEqual(parts[0].count(self._QUALIFIED_BUILD_IF + "\n"), 1,
                         "only explicit qualified dispatch may skip rebuilding")
        self.assertNotRegex(parts[0].replace(self._QUALIFIED_BUILD_IF + "\n", "", 1), control,
                            "no additional job conditional is permitted")
        self.assertEqual(parts[0].count("    outputs:\n      program_candidate: ${{ steps.program-mode.outputs.active }}\n"), 1,
                         "program deployment hold must use its actual mode output")
        diagnostics = {
            "Retain browser review evidence": (
                "${{ !cancelled() }}", "site-browser-evidence",
                "site/.astro/browser-evidence/", 5),
            "Retain browser failure diagnostics": (
                "${{ failure() && steps.browser-gate.outcome == 'failure' }}",
                "site-browser-failures", "site/.astro/playwright/", 3),
        }
        seen = []
        role_seen = []
        setup_seen = []
        names = []
        for step in parts[1:]:
            match = re.match(r"      - name: ([^\n]+)\n", step)
            name = match.group(1) if match else None
            names.append(name)
            if name == self._RELEASE_READBACK_NAME:
                continue  # The release-only role was matched in full above.
            if name in self._PROGRAM_ROLES:
                self.assertEqual(step.rstrip(), self._PROGRAM_ROLES[name],
                                 "closed Docs role changed or gained executable authority")
                role_seen.append(name)
                continue
            if name is None:
                self.assertIn(step.rstrip(), self._SETUP_ROLES, "unknown setup/action role")
                setup_seen.append(step.rstrip())
            else:
                self.assertIn(name, {*diagnostics, "Install deps", "Build", "Link audit",
                    "Record runner Chrome version", "Browser component acceptance", "Upload Pages artifact"},
                    "unknown executable or metadata role")
            if name not in diagnostics:
                self.assertNotRegex(step, control,
                                    "validation and Pages upload must remain success-gated")
                continue
            seen.append(name)
            condition, artifact, path, retention = diagnostics[name]
            expected = (
                f"      - name: {name}\n"
                f"        if: {condition}\n"
                "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n"
                "        with:\n"
                f"          name: {artifact}\n"
                f"          path: {path}\n"
                "          if-no-files-found: ignore\n"
                f"          retention-days: {retention}\n"
            )
            self.assertEqual(step.rstrip(), expected.rstrip(),
                             "diagnostic exceptions may only upload their bounded evidence")
        self.assertCountEqual(role_seen, list(self._PROGRAM_ROLES),
                              "all reviewed program roles must occur exactly once")
        self.assertCountEqual(setup_seen, self._SETUP_ROLES,
                              "all reviewed setup actions must occur exactly once")
        self.assertEqual(re.findall(r"(?m)^\s+(?:GH_TOKEN|GITHUB_TOKEN):.*$", build),
                         ["          GH_TOKEN: ${{ github.token }}"] * 3,
                         "only the exact release reader and two metadata emitters may receive a token")
        self.assertEqual(len(re.findall(r"\$\{\{\s*github\.token\s*\}\}", build)), 3)
        self.assertNotIn("secrets.", build)
        self.assertEqual(self._build_commands(build), self._ORIGINAL_COMMANDS,
                         "new roles cannot add, remove, repeat or suppress an original command")
        self.assertCountEqual(seen, list(diagnostics),
                              "both diagnostic uploads must occur exactly once")
        self.assertLess(names.index("Emit Docs qualification report"),
                        names.index("Retain Docs qualification diagnostics"))
        self.assertLess(names.index("Retain Docs qualification diagnostics"),
                        names.index("Upload Docs qualification report"))
        for name in ("Browser publication gate", "Upload Pages artifact"):
            self.assertEqual(names.count(name), 1, f"missing or duplicate {name}")
        gate = next(step for step in parts[1:]
                    if step.startswith("      - name: Browser publication gate\n"))
        self.assertRegex(gate, r"(?m)^        id: browser-gate$")

    def test_original_pages_artifact_retains_live_proof_for_fourteen_days(self):
        build = workflow_jobs(DOCS_WORKFLOW.read_text(encoding="utf-8"))["build"]
        steps = re.split(r"(?m)(?=^      - )", build)[1:]
        pages, = [step for step in steps if step.startswith("      - name: Upload Pages artifact\n")]
        self.assertEqual(re.findall(r"(?m)^          retention-days: ([^\n]+)$", pages), ["14"],
                         "Original Pages bytes must remain available as long as their qualification report")

    def test_component_suite_is_discovered_and_success_gates_pages_upload(self):
        scripts = json.loads((REPO_ROOT / "site/package.json").read_text(encoding="utf-8"))["scripts"]
        self.assertEqual(scripts.get("test:components"),
                         "playwright test --config=playwright.components.config.ts",
                         "component specs are outside the production browser testDir")
        config = (REPO_ROOT / "site/playwright.components.config.ts").read_text(encoding="utf-8")
        self.assertRegex(config, r"testDir:\s*['\"]\./test/components['\"]")
        self.assertRegex(config, r"channel:\s*['\"]chrome['\"]")
        build = re.sub(r"(?m)\s+#.*$", "", workflow_jobs(
            DOCS_WORKFLOW.read_text(encoding="utf-8"))["build"])

        def assert_lane(candidate):
            self._assert_build_control_flow(candidate)
            steps = re.split(r"(?m)(?=^      - )", candidate)[1:]
            selected = [step for step in steps
                        if step.startswith("      - name: Browser component acceptance\n")]
            self.assertEqual(len(selected), 1, "component suite must execute exactly once")
            self.assertEqual(selected[0].rstrip(), self._PROGRAM_ROLES["Browser component acceptance"])

            self.assertLess(candidate.index("run: google-chrome --version"),
                            candidate.index("      - name: Browser component acceptance\n"))
            self.assertLess(candidate.index("      - name: Browser component acceptance\n"),
                            candidate.index("uses: actions/upload-pages-artifact@"))

        actual_steps = re.split(r"(?m)(?=^      - )", build)[1:]
        source_upload, = [step for step in actual_steps
                          if step.startswith("      - name: Upload original component source-test inputs\n")]
        checkout, = [step for step in actual_steps if "uses: actions/checkout@" in step]
        for boundary, step, required in (
            ("complete-hidden-source-members", source_upload, "          include-hidden-files: true\n"),
            ("tokenless-source-checkout", checkout, "          persist-credentials: false\n"),
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(required, step)
        assert_lane(build)
        for mutation in (
            build.replace("            npm run test:components", "            npm run test:browser", 1),
            build.replace("        id: component-gate\n", "        id: component-gate\n        if: false\n", 1),
            build.replace("        id: component-gate\n", "        id: component-gate\n        continue-on-error: true\n", 1),
            build.replace("COMPONENT_PROGRAM_OBSERVE\" = true", "COMPONENT_PROGRAM_OBSERVE\" = false", 1),
            build.replace("--source-payload \"$RUNNER_TEMP/component-source-inputs\"", "--source-payload \"$RUNNER_TEMP/other-inputs\"", 1),
            build.replace("          include-hidden-files: true\n", "", 1),
            build.replace("          include-hidden-files: true\n", "          include-hidden-files: false\n", 1),
            build.replace("          persist-credentials: false\n", "", 1),
            build.replace("          persist-credentials: false\n", "          persist-credentials: true\n", 1),
        ):
            with self.subTest(mutation=mutation):
                self.assertNotEqual(mutation, build)
                with self.assertRaises(AssertionError):
                    assert_lane(mutation)

    def test_diagnostic_exceptions_reject_publication_bypasses_and_unbounded_uploads(self):
        """Mutations must not turn evidence retention into publication authorization."""
        build = re.sub(r"(?m)\s+#.*$", "", workflow_jobs(
            DOCS_WORKFLOW.read_text(encoding="utf-8"))["build"])
        self._assert_build_control_flow(build)
        evidence = next(step for step in re.split(r"(?m)(?=^      - )", build)
                        if step.startswith("      - name: Retain browser review evidence\n"))
        diagnostic = self._PROGRAM_ROLES["Retain Docs qualification diagnostics"]
        def mutate_diagnostic(before, after):
            self.assertIn(before, diagnostic)
            return build.replace(diagnostic, diagnostic.replace(before, after, 1), 1)
        mutations = {
            "Docs diagnostic always": mutate_diagnostic("${{ !cancelled() &&", "${{ always() &&"),
            "Docs diagnostic failed browser": mutate_diagnostic("steps.browser-gate.outcome == 'success'", "steps.browser-gate.outcome != 'success'"),
            "Docs diagnostic PR event": mutate_diagnostic("github.event_name == 'push'", "github.event_name == 'pull_request'"),
            "Docs diagnostic wrong artifact": mutate_diagnostic("name: site-qualification-diagnostics", "name: github-pages"),
            "Docs diagnostic publication path": mutate_diagnostic("${{ runner.temp }}/docs-browser-observation.json", "site/dist"),
            "Docs diagnostic unbounded path": mutate_diagnostic("${{ runner.temp }}/docs-qualification.json.refusal.json", "${{ runner.temp }}/**"),
            "Docs diagnostic credential": mutate_diagnostic("        uses:", "        env:\n          GH_TOKEN: ${{ github.token }}\n        uses:"),
            "Docs diagnostic executable": mutate_diagnostic("        uses:", "        run: npm run deploy\n        uses:"),
            "Docs diagnostic overwrite": mutate_diagnostic("overwrite: false", "overwrite: true"),
            "Docs diagnostic missing": build.replace(diagnostic, "", 1),
            "Docs diagnostic duplicate": build.replace(diagnostic, diagnostic + "\n" + diagnostic, 1),
            "conditional job": build.replace("  build:\n", "  build:\n    if: always()\n", 1),
            "conditional browser": build.replace("        id: browser-gate\n",
                                                 "        id: browser-gate\n        if: false\n", 1),
            "tolerated browser failure": build.replace("        id: browser-gate\n",
                "        id: browser-gate\n        continue-on-error: true\n", 1),
            "unconditional Pages upload": build.replace("      - name: Upload Pages artifact\n",
                "      - name: Upload Pages artifact\n        if: always()\n", 1),
            "unbounded diagnostic condition": build.replace("if: ${{ !cancelled() }}", "if: always()", 1),
            "wrong diagnostic action": build.replace(evidence, evidence.replace(
                "actions/upload-artifact@", "actions/upload-pages-artifact@", 1), 1),
            "wrong diagnostic directory": build.replace("path: site/.astro/browser-evidence/",
                                                         "path: site/dist", 1),
            "unbounded retention": build.replace("retention-days: 3", "retention-days: 90", 1),
            "executable diagnostic step": build.replace(evidence,
                evidence.rstrip() + "\n        run: npm run deploy\n", 1),
            "missing diagnostic step": build.replace(evidence, "", 1),
            "duplicate diagnostic step": build.replace(evidence, evidence + evidence, 1),
            "wrong browser identity": build.replace("id: browser-gate", "id: renamed-gate", 1),
        }
        for mutation, candidate in mutations.items():
            with self.subTest(mutation=mutation):
                self.assertNotEqual(candidate, build, "mutation must alter the real workflow")
                with self.assertRaises(AssertionError):
                    self._assert_build_control_flow(candidate)

    def test_browser_gate_blocks_artifact_upload_and_keeps_pr_execution_read_only(self):
        workflow = DOCS_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(workflow)
        # Strip comments before checking executed commands and control-flow keys.
        build = re.sub(r"(?m)\s+#.*$", "", jobs["build"])
        commands = self._build_commands(build)
        version = "google-chrome --version"
        self.assertIn(version, commands, "hosted build must record runner-provided Chrome")
        self.assertIn("npm run test:browser", commands)
        self.assertLess(commands.index("npm run build"), commands.index(version))
        self.assertLess(commands.index("npm run build"), commands.index("npm run test:browser"))
        self.assertLess(commands.index(version), commands.index("npm run test:browser"))
        self.assertLess(build.index("      - name: Browser publication gate\n"),
                        build.index("uses: actions/upload-pages-artifact@"))
        self.assertRegex(build, r"(?m)^    runs-on: ubuntu-latest$")
        self._assert_build_control_flow(build)
        for boundary in ("GitHub runner image", "No exact hosted Chrome version",
                         "npm lockfile does not authenticate browser bytes"):
            self.assertIn(boundary, jobs["build"])
        global_config = workflow.split("jobs:", 1)[0]
        self.assertRegex(global_config, r"(?m)^permissions:\n  contents: read\n")
        self.assertNotRegex(global_config, r"(?m)^\s+(?:pages|id-token): write")
        self.assertNotIn("pull_request_target:", workflow)
        self._assert_workflow_authority(jobs)
        deploy = re.sub(r"(?m)\s+#.*$", "", jobs["deploy"])
        self.assertRegex(deploy, r"(?m)^    needs: \[build, site-check\]$")
        self.assertIn("    " + ALLOWLISTED_DEPLOY_IF + " && needs.build.outputs.program_candidate != 'true' && inputs.qualified_core_run_id == ''\n", deploy)
        # A release-triggered run waits instead of cancelling, so an outside
        # contributor completing release runs cannot keep cancelling the deploy.
        concurrency = workflow.split("\nconcurrency:\n", 1)[1].split("\njobs:\n", 1)[0]
        self.assertIn("group: pages-${{ github.ref }}", concurrency)
        self.assertIn("cancel-in-progress: ${{ github.event_name != 'workflow_run' }}", concurrency)
        self.assertNotIn("cancel-in-progress: true", concurrency)
        self.assertRegex(deploy, r"(?m)^    permissions:\n      contents: read\n"
                                r"      pages: write\n      id-token: write\n")
        self.assertNotIn("continue-on-error:", deploy)
        scripts = json.loads((REPO_ROOT / "site/package.json").read_text(encoding="utf-8"))["scripts"]
        for name, command in scripts.items():
            if name not in {"test:browser", "test:components"}:
                self.assertNotRegex(command, r"playwright|test:browser", name)
        from project_knowledge import context_text
        self.assertNotRegex(context_text("tech-stack"), r"playwright install|run test:browser")
        self.assertNotRegex((REPO_ROOT / "core/surface/skills/commit-gate/SKILL.md").read_text(encoding="utf-8"), r"playwright install|run test:browser")

    def test_build_has_no_browser_ffmpeg_or_os_dependency_acquisition(self):
        build = re.sub(r"(?m)\s+#.*$", "", workflow_jobs(
            DOCS_WORKFLOW.read_text(encoding="utf-8"))["build"])
        self.assertNotRegex(build, r"(?i)playwright\s+install|\bffmpeg\b|\bapt(?:-get)?\b")
        self.assertNotRegex(build, r"(?i)\b(?:curl|wget)\b|install-(?:browser|deps)")
        self.assertEqual(self._build_commands(build), [
            "npm ci", "npm run build", "npm run link-audit",
            "google-chrome --version", "npm run test:components", "npm run test:browser",
        ], "browser validation must consume the runner image without executable downloads")

    def test_playwright_configuration_is_inside_the_typecheck_scope(self):
        config = json.loads((REPO_ROOT / "site/tsconfig.json").read_text(encoding="utf-8"))
        self.assertIn("playwright.config.ts", config["include"])

    def test_browser_results_stay_in_ignored_non_publication_output(self):
        config = (REPO_ROOT / "site/playwright.config.ts").read_text(encoding="utf-8")
        self.assertIn('outputDir: "./.astro/playwright"', config)
        ignored = subprocess.run(
            ["git", "check-ignore", "site/.astro/playwright/test/trace.zip"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(ignored.returncode, 0, ignored.stderr)


    def test_release_readback_refuses_event_credential_command_and_consumer_drift(self):
        jobs = workflow_jobs(DOCS_WORKFLOW.read_text(encoding="utf-8"))
        self._assert_workflow_authority(jobs)
        role = self._RELEASE_READBACK
        for job_id, consumer, prerequisite in (
            ("site-check", "Generate release applicability", "Audit (CVE gate - fail on HIGH)"),
            ("build", "Build", "Install deps"),
        ):
            job = jobs[job_id]
            self.assertIn(role + "\n", job)
            mutations = {
                "push event": job.replace(role, role.replace("'workflow_run'", "'push'"), 1),
                "wrong branch": job.replace(role, role.replace("'refs/heads/main'", "'refs/heads/major/state-contracts'"), 1),
                "extra credential": job.replace(role, role.replace("        run:", "          OTHER_TOKEN: ${{ github.token }}\n        run:"), 1),
                "different event payload": job.replace(role, role.replace("$GITHUB_EVENT_PATH", "$RUNNER_TEMP/other.json"), 1),
                "incorrect repository": job.replace(role, role.replace("--repo ..", "--repo ."), 1),
                "wrong output": job.replace(role, role.replace("/route-publication-observation.json", "/publication.json"), 1),
                "folded reader changed": job.replace(role, role.replace("run: >-", "run: |"), 1),
                "reader tolerated failure": job.replace(role, role.replace("        env:", "        continue-on-error: true\n        env:"), 1),
                "reader omitted": job.replace(role + "\n", "", 1),
                "reader repeated": job.replace(role + "\n", (role + "\n") * 2, 1),
                "consumer skipped": job.replace(f"      - name: {consumer}\n",
                                                 f"      - name: {consumer}\n        if: false\n", 1),
                "consumer wrong variable": job.replace("CODEARBITER_PUBLICATION_OBSERVATION:", "OBSERVATION:", 1),
                "reader before prerequisite": job.replace(role + "\n", "", 1).replace(
                    f"      - name: {prerequisite}\n", role + f"\n      - name: {prerequisite}\n", 1),
                "different job working directory": job.replace("        working-directory: site\n",
                                                                "        working-directory: .\n", 1),
            }
            for mutation, candidate in mutations.items():
                with self.subTest(job=job_id, mutation=mutation):
                    self.assertNotEqual(candidate, job)
                    with self.assertRaises(AssertionError):
                        self._assert_workflow_authority({**jobs, job_id: candidate})

    def test_program_roles_refuse_unknown_duplicate_token_and_qualified_header_changes(self):
        workflow = DOCS_WORKFLOW.read_text(encoding="utf-8")
        build = re.sub(r"(?m)\s+#.*$", "", workflow_jobs(workflow)["build"])
        role = self._PROGRAM_ROLES["Identify program qualification mode"]
        emitter = self._PROGRAM_ROLES["Emit Docs qualification report"]
        mutations = {
            "widened qualified job skip": build.replace(self._QUALIFIED_BUILD_IF, "    if: true", 1),
            "second qualified job skip": build.replace(self._QUALIFIED_BUILD_IF,
                self._QUALIFIED_BUILD_IF + "\n" + self._QUALIFIED_BUILD_IF, 1),
            "wrong mode output": build.replace("program_candidate: ${{ steps.program-mode.outputs.active }}", "program_candidate: false", 1),
            "duplicate metadata role": build + "\n" + role + "\n",
            "unknown executable role": build + "\n      - name: New metadata\n        run: curl https://example.invalid\n",
            "observer selection": build.replace("observe --repo ..", "observe --repo .. --grep one", 1),
            "changed browser branch": build.replace('if [ "$DOCS_PROGRAM_OBSERVE" = true ]; then', 'if false; then', 1),
            "changed emitter branch": build.replace("github.event_name == 'push' && contains", "github.event_name != 'push' && contains", 1),
            "token in browser": build.replace("        id: browser-gate\n",
                "        id: browser-gate\n        env:\n          GH_TOKEN: ${{ github.token }}\n", 1),
            "token in source mode": build.replace('run: echo "active=', 'env:\n          GH_TOKEN: ${{ github.token }}\n        run: echo "active=', 1),
            "changed report upload": build.replace("if: steps.docs-report.outcome == 'success'", "if: always()", 1),
            "wrong report path": build.replace('path: ${{ runner.temp }}/docs-qualification.json', 'path: site/dist', 1),
            "folded emitter changed": build.replace(emitter, emitter.replace("        run: >-", "        run: |", 1), 1),
            "extra setup action": build + "\n      - uses: unreviewed/browser@main\n",
        }
        for name, candidate in mutations.items():
            with self.subTest(mutation=name):
                self.assertNotEqual(candidate, build)
                with self.assertRaises(AssertionError):
                    self._assert_build_control_flow(candidate)
        for name, candidate in {
            "write in preparation": workflow.replace("  qualified-pages:\n", "  qualified-pages:\n    permissions:\n      pages: write\n", 1),
            "qualified deploy wrong event": workflow.replace("  deploy-qualified:\n", "  deploy-qualified:\n    if: github.event_name == 'push'\n", 1),
            "qualified deploy executable": workflow + "\n      - run: npm run deploy\n",
        }.items():
            with self.subTest(mutation=name), self.assertRaises(AssertionError):
                self._assert_workflow_authority(workflow_jobs(candidate))


class ArtifactEngineCIContractTest(unittest.TestCase):
    def test_native_registry_and_every_owned_suite_edit_select_the_existing_fast_guard(self):
        # Read only the literal suite registry: importing it could run/build
        # native code. The oracle here is actual workflow path selection.
        registry_path = REPO_ROOT / ".github/scripts/test_artifact_conformance.py"
        declarations = [node for node in ast.parse(registry_path.read_text(encoding="utf-8")).body
                        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
                            and target.id == "EXPECTED_SUITES" for target in node.targets)]
        self.assertEqual(len(declarations), 1)
        owners = ast.literal_eval(declarations[0].value)
        self.assertIsInstance(owners, dict)
        self.assertTrue(owners)
        subjects = {".github/scripts/test_artifact_conformance.py"}
        for name in owners:
            self.assertIsInstance(name, str)
            self.assertEqual(Path(name).name, name)
            self.assertTrue(name.startswith("test_") and name.endswith(".py"))
            subjects.add(".github/scripts/" + name)
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        def check(text):
            selected = paths_filter(text, "impact")
            self.assertIn("tools/ci-impact.py", selected)
            job = workflow_jobs(text)["ci-impact"]
            self.assertIn("if: needs.changes.outputs.impact == 'true'", job)
            roles = impact_source_roles(job)
            self.assertIn("Observe original impact planner contract tests", roles)
            self.assertIn("-- .github/scripts/test_ci_impact.py", roles["Observe original impact planner contract tests"])
            missing = [subject for subject in sorted(subjects)
                       if not any(fnmatch.fnmatchcase(subject, pattern) for pattern in selected)]
            self.assertEqual(missing, [], "edits skip their existing fast registry guard")
        check(ci)
        # Every newly-owned edge matters; removing any one must fail closed.
        begin = ci.index("            impact:\n")
        end = ci.index("            codex-resources:\n", begin)
        original = ci[begin:end]
        for subject in sorted(subjects):
            entry = "              - '" + subject + "'\n"
            self.assertIn(entry, original)
            mutated = ci[:begin] + original.replace(entry, "", 1) + ci[end:]
            with self.subTest(missing_input=subject), self.assertRaises(AssertionError): check(mutated)

    def test_retained_recovery_receives_independent_production_context(self):
        ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        block = workflow_jobs(ci)["artifact-package-cold"]
        recovery = block.split("- name: Qualify recovery against the retained exact package cohort", 1)[1]
        recovery = recovery.split("\n      - ", 1)[0]
        for argument in (
            '--trusted-source-commit "${{ github.sha }}"',
            '--trusted-workflow ".github/workflows/ci.yml"',
            '--trusted-workflow-run "${{ github.run_id }}"',
            '--release-package-stage "${{ runner.temp }}/artifact-host-payloads"',
            '--promotion-receipt-sha256 "${{ needs.artifact-package-assembly.outputs.promotion-receipt-sha256 }}"',
        ):
            with self.subTest(argument=argument):
                self.assertIn(argument, recovery)

    """The structured-artifact engine is a required six-platform package gate."""

    def test_candidate_suites_have_one_qualified_execution(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        job = jobs["artifact-native-bridges"]
        source = (REPO_ROOT / ".github/scripts/test_artifact_conformance.py").read_text(encoding="utf-8")
        assignment = next(
            node for node in ast.parse(source).body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "EXPECTED_SUITES"
                    for target in node.targets)
        )
        suites = ast.literal_eval(assignment.value)
        expected = {
            "test_artifact_bridge.py", "test_artifact_authoring.py",
            "test_artifact_workflow.py", "test_artifact_farm.py",
            "test_artifact_package.py", "test_artifact_work_cli.py",
            "test_work_adopt.py", "test_work_github.py",
        }
        self.assertEqual(set(suites), expected)
        for script, registered in suites.items():
            with self.subTest(suite=script):
                suite_tree = ast.parse((REPO_ROOT / ".github/scripts" / script).read_text(encoding="utf-8"))
                declared = [
                    method.name
                    for case in suite_tree.body if isinstance(case, ast.ClassDef)
                    for method in case.body
                    if isinstance(method, ast.FunctionDef) and method.name.startswith("test_")
                ]
                self.assertEqual(len(declared), len(set(declared)), f"duplicate source test in {script}")
                self.assertEqual(set(declared), registered, f"stale suite membership in {script}")
        self.assertIn("for script, expected in EXPECTED_SUITES.items():", source)
        self.assertIn("[sys.executable, str(REPO / \".github/scripts\" / script)]", source)
        candidate_suite_invocation_contract(source)
        self.assertIn("ARTIFACT_TEST_INSTALLATION=str(INSTALLATION)", source)
        self.assertIn("self.assertEqual(candidate_identity(), CANDIDATE_IDENTITY)", source)
        for script in expected:
            self.assertNotIn(f"run: python .github/scripts/{script}", job)
        self.assertEqual(job.count("test_artifact_conformance.py"), 1)
        self.assertEqual(bridge_suite_arguments(job), [
            ".github/scripts/test_artifact_approval_adapter.py",
            ".github/scripts/test_artifact_prerequisite_adapter.py",
            ".github/scripts/test_artifact_reconciliation_adapter.py",
            ".github/scripts/test_replylib.py",
            ".github/scripts/test_literal_python_reads.py",
            "--interpreter-env", "ARTIFACT_CONFORMANCE_PYTHON",
            ".github/scripts/test_artifact_conformance.py",
        ])
        qualifier = jobs["artifact-engine"]
        self.assertIn("artifact-native-bridges", qualifier.split("    needs:", 1)[1].splitlines()[0])
        self.assertLess(qualifier.index("ci20_native_binding.py gate"),
                        qualifier.index("ci20_native_binding.py qualify-recorded"))

    def test_native_statement_collector_alone_starts_push_ci(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("tools/artifact-coverage.py", push_trigger_paths(ci))

    def test_native_statement_coverage_is_complete_and_merge_required(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        engine = jobs["artifact-native-coverage"]
        for command in (
            "python .github/scripts/test_artifact_cli.py --coverage-output",
            "python tools/artifact-coverage.py collect",
            "--expect-platform \"${{ matrix.expected_platform }}\"",
            "--extra-profile",
            "name: artifact-statements-${{ matrix.os }}",
        ):
            self.assertIn(command, engine)
        self.assertIn("artifact-coverage", jobs)
        coverage = jobs["artifact-coverage"]
        for control in (
            "needs: [changes, artifact-native-coverage]", "!cancelled()",
            "needs.changes.outputs.artifacts == 'true'",
            "runs-on: ubuntu-24.04", "pattern: artifact-statements-*",
            "merge-multiple: false", "artifact-coverage.py", "summarize",
            "--minimum-statements", '"70"', "--require-integration",
            "python .github/scripts/test_artifact_coverage.py",
            "needs.artifact-native-coverage.result", '!= success',
        ):
            self.assertIn(control, coverage)
        self.assertNotIn("self-hosted", coverage)
        self.assertNotIn("continue-on-error:", coverage)
        aggregate = jobs["ci-passed"]
        self.assertRegex(aggregate, r"(?m)^      - artifact-coverage$")
        self.assertIn("${{ needs['artifact-coverage'].result }}", aggregate)
        self.assertIn('artifact_coverage_required="${{ needs.changes.outputs.artifacts }}"', aggregate)
        self.assertIn('artifact_coverage_result="${{ needs[\'artifact-coverage\'].result }}"', aggregate)
        self.assertIn('[ "$artifact_coverage_required" = true ] && [ "$artifact_coverage_result" != success ]', aggregate)
        changes = jobs["changes"]
        impact = module.load_map(REPO_ROOT / ".github" / "ci-impact-map.json")
        for path in (
            "tools/artifact-coverage.py", ".github/scripts/test_artifact_cli.py",
            ".github/scripts/test_artifact_coverage.py",
        ):
            self.assertIn(f"- '{path}'", changes)
            selected = module.evaluate(impact, [path], hosts())
            self.assertFalse(selected.fallback, path)
            self.assertIn("artifact-engine", {check.id for check in selected.selected})

    def test_native_qualification_has_a_bounded_platform_job_budget(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        qualifier = jobs["artifact-engine"]
        self.assertEqual(re.findall(r"(?m)^    timeout-minutes: (.+)$", qualifier), ["15"])
        self.assertIn("ci20_native_binding.py gate", qualifier)
        # One Linux issuer qualifies all six platforms from recorded native
        # results (plan CI20-04); no native runner is held to issue receipts.
        self.assertIn("ci20_native_binding.py qualify-recorded", qualifier)
        self.assertIn("Bind each candidate to its recorded native result", qualifier)
        self.assertIn("    runs-on: ubuntu-24.04\n", qualifier)
        self.assertNotIn("matrix", qualifier)
        self.assertNotIn("setup-go", qualifier)
        for runner, platform in RECORDED_RUNNERS:
            self.assertEqual(qualifier.count(
                "Preserve the exact native candidate and qualification receipt (" + platform + ")"), 1)
            self.assertEqual(qualifier.count("name: artifact-native-" + runner + "\n"), 1)
        for group in ("artifact-native-build", "artifact-native-default",
                      "artifact-native-coverage",
                      "artifact-native-bridges"):
            job = jobs[group]
            self.assertIn("fail-fast: false", job)
            self.assertNotIn("continue-on-error:", job)
            self.assertIn('go-version: "1.27.1"', job)
        for script in ("test_artifact_conformance.py", "test_artifact_approval_adapter.py",
                       "test_artifact_prerequisite_adapter.py", "test_artifact_reconciliation_adapter.py"):
            self.assertIn(script, jobs["artifact-native-bridges"])
        self.assertIn("test_artifact_native.py", jobs["artifact-native-default"])

    def test_artifact_consumer_closure_selects_exactly_one_declared_native_cell(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        job = jobs["artifact-native-default"]
        declared_cells = re.findall(r"(?m)^          - os: ([^\s]+)$", job)
        step = re.search(
            r"(?ms)^      - name: Verify artifact consumer inventory closure\n"
            r"(?P<body>.*?)(?=^      - name:)",
            job,
        )
        self.assertIsNotNone(step, "artifact consumer inventory step is missing")
        predicate = re.search(
            r"(?m)^        if: matrix\.os == '([^']+)'$", step.group("body")
        )
        self.assertIsNotNone(predicate, "consumer closure needs one exact matrix-cell predicate")
        selected = predicate.group(1)
        self.assertIn(selected, declared_cells, "consumer closure targets no declared matrix cell")
        self.assertEqual(
            declared_cells.count(selected), 1,
            "consumer closure predicate must select exactly one declared matrix cell",
        )

    def test_artifact_engine_is_reachable_pinned_and_merge_required(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        self.assertIn("artifact-engine", jobs)
        job = "\n".join(jobs[name] for name in (
            "artifact-engine", "artifact-native-build", "artifact-native-default",
            "artifact-native-bridges"))
        self.assertIn("ci20_native_binding.py gate", jobs["artifact-engine"])
        self.assertIn("ci20_native_binding.py stamp", jobs["artifact-native-build"])

        self.assertIn("needs: changes", job)
        self.assertIn("needs.changes.outputs.artifacts == 'true'", job)
        # Retain the measured 45m Intel macOS and Windows budgets;
        # all other platforms keep 30m and every suite remains required.
        self.assertIn(
            "    timeout-minutes: ${{ (matrix.expected_platform == 'darwin/amd64' || matrix.expected_platform == 'windows/arm64' || matrix.expected_platform == 'windows/amd64') && 60 || 30 }}",
            job,
        )
        for runner in (
            "ubuntu-24.04", "ubuntu-24.04-arm", "windows-2025", "windows-11-arm",
            "macos-15-intel", "macos-26",
        ):
            self.assertIn(runner, job)
        for platform_name in (
            "linux/amd64", "linux/arm64", "windows/amd64", "windows/arm64",
            "darwin/amd64", "darwin/arm64",
        ):
            self.assertIn(f"expected_platform: {platform_name}", job)

        self.assertIn(
            "actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5 # v7.1.0",
            job,
        )
        self.assertIn(
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0",
            job,
        )
        self.assertIn("fetch-depth: 0", job)
        for control in (
            'python-version: "3.14"',
            'go-version: "1.27.1"',
            "actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1 # v7.1.0",
            "node-version: 22.19.0",
            "check-latest: false",
            "cache: false",
            "go-download-base-url: https://go.dev/dl",
            "GOTOOLCHAIN: local",
            "subprocess.check_output(['go', 'env', 'GOVERSION']",
            'python tools/go_test_parallel.py --module core/artifacts --build-flag=-race',
            'python .github/scripts/test_artifact_native.py',
            'python tools/build-artifacts.py\n          --output "${{ runner.temp }}/artifact-candidate"\n          --test-observation "${{ runner.temp }}/native-tests.json"',
            'python .github/scripts/run_concurrent_suites.py',
            '.github/scripts/test_artifact_approval_adapter.py',
            '.github/scripts/test_artifact_prerequisite_adapter.py',
            'python .github/scripts/test_artifact_consumers.py',
            "--interpreter-env ARTIFACT_CONFORMANCE_PYTHON\n          .github/scripts/test_artifact_conformance.py",
            'python .github/scripts/test_artifact_surface.py',
            "ARTIFACT_CONFORMANCE_PYTHON",
            "--isolated",
            "--require-virtualenv",
            "--only-binary=:all:",
            "--require-hashes",
            "--no-deps",
            ".github/requirements/artifact-conformance-py314.lock",
            "ci20_native_binding.py qualify-recorded",
            "name: artifact-native-macos-26",
        ):
            self.assertIn(control, job)
        qualification_position = jobs["artifact-engine"].index(
            "ci20_native_binding.py qualify-recorded")
        for proving_step in (
            "python .github/scripts/test_artifact_native.py",
            ".github/scripts/test_artifact_conformance.py",
        ):
            self.assertIn(proving_step, job)
        self.assertLess(jobs["artifact-engine"].index("ci20_native_binding.py gate"),
                        qualification_position)
        self.assertGreater(jobs["artifact-engine"].index("name: artifact-native-ubuntu-24.04\n"),
                           qualification_position)
        self.assertNotIn("continue-on-error", job)
        builder = (REPO_ROOT / "tools" / "build-artifacts.py").read_text(encoding="utf-8")
        self.assertIn('os.environ.get("GITHUB_JOB") != QUALIFICATION_JOB', builder)
        self.assertIn('QUALIFICATION_JOB = "artifact-engine"', builder)
        self.assertNotIn("CA_ARTIFACT_QUALIFICATION_JOB", builder)

        self.assertIn("artifact-package-assembly", jobs)
        assembly = jobs["artifact-package-assembly"]
        for control in (
            "needs: [changes, artifact-engine]",
            "needs.artifact-engine.result == 'success'",
            "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2",
            "pattern: artifact-native-*",
            '"--trusted-source-commit", os.environ["GITHUB_SHA"]',
            '"--trusted-workflow-run", os.environ["GITHUB_RUN_ID"]',
            '"--trusted-workflow", ".github/workflows/ci.yml"',
            "exact-host receipts, found",
            "name: artifact-host-payloads-${{ github.sha }}",
            "name: artifact-release-packages-${{ github.sha }}",
            '--release-package-stage "${{ runner.temp }}/artifact-host-payloads"',
            '--release-package-output "${{ runner.temp }}/artifact-release-packages"',
            '--source-repo .',
            "Acquire reviewed npm@11.19.1 CLI for Pi assembly",
            'NPM_CLI_VERSION: "11.19.1"',
            'NPM_CLI_INTEGRITY: "sha512-ztsxKxt/kkIaAs+2i0GU6I+DRmUdrNasxTZKJe9TCdSjKxlhah/4r/hl5ygMD6XAg1qZ9c2TNomR4qgOydp10g=="',
            '--npm-executable "${{ steps.npm-cli.outputs.executable }}"',
            '--npm-package-integrity "${{ steps.npm-cli.outputs.integrity }}"',
            '--promotion-receipt-sha256 "${{ steps.assemble.outputs.promotion-receipt-sha256 }}"',
            'REQUIRED_PLATFORMS = {"darwin/amd64", "darwin/arm64", "linux/amd64", "linux/arm64", "windows/amd64", "windows/arm64"}',
            '"promotion-receipt-sha256=" + result["promotion_receipt_sha256"]',
        ):
            self.assertIn(control, assembly)
        self.assertLess(
            assembly.index("Acquire reviewed npm@11.19.1 CLI for Pi assembly"),
            assembly.index("Build and verify the exact-head normal release packages"),
        )
        self.assertIn(
            'test "$ACTUAL_INTEGRITY" = "$NPM_CLI_INTEGRITY"', assembly
        )
        self.assertIn(
            'test "$("$resolved_cli" --version)" = "$NPM_CLI_VERSION"', assembly
        )

        for observation_step in (
            '--installed-package-cohort "${{ runner.temp }}/artifact-release-packages"',
            '--receipt "${{ runner.temp }}/artifact-installed-package-identity.json"',
            "name: artifact-installed-package-identity-${{ github.sha }}",
        ):
            self.assertIn(observation_step, assembly)
        self.assertLess(
            assembly.index("Build and verify the exact-head normal release packages"),
            assembly.index("Replay installed Claude helper, doctor, and Farm from the verified cohort"),
        )
        self.assertLess(
            assembly.index("Replay installed Claude helper, doctor, and Farm from the verified cohort"),
            assembly.index("Preserve the installed package identity observation"),
        )

        self.assertIn("artifact-package-cold", jobs)
        cold = jobs["artifact-package-cold"]
        self.assertIn("needs: [changes, artifact-package-assembly]", cold)
        self.assertIn("needs.artifact-package-assembly.result == 'success'", cold)
        # One job per platform; each host runs as its own isolated step with its
        # own receipt artifact, and a failing host never hides the others.
        self.assertNotIn("matrix.host", cold)
        self.assertIn("Create one isolated receipt directory per host\n"
                      "        if: ${{ !cancelled() }}\n", cold)
        cold_hosts = cold.split("Create one isolated receipt directory per host", 1)[1]
        for binding in ('--release-package-stage "${{ runner.temp }}/artifact-host-payloads"',
                        '--cold-package-root "${{ runner.temp }}/artifact-release-packages"',
                        '--cold-platform "${{ matrix.platform }}"',
                        'needs.artifact-package-assembly.outputs.promotion-receipt-sha256'):
            self.assertEqual(cold_hosts.count(binding), 3, binding)
        for host in ("claude", "codex", "pi"):
            self.assertEqual(cold.count(f'--cold-host "{host}"'), 1)
            self.assertEqual(cold.count(f"id: cold_{host}\n"), 1)
            if host == "claude":
                self.assertIn("if: ${{ !cancelled() && (steps.cold_claude.outcome == 'success' || steps.cold_claude_observed.outcome == 'success') }}", cold)
            else:
                self.assertIn(f"if: ${{{{ !cancelled() && steps.cold_{host}.outcome == 'success' }}}}", cold)
            self.assertIn(f'--cold-receipt "${{{{ runner.temp }}}}/cold-{host}/artifact-package-cold.json"', cold)
            self.assertIn(f"name: artifact-package-cold-${{{{ matrix.platform_token }}}}-{host}-${{{{ github.sha }}}}", cold)
        for runner, platform_name in (
            ("ubuntu-24.04", "linux/amd64"),
            ("ubuntu-24.04-arm", "linux/arm64"),
            ("windows-2025", "windows/amd64"),
            ("windows-11-arm", "windows/arm64"),
            ("macos-15-intel", "darwin/amd64"),
            ("macos-26", "darwin/arm64"),
        ):
            self.assertEqual(
                len(re.findall(rf"(?m)^\s+- os: {re.escape(runner)}$", cold)), 1
            )
            self.assertEqual(
                len(re.findall(rf"(?m)^\s+platform: {re.escape(platform_name)}$", cold)), 1
            )
        for control in (
            "name: artifact-host-payloads-${{ github.sha }}",
            "name: artifact-release-packages-${{ github.sha }}",
            '--release-package-stage "${{ runner.temp }}/artifact-host-payloads"',
            '--cold-package-root "${{ runner.temp }}/artifact-release-packages"',
            '--source-repo .',
            '--cold-platform "${{ matrix.platform }}"',
            'needs.artifact-package-assembly.outputs.promotion-receipt-sha256',
            "retention-days: 14",
        ):
            self.assertIn(control, cold)
        self.assertNotIn("continue-on-error", cold)

        changes = jobs["changes"]
        self.assertRegex(changes, r"(?m)^    steps:$")
        self.assertRegex(
            changes,
            r"(?m)^      - uses: dorny/paths-filter@[0-9a-f]+[^\n]*\n"
            r"        id: filter\n"
            r"        with:$",
        )
        # Every main push must build the cohort release.yml publishes from.
        self.assertIn(
            "artifacts: ${{ steps.filter.outputs.artifacts == 'true' || "
            "(github.event_name == 'push' && github.ref == 'refs/heads/main') || "
            "(github.event_name == 'push' && github.ref == 'refs/heads/major/state-contracts') }}",
            changes,
        )
        self.assertIn(
            ".github/workflows/release.yml",
            paths_filter(ci, "artifacts"),
            "release workflow changes must build the exact-head package cohort "
            "consumed by auto-release",
        )
        for path in (
            "core/artifacts/**",
            "core/pysrc/**",
            "core/surface/**",
            ".github/scripts/test_artifact_bridge.py",
            ".github/scripts/test_artifact_approval_adapter.py",
            ".github/scripts/test_artifact_prerequisite_adapter.py",
            ".github/scripts/test_artifact_authoring.py",
            ".github/scripts/test_artifact_installed_host.py",
            ".github/scripts/test_artifact_consumers.py",
            ".github/scripts/test_artifact_conformance.py",
            ".github/scripts/test_artifact_farm.py",
            ".github/scripts/test_artifact_native.py",
            ".github/scripts/test_artifact_package.py",
            ".github/scripts/test_artifact_surface.py",
            ".github/scripts/test_artifact_workflow.py",
            ".github/requirements/artifact-conformance.in",
            ".github/requirements/artifact-conformance-py314.lock",
            "docs/artifacts/**",
            "site/package.json",
            "site/package-lock.json",
            "site/playwright.config.ts",
            "site/test/browser/artifact-review.spec.ts",
            "plugins/ca-pi/tools/src/**",
            "plugins/ca/tools/farm.ts",
            "plugins/ca/tools/farm.js",
            ".github/scripts/test_artifact_farm.py",
            "plugins/ca/tools/farm.js",
            "site/src/content/docs/**",
            "site/src/curated/**",
            "tools/build-artifacts.py",
            "tools/test-artifact-mixed-schema.py",
            "tools/test-artifact-work-old-client.py",
            "tools/build-host-packages.py",
            "tools/install-artifact-payload.py",
            "tools/generate-artifact-types.py",
            "tools/create-artifact-examples.py",
        ):
            self.assertIn(f"- '{path}'", changes)

        impact_map = json.loads(
            (REPO_ROOT / ".github" / "ci-impact-map.json").read_text(
                encoding="utf-8"
            )
        )
        artifact_edges = {
            edge["glob"]
            for edge in impact_map["edges"]
            if "artifact-engine" in edge.get("checks", [])
        }
        for path in (
            "core/pysrc/**",
            "core/surface/**",
            "plugins/ca-pi/tools/src/**",
            "plugins/ca/tools/farm.ts",
            "site/src/content/docs/**",
            "site/src/curated/**",
            ".github/scripts/test_artifact_conformance.py",
            ".github/requirements/artifact-conformance*",
        ):
            self.assertIn(path, artifact_edges)

        real_map = module.load_map(REPO_ROOT / ".github" / "ci-impact-map.json")
        for path in (
            "core/surface/command-routes.json",
            "core/surface/agents/security-reviewer.md",
            "core/surface/skills/tdd/SKILL.md",
            "core/surface/arbiter.md",
            "core/pysrc/session-start.py",
            "plugins/ca-pi/tools/src/extension.ts",
            "plugins/ca/tools/farm.ts",
            "plugins/ca/tools/farm.js",
            ".github/scripts/test_artifact_farm.py",
            "site/src/content/docs/guides/feature-lane.md",
            "site/src/curated/commands/sprint.md",
            "tools/create-artifact-examples.py",
            ".github/scripts/test_artifact_conformance.py",
            "tools/test-artifact-mixed-schema.py",
            "tools/test-artifact-work-old-client.py",
            ".github/requirements/artifact-conformance-py314.lock",
        ):
            result = module.evaluate(real_map, [path], hosts())
            self.assertFalse(result.fallback, path)
            self.assertIn(
                "artifact-engine",
                {check.id for check in result.selected},
                path,
            )

        aggregate = jobs["ci-passed"]
        self.assertRegex(aggregate, r"(?m)^      - artifact-engine$")
        self.assertRegex(aggregate, r"(?m)^      - artifact-authority$")
        self.assertIn("${{ needs['artifact-authority'].result }}", aggregate)
        authority = jobs["artifact-authority"]
        self.assertIn("run_artifact_authority_shard.py", authority)
        # One job per platform runs all partitions as concurrent bounded children.
        self.assertIn("AUTHORITY_SHARD: all", authority)
        self.assertNotIn("matrix.shard", authority)
        self.assertEqual(authority.count("            expected_platform: "), 6)
        self.assertNotIn("continue-on-error", authority)
        self.assertRegex(aggregate, r"(?m)^      - artifact-browser$")
        self.assertRegex(aggregate, r"(?m)^      - artifact-package-assembly$")
        self.assertRegex(aggregate, r"(?m)^      - artifact-package-cold$")
        self.assertIn("${{ needs['artifact-engine'].result }}", aggregate)
        self.assertIn("${{ needs['artifact-browser'].result }}", aggregate)
        self.assertIn("${{ needs['artifact-package-assembly'].result }}", aggregate)
        self.assertIn("${{ needs['artifact-package-cold'].result }}", aggregate)

        engine = jobs["artifact-native-bridges"]
        self.assertIn("Generate review examples with the native candidate", engine)
        self.assertIn("python tools/create-artifact-examples.py", engine)
        self.assertIn('${{ runner.temp }}/artifact-review', engine)

    def test_artifact_browser_qualification_is_local_pinned_and_required(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        jobs = workflow_jobs(ci)
        self.assertIn("artifact-browser", jobs)
        browser = jobs["artifact-browser"]
        for control in (
            "needs: [changes, artifact-engine]",
            "needs.artifact-engine.result == 'success'",
            "runs-on: ubuntu-24.04",
            "persist-credentials: false",
            'node-version: "22.23.4"',
            'python-version: "3.14"',
            "artifact-native-ubuntu-24.04",
            "tools/create-artifact-examples.py",
            "ca-artifact-linux-amd64",
            "npm ci",
            SITE_AUDIT_GATE,
            "google-chrome --version",
            'ARTIFACT_BROWSER_ONLY: "true"',
            "ARTIFACT_REVIEW_ROOT:",
            "npm run test:browser -- artifact-review.spec.ts",
            "Preserve browser qualification views",
            "name: artifact-browser-review",
            "path: site/.astro/playwright",
        ):
            self.assertIn(control, browser)
        self.assertNotIn("continue-on-error", browser)

        playwright_config = (REPO_ROOT / "site/playwright.config.ts").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            'testIgnore: artifactOnly ? undefined : "artifact-review.spec.ts"',
            playwright_config,
        )
        self.assertIn('preserveOutput: artifactOnly ? "always" : "failures-only"', playwright_config)

        contract = (REPO_ROOT / "site/test/browser/artifact-review.spec.ts").read_text(
            encoding="utf-8"
        )
        for boundary in (
            "Chrome-only",
            "JavaScript",
            "remoteRequests",
            "scrollWidth",
            "emulateMedia",
            "toBeFocused",
            "headingJump",
            "full WCAG certification",
            "route(/^https?:/u",
            "executableScripts",
            "bypassCSP: true",
            "testInfo.outputPath",
            "wcag22aa",
        ):
            self.assertIn(boundary, contract)

        qualification = json.loads(
            (REPO_ROOT / "docs/artifacts/browser-qualification.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(qualification["browser"]["channel"], "chrome")
        self.assertEqual(
            {cell["name"] for cell in qualification["viewports"]},
            {"desktop", "compact"},
        )
        self.assertIn("full WCAG certification", qualification["browser"]["unsupported_claims"])
        self.assertIn("@axe-core/playwright", contract)
        manifest = json.loads((REPO_ROOT / "site/package.json").read_text(encoding="utf-8"))
        lock = json.loads((REPO_ROOT / "site/package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["devDependencies"].get("@axe-core/playwright"), "4.13.0")
        axe_playwright = lock["packages"]["node_modules/@axe-core/playwright"]
        axe_core = lock["packages"]["node_modules/axe-core"]
        self.assertEqual(axe_playwright["version"], "4.13.0")
        self.assertEqual(
            axe_playwright["resolved"],
            "https://registry.npmjs.org/@axe-core/playwright/-/playwright-4.13.0.tgz",
        )
        self.assertEqual(axe_playwright["license"], "MPL-2.0")
        self.assertEqual(axe_playwright["dependencies"], {"axe-core": "~4.13.0"})
        self.assertEqual(axe_core["version"], "4.13.0")
        self.assertEqual(
            axe_core["resolved"],
            "https://registry.npmjs.org/axe-core/-/axe-core-4.13.0.tgz",
        )
        self.assertEqual(axe_core["license"], "MPL-2.0")

    def test_artifact_conformance_dependency_graph_is_exact_and_wheel_only(self):
        direct = (REPO_ROOT / ".github/requirements/artifact-conformance.in").read_text(
            encoding="utf-8"
        )
        lock = (REPO_ROOT / ".github/requirements/artifact-conformance-py314.lock").read_text(
            encoding="utf-8"
        )
        self.assertEqual(
            [line for line in direct.splitlines() if line and not line.startswith("#")],
            ["jsonschema==4.26.0", "referencing==0.37.0"],
        )
        for package in (
            "attrs==26.1.0",
            "jsonschema==4.26.0",
            "jsonschema-specifications==2025.9.1",
            "referencing==0.37.0",
            "rpds-py==2026.6.3",
        ):
            self.assertEqual(lock.count(package), 1, package)
        expected_rpds_platform_hashes = {
            "linux/amd64": "dc319e5a1de4b6913aac94bf6a2f9e847371e0a140a43dd4991db1a09bc2d504",
            "linux/arm64": "bcfbcf66006befb9fd2aeaa9e01feaf881b4dc330a02ba07d2322b1c11be7b5d",
            "windows/amd64": "0be972be84cfcaf46c8c6edf690ca0f154ac17babf1f6a955a51579b34ad2dc5",
            "windows/arm64": "2a9c6f195058cb45335e8cc3802745c603d716eb96bc9625950c1aac71c0c703",
            "darwin/amd64": "931908d9fc855d8f74783377822be318edb6dcb19e47169dc038f9a1bf60b06e",
            "darwin/arm64": "d7469697dce35be237db177d42e2a2ee26e6dcc5fc052078a6fefabd288c6edd",
        }
        rpds = lock.split("rpds-py==2026.6.3", 1)[1]
        actual_rpds_hashes = set(re.findall(r"--hash=sha256:([0-9a-f]{64})", rpds))
        self.assertEqual(set(expected_rpds_platform_hashes.values()), actual_rpds_hashes)
        self.assertEqual(lock.count("--hash=sha256:"), 10)


class SiteBrowserBehaviorContractTest(unittest.TestCase):
    """AC-01/02/03: retain production-browser obligations in the hosted suite."""

    def test_preview_stays_owned_in_agent_environments(self):
        config = (REPO_ROOT / "site/playwright.config.ts").read_text(encoding="utf-8")
        self.assertIn('env: { ASTRO_PREVIEW_BACKGROUND: "1" }', config)

    def test_browser_command_runs_the_publication_contract(self):
        manifest = json.loads((REPO_ROOT / "site/package.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["scripts"].get("test:browser"), "playwright test")

    def test_browser_scenarios_cover_heading_keyboard_and_pagefind_lifecycle(self):
        path = REPO_ROOT / "site/test/browser/publication.spec.ts"
        self.assertTrue(path.is_file(), "missing production-browser behavior contract")
        source = path.read_text(encoding="utf-8")
        for obligation in ("AC-01", "AC-02", "AC-03"):
            self.assertRegex(source, rf'test\("{obligation}:')
        for assertion in ('getByRole("heading"', 'getByRole("combobox"',
                          'getByRole("listbox"', 'getByRole("option"',
                          '"ControlOrMeta+k"', '"Escape"', '"ArrowDown"', '"Enter"',
                          "toBeFocused()", "toHaveURL(", '"aria-activedescendant"',
                          '"aria-expanded", "false"', 'fill("")',
                          "toBeHidden()", "toHaveCount(1)", "astro:page-load"):
            self.assertIn(assertion, source)

    def test_browser_contract_checks_academy_and_search_geometry_at_both_viewports(self):
        source = (REPO_ROOT / "site/test/browser/publication.spec.ts").read_text(encoding="utf-8")
        for width, height in ((1440, 900), (390, 844)):
            self.assertRegex(source, rf"\{{\s*width: {width},\s*height: {height}\s*\}}")
        self.assertIn('test(`AC-04:', source)
        responsive = source.split('test(`AC-04:', 1)[1]
        for obligation in ("page.setViewportSize(viewport)", 'page.goto("/academy/")',
                           'getByRole("combobox"', 'getByRole("listbox"',
                           "search.fill(quickstartTitle)", "toBeVisible()",
                           "document.documentElement.scrollWidth",
                           "document.documentElement.clientWidth", "toBeLessThanOrEqual(0)"):
            self.assertIn(obligation, responsive)
        self.assertGreaterEqual(responsive.count("await expectNoHorizontalOverflow()"), 2,
                                "check geometry both before and during visible search results")


class ContextImpactClosureTest(unittest.TestCase):
    """The context producer, consumer and schema changes reach their real runners."""

    def shortDescription(self):
        return None

    def _greenfield_step(self, engine):
        lines = engine.splitlines(keepends=True)
        starts = [index for index, line in enumerate(lines) if line.startswith("      - ")]
        steps = ["".join(lines[start:end]) for start, end in
                 zip(starts, starts[1:] + [len(lines)])]
        selected = [step for step in steps if
                    "        run: python .github/scripts/test_greenfield_context.py\n" in step]
        self.assertEqual(len(selected), 1)
        return selected[0]

    def _assert_context_closure(self, ci, impact):
        jobs = workflow_jobs(ci)
        hooks = jobs["hooks"]
        engine = jobs["artifact-native-default"]
        bridges = jobs["artifact-native-bridges"]
        qualifier = jobs["artifact-engine"]
        cold = jobs["artifact-package-cold"]
        aggregate = jobs["ci-passed"]
        for script in (
            "test_context_fixtures.py", "test_context_contracts.py",
            "test_context_evaluation.py", "test_context_named_output.py",
            "test_context_host.py", "test_context_consumers.py",
        ):
            command = f"python .github/scripts/{script}"
            self.assertEqual(run_step_index(hooks, command) >= 0, True, command)
        for script in ("test_context_verification.py", "test_context_native.py",
                       "test_context_workflow.py"):
            command = f"python .github/scripts/{script}"
            index = run_step_index(engine, command)
            self.assertGreaterEqual(index, 0, command)
            self.assertIn("artifact-native-default",
                          qualifier.split("    needs:", 1)[1].splitlines()[0])
        self.assertIn('go-version: "1.27.1"', engine)
        self.assertIn("needs: [changes, artifact-package-assembly]", cold)
        self.assertIn("needs.artifact-package-assembly.result == 'success'", cold)
        self.assertIn('name: artifact-release-packages-${{ github.sha }}', cold)
        self.assertIn('--cold-package-root "${{ runner.temp }}/artifact-release-packages"', cold)
        self.assertIn("${{ needs['artifact-package-cold'].result }}", aggregate)
        for path, required in (
            ("core/pysrc/_contextreportlib.py", {"hooks", "artifact-engine", "artifact-package-cold"}),
            ("core/surface/skills/context-creation/SKILL.md", {"hooks", "artifact-engine", "artifact-package-cold"}),
            ("core/artifacts/schemas/context.schema.json", {"artifact-engine", "artifact-package-cold"}),
            (".github/fixtures/context-onboarding/observation.schema.json", {"hooks"}),
            (".github/scripts/_contextverificationlib.py", {"artifact-engine"}),
            (".github/scripts/test_context_native.py", {"artifact-engine"}),
            (".github/scripts/test_context_workflow.py", {"artifact-engine"}),
            (".github/scripts/test_greenfield_context.py", {"artifact-engine"}),
            (".github/scripts/test_context_host.py", {"hooks"}),
            (".github/scripts/test_context_consumers.py", {"hooks"}),
        ):
            selected = module.evaluate(impact, [path], hosts())
            self.assertFalse(selected.fallback, path)
            self.assertTrue(required <= {check.id for check in selected.selected}, path)
        for path in (".github/scripts/_contextverificationlib.py",
                     ".github/scripts/test_context_native.py",
                     ".github/scripts/test_context_verification.py",
                      ".github/scripts/test_greenfield_context.py",
                     ".github/scripts/test_context_workflow.py"):
            self.assertIn(path, paths_filter(ci, "artifacts"))
        greenfield = run_step_index(bridges, "python .github/scripts/test_greenfield_context.py")
        self.assertGreaterEqual(greenfield, 0)
        self.assertLess(bridges.index("ci20_native_binding.py verify"),
                        bridges.index("run: python .github/scripts/test_greenfield_context.py"))
        step = self._greenfield_step(bridges)
        environments = re.findall(r"(?m)^        env:\n((?:          [^\n]*\n)*)", step)
        self.assertEqual(len(environments), 1)
        self.assertIn("          ARTIFACT_TEST_INSTALLATION: ${{ runner.temp }}/artifact-candidate\n",
                      environments[0])
        self.assertIn(".github/fixtures/context-onboarding/**", paths_filter(ci, "hooks"))

    def test_t043_context_impact_closure_positive_controls(self):
        self._assert_context_closure(
            CI_WORKFLOW.read_text(encoding="utf-8"),
            module.load_map(REPO_ROOT / ".github/ci-impact-map.json"),
        )

    def test_greenfield_candidate_binding_negative_controls(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        impact = module.load_map(REPO_ROOT / ".github/ci-impact-map.json")
        step = self._greenfield_step(workflow_jobs(ci)["artifact-native-bridges"])
        binding = "          ARTIFACT_TEST_INSTALLATION: ${{ runner.temp }}/artifact-candidate\n"
        self.assertIn(binding, step)
        for replacement in ("", binding.replace("/artifact-candidate", "/different-candidate")):
            with self.subTest(binding=replacement or "removed"):
                changed = ci.replace(step, step.replace(binding, replacement), 1)
                self.assertIn(binding, workflow_jobs(changed)["artifact-native-bridges"])
                with self.assertRaises(AssertionError):
                    self._assert_context_closure(changed, impact)

    def test_t043_context_impact_closure_negative_controls(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        impact = module.load_map(REPO_ROOT / ".github/ci-impact-map.json")
        for before, after in (
            ("run: python .github/scripts/test_context_native.py", "run: python absent.py"),
            ('go-version: "1.27.1"', 'go-version: "1.22"'),
            ("needs: [changes, artifact-package-assembly]", "needs: changes"),
            ('--cold-package-root "${{ runner.temp }}/artifact-release-packages"',
             '--cold-package-root "${{ runner.temp }}/source-checkout"'),
            ("${{ needs['artifact-package-cold'].result }}", "${{ needs.changes.result }}"),
        ):
            with self.subTest(removed=before):
                self.assertIn(before, ci)
                if before == 'go-version: "1.27.1"':
                    start = ci.index(chr(10) + "  artifact-native-default:" + chr(10))
                    end = ci.index(chr(10) + "  artifact-native-coverage:" + chr(10), start)
                    engine = ci[start:end]
                    self.assertEqual(engine.count(before), 1)
                    changed = ci[:start] + engine.replace(before, after, 1) + ci[end:]
                else:
                    # Every host step must keep the binding; replace them all.
                    changed = ci.replace(before, after)
                with self.assertRaises(AssertionError):
                    self._assert_context_closure(changed, impact)
        missing_host_edge = module.ImpactMap(
            checks=impact.checks,
            edges=tuple(edge for edge in impact.edges
                        if edge.glob != ".github/scripts/test_context_host.py"),
        )
        with self.assertRaises(AssertionError):
            self._assert_context_closure(ci, missing_host_edge)


class VitestSourceQualificationWiringTest(unittest.TestCase):
    def test_exact_source_emitter_roles_refuse_predicate_copy_or_widening(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        for job_id in ("coverage-union-pi", "ca-sandbox-tools"):
            with self.subTest(job_id=job_id):
                block = jobs[job_id]
                predicate, = reviewed_vitest_source_event_guards(block, job_id)
                self.assertIn("actions: read", block)
                self.assertIn("contents: read", block)
                self.assertNotRegex(block, r"(?m)^\s+[A-Za-z-]+: write\s*$")
                self.assertEqual(block.count("GH_TOKEN: ${{ github.token }}"), 1)
                emitter = next(step for step in re.split(r"(?m)^      - name: ", block)[1:]
                    if step.splitlines()[0].startswith("Emit original "))
                self.assertIn("GH_TOKEN: ${{ github.token }}", emitter)
                self.assertIn("major_qualification_report.py emit", emitter)
                self.assertNotIn("continue-on-error:", block)
                for failure in ("pr", "branch", "upload", "renamed", "copy", "other-job"):
                    changed = block
                    if failure == "pr": changed = changed.replace(predicate, predicate.replace("github.event_name == 'push'", "github.event_name != 'merge_group'"))
                    if failure == "branch": changed = changed.replace(predicate, predicate.replace("refs/heads/major/state-contracts", "refs/heads/untrusted"))
                    if failure == "upload": changed = changed.replace(predicate, predicate.replace("_source_upload.outcome == 'success'", "_source_upload.outcome != 'skipped'"))
                    if failure == "renamed": changed = changed.replace("source qualification report\n", "unreviewed source report\n")
                    if failure == "copy": changed += "      - name: Unrelated step\n        if: " + predicate + "\n        run: echo inert\n"
                    if failure == "other-job": changed = changed.replace("  " + job_id + ":", "  unreviewed-job:", 1)
                    with self.subTest(failure=failure), self.assertRaises(ValueError): reviewed_vitest_source_event_guards(changed, job_id)

    def test_original_coverage_and_docker_invocations_remain_once_and_report_after_upload(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        pi, sandbox = jobs["coverage-union-pi"], jobs["ca-sandbox-tools"]
        def step(block, name):
            matches = [part for part in re.split(r"(?m)^      - name: ", block)[1:] if part.splitlines()[0] == name]
            self.assertEqual(len(matches), 1, name)
            return matches[0]
        original = step(pi, "Coverage (blob)")
        observed = step(pi, "Observe original Pi coverage invocation")
        self.assertIn("if: matrix.os != 'windows-latest'", original)
        self.assertIn("if: matrix.os == 'windows-latest'", observed)
        self.assertEqual(original.count("npx vitest run --coverage --reporter=blob --reporter=default"), 1)
        self.assertIn("-- npx vitest run --coverage --reporter=blob --reporter=default", observed)
        self.assertIn("--outputFile.blob=coverage-inputs/${{ matrix.os }}.json", observed)
        self.assertIn("--execution-cwd plugins/ca-pi/tools", observed)
        self.assertIn("coverage_union.py prepare --check", step(pi, "Recheck coverage inputs after execution"))
        self.assertLess(pi.index("name: Recheck coverage inputs after execution"), pi.index("name: Upload Pi source-test inputs"))
        self.assertEqual(sandbox.count("-- npm test -- --reporter=default --reporter=github-actions --reporter=json --coverage"), 1)
        body = step(sandbox, "Test (Docker required - a missing daemon fails the run)")
        self.assertIn("--execution-cwd plugins/ca-sandbox/tools", body)
        self.assertIn('--outputFile.json="$RUNNER_TEMP/ca-sandbox-vitest.json"', body)
        self.assertIn('CA_SANDBOX_REQUIRE_DOCKER: "1"', sandbox)
        self.assertIn("docker info --format", step(sandbox, "Docker preflight (REQUIRED prerequisite - fail, never skip)"))
        self.assertIn("check_sandbox_docker_layers.py --sentinel", step(sandbox, "Assert every real-container layer executed"))
        self.assertIn("docker pull node:20-slim@sha256:", step(sandbox, "Acquire the existing reviewed Sandbox image"))
        self.assertIn("path: ${{ runner.temp }}/ca-sandbox-vitest.json", step(sandbox, "Preserve original Sandbox named test results"))
        for block, title, key in ((pi, "Pi", "pi"), (sandbox, "Sandbox", "sandbox")):
            upload = step(block, "Upload " + title + " source-test inputs")
            self.assertIn("actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9", upload)
            self.assertIn("include-hidden-files: true", upload)
            self.assertIn("overwrite: false", upload)
            self.assertLess(block.index("name: Upload " + title + " source-test inputs"), block.index("name: Emit original " + title + " source qualification report"))
            self.assertIn("if: steps." + key + "_qualification_emit.outcome == 'success'", step(block, "Upload major qualification report"))

    def test_only_four_exact_software_cells_are_added_to_original_assertion_routes(self):
        root = CI_WORKFLOW.parents[2]
        selections = json.loads((root / ".github/major-test-selections.json").read_text(encoding="utf-8"))
        policy = json.loads((root / ".github/major-qualification-policy.json").read_text(encoding="utf-8"))
        groups = [g for g in selections["groups"] if g["id"].startswith(("software-pi-disposable-home-", "software-sandbox-valid-dispatch-and-interrupt"))]
        expected = {"disposition:transitions:pi-qualification:disposable-home:" + n for n in ("01", "02", "03")} | {"disposition:transitions:S54:01"}
        self.assertEqual(len(groups), 4)
        self.assertEqual({cell for group in groups for cell in group["cells"]}, expected)
        for group in groups:
            self.assertEqual(group["proof_kind"], "source-test")
            self.assertTrue(group["selectors"])
            self.assertTrue(all(selector.startswith("vitest:plugins/") for selector in group["selectors"]))
            self.assertTrue(all(policy["cell_job_bindings"][cell] == group["job"] for cell in group["cells"]))
            if group["id"].startswith("software-pi"):
                self.assertEqual(group["job"], "Coverage union (Pi)  <os: windows-latest>")
                self.assertEqual(group["payload_name"], "major-source-inputs-pi-windows-coverage")
                self.assertTrue(any("setup failure and exit boundaries" in name for name in group["selectors"]))
            else:
                self.assertEqual(group["job"], "[CHECK] | [SBX ] | Sandbox driver contract")
                self.assertEqual(group["payload_name"], "major-source-inputs-sandbox-driver")
                self.assertEqual(set(group["selectors"]), {'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) dispatches exec -> await handlers.exec(id, argv) and returns the inner exitCode (AC-09)', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) dispatches cp -> await handlers.cp(id, containerPath, hostDest) (AC-10)', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) dispatches destroy -> await handlers.destroy(id, {keepVolume}) (AC-11)', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) dispatches prune -> await handlers.prune() (AC-11)', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) returns a non-zero code and does NOT throw on an unknown flag', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) dispatches shell -> await handlers.shell(id, shell) and returns its code', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:runCli — dispatch to modules (AC-01/09/10/11) dispatches create -> await handlers.create(url, {netPolicy, keepVolume})', 'vitest:plugins/ca-sandbox/tools/cli.test.ts:CLI direct-entry signal wiring installs SIGINT before one valid dispatch and forwards cancellation through the original entry'})


class NativeQualificationTimeBudgetTest(unittest.TestCase):
    def test_publication_reports_are_trusted_main_only_and_read_only(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        native = jobs['artifact-native-build']
        emit = native.split('- name: Emit named major qualification report', 1)[1].split('- name:', 1)[0]
        self.assertIn("github.event_name == 'push'", emit)
        self.assertIn("github.ref == 'refs/heads/main'", emit)
        self.assertIn("matrix.expected_platform == 'windows/amd64'", emit)
        self.assertIn('GH_TOKEN: ${{ github.token }}', emit)
        self.assertIn('major_qualification_report.py emit', emit)
        self.assertNotIn('continue-on-error:', native)
        producer = jobs['major-readiness-producer']
        self.assertIn('name: major readiness producer', producer)
        self.assertIn("github.event_name == 'push'", producer)
        self.assertIn("github.ref == 'refs/heads/main'", producer)
        self.assertIn('needs: [changes, ci-passed, pi-installed-package]', producer)
        self.assertIn('actions: read', producer)
        self.assertIn('contents: read', producer)
        self.assertNotIn(': write', producer)
        self.assertIn('major_readiness.py produce', producer)
        self.assertIn('name: Upload major readiness record', producer)
        self.assertIn("if: hashFiles('.github/integration-candidate.json') != ''", producer)
        self.assertIn("if: steps.major-readiness.outcome == 'success'", producer)
        self.assertIn('major-readiness-${{ github.sha }}', producer)
        self.assertNotIn('continue-on-error:', producer)

    def test_native_named_outcomes_come_from_the_original_build_run(self):
        job = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))["artifact-native-build"]
        self.assertEqual(job.count("python tools/build-artifacts.py"), 1)
        self.assertIn('--test-observation "${{ runner.temp }}/native-tests.json"', job)
        self.assertIn('major_qualification_report.py admit-go', job)
        self.assertLess(job.index('ci20_native_binding.py stamp'),
                        job.index('major_qualification_report.py admit-go'))
        self.assertLess(job.index('major_qualification_report.py admit-go'),
                        job.index('name: Share the real tested candidate'))
        upload = job.split('name: Share the real tested candidate', 1)[1]
        self.assertIn('${{ runner.temp }}/native-tests.json', upload)
        self.assertIn('${{ runner.temp }}/native-observation.json', upload)
        self.assertNotIn('continue-on-error:', job)

    def test_complete_native_qualification_retains_bounded_time_for_slow_hosts(self):
        jobs = workflow_jobs(CI_WORKFLOW.read_text(encoding="utf-8"))
        qualifier = jobs["artifact-engine"]
        self.assertIn("timeout-minutes: 15", qualifier)
        self.assertIn("ci20_native_binding.py gate", qualifier)
        self.assertNotIn("continue-on-error:", qualifier)
        self.assertNotIn("strategy:", qualifier)
        for name in ("artifact-native-build", "artifact-native-default",
                     "artifact-native-coverage",
                     "artifact-native-bridges"):
            block = jobs[name]
            self.assertIn('go-version: "1.27.1"', block)
            self.assertIn("fail-fast: false", block)
            self.assertNotIn("continue-on-error:", block)
            for platform in ("linux/amd64", "linux/arm64", "windows/amd64",
                             "windows/arm64", "darwin/amd64", "darwin/arm64"):
                self.assertIn("expected_platform: " + platform, block)
        self.assertIn("test_artifact_native.py", jobs["artifact-native-default"])
        for script in ("test_artifact_approval_adapter.py",
                       "test_artifact_prerequisite_adapter.py",
                       "test_artifact_reconciliation_adapter.py",
                       "test_artifact_conformance.py"):
            self.assertIn(script, jobs["artifact-native-bridges"])
        authority = jobs["artifact-authority"]
        self.assertEqual(authority.count("            expected_platform: "), 6)
        self.assertIn("AUTHORITY_SHARD: all", authority)
        self.assertIn("timeout-minutes: 45", authority)
        self.assertIn("fail-fast: false", authority)
        self.assertNotIn("continue-on-error:", authority)



RECORDED_RUNNERS = (('ubuntu-24.04', 'linux/amd64'), ('ubuntu-24.04-arm', 'linux/arm64'), ('windows-2025', 'windows/amd64'), ('windows-11-arm', 'windows/arm64'), ('macos-15-intel', 'darwin/amd64'), ('macos-26', 'darwin/arm64'))


def bridge_suite_arguments(job: str) -> list[str]:
    """Return the suite arguments of the bridges job's single concurrent step."""
    step = re.search(
        r"(?ms)^      - name: Test host-owned bridges, reply capture and cross-kind conformance\n"
        r"(?P<body>.*?)(?=^      - name:|\Z)",
        job,
    )
    if step is None or "run: >-\n" not in step.group("body"):
        return []
    command = step.group("body").split("run: >-\n", 1)[1].split()
    if command[:2] != ["python", ".github/scripts/run_concurrent_suites.py"]:
        return []
    return command[2:]


class SuiteEntrypointTest(unittest.TestCase):
    """A suite CI runs as `python <file>` must execute its tests when run that way.

    PR #1013 briefly lost this file's own entry point: `python test_ci_impact.py`
    then defined 108 tests, ran none, and exited 0, so the impact job and the
    debug-suite step passed while measuring nothing.
    """

    ENTRY = re.compile(r"(?m)^if __name__\s*==\s*['\"]__main__['\"]\s*:")
    INVOKED = re.compile(
        r"python3? (?:-[A-Za-z]\S* )*((?:\.github/scripts|tools|plugins/\S+?)/test[_-][A-Za-z0-9_.-]+\.py)")

    def test_every_directly_invoked_suite_has_an_entry_point(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        invoked = sorted(set(self.INVOKED.findall(ci)))
        self.assertGreater(len(invoked), 50)
        missing = [path for path in invoked
                   if not self.ENTRY.search((REPO_ROOT / path).read_text(encoding="utf-8"))]
        self.assertEqual(missing, [])

    def test_the_guard_recognizes_a_missing_entry_point(self):
        self.assertIsNone(self.ENTRY.search("class T(unittest.TestCase):\n    pass\n"))
        self.assertIsNotNone(self.ENTRY.search("if __name__=='__main__':\n    main()\n"))
        self.assertIsNotNone(self.ENTRY.search('if __name__ == "__main__":\n    unittest.main()\n'))


class SdkFooterSourceWorkflowTests(unittest.TestCase):
    _SOURCE_ROLES = {'Prepare Pi SDK footer source-test inputs': '      - name: Prepare Pi SDK footer source-test '
                                                 'inputs\n'
                                                 '        id: pi_sdk_source_prepare\n'
                                                 '        working-directory: .\n'
                                                 '        run: >-\n'
                                                 '          python -B '
                                                 '.github/scripts/major_qualification_report.py '
                                                 'prepare-source\n'
                                                 '          --repo . --source-profile '
                                                 'pi-sdk-footer-v1\n'
                                                 '          --job-name "[CHECK] | [PI  ] | '
                                                 'Host-independent adapter contract"\n'
                                                 '          --output "${{ runner.temp '
                                                 '}}/pi-sdk-source-inputs"',
     'Test release package contract': '      - name: Test release package contract\n'
                                      '        id: pi_sdk_observed\n'
                                      '        working-directory: .\n'
                                      '        run: >-\n'
                                      '          python -B '
                                      '.github/scripts/major_qualification_report.py observe-python\n'
                                      '          --repo . --source-profile pi-sdk-footer-v1\n'
                                      '          --source-payload "${{ runner.temp '
                                      '}}/pi-sdk-source-inputs"\n'
                                      '          --output "${{ runner.temp '
                                      '}}/pi-sdk-python-observation.json"\n'
                                      '          -- .github/scripts/test_pi_package.py',
     'Upload Pi SDK footer source-test inputs': '      - name: Upload Pi SDK footer source-test '
                                                'inputs\n'
                                                '        id: pi_sdk_source_upload\n'
                                                '        if: ${{ !cancelled() && (success() || '
                                                'failure()) && steps.pi_sdk_source_prepare.outcome == '
                                                "'success' }}\n"
                                                '        uses: '
                                                'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n'
                                                '        with:\n'
                                                '          name: major-source-inputs-pi-sdk-footer\n'
                                                '          path: ${{ runner.temp '
                                                '}}/pi-sdk-source-inputs/\n'
                                                '          if-no-files-found: error\n'
                                                '          retention-days: 14\n'
                                                '          include-hidden-files: true\n'
                                                '          overwrite: false',
     'Emit original Pi SDK footer source qualification report': '      - name: Emit original Pi SDK '
                                                                'footer source qualification report\n'
                                                                '        id: pi_sdk_emit\n'
                                                                '        if: ${{ !cancelled() && '
                                                                "github.event_name == 'push' && "
                                                                "(github.ref == 'refs/heads/main' || "
                                                                'github.ref == '
                                                                "'refs/heads/major/state-contracts') "
                                                                '&& '
                                                                "hashFiles('.github/integration-candidate.json') "
                                                                "!= '' && "
                                                                'steps.pi_sdk_observed.outcome == '
                                                                "'success' && "
                                                                'steps.pi_sdk_source_upload.outcome == '
                                                                "'success' }}\n"
                                                                '        working-directory: ${{ '
                                                                'github.workspace }}\n'
                                                                '        shell: bash\n'
                                                                '        env:\n'
                                                                '          GH_TOKEN: ${{ github.token '
                                                                '}}\n'
                                                                '        run: |\n'
                                                                '          python -B '
                                                                '.github/scripts/major_qualification_report.py '
                                                                'emit \\\n'
                                                                '            --repo . --output '
                                                                '"$RUNNER_TEMP/qualification.json" '
                                                                '\\\n'
                                                                '            --job-name "[CHECK] | '
                                                                '[PI  ] | Host-independent adapter '
                                                                'contract" \\\n'
                                                                '            --observation '
                                                                '"pi-sdk-footer=$RUNNER_TEMP/pi-sdk-python-observation.json" '
                                                                '\\\n'
                                                                '            --payload-root '
                                                                '"major-source-inputs-pi-sdk-footer=${{ '
                                                                'github.workspace }}"\n'
                                                                "          python -c 'import json,os; "
                                                                'from pathlib import Path; '
                                                                'r=json.loads((Path(os.environ["RUNNER_TEMP"])/"qualification.json").read_text(encoding="utf-8")); '
                                                                'j=r["job_id"]; assert type(j) is int '
                                                                'and j>0; '
                                                                'f=open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8"); '
                                                                'print("artifact_name=major-qualification-"+str(j),file=f); '
                                                                "f.close()'",
     'Upload major qualification report': '      - name: Upload major qualification report\n'
                                          "        if: steps.pi_sdk_emit.outcome == 'success'\n"
                                          '        uses: '
                                          'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n'
                                          '        with:\n'
                                          '          name: ${{ steps.pi_sdk_emit.outputs.artifact_name '
                                          '}}\n'
                                          '          path: ${{ runner.temp '
                                          '}}/qualification.json\n'
                                          '          if-no-files-found: error\n'
                                          '          retention-days: 14\n'
                                          '          include-hidden-files: false\n'
                                          '          overwrite: false'}

    def assert_sdk_route(self,ci):
        jobs=workflow_jobs(ci);job=jobs["ca-pi-checks"]
        from test_hook_ci_partition import step_blocks
        self.assertEqual(re.findall(r"(?m)^    if: ([^\n]+)$", job),
                         ["needs.changes.outputs.ca-pi == 'true'"])
        self.assertNotRegex(job, r"(?m)^    continue-on-error:")
        self.assertEqual(re.findall(r"(?m)^    permissions:\n(?:      [^\n]+\n)+", job),
                         ["    permissions:\n      contents: read\n      actions: read\n"])
        self.assertNotIn("secrets.", job)
        selected = step_blocks(job)
        positions = []
        for name, expected in self._SOURCE_ROLES.items():
            found = [(i, step) for i, step in enumerate(selected)
                     if step.startswith("      - name: " + name + "\n")]
            self.assertEqual(len(found), 1, "SDK source role missing or repeated")
            index, step = found[0]
            self.assertEqual(re.sub(r"(?m)\s+#.*$", "", step).rstrip(), expected,
                             "SDK source role changed or gained authority")
            positions.append(index)
        self.assertEqual(positions, sorted(positions), "SDK source roles are out of order")
        self.assertIn('name: "[CHECK] | [PI  ] | Host-independent adapter contract"',job)
        self.assertIn('runs-on: ubuntu-latest',job)
        self.assertIn('      contents: read\n      actions: read',job)
        self.assertNotIn('strategy:',job)
        self.assertEqual(job.count('pi_host_locks.py install --version'),1)
        suite=re.search(r'(?ms)^      - name: Test release package contract\n(?P<body>.*?)(?=^      - |\Z)',job)
        self.assertIsNotNone(suite)
        body=suite.group('body')
        self.assertNotIn('if:',body);self.assertNotIn('continue-on-error',body)
        self.assertNotIn('||',body);self.assertNotIn('--rpc-commands',body)
        self.assertNotIn('--platform-partition',body)
        self.assertIn('working-directory: .',body)
        self.assertIn('run: >-',body)
        command=' '.join(line.strip() for line in body.split('run: >-',1)[1].splitlines() if line.strip())
        self.assertEqual(command,'python -B .github/scripts/major_qualification_report.py observe-python '
          '--repo . --source-profile pi-sdk-footer-v1 '
          '--source-payload "${{ runner.temp }}/pi-sdk-source-inputs" '
          '--output "${{ runner.temp }}/pi-sdk-python-observation.json" -- .github/scripts/test_pi_package.py')
        self.assertEqual(job.count('-- .github/scripts/test_pi_package.py'),1)
        self.assertNotIn('run: python .github/scripts/test_pi_package.py\n',job)
        prepare=job.index('name: Prepare Pi SDK footer source-test inputs')
        execute=job.index('name: Test release package contract')
        upload=job.index('name: Upload Pi SDK footer source-test inputs')
        emit=job.index('name: Emit original Pi SDK footer source qualification report')
        self.assertLess(prepare,execute);self.assertLess(execute,upload);self.assertLess(upload,emit)
        self.assertIn("steps.pi_sdk_source_prepare.outcome == 'success'",job[upload:emit])
        self.assertIn('actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9',job[upload:emit])
        self.assertIn('include-hidden-files: true',job[upload:emit]);self.assertIn('overwrite: false',job[upload:emit])
        emitter=job[emit:]
        for token in ("github.event_name == 'push'","github.ref == 'refs/heads/main'",
                      "github.ref == 'refs/heads/major/state-contracts'","hashFiles('.github/integration-candidate.json') != ''",
                      "steps.pi_sdk_observed.outcome == 'success'","steps.pi_sdk_source_upload.outcome == 'success'"):
            self.assertIn(token,emitter)
        self.assertEqual(job.count('GH_TOKEN:'),1);self.assertNotIn('GH_TOKEN:',job[:emit])
        self.assertIn('GH_TOKEN: ${{ github.token }}',emitter)
        self.assertIn('run: python .github/scripts/test_pi_package.py --rpc-commands',jobs['ca-pi-tools'])
        self.assertIn('--pi-version ${{ matrix.pi-version }}',jobs['ca-pi-tools'])

    def test_sdk_footer_preserves_original_suite_once_and_closed_owner_event_roles(self):
        ci=CI_WORKFLOW.read_text(encoding='utf-8');self.assert_sdk_route(ci)
        mutations=[
            ('observe-python','observe-vitest'),
            ('-- .github/scripts/test_pi_package.py','-- .github/scripts/test_pi_package.py --rpc-commands'),
            ('-- .github/scripts/test_pi_package.py','-- .github/scripts/test_pi_package.py || true'),
            ('-- .github/scripts/test_pi_package.py','-- .github/scripts/test_pi_package.py\n          python .github/scripts/test_pi_package.py'),
            ('      - name: Test release package contract\n','      - name: Test release package contract\n        if: false\n'),
            ('      - name: Test release package contract\n','      - name: Test release package contract\n        continue-on-error: true\n'),
            ('-- .github/scripts/test_pi_package.py','-- .github/scripts/not-the-owner.py'),
            ('name: Prepare Pi SDK footer source-test inputs','name: Missing source preparation'),
            ('name: Upload Pi SDK footer source-test inputs','name: Unknown uploader'),
            ('name: Emit original Pi SDK footer source qualification report','name: Unknown emitter'),
        ]
        # Mutate only the owning job, leaving coincident predicates in other jobs irrelevant.
        start=ci.index('  ca-pi-checks:\n');end=ci.index('  ca-pi-tools:\n',start)
        for before,after in mutations:
            job=ci[start:end];self.assertIn(before,job)
            broken=ci[:start]+job.replace(before,after,1)+ci[end:]
            with self.subTest(mutation=before),self.assertRaises((AssertionError,ValueError)):
                self.assert_sdk_route(broken)
        for before,after in (("github.event_name == 'push'","github.event_name == 'pull_request'"),
                             ('GH_TOKEN: ${{ github.token }}','OTHER_TOKEN: ${{ github.token }}')):
            job=ci[start:end];broken=ci[:start]+job.replace(before,after,1)+ci[end:]
            with self.subTest(mutation=before),self.assertRaises(AssertionError):self.assert_sdk_route(broken)


    def test_sdk_report_merge_group_exemption_requires_exact_original_role(self):
        ci = CI_WORKFLOW.read_text(encoding="utf-8")
        job = workflow_jobs(ci)["ca-pi-checks"]
        expected = reviewed_sdk_source_event_guards(ci, job)
        self.assertEqual(len(expected), 1)
        predicate = next(iter(expected))
        mutations = {
            "duplicate emitter": job.replace(self._SOURCE_ROLES["Emit original Pi SDK footer source qualification report"],
                self._SOURCE_ROLES["Emit original Pi SDK footer source qualification report"] + "\n" + self._SOURCE_ROLES["Emit original Pi SDK footer source qualification report"], 1),
            "original suite conditional": job.replace("        id: pi_sdk_observed\n", "        id: pi_sdk_observed\n        if: " + predicate + "\n", 1),
            "emitter always": job.replace(predicate, "always()", 1),
            "emitter predicate copied to other step": job + "\n      - name: Unknown evidence\n        if: " + predicate + "\n        run: echo skipped-verdict\n",
            "source uploader failed accepted": job.replace("steps.pi_sdk_source_upload.outcome == 'success'", "steps.pi_sdk_source_upload.outcome != 'success'", 1),
            "wrong source upload path": job.replace("path: ${{ runner.temp }}/pi-sdk-source-inputs/", "path: ${{ runner.temp }}/other/", 1),
            "wrong source artifact": job.replace("name: major-source-inputs-pi-sdk-footer", "name: unrelated-inputs", 1),
            "source upload overwrite": job.replace("overwrite: false", "overwrite: true", 1),
            "job suppression": job.replace("  ca-pi-checks:\n", "  ca-pi-checks:\n    continue-on-error: true\n", 1),
            "job write permission": job.replace("      contents: read\n", "      contents: write\n", 1),
            "job path-scope changed": job.replace("    if: needs.changes.outputs.ca-pi == 'true'", "    if: true", 1),
        }
        for name, broken_job in mutations.items():
            with self.subTest(mutation=name):
                self.assertNotEqual(broken_job, job)
                broken = ci.replace(job, broken_job, 1)
                with self.assertRaises((AssertionError, ValueError)):
                    reviewed_sdk_source_event_guards(broken, broken_job)
        with self.assertRaises(ValueError):
            reviewed_sdk_source_event_guards(ci, workflow_jobs(ci)["ca-pi-tools"])
        # A copied producer predicate never exempts a different enforced job.
        other = workflow_jobs(ci)["version-bump"]
        changed = other + "\n      - name: Unknown SDK exception\n        if: " + predicate + "\n        run: echo skipped-verdict\n"
        broken = ci.replace(other, changed, 1)
        with mock.patch.object(sys.modules[__name__], "CI_WORKFLOW") as workflow:
            workflow.read_text.return_value = broken
            with self.assertRaises(AssertionError):
                WorkflowContractTest("test_every_enforced_job_is_reachable_and_correctly_based_in_a_merge_group").test_every_enforced_job_is_reachable_and_correctly_based_in_a_merge_group()



if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--run-debug-suite":
        if os.environ.get("MAJOR_DEBUG_SOURCE_PROFILE"):
            from major_qualification_report import observe_original_debug_suite
            raise SystemExit(observe_original_debug_suite(REPO_ROOT, sys.argv, run_debug_suite))
        raise SystemExit(run_debug_suite(Path(sys.argv[2])))
    unittest.main()
