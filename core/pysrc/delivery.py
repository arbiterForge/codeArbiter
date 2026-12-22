#!/usr/bin/env python3
"""Resolve an explicitly selected forge or inspect and accept a local candidate."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit
from uuid import uuid4

from _gitexec import git_executable, local_read_git_env
from _workflowrecoverylib import _common_directory


def git(root, *args):
    result = subprocess.run([git_executable(), "--no-lazy-fetch", "--no-replace-objects", *args],
                            cwd=root, env=local_read_git_env(), capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError(f"Git {args[0]} failed. Inspect repository state before retrying.")
    return result.stdout.decode("utf-8").rstrip("\r\n")


def remote_identity(url):
    match = re.fullmatch(r"git@([A-Za-z0-9.-]+):([^\s]+)", url)
    if match:
        url = "ssh://git@" + match[1] + "/" + match[2]
    parts = urlsplit(url)
    if (parts.scheme not in ("https", "ssh") or not parts.hostname or parts.password is not None
            or parts.query or parts.fragment or parts.username not in (None, "git")
            or (parts.scheme == "https" and parts.username is not None)):
        raise ValueError("Resolve the remote to an approved HTTPS or SSH repository without credentials.")
    repo = parts.path.removeprefix("/").removesuffix(".git")
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo):
        raise ValueError("Expected one owner and one repository. Resolve aliases and nested paths first.")
    host = parts.hostname
    if parts.scheme == "https" and parts.port not in (None, 443):
        host += ":" + str(parts.port)
    return host, repo


def resolve(root, provider, remote, host, repository):
    if provider not in ("github", "gitea"):
        raise ValueError("Unsupported provider")
    if not remote or remote.startswith("-") or remote not in git(root, "remote").splitlines():
        raise ValueError("Choose the intended existing remote explicitly.")
    for flags in ([], ["--push"]):
        urls = git(root, "remote", "get-url", *flags, "--all", remote).splitlines()
        if len(urls) != 1 or remote_identity(urls[0]) != (host, repository):
            raise ValueError("Remote target mismatch or ambiguity. Resolve fetch and push targets.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*(?::[0-9]+)?", host) or (host == "github.com") != (provider == "github"):
        raise ValueError("Unsupported forge and host combination.")
    github = provider == "github"
    api = "https://api.github.com" if github else "https://" + host + "/api/v1"
    base = api + "/repos/" + repository
    return {"provider": provider, "repository": repository, "host": host,
            "cli": "gh" if github else "tea", "api": base,
            "pulls": base + "/pulls", "issues": base + "/issues", "releases": base + "/releases",
            "status": base + "/commits/{sha}/status",
            "diff": base + "/pulls/{number}" + ("" if github else ".diff"),
            "merge_method": "PUT" if github else "POST",
            "merge_head_field": "sha" if github else "head_commit_id",
            "authenticated": None, "merge_authorized": False}


def local_candidate(root, base, feature):
    if git(root, "remote") or git(root, "config", "--local", "--get", "codearbiter.delivery") != "local-only":
        raise ValueError("Local delivery requires explicit local-only configuration and no remote.")
    if base == feature or git(root, "config", "--local", "--get", "codearbiter.defaultBranch") != base:
        raise ValueError("Confirm the local default and select a distinct feature.")
    for branch in (base, feature):
        if branch.startswith("-") or git(root, "check-ref-format", "--branch", branch) != branch:
            raise ValueError("Use explicit branch names.")
    for state in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        if (root / git(root, "rev-parse", "--git-path", state)).exists():
            raise ValueError("Complete the current Git operation first.")
    if git(root, "symbolic-ref", "HEAD") != "refs/heads/" + feature:
        raise ValueError("Run from the checked-out feature.")
    if git(root, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("Resolve local worktree changes first.")
    if "branch refs/heads/" + base in git(root, "worktree", "list", "--porcelain").splitlines():
        raise ValueError("Release the default branch from its other worktree before local delivery.")
    old, head = [git(root, "rev-parse", "--verify", "refs/heads/" + x + "^{commit}") for x in (base, feature)]
    if head == old or git(root, "merge-base", old, head) != old:
        raise ValueError("Expected a new fast-forward candidate. Review a fresh candidate after divergence.")
    return {"base": base, "before": old, "feature": feature, "head": head,
            "tree": git(root, "rev-parse", head + "^{tree}"), "provider": "local-only"}


def integrate(root, candidate, proof, confirm):
    if not isinstance(proof, dict) or set(proof) != {"candidate", "checks", "reviews"}:
        raise ValueError("Provide exactly candidate, checks and reviews. Keep raw output separate.")
    if proof.get("candidate") != candidate:
        raise ValueError("Evidence must identify the current local candidate.")
    for key in ("checks", "reviews"):
        rows = proof.get(key)
        if not isinstance(rows, dict) or not rows or any(
                not name.strip() or result != "PASS" for name, result in rows.items()):
            raise ValueError("Required checks and independent reviews must all pass.")
        required = git(root, "config", "--local", "--get-all", "codearbiter." + key).splitlines()
        if not required or set(required) != set(rows):
            raise ValueError("Match the agreed required checks and reviewers exactly.")
    if not confirm(candidate, proof):
        raise ValueError("Local fast-forward was not confirmed.")
    common = _common_directory(root)
    directory = common / "codearbiter-local-delivery"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.resolve() != common.resolve() / directory.name:
        raise ValueError("Invalid evidence directory.")
    receipt = directory / (uuid4().hex + ".jsonl")
    base, feature = candidate["base"], candidate["feature"]
    for key in ("checks", "reviews"):
        if set(git(root, "config", "--local", "--get-all", "codearbiter." + key).splitlines()) != set(proof[key]):
            raise ValueError("Required evidence changed during confirmation.")
    if candidate != local_candidate(root, base, feature):
        raise ValueError("Candidate changed during confirmation.")
    with receipt.open("x", encoding="utf-8") as out:
        def record(row):
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()
            os.fsync(out.fileno())
        record({"state": "confirmed", "proof": proof})
        ref = "refs/heads/" + base
        transaction = ("start\nverify refs/heads/" + feature + " " + candidate["head"] +
                       "\nupdate " + ref + " " + candidate["head"] + " " + candidate["before"] +
                       "\nprepare\ncommit\n")
        subprocess.run([git_executable(), "update-ref", "--no-deref", "--stdin", "-m",
                        "codeArbiter reviewed local fast-forward"], cwd=root, env=local_read_git_env(),
                       input=transaction.encode(), capture_output=True, check=True, timeout=30)
        if git(root, "rev-parse", "--verify", ref) != candidate["head"]:
            raise ValueError("Local delivery changed during readback. Inspect the evidence directory.")
        record({"state": "verified", "head": candidate["head"]})
    return {"receipt": str(receipt), "candidate": candidate}


def authorize(candidate, proof):
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        return False
    print(json.dumps(proof, indent=2), file=sys.stderr)
    print("Verify every result independently. To approve this one local merge, enter the full head ID.",
          file=sys.stderr)
    return input() == candidate["head"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("github", "gitea", "local-only"))
    for flag in ("remote", "host", "repository", "base", "feature", "integrate"):
        parser.add_argument("--" + flag)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    try:
        if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
            raise ValueError("Run at the worktree root.")
        if args.provider == "local-only":
            if not args.base or not args.feature:
                parser.error("provide --base and --feature")
            result = local_candidate(root, args.base, args.feature)
            if args.integrate:
                result = integrate(root, result, json.loads(Path(args.integrate).read_text("utf-8")), authorize)
        else:
            if args.integrate or not all((args.remote, args.host, args.repository)):
                parser.error("provide --remote, --host and --repository for hosted discovery")
            result = resolve(root, args.provider, args.remote, args.host, args.repository)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, AttributeError) as error:
        print(f"Delivery stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
