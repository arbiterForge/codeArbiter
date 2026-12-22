#!/usr/bin/env python3
"""Append one explicitly selected direct decision without granting ADR acceptance."""
import argparse
from datetime import datetime, timezone
import re
import sys

from _activationlib import arbiter_active
from _adrlifecyclewrite import CANONICAL_STEM, _append, _file_bytes, _ledger_path
from _overrideappendlib import _field, _root, OverrideAppendError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("adr", "choice", "basis", "decider"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    try:
        root = _root(".")
        directory = _ledger_path(root).parent
        if any(getattr(p.lstat(), "st_file_attributes", 0) & 0x400
               for p in (directory, directory.parent)) or not arbiter_active(root):
            raise ValueError("expected enabled project with a local decisions directory")
        if not CANONICAL_STEM.fullmatch(args.adr) or not _file_bytes(directory / (args.adr + ".md")):
            raise ValueError("name an existing ADR by its numbered stem")
        for name, value in vars(args).items():
            if not value.isprintable() or value != value.strip():
                raise ValueError(f"expected a single trimmed line for {name}")
            _field(name, value)
        path = directory / "decision-log.md"
        before = _file_bytes(path)
        history = (before or b"").decode("utf-8")
        if history and (not history.endswith("\n") or "\x00" in history or history.startswith("\ufeff")):
            raise ValueError("expected UTF-8 without BOM and an LF-terminated history")
        numbers = re.findall(r"^## DECISION-([^\s]+)", history, re.M)
        if numbers != [f"{i:04d}" for i in range(1, len(numbers) + 1)]:
            raise ValueError("check existing decision numbering before appending")
        date = datetime.now(timezone.utc).date().isoformat()
        separator = "" if not history or history.rstrip().endswith("---") else "---\n"
        row = (f"{separator}## DECISION-{len(numbers)+1:04d} — {args.adr} — {args.choice}\n\n"
               f"**Date:** {date}\n**Kind:** direct\n**Status:** selected\n"
               f"**Decided by:** {args.decider}\n**ADR:** {args.adr}\n\n"
               f"### Decision\n{args.choice}\n\n### Basis\n{args.basis}\n\n---\n")
        _append(path, before, row.encode("utf-8"), root)
    except (OSError, ValueError, OverrideAppendError) as exc:
        print(f"Cannot append direct decision: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
