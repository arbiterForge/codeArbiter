#!/usr/bin/env python3
"""Create or append an attributed lane choice without rewriting history."""
import argparse
from datetime import datetime, timezone
import sys

from _activationlib import arbiter_active
from _adrlifecyclewrite import _append, _file_bytes
from _overrideappendlib import _field, _identity, _root, OverrideAppendError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", choices=("small", "full"), required=True)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--basis", required=True)
    args = parser.parse_args()
    try:
        root = _root(".")
        cad = root / ".codearbiter"
        if cad.is_symlink() or getattr(cad.lstat(), "st_file_attributes", 0) & 0x400 or not arbiter_active(root):
            raise ValueError("Expected an enabled repository with a local state directory")
        path = cad / "triage.log"
        before = _file_bytes(path)
        if before and (not before.endswith(b"\n") or b"\x00" in before):
            raise ValueError("triage.log must end in LF and contain no NUL")
        if before:
            before.decode("utf-8")
        scope = _field("scope", args.scope.strip())
        basis = _field("basis", args.basis.strip())
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        line = f"[{stamp}] | BY: {_identity(root)} | LANE: {args.lane} | SCOPE: {scope} | BASIS: {basis}\n"
        if any(ord(c) < 32 for c in line[:-1]):
            raise ValueError("control character in audit row")
        _append(path, before, line.encode("utf-8"), root)
    except (OSError, ValueError, OverrideAppendError) as exc:
        print(f"Cannot append triage.log: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
