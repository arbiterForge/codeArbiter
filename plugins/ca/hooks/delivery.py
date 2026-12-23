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



class Gitea:
    """Use a user-selected, authenticated instance transport with redirects disabled."""

    def __init__(self, target, send):
        if target["provider"] != "gitea":
            raise ValueError("Expected a resolved Gitea target")
        self.target = dict(target)
        self.send = send

    @classmethod
    def https(cls, target, approved_api, credentials, permit, *, context=None):
        """Bind a host-provided credential callback and explicit per-write authority."""
        import urllib.request
        if approved_api != target["api"] or not approved_api.startswith("https://"):
            raise ValueError("Confirm the exact API origin and repository before connecting")

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None

        opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=context))
        def send(method, url, data):
            if not url.startswith(approved_api + "/"):
                raise ValueError("Provider target changed")
            if method != "GET" and not permit(method, url, data):
                raise ValueError("External mutation not authorized")
            request = urllib.request.Request(url, method=method,
                                             data=None if data is None else json.dumps(data).encode(),
                                             headers={"Authorization": credentials(approved_api),
                                                      "Content-Type": "application/json"})
            with opener.open(request, timeout=30) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError("Provider response exceeds inspection budget")
            if url.endswith(".diff"):
                return raw
            return json.loads(raw) if raw else None

        return cls(target, send)

    def request(self, method, path, data=None):
        return self.send(method, self.target["api"] + "/" + path, data)

    def pages(self, resource):
        for page in range(1, 101):
            sep = "&" if "?" in resource else "?"
            rows = self.request("GET", f"{resource}{sep}limit=50&page={page}")
            if not isinstance(rows, list):
                raise ValueError("Incomplete Gitea list")
            if not rows:
                return
            yield from rows
        raise ValueError("Gitea pagination limit reached")

    def pull(self, number, head, base):
        row = self.request("GET", f"pulls/{int(number)}")
        if (row["number"] != number or row["head"]["sha"] != head or row["base"]["sha"] != base
                or row["base"]["repo"]["full_name"] != self.target["repository"]):
            raise ValueError("Pull request identity changed")
        return row

    def open_pull(self, branch, target, head, base, title, body):
        rows = [r for r in self.pages("pulls?state=open")
                if r["head"]["sha"] == head and r["head"]["ref"] == branch
                and r["head"]["repo"]["full_name"] == self.target["repository"]
                and r["base"]["ref"] == target]
        if len(rows) > 1:
            raise ValueError("Multiple candidate pull requests")
        row = rows[0] if rows else self.request("POST", "pulls", {
            "base": target, "head": branch, "title": title, "body": body})
        return self.pull(row["number"], head, base)

    def diff(self, number, head, base):
        self.pull(number, head, base)
        content = self.request("GET", f"pulls/{number}.diff")
        self.pull(number, head, base)
        return content

    def review(self, number, head, base, event, body, reviewer):
        if event not in ("APPROVED", "COMMENT", "REQUEST_CHANGES") or not body.strip():
            raise ValueError("Select a supported review disposition and provide the verdict")
        self.pull(number, head, base)
        path = f"pulls/{number}/reviews"
        def matches():
            return [r for r in self.pages(path) if r.get("commit_id") == head
                    and r.get("user", {}).get("login") == reviewer and r.get("body") == body
                    and r.get("state") == event and not r.get("dismissed")]
        if not matches():
            self.request("POST", path, {"event": event, "body": body, "commit_id": head})
        self.pull(number, head, base)
        results = matches()
        if len(results) != 1:
            raise ValueError("Review readback incomplete or ambiguous")
        return results[0]

    def _trusted(self, head, result, owner):
        if isinstance(owner, str):
            return bool(owner) and (result.get("creator") or {}).get("login") == owner
        if not isinstance(owner, dict) or not all(owner.get(k) for k in ("runner_id", "path", "event", "job")):
            return False
        prefix = "/" + self.target["repository"] + "/actions/runs/"
        match = re.fullmatch(re.escape(prefix) + r"([0-9]+)/jobs/([0-9]+)", result.get("target_url") or "")
        if not match:
            return False
        run_id, job_id = map(int, match.groups())
        job = self.request("GET", f"actions/jobs/{job_id}")
        run = self.request("GET", f"actions/runs/{run_id}")
        return (job.get("id") == job_id and job.get("run_id") == run_id == run.get("id")
                and job.get("runner_id") == owner["runner_id"] and job.get("name") == owner["job"]
                and run.get("path") == owner["path"] and run.get("event") == owner["event"]
                and all(row.get("head_sha") == head and row.get("status") == "completed"
                        and row.get("conclusion") == "success" for row in (job, run)))

    def statuses(self, head, required):
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", head) or not required:
            raise ValueError("Expected a pinned head and required checks with trusted owners")
        latest = {}
        for row in self.pages("statuses/" + head):
            name = row["context"]
            if name not in latest or row["id"] > latest[name]["id"]:
                latest[name] = row
        for name, owner in required.items():
            result = latest.get(name)
            if (not result or result.get("status") != "success" or not owner
                    or not self._trusted(head, result, owner)):
                raise ValueError(f"Missing, untrusted or incomplete check: {name}")
        return latest

    def merge(self, number, head, base, required, method, authorize):
        if method not in ("merge", "squash", "rebase", "fast-forward-only"):
            raise ValueError("Unsupported merge method")
        row = self.pull(number, head, base)
        if row["merged"]:
            return row
        statuses = self.statuses(head, required)
        if not authorize(row, statuses, method):
            raise ValueError("Independent review, base protection and merge authority required")
        self.statuses(head, required)
        current = self.pull(number, head, base)
        if current["state"] != "open" or current.get("mergeable") is not True:
            raise ValueError("Pull request is not open and mergeable")
        from urllib.parse import quote
        branch = self.request("GET", "branches/" + quote(current["base"]["ref"], safe=""))
        if branch["commit"]["id"] != base:
            raise ValueError("Base moved before merge")
        self.request("POST", f"pulls/{number}/merge", {"Do": method, "head_commit_id": head})
        result = self.request("GET", f"pulls/{number}")
        if (result["head"]["sha"] != head or not result["merged"] or not result.get("merge_commit_sha")
                or result["base"]["ref"] != row["base"]["ref"]):
            raise ValueError("Cannot verify merged candidate. Inspect before retrying.")
        return result

    def issue(self, work_id, title, body, state="open"):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", work_id) or state not in ("open", "closed"):
            raise ValueError("Invalid issue binding")
        marker = f"<!-- codearbiter-work:{work_id} -->"
        rows = [r for r in self.pages("issues?state=all&type=issues")
                if (r.get("body") or "").splitlines()[:1] == [marker]]
        if len(rows) > 1:
            raise ValueError("Duplicate work binding")
        data = {"title": title, "body": marker + "\n" + body}
        if not rows and state != "open":
            raise ValueError("Cannot close an unbound issue")
        item = rows[0] if rows else self.request("POST", "issues", data)
        path = "issues/" + str(int(item["number"]))
        data["state"] = state
        if any(item.get(k) != v for k, v in data.items()):
            self.request("PATCH", path, data)
        checked = self.request("GET", path)
        if any(checked.get(k) != v for k, v in data.items()):
            raise ValueError("Issue readback mismatch")
        return checked

    def release(self, tag, head, name, body, draft):
        from urllib.parse import quote
        path = "tags/" + quote(tag, safe="")
        if not tag or tag in (".", "..") or self.request("GET", path)["commit"]["sha"] != head:
            raise ValueError("Release tag target differs")
        rows = [r for r in self.pages("releases") if r["tag_name"] == tag]
        if len(rows) > 1:
            raise ValueError("Ambiguous release")
        data = {"name": name, "body": body, "draft": draft}
        if not rows:
            item = self.request("POST", "releases", dict(data, tag_name=tag, target_commitish=head))
        else:
            item = rows[0]
            if any(item.get(k) != v for k, v in data.items()):
                self.request("PATCH", "releases/" + str(int(item["id"])), data)
        checked = self.request("GET", "releases/" + str(int(item["id"])))
        if (checked["tag_name"] != tag or any(checked.get(k) != v for k, v in data.items())
                or self.request("GET", path)["commit"]["sha"] != head):
            raise ValueError("Release readback mismatch")
        return checked


def local_candidate(root, base, feature, *, bootstrap=False):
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
    head = git(root, "rev-parse", "--verify", "refs/heads/" + feature + "^{commit}")
    if bootstrap:
        probe = subprocess.run([git_executable(), "show-ref", "--exists", "refs/heads/" + base],
                               cwd=root, env=local_read_git_env(), capture_output=True, timeout=10)
        if probe.returncode != 2:
            raise ValueError("Bootstrap requires a verified absent default ref.")
        old = None
    else:
        old = git(root, "rev-parse", "--verify", "refs/heads/" + base + "^{commit}")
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
    if candidate != local_candidate(root, base, feature, bootstrap=candidate["before"] is None):
        raise ValueError("Candidate changed during confirmation.")
    with receipt.open("x", encoding="utf-8") as out:
        def record(row):
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()
            os.fsync(out.fileno())
        record({"state": "confirmed", "proof": proof})
        ref = "refs/heads/" + base
        change = ("create " + ref + " " + candidate["head"] if candidate["before"] is None
                  else "update " + ref + " " + candidate["head"] + " " + candidate["before"])
        transaction = ("start\nverify refs/heads/" + feature + " " + candidate["head"] +
                       "\n" + change + "\nprepare\ncommit\n")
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


def sync_gitea_issue(root, target, work_id, state, title, body, terminal):
    """Review an explicit issue projection and bind each mutation to its destination."""
    import getpass
    if not terminal.isatty() or not sys.stderr.isatty():
        raise ValueError("Issue sync requires an interactive operator")
    if not title.strip() or not body.strip() or "<!-- codearbiter-work:" in body:
        raise ValueError("Supply a reviewed title and body without embedded work bindings")
    if any(ord(ch) < 32 and ch not in "\r\n\t" for ch in title + body):
        raise ValueError("Unexpected control character in issue text")
    api = target["api"]
    print(f"Review issue {work_id} on {api}", file=sys.stderr)
    if input("Type the approved repository API URL to connect: ").strip() != api:
        raise ValueError("Target confirmation declined")
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            token = getpass.getpass("Gitea token for this operation: ")
        except getpass.GetPassWarning:
            raise ValueError("Cannot hide credential input on this terminal") from None
    if not token or not token.isascii() or not token.isalnum():
        raise ValueError("Invalid token format")

    def permit(method, url, data):
        if resolve(root, "gitea", target["remote"], target["host"], target["repository"])["api"] != api:
            return False
        print(method, url, json.dumps(data, ensure_ascii=True), file=sys.stderr)
        return input("Type the work ID to authorize this change: ") == work_id

    client = Gitea.https(target, api, lambda _: "token " + token, permit)
    try:
        item = client.issue(work_id, title, body, state)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Provider response unavailable. Verify the issue before retrying.") from None
    number = int(item["number"])
    expected = f"https://{target['host']}/{target['repository']}/issues/{number}"
    if item.get("html_url") != expected or item.get("pull_request"):
        raise ValueError("Unexpected issue identity. Reconcile before retrying.")
    return {"provider": "gitea", "work_id": work_id, "issue": expected, "state": item["state"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("github", "gitea", "local-only"))
    for flag in ("remote", "host", "repository", "base", "feature", "integrate"):
        parser.add_argument("--" + flag)
    parser.add_argument("--bootstrap", action="store_true", help="explicit first creation of a local default ref")
    parser.add_argument("--issue", metavar="WORK_ID")
    parser.add_argument("--title")
    parser.add_argument("--body-file", type=Path)
    parser.add_argument("--state", choices=("open", "closed"))
    args = parser.parse_args()
    if args.bootstrap and args.provider != "local-only":
        parser.error("--bootstrap is only for explicit local delivery")
    issue_args = (args.issue, args.title, args.body_file, args.state)
    if any(v is not None for v in issue_args) and (args.provider != "gitea" or not all(issue_args)):
        parser.error("Gitea sync requires --issue, --title, --body-file and --state")
    root = Path.cwd().resolve()
    try:
        if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
            raise ValueError("Run at the worktree root.")
        if args.provider == "local-only":
            if not args.base or not args.feature:
                parser.error("provide --base and --feature")
            result = local_candidate(root, args.base, args.feature, bootstrap=args.bootstrap)
            if args.integrate:
                result = integrate(root, result, json.loads(Path(args.integrate).read_text("utf-8")), authorize)
        else:
            if args.integrate or not all((args.remote, args.host, args.repository)):
                parser.error("provide --remote, --host and --repository for hosted discovery")
            result = resolve(root, args.provider, args.remote, args.host, args.repository)
            if args.issue:
                if args.body_file.is_symlink() or not args.body_file.is_file() or args.body_file.stat().st_size > 65536:
                    raise ValueError("Select a regular issue body file up to 64 KiB")
                result["remote"] = args.remote
                result = sync_gitea_issue(root, result, args.issue, args.state, args.title,
                                          args.body_file.read_text(encoding="utf-8"), sys.stdin)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (EOFError, KeyError, TypeError):
        print("Delivery stopped. Verify the remote state before retrying.", file=sys.stderr)
        return 1
    except (ValueError, OSError, subprocess.SubprocessError, AttributeError) as error:
        print(f"Delivery stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
