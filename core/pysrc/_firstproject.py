"""Read-only installation probes shared by onboarding, doctor and native builds."""
from pathlib import Path
import re
import subprocess

from _gitexec import git_executable, root_bound_git_env


def require_git(root=None):
    try:
        def probe(*args):
            return subprocess.run([git_executable(), "--no-lazy-fetch", *args],
                                  cwd=root, env=root_bound_git_env(), timeout=8,
                                  capture_output=True, check=False)
        version = probe("--version")
        match = re.search(rb"git version (\d+)\.(\d+)", version.stdout)
        if version.returncode or not match or tuple(map(int, match.groups())) < (2, 45):
            raise ValueError("Git 2.45+ with --no-lazy-fetch is required. Upgrade the selected Git.")
        if root is not None:
            top = probe("rev-parse", "--show-toplevel")
            if top.returncode:
                raise ValueError("No accessible Git worktree. Check access or ask before git init -b <branch>.")
            if Path(top.stdout.rstrip(b"\r\n").decode()).resolve() != Path(root).resolve():
                raise ValueError("Select the exact Git worktree root.")
            common = probe("rev-parse", "--path-format=absolute", "--git-common-dir")
            if common.returncode or not Path(common.stdout.rstrip(b"\r\n").decode()).is_dir():
                raise ValueError("Git common directory unavailable. Check worktree registration and permissions.")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Cannot run the selected Git. Check installation and permissions.") from exc


def remedy(script):
    from _artifactlib import helper_installation
    target = helper_installation(script)
    plugin = target.parent.parent
    build = plugin.parent.parent / "tools" / "build-artifacts.py"
    if plugin.parent.name == "plugins" and build.is_file():
        action = (f'From the trusted source checkout run python3 tools/build-artifacts.py '
                  f'--output "plugins/{plugin.name}/helpers/artifacts" with native tests enabled.')
    else:
        action = "Repair the installed native payload for this platform or reinstall the published bundle."
    return f"{target}: {action}"


def require_html(root, script):
    from _artifactlib import ArtifactClient, ArtifactError, PROTOCOL, SCHEMA_VERSION, helper_installation
    try:
        client = ArtifactClient(root, helper_installation(script), initialize_store=False)
        result = client.call("capabilities")
    except ArtifactError as exc:
        raise ValueError(f"{exc.code}: {remedy(script)}") from exc
    if (not isinstance(result, dict) or result.get("binary") != "ca-artifact" or result.get("protocol") != PROTOCOL
            or result.get("schema_version") != SCHEMA_VERSION
            or result.get("repository_operations_available") is not True):
        raise ValueError("Incompatible HTML helper. " + remedy(script))
