#!/usr/bin/env python3
"""Validate and observe RA-11 first-containing Release declarations.

Declaration checks are repository-local and hermetic. Only the separate
retirement mode reads GitHub, and only after a named approval matches.
Observation consumes raw
`gh api --include` responses captured by the release workflow. Pre-publication
lookup consumes the complete authenticated `gh api --paginate --slurp` Release
list, because GitHub's by-tag endpoint exposes published Releases only and can
hide a draft behind 404. A Git tag is install evidence, not publication evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import NamedTuple


REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "core/pysrc"))
from _gitexec import local_read_git_env  # noqa: E402
sys.path.insert(0, str(REPO / "tools"))
from command_compatibility import (  # noqa: E402
    APPROVED_RETIREMENTS, ReleaseIdentity, RetirementDecision, retirement_decisions,
    retirement_routes, validate_migration_notice, validate_removal_policy,
)
REGISTRY_PATH = Path("core/surface/command-routes.json")
TARGETS = {
    "claude": {
        "manifest": Path("plugins/ca/.claude-plugin/plugin.json"),
        "tagPrefix": "v",
    },
    "codex": {
        "manifest": Path("plugins/ca-codex/.codex-plugin/plugin.json"),
        "tagPrefix": "ca-codex-v",
    },
    "pi": {
        "manifest": Path("plugins/ca-pi/package.json"),
        "tagPrefix": "ca-pi-v",
    },
}
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$", re.ASCII)
STABLE_TAG_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
HTTP_STATUS = re.compile(r"^HTTP/\S+\s+(\d{3})(?:\s|$)")
COMMIT = re.compile(r"^[0-9a-f]{40}$")


class ContractError(ValueError):
    """The committed declaration or supplied evidence is invalid."""


class Declaration(NamedTuple):
    target: str
    version: str
    tag: str
    manifest: Path
    manifest_version: str


def strict_version(value: object, where: str) -> tuple[int, int, int]:
    match = SEMVER.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ContractError(f"{where} must be a strict semantic version")
    try:
        return tuple(int(part) for part in match.groups())
    except ValueError as error:
        raise ContractError(f"{where} exceeds the supported version range") from error


def validate_target_declaration(
    target: str,
    metadata: object,
    manifest_version: object,
    tag_prefix: str,
    manifest: Path = Path("manifest.json"),
) -> Declaration:
    where = f"compatibility.targets.{target}"
    required = {"publishedWithoutMetadata", "firstContainingRelease"}
    if not isinstance(metadata, dict) or set(metadata) != required:
        raise ContractError(f"{where} must contain exactly {sorted(required)!r}")
    baseline = strict_version(metadata["publishedWithoutMetadata"], f"{where}.publishedWithoutMetadata")
    first_text = metadata["firstContainingRelease"]
    first = strict_version(first_text, f"{where}.firstContainingRelease")
    current = strict_version(manifest_version, f"{manifest}.version")
    if first <= baseline:
        raise ContractError(f"{where}.firstContainingRelease must follow the published baseline")
    if current < first:
        raise ContractError(
            f"{manifest}.version {manifest_version} is behind declared first-containing "
            f"release {first_text}"
        )
    return Declaration(target, first_text, f"{tag_prefix}{first_text}", manifest, manifest_version)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("duplicate field in command-route evidence")
        result[key] = value
    return result


def _registry(repo):
    try:
        return json.loads((repo / REGISTRY_PATH).read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_fields)
    except (OSError, ValueError) as error:
        raise ContractError(f"cannot read {REGISTRY_PATH}") from error


def load_declarations(repo: Path, registry=None) -> tuple[Declaration, ...]:
    if registry is None:
        registry = _registry(repo)
    compatibility = registry.get("compatibility") if isinstance(registry, dict) else None
    if not isinstance(compatibility, dict):
        raise ContractError("registry compatibility must be an object")
    if set(compatibility) != {"clockStarts", "removalRequires", "targets"}:
        raise ContractError("registry compatibility must contain exactly clockStarts, removalRequires and targets")
    try:
        validate_removal_policy(compatibility["removalRequires"])
    except ValueError as error:
        raise ContractError(str(error)) from error
    if compatibility.get("clockStarts") != "confirmed-non-draft-github-release":
        raise ContractError(
            "compatibility.clockStarts must be 'confirmed-non-draft-github-release'"
        )
    targets = compatibility.get("targets")
    if not isinstance(targets, dict) or set(targets) != set(TARGETS):
        raise ContractError(f"compatibility.targets must be exactly {sorted(TARGETS)!r}")

    declarations = []
    for target, config in TARGETS.items():
        manifest = config["manifest"]
        try:
            manifest_document = json.loads((repo / manifest).read_text(encoding="utf-8"),
                                           object_pairs_hook=_unique_fields)
            manifest_version = manifest_document["version"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ContractError(f"cannot read {manifest}.version: {error}") from error
        declarations.append(
            validate_target_declaration(
                target,
                targets[target],
                manifest_version,
                config["tagPrefix"],
                manifest,
            )
        )
    return tuple(declarations)


def parse_api_response(exit_code: int, response: str) -> tuple[str, dict | None]:
    normalized = response.replace("\r\n", "\n")
    statuses = [
        int(match.group(1))
        for line in normalized.splitlines()
        if (match := HTTP_STATUS.match(line))
    ]
    if not statuses:
        return "unavailable", None
    status = statuses[-1]
    if status == 404:
        return "missing", None
    if status != 200 or exit_code != 0 or "\n\n" not in normalized:
        return "unavailable", None
    body = normalized.rsplit("\n\n", 1)[1].strip()
    try:
        release = json.loads(body)
    except json.JSONDecodeError:
        return "unavailable", None
    if not isinstance(release, dict):
        return "unavailable", None
    return "available", release


def classify_release_list(expected_tag: str, exit_code: int, response: str) -> str:
    """Classify a complete authenticated Release listing before tag mutation."""
    if exit_code != 0:
        return "api-unavailable"
    try:
        pages = json.loads(response, object_pairs_hook=_unique_fields)
    except ValueError:
        return "mismatch"
    if not isinstance(pages, list) or not pages:
        return "mismatch"

    matches = []
    for page in pages:
        if not isinstance(page, list):
            return "mismatch"
        for release in page:
            if (
                not isinstance(release, dict)
                or not isinstance(release.get("tag_name"), str)
                or not isinstance(release.get("draft"), bool)
            ):
                return "mismatch"
            if release["tag_name"] == expected_tag:
                matches.append(release)
    if not matches:
        return "missing"
    if len(matches) != 1:
        return "mismatch"
    return "draft" if matches[0]["draft"] else "published"


def classify_release_state(
    *,
    expected_tag: str,
    expected_version: str,
    evidence: object,
    require_route_registry: bool = True,
) -> str:
    if not isinstance(evidence, dict):
        return "mismatch"
    lookup = evidence.get("lookup")
    if lookup == "unavailable":
        return "api-unavailable"
    if lookup not in {"available", "missing"}:
        return "mismatch"

    tag_exists = evidence.get("tagExists")
    if tag_exists is False:
        return "planned" if lookup == "missing" and evidence.get("release") is None else "mismatch"
    if tag_exists is not True:
        return "mismatch"

    tag_commit = evidence.get("tagCommit")
    if (
        not isinstance(tag_commit, str)
        or COMMIT.fullmatch(tag_commit) is None
        or (require_route_registry and (
            evidence.get("tagContainsRegistry") is not True
            or evidence.get("tagRegistryMatches") is not True))
        or evidence.get("tagManifestVersion") != expected_version
    ):
        return "mismatch"
    if lookup == "missing":
        return "tag-only" if evidence.get("release") is None else "mismatch"

    release = evidence.get("release")
    if not isinstance(release, dict) or not isinstance(release.get("draft"), bool):
        return "mismatch"
    if release["draft"]:
        return "draft"
    target = release.get("target_commitish")
    # The tag's commit (read from Git) is the identity. A Release created
    # against an existing tag records a branch name such as "main" as its
    # mutable target_commitish; only a commit-shaped value can contradict it.
    if (
        release.get("tag_name") != expected_tag
        or not isinstance(target, str)
        or not target.strip()
        or (COMMIT.fullmatch(target.lower()) is not None and target.lower() != tag_commit)
    ):
        return "mismatch"
    return "published"


OBSERVATION_FORMAT = "codearbiter.route-publication-observation/0.1.0"


def _release_for(expected_tag: str, exit_code: int, response: str,
                 visibility: str) -> tuple[str, dict | None]:
    """Map a Release list without inferring the absence of hidden drafts."""
    state = classify_release_list(expected_tag, exit_code, response)
    if state == "api-unavailable":
        return "unavailable", None
    if state == "missing":
        return ("missing" if visibility == "draft-inclusive" else "unavailable"), None
    if state == "mismatch":
        return "mismatch", None
    pages = json.loads(response)
    release = next(r for page in pages for r in page if r["tag_name"] == expected_tag)
    return "available", release


def record_observations(repo: Path, declarations, exit_code: int, response: str, *,
                        source: str, run_id: str, observed_at: str,
                        visibility: str = "public") -> dict:
    """Non-mutating observation of every declared first-containing Release.

    Publication clocks start only from an observed non-draft Release. An
    unreadable listing or absence from a draft-hidden public listing is
    `api-unavailable` (unknown), never `published`, and
    the record carries no removal authority: alias removal stays a separate,
    explicitly approved decision (`compatibility.removalRequires`).
    """
    rows = []
    for declaration in declarations:
        lookup, release = _release_for(declaration.tag, exit_code, response, visibility)
        evidence = collect_tag_evidence(repo, declaration)
        if lookup == "mismatch":
            state = "mismatch"
        else:
            evidence.update({"lookup": lookup, "release": release})
            state = classify_release_state(expected_tag=declaration.tag,
                                           expected_version=declaration.version,
                                           evidence=evidence)
        rows.append({
            "target": declaration.target, "tag": declaration.tag,
            "first_containing_version": declaration.version, "state": state,
            "tag_commit": evidence.get("tagCommit") or None,
            "release_id": release.get("id") if isinstance(release, dict) else None,
            "release_draft": release.get("draft") if isinstance(release, dict) else None,
        })
    return {
        "format": OBSERVATION_FORMAT, "observed_at": observed_at,
        "source_commit": source, "workflow_run": run_id,
        "release_visibility": visibility,
        "clock_starts": "confirmed-non-draft-github-release",
        "removal_authorization": "not-evaluated",
        "observations": rows,
    }


def record_site_observations(repo: Path, exit_code: int, response: str, *, visibility: str) -> list[dict]:
    """Observe each current stable Docs tag independently of the frozen route clock."""
    rows = []
    for target, config in TARGETS.items():
        prefix = config["tagPrefix"]
        result = _git(repo, "tag", "--list", "--sort=refname", prefix + "*", check=False)
        stable = []
        for tag in result.stdout.splitlines():
            match = STABLE_TAG_VERSION.fullmatch(tag.removeprefix(prefix))
            if tag.startswith(prefix) and match:
                stable.append((tuple(map(int, match.groups())), tag))
        if result.returncode or not stable:
            continue
        highest = max(version for version, _ in stable)
        # Build metadata does not affect SemVer precedence. Resolve ties by
        # the first Git refname, as the Docs tag selector also does.
        tag = min(tag for version, tag in stable if version == highest)
        version = tag.removeprefix(prefix)
        ref = f"refs/tags/{tag}"
        try:
            commit = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
        except subprocess.CalledProcessError:
            continue
        version_at_tag = None
        try:
            manifest = json.loads(_git(repo, "show", f"{commit}:{config['manifest'].as_posix()}").stdout)
            if isinstance(manifest, dict):
                version_at_tag = manifest.get("version")
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            pass
        lookup, release = _release_for(tag, exit_code, response, visibility)
        evidence = {"tagExists": True, "tagCommit": commit, "tagManifestVersion": version_at_tag,
                    "lookup": lookup, "release": release}
        state = classify_release_state(expected_tag=tag, expected_version=version, evidence=evidence,
                                       require_route_registry=False)
        rows.append({
            "target": target, "tag": tag, "version": version, "tag_commit": commit, "state": state,
            "release_id": release.get("id") if isinstance(release, dict) else None,
            "release_draft": release.get("draft") if isinstance(release, dict) else None,
        })
    return rows


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    executable = shutil.which("git")
    if not executable:
        raise OSError("Git is required for local release observation")
    return subprocess.run(
        [str(Path(executable).resolve(strict=True)), "--no-replace-objects", "--no-lazy-fetch", *args],
        cwd=repo,
        env=local_read_git_env(),
        check=check,
        capture_output=True,
        encoding="utf-8",
    )


def collect_tag_evidence(repo: Path, declaration: Declaration, *, retiring=()) -> dict:
    ref = f"refs/tags/{declaration.tag}"
    if not retiring and _git(repo, "show-ref", "--verify", "--quiet", ref, check=False).returncode != 0:
        return {
            "tagExists": False,
            "tagCommit": None,
            "tagContainsRegistry": False,
            "tagRegistryMatches": False,
            "tagManifestVersion": None,
        }
    if retiring:
        # Immutable proof reads disable replacement objects and lazy fetch.
        # The mutable tag ref and its peel must be read anew at finalization.
        from major_readiness import blob, command
        tag_object, commit = command([
            "git", "--no-replace-objects", "--no-lazy-fetch", "rev-parse", ref, f"{ref}^{{commit}}",
        ], cwd=repo).decode("ascii").splitlines()

        def read(path):
            return blob(repo, commit, path).decode("utf-8")
    else:
        def read(path):
            return _git(repo, "show", f"{commit}:{path}").stdout

    try:
        if retiring:
            contains = True  # A missing blob fails the immutable read below.
        else:
            tag_object = None
            commit = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
            contains = _git(repo, "ls-tree", "--name-only", commit, "--", REGISTRY_PATH.as_posix()
                            ).stdout.splitlines() == [REGISTRY_PATH.as_posix()]
        tag_registry = json.loads(read(REGISTRY_PATH.as_posix()), object_pairs_hook=_unique_fields) if contains else None
        tag_manifest = json.loads(read(declaration.manifest.as_posix()), object_pairs_hook=_unique_fields)
        matches = (
            isinstance(tag_registry, dict)
            and tag_registry.get("compatibility", {}).get("targets", {}).get(
                declaration.target, {}
            ).get("firstContainingRelease") == declaration.version
        )
        manifest_version = tag_manifest.get("version") if isinstance(tag_manifest, dict) else None
    except (subprocess.CalledProcessError, ValueError, AttributeError):
        tag_object, commit, contains, matches, manifest_version = "", "", False, False, None
    if retiring and matches:
        retirement_routes(tag_registry, historical=True)
        for route in retiring:
            try:
                notice = read(f"core/surface/commands/{route}.md")
            except ValueError as error:
                raise ContractError(f"{route}: missing tagged migration notice") from error
            validate_migration_notice(route, notice)
    return {
        "tagExists": True,
        "tagObject": tag_object,
        "tagCommit": commit,
        "tagContainsRegistry": contains,
        "tagRegistryMatches": matches,
        "tagManifestVersion": manifest_version,
    }


def _github_read(path, *, paginate=False):
    """Authenticated read-only requests to the fixed repository, with no cache."""
    from major_readiness import REPOSITORY, command

    args = ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    if paginate:
        args.extend(("--paginate", "--slurp"))
    return command([*args, f"repos/{REPOSITORY}/{path}"]).decode("utf-8")


def _published_history(repo, declarations, routes):
    """Bind a fresh Release list and each remote ref to the actual tagged payloads."""
    response = _github_read("releases?per_page=100", paginate=True)
    result = []
    for declaration in declarations:
        lookup, release = _release_for(declaration.tag, 0, response, "public")
        if lookup != "available" or type(release.get("id")) is not int or release["id"] <= 0:
            raise ContractError(f"{declaration.tag}: missing or invalid Release identity")
        evidence = collect_tag_evidence(repo, declaration, retiring=routes)
        state = classify_release_state(
            expected_tag=declaration.tag, expected_version=declaration.version,
            evidence=dict(evidence, lookup=lookup, release=release))
        if state != "published":
            raise ContractError(f"{declaration.tag}: expected published Release, got {state}")
        ref = json.loads(_github_read(f"git/ref/tags/{declaration.tag}"), object_pairs_hook=_unique_fields)
        kind = "commit" if evidence["tagObject"] == evidence["tagCommit"] else "tag"
        if (not isinstance(ref, dict) or ref.get("ref") != f"refs/tags/{declaration.tag}"
                or not isinstance(ref.get("object"), dict) or ref["object"].get("type") != kind
                or ref["object"].get("sha") != evidence["tagObject"]):
            raise ContractError(f"{declaration.tag}: remote and local tag identities differ")
        result.append(ReleaseIdentity(declaration.target, declaration.tag, evidence["tagObject"],
                                      evidence["tagCommit"], release["id"]))
    if len({row.release_id for row in result}) != len(result):
        raise ContractError("duplicate published Release identity")
    return tuple(result)


def _verify_decision(repo: Path, decision: RetirementDecision):
    from major_readiness import command
    raw = command(["git", "--no-replace-objects", "--no-lazy-fetch", "cat-file", "blob",
                   decision.decision_blob], cwd=repo)
    if not raw or hashlib.sha256(raw).hexdigest() != decision.decision_sha256:
        raise ContractError(f"{decision.route}: approved decision bytes do not match")


def check_retirements(repo, registry, declarations, *, live):
    """Evaluate only a changed alias set. Never authorize from the observer."""
    routes = retirement_routes(registry)
    if not routes:
        return ()
    versions = {declaration.target: declaration.manifest_version for declaration in declarations}
    decisions = retirement_decisions(routes, versions, APPROVED_RETIREMENTS)
    if not live:
        raise ContractError("changed aliases require the live retirement gate")
    from major_readiness import blob_transaction
    for decision in decisions:
        _verify_decision(repo, decision)
    with blob_transaction(repo):
        initial = _published_history(repo, declarations, routes)
        if any(decision.publications != initial for decision in decisions):
            raise ContractError("publication history differs from the approved removal decision")
        final = _published_history(repo, declarations, routes)
    current = _registry(repo)
    if (initial != final or current != registry
            or load_declarations(repo, current) != declarations):
        raise ContractError("candidate or publication history changed; revalidate the removal")
    return routes


def _read_observation(evidence_dir: Path, target: str) -> tuple[str, dict | None]:
    try:
        exit_code = int((evidence_dir / f"{target}.exit").read_text(encoding="utf-8").strip())
        response = (evidence_dir / f"{target}.http").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return "unavailable", None
    return parse_api_response(exit_code, response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("api-lookup", "declarations", "plan", "observe", "record", "retirement"))
    parser.add_argument("--repo", type=Path, default=REPO)
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--expected-tag")
    parser.add_argument("--api-response", type=Path)
    parser.add_argument("--api-exit", type=int)
    parser.add_argument("--releases", type=Path, help="record: observed Release list")
    parser.add_argument("--releases-exit", type=int, help="record: exit code of that listing")
    parser.add_argument("--releases-visibility", choices=("public", "draft-inclusive"),
                        default="public", help="record: visibility actually established by the reader")
    parser.add_argument("--source", help="record: the observing workflow's source commit")
    parser.add_argument("--run-id", default="", help="record: the observing workflow run")
    parser.add_argument("--ci-run-id", help="record: selected original successful Core run ID")
    parser.add_argument("--output", type=Path, help="record: observation JSON to write")
    parser.add_argument("--summary", type=Path, help="record: Markdown summary to append")
    args = parser.parse_args(argv)

    if args.mode == "api-lookup":
        if args.expected_tag is None or args.api_response is None or args.api_exit is None:
            parser.error("api-lookup requires --expected-tag, --api-response, and --api-exit")
        try:
            response = args.api_response.read_text(encoding="utf-8")
        except OSError:
            state = "api-unavailable"
        else:
            state = classify_release_list(args.expected_tag, args.api_exit, response)
        print(state)
        if state not in {"missing", "published"}:
            print(
                f"command-route release lookup for {args.expected_tag} is {state}; "
                "refusing publication before tag mutation",
                file=sys.stderr,
            )
            return 1
        return 0

    repo = args.repo.resolve()
    qualified_record = args.mode == "record" and args.ci_run_id is not None
    if qualified_record:
        if not re.fullmatch(r"[1-9][0-9]*", args.ci_run_id) or not re.fullmatch(r"[1-9][0-9]*", args.run_id):
            parser.error("record requires positive release and selected Core run ids")
        if args.source is None or COMMIT.fullmatch(args.source) is None:
            parser.error("record requires --source as a full commit id")
        if _git(repo, "rev-parse", "--verify", "HEAD").stdout.strip() != args.source:
            parser.error("record checkout differs from the selected release source")
    try:
        registry = _registry(repo)
        declarations = load_declarations(repo, registry)
    except ContractError as error:
        if not qualified_record:
            print(f"command-route release contract: {error}", file=sys.stderr)
            return 2
        # A selected historical source may predate the clock declarations.
        # Keep that role explicitly unknown while observing the Docs tags.
        print("command-route publication declarations are unavailable for the selected source.", file=sys.stderr)
        declarations = ()

    if args.mode == "plan":
        for declaration in declarations:
            print(f"{declaration.target}\t{declaration.tag}")
        return 0
    if args.mode in {"declarations", "retirement"}:
        try:
            routes = check_retirements(repo, registry, declarations, live=args.mode == "retirement")
        except (ValueError, OSError) as error:
            print(f"command-route retirement refused: {error}", file=sys.stderr)
            return 2
        if args.mode == "retirement":
            print(f"Retirement eligibility verified for {', '.join(routes)}." if routes
                  else "All compatibility aliases retained. No retirement assessed.")
            return 0
        for declaration in declarations:
            print(
                f"{declaration.target}: first-containing candidate {declaration.tag}; "
                f"current manifest {declaration.manifest_version}"
            )
        return 0
    if args.mode == "record":
        if args.releases is None or args.releases_exit is None or args.output is None:
            parser.error("record requires --releases, --releases-exit and --output")
        if args.source is None or COMMIT.fullmatch(args.source) is None:
            parser.error("record requires --source as a full commit id")
        try:
            response = args.releases.read_text(encoding="utf-8")
            exit_code = args.releases_exit
        except OSError:
            response, exit_code = "", 1
        from datetime import datetime, timezone
        document = record_observations(
            repo, declarations, exit_code, response, source=args.source,
            run_id=args.run_id, visibility=args.releases_visibility,
            observed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        if qualified_record:
            document["ci_run_id"] = args.ci_run_id
            document["route_clock_status"] = "observed" if declarations else "declarations-unavailable"
            document["site_observations"] = record_site_observations(repo, exit_code, response,
                                                                     visibility=args.releases_visibility)
        args.output.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
        lines = [f"{row['target']}: {row['tag']}: {row['state']}"
                 for row in document["observations"]]
        print("\n".join(lines))
        if args.summary:
            with args.summary.open("a", encoding="utf-8") as stream:
                stream.write("### Command-route publication observation\n\n"
                             + "".join(f"- `{line}`\n" for line in lines)
                             + "\nObservation only: it starts no removal and undoes nothing.\n")
        # Observation never fails or reverses a settled publication.
        return 0
    if args.evidence_dir is None:
        parser.error("observe requires --evidence-dir")

    states = []
    for declaration in declarations:
        lookup, release = _read_observation(args.evidence_dir, declaration.target)
        evidence = collect_tag_evidence(repo, declaration)
        evidence.update({"lookup": lookup, "release": release})
        state = classify_release_state(
            expected_tag=declaration.tag,
            expected_version=declaration.version,
            evidence=evidence,
        )
        states.append(state)
        print(f"{declaration.target}: {declaration.tag}: {state}")
    return 0 if all(state == "published" for state in states) else 1


if __name__ == "__main__":
    raise SystemExit(main())
