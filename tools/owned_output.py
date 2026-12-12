"""Bounded generated-file publication: stage all bytes, serialize, rollback on failure.

A surviving lock is an explicit unusable-output marker (including process death).
Never delete it automatically: its journal and backups are recovery evidence.
"""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import shutil
import stat
import tempfile


def assert_complete(root, namespace):
    _check_markers(root, namespace, owned=None)


def _check_markers(root, namespace, owned):
    # Unlike glob, iterdir propagates enumeration failures.
    for marker in Path(root).iterdir():
        if marker != owned and marker.match(".generated-*.lock"):
            raise OSError(f"incomplete or concurrent generated output ({namespace}): {marker}")


def validate_targets(root, paths):
    root = Path(os.path.abspath(root))
    for path in paths:
        _target(root, path)


def _guard_ancestors(path):
    cursor = Path(path)
    while True:
        try:
            info = cursor.lstat()
        except FileNotFoundError:
            info = None
        if info is not None and (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise OSError(f"generated target traverses symlink or reparse point: {cursor}")
        parent = cursor.parent
        if parent == cursor:
            return
        cursor = parent


def _target(root, path):
    target = Path(os.path.abspath(path))
    try:
        relative = target.relative_to(root)
    except ValueError:
        raise OSError(f"generated target escapes owner root: {target}") from None
    if not relative.parts:
        raise OSError("generated target cannot replace owner root")
    _guard_ancestors(target)
    if target.exists() and not target.is_file():
        raise OSError(f"generated target is not a regular file: {target}")
    return target


def publish_files(root, namespace, updates, removals=()):
    """Publish already materialized bytes. Use output_writer for read/modify/write."""
    with output_writer(root, namespace) as writer:
        return writer.publish(updates, removals)


@contextmanager
def _directory_access(root, namespace, *, writing):
    """Hold the existing directory across a whole scan or publication.

    Sampling a marker at both ends misses a writer that starts and finishes
    between reads. A directory handle needs no reader file, is released by
    the OS on exit, and covers generators that consume each other's output.
    """
    root = Path(os.path.abspath(root))
    _guard_ancestors(root)
    busy = f"incomplete or concurrent generated output ({namespace}): {root}"
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        # Readers deny only directory write access. Writers request FILE_ADD_FILE
        # and continue to serialize with other writers via the existing marker.
        # Ordinary child file access, listing and unrelated roots remain usable.
        access = 0x02 if writing else 0x01  # FILE_ADD_FILE / FILE_LIST_DIRECTORY
        share = 0x07 if writing else 0x05  # all / FILE_SHARE_READ | FILE_SHARE_DELETE
        handle = kernel.CreateFileW(str(root), access, share, None, 3,
                                    0x02000000 | 0x00200000, None)  # directory, no reparse
        if handle == wintypes.HANDLE(-1).value:
            error = ctypes.get_last_error()
            if error == 32:  # ERROR_SHARING_VIOLATION
                raise OSError(busy)
            raise ctypes.WinError(error)
        try:
            yield root
        finally:
            if not kernel.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())
    elif os.name == "posix":
        import fcntl

        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            mode = fcntl.LOCK_EX if writing else fcntl.LOCK_SH
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise OSError(busy) from error
            yield root
        finally:
            os.close(fd)
    else:
        raise OSError("generated output directory locking is unsupported on this platform")


@contextmanager
def output_reader(root, namespace):
    """Share a read-only scan with other readers, preserving crash evidence."""
    with _directory_access(root, namespace, writing=False) as root:
        assert_complete(root, namespace)
        yield


@contextmanager
def output_writer(root, namespace):
    """Reserve the complete input discovery, rendering and replacement interval."""
    with _directory_access(root, namespace, writing=True) as root:
        with _publication(root, namespace) as writer:
            yield writer


@contextmanager
def _publication(root, namespace):
    marker = root / (".generated-" + namespace + ".lock")
    # Exclusive creation serializes writers. A failed exclusive create never
    # removes another writer's marker or journal.
    lock = marker.open("x", encoding="utf-8")
    writer = _Writer(root, namespace, lock)
    try:
        with lock:
            writer.mark("publication pending; do not consume generated output\n")
            # Another generator may own one of our inputs. Check after our
            # exclusive create so two writers cannot both enter the body.
            _check_markers(root, namespace, owned=marker)
            yield writer
    finally:
        writer.active = False
        if not writer.retain:
            if writer.staging is not None:
                shutil.rmtree(writer.staging)
            marker.unlink()


class _Writer:
    def __init__(self, root, namespace, lock):
        self.root = root
        self.namespace = namespace
        self.lock = lock
        self.active = True
        self.retain = False
        self.staging = None

    def mark(self, message):
        # Write through the exclusive descriptor, never a reopened path.
        self.lock.seek(0)
        self.lock.truncate()
        self.lock.write(message)
        self.lock.flush()
        os.fsync(self.lock.fileno())

    def publish(self, updates, removals=()):
        if not self.active:
            raise RuntimeError("generated output writer is no longer active")
        self.active = False
        return _replace_files(self, updates, removals)


def _replace_files(writer, updates, removals):
    root = writer.root
    applied = []
    old = {}
    try:
        changes = {_target(root, path): data for path, data in updates.items()}
        deleted = {_target(root, path) for path in removals}
        if deleted & changes.keys():
            raise OSError("generated target both written and removed")
        if any(not isinstance(data, bytes) for data in changes.values()):
            raise TypeError("generated bytes must be fully rendered before publication")
        staging = Path(tempfile.mkdtemp(prefix=".generated-" + writer.namespace + "-", dir=root))
        writer.staging = staging
        pending = {}
        for index, target in enumerate(sorted(changes.keys() | deleted)):
            before = target.read_bytes() if target.exists() else None
            old[target] = before
            if before is not None:
                (staging / f"{index}.old").write_bytes(before)
            if target in changes:
                staged = staging / f"{index}.new"
                staged.write_bytes(changes[target])
                if staged.read_bytes() != changes[target]:
                    raise OSError(f"staged byte mismatch: {target}")
                pending[target] = staged
        (staging / "journal.json").write_text(json.dumps([
            {"path": str(path.relative_to(root)), "existed": old[path] is not None}
            for path in sorted(old)], indent=2), encoding="utf-8")
        writer.mark(str(staging))
        for target in sorted(old):
            _target(root, target)  # recheck immediately before each effect
            target.parent.mkdir(parents=True, exist_ok=True)
            if target in pending:
                os.replace(pending[target], target)
            elif target.exists():
                target.unlink()
            applied.append(target)
        return len(old)
    except BaseException:
        for target in reversed(applied):
            try:
                _target(root, target)
                if old[target] is None:
                    target.unlink(missing_ok=True)
                else:
                    recovery = staging / "rollback"
                    recovery.write_bytes(old[target])
                    os.replace(recovery, target)
            except BaseException:
                writer.retain = True
        raise
