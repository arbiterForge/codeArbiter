#!/usr/bin/env python3
"""Build this standalone module offline. No host payload is enabled by a build."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core/pysrc"))
from _artifactmanifestlib import CONTRACT as MANIFEST_CONTRACT, validate_release_manifest

QUALIFICATION_FORMAT = "codearbiter.artifact-qualification/0.1.0"
QUALIFICATION_WORKFLOW = ".github/workflows/ci.yml"
QUALIFICATION_JOB = "artifact-engine"
QUALIFIED_CI_PLATFORMS = frozenset({
    "linux/amd64", "linux/arm64", "windows/amd64", "windows/arm64",
    "darwin/amd64", "darwin/arm64",
})
NATIVE_TESTS = [
    "artifact-bridge", "artifact-conformance", "artifact-native", "artifact-package",
    "go-test", "go-vet",
]


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate context observation field")
        value[key] = item
    return value


def load_context_observation(path: Path, go_digest: str | None = None) -> dict:
    """Bind six real finite Go outcomes to this checkout and pinned Go tool.

    Without `go_digest` the tool is this host's Go executable. An off-host
    issuer passes the native stamp's recorded Go digest instead."""
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("context native observation must be an independent real file")
    raw = path.read_bytes()
    if len(raw) > 65_536:
        raise ValueError("context native observation exceeds its bound")
    record = json.loads(raw, object_pairs_hook=_unique_object)
    scripts = Path(__file__).resolve().parents[1] / ".github" / "scripts"
    sys.path.insert(0, str(scripts))
    try:
        import _contextverificationlib as bridge
        import test_context_native as context_tests
    finally:
        sys.path.remove(str(scripts))
    module = Path(__file__).resolve().parents[1] / "core" / "artifacts"
    if go_digest is None:
        go_name = shutil.which("go")
        if go_name is None:
            raise ValueError("pinned Go executable is unavailable")
        go_digest = hashlib.sha256(Path(go_name).resolve(strict=True).read_bytes()).hexdigest()
    elif re.fullmatch(r"[0-9a-f]{64}", go_digest) is None:
        raise ValueError("recorded Go executable digest is malformed")
    expected = {
        "TestContextRepresentationBoundary": (context_tests.SOURCE, context_tests.SUBTESTS),
        "TestContextDocumentContract": (context_tests.DOCUMENT_SOURCE, context_tests.DOCUMENT_SUBTESTS),
        "TestContextMarkdownPreservation": (context_tests.MARKDOWN_SOURCE, context_tests.MARKDOWN_SUBTESTS),
        "TestContextBoundedRender": (context_tests.RENDER_SOURCE, context_tests.RENDER_SUBTESTS),
        "TestContextMutationAdmission": (context_tests.MUTATION_SOURCE, context_tests.MUTATION_SUBTESTS),
        "TestContextRecoveryAndPaths": (context_tests.RECOVERY_SOURCE, context_tests.RECOVERY_SUBTESTS),
    }
    if (not isinstance(record, dict) or set(record) != {"format", "module_sha256", "go_sha256", "cases"}
            or record["format"] != "codearbiter.context-native-observation/0.1.0"
            or record["module_sha256"] != bridge.hash_go_module(module)
            or record["go_sha256"] != go_digest
            or not isinstance(record["cases"], list)
            or len(record["cases"]) != len(expected)):
        raise ValueError("context native observation lacks exact source/tool identity")
    seen = set()
    for case in record["cases"]:
        if not isinstance(case, dict) or set(case) != {
                "name", "subtests", "source_sha256", "stdout_sha256",
                "stderr_sha256", "exit_code"}:
            raise ValueError("context native observation has an invalid case")
        name = case["name"]
        if name not in expected or name in seen or case["exit_code"] != 0:
            raise ValueError("context native observation has a missing or failed case")
        source, subtests = expected[name]
        if (case["subtests"] != list(subtests)
                or case["source_sha256"] != hashlib.sha256(source.read_bytes()).hexdigest()
                or any(not isinstance(case[field], str) or re.fullmatch(r"[0-9a-f]{64}", case[field]) is None
                       for field in ("stdout_sha256", "stderr_sha256"))):
            raise ValueError("context native observation case drifted")
        seen.add(name)
    if seen != set(expected):
        raise ValueError("context native observation omitted required cases")
    return record


def recorded_native_binding(candidate: Path, binding_path: Path, platform_name: str) -> dict:
    """Check the native builder's same-run stamp for an off-host issuer."""
    scripts = Path(__file__).resolve().parents[1] / ".github" / "scripts"
    sys.path.insert(0, str(scripts))
    try:
        import ci20_native_binding as binding
    finally:
        sys.path.remove(str(scripts))
    try:
        return binding.recorded(candidate, binding_path, platform_name)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"recorded native binding refused: {error}") from error


def write_qualification(candidate: Path, destination: Path,
                        context_observation: Path | None = None,
                        native_binding: Path | None = None) -> None:
    """Emit the exact-host receipt only inside the protected CI job.

    On the native host, the host's own `go env` and Go executable bind the
    receipt. With `native_binding`, a single issuer qualifies each platform
    from that platform's same-run stamp instead (plan CI20-04b)."""
    source_commit = os.environ.get("GITHUB_SHA", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    workflow_ref = os.environ.get("GITHUB_WORKFLOW_REF", "")
    expected_platform = os.environ.get("EXPECTED_ARTIFACT_PLATFORM", "")
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_JOB") != QUALIFICATION_JOB
            or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
            or not re.fullmatch(r"[1-9][0-9]*", run_id)
            or expected_platform not in QUALIFIED_CI_PLATFORMS
            or f"/{QUALIFICATION_WORKFLOW}@" not in workflow_ref):
        raise SystemExit("native qualification receipts are emitted only by the protected exact-host CI job")
    repo = Path(__file__).resolve().parents[1]
    actual_commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True, encoding="utf-8"
    ).strip()
    if actual_commit != source_commit:
        raise SystemExit("qualification source commit does not match the checked-out tree")
    manifest_path = candidate / "release.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("format") != QUALIFICATION_FORMAT.replace(
            "qualification", "release") or manifest.get("version") != "0.1.0"
            or manifest.get("protocol") != "codearbiter.artifact-api/0.1.0"
            or manifest.get("schema_version") != "0.3.2"):
        raise SystemExit("candidate identity is not eligible for native qualification")
    entries = manifest.get("binaries")
    if not isinstance(entries, dict) or len(entries) != 1:
        raise SystemExit("qualification requires exactly one native candidate")
    platform_name, entry = next(iter(entries.items()))
    if native_binding is None:
        goos = subprocess.check_output(["go", "env", "GOOS"], text=True).strip()
        goarch = subprocess.check_output(["go", "env", "GOARCH"], text=True).strip()
        host_mismatch = platform_name != f"{goos}/{goarch}"
    elif context_observation is None:
        raise SystemExit("recorded qualification requires the native context observation")
    else:
        # The native builder's stamp stands in for this host's toolchain.
        host_mismatch = False
    if (platform_name != expected_platform or host_mismatch
            or entry.get("native_tested") is not True):
        raise SystemExit("candidate platform does not match the exact host")
    go_digest = (None if native_binding is None
                 else recorded_native_binding(candidate, native_binding, platform_name)["go_sha256"])
    binary = candidate / entry["file"]
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    if digest != entry.get("sha256"):
        raise SystemExit("candidate digest changed before qualification")
    if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
        raise SystemExit("qualification output must be a new file in an existing directory")
    receipt = {
        "format": QUALIFICATION_FORMAT,
        "source_commit": source_commit,
        "workflow": QUALIFICATION_WORKFLOW,
        "run_id": run_id,
        "job": QUALIFICATION_JOB,
        "platform": platform_name,
        "binary_sha256": digest,
        "version": manifest["version"],
        "protocol": manifest["protocol"],
        "schema_version": manifest["schema_version"],
        "native_tests": NATIVE_TESTS,
    }
    if context_observation is not None:
        receipt["context_native"] = load_context_observation(context_observation, go_digest)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--skip-tests", action="store_true", help="development only; marks binary unqualified")
    parser.add_argument("--npm-binding-observations", type=Path,
                        help="opt-in original Python/npm producer identities; no second test run")
    parser.add_argument("--test-observation", type=Path,
                        help="create-only named outcomes from the existing native module test run")
    parser.add_argument("--qualify-existing", type=Path)
    parser.add_argument("--qualification-output", type=Path)
    parser.add_argument("--context-native-observation", type=Path)
    parser.add_argument("--native-binding", type=Path,
                        help="CI only: qualify off-host from the native builder's same-run stamp")
    args = parser.parse_args()
    if args.qualify_existing is not None or args.qualification_output is not None:
        if args.output is not None or args.skip_tests or args.test_observation is not None or args.npm_binding_observations is not None or args.qualify_existing is None or args.qualification_output is None:
            parser.error("qualification mode requires --qualify-existing and --qualification-output only")
        write_qualification(args.qualify_existing.resolve(strict=True),
                            args.qualification_output.absolute(),
                            args.context_native_observation.absolute()
                            if args.context_native_observation is not None else None,
                            args.native_binding.absolute()
                            if args.native_binding is not None else None)
        print(json.dumps({"qualification": str(args.qualification_output.absolute())}, indent=2))
        return
    if args.output is None:
        parser.error("--output is required when building a candidate")
    if args.context_native_observation is not None or args.native_binding is not None:
        parser.error("--context-native-observation and --native-binding require qualification mode")
    if args.skip_tests and args.npm_binding_observations is not None:
        parser.error("--npm-binding-observations requires actual native tests")
    if args.skip_tests and args.test_observation is not None:
        parser.error("--test-observation requires the actual native tests")
    repo = Path(__file__).resolve().parents[1]
    module = repo / "core/artifacts"
    from _firstproject import require_git
    try:
        require_git()
    except ValueError as error:
        parser.error(str(error))
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off", CGO_ENABLED="0")
    env.pop("CA_NATIVE_NPM_BINDING_OBSERVATION_DIR", None)
    if args.npm_binding_observations is not None:
        identities = args.npm_binding_observations.resolve()
        if identities.exists() or identities.is_relative_to(repo):
            parser.error("npm identities require a new external owned directory")
        identities.mkdir(mode=0o700)
        env["CA_NATIVE_NPM_BINDING_OBSERVATION_DIR"] = str(identities)
    goos = subprocess.check_output(["go", "env", "GOOS"], env=env, text=True).strip()
    goarch = subprocess.check_output(["go", "env", "GOARCH"], env=env, text=True).strip()
    if goos not in {"linux", "darwin", "windows"}:
        raise SystemExit("No qualified native repository backend exists for this platform.")
    native_os = platform.system().lower()
    native_arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    if not args.skip_tests and (goos, goarch) != (native_os, native_arch):
        raise SystemExit("Native qualification requires the actual host target; unset cross-build GOOS/GOARCH or use --skip-tests.")
    if not args.skip_tests:
        # An explicit bound replaces Go's implicit 10-minute per-package default.
        # Every listed test still runs once; isolated processes use the host's cores.
        test_command = [sys.executable, str(repo / "tools/go_test_parallel.py"), "--module", str(module),
                        "--timeout", "30m"]
        if args.test_observation is not None:
            test_command.extend(("--observation", str(args.test_observation.absolute())))
        subprocess.run(test_command, cwd=module, env=env, check=True)
        subprocess.run(["go", "vet", "./..."], cwd=module, env=env, check=True)
    name = f"ca-artifact-{goos}-{goarch}" + (".exe" if goos == "windows" else "")
    subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w", "-o", str(output/name), "./cmd/ca-artifact"], cwd=module, env=env, check=True)
    executable = output/name
    if goos != "windows":
        executable.chmod(0o755)
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    manifest = {"format":MANIFEST_CONTRACT["format"], "version":"0.1.0", "protocol":MANIFEST_CONTRACT["protocol"], "schema_version":MANIFEST_CONTRACT["schema_version"], "binaries":{f"{goos}/{goarch}":{"file":name,"sha256":digest,"native_tested":not args.skip_tests}}}
    validate_release_manifest(manifest)
    (output/"release.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(json.dumps({"binary":str(executable),"sha256":digest,"toolchain":subprocess.check_output(["go","version"],text=True).strip(),"platform":platform.platform(),"module_tests_passed":not args.skip_tests,"upstream_host_qualified":False},indent=2))

if __name__ == "__main__":
    main()
