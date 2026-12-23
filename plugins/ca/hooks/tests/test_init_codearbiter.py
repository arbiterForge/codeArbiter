import importlib.util
import io
import subprocess
import os
import sys
import tempfile
import unittest
from unittest import mock


# #462: an unclosed file handle is not cosmetic on Windows -- it blocks the
# enclosing TemporaryDirectory's cleanup, so teardown RAISES instead of the
# assertion failing. That is the shape the intermittent suite showed: errors,
# not failures, with no code change between runs. A suite that is red once in
# four trains everyone to re-run first and diagnose never, which is how a real
# regression gets waved through.
def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


# Load init-codearbiter.py as a module (filename has a hyphen).
_HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPT = os.path.join(_HOOKS_DIR, "init-codearbiter.py")
_spec = importlib.util.spec_from_file_location("init_codearbiter", _SCRIPT)
ic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ic)

# Expected files that a fresh scaffold should produce.
EXPECTED_FILES = [
    "CONTEXT.md",
    "open-questions.md",
    "overrides.log",
    "last-checkpoint",
]


class TestFreshScaffold(unittest.TestCase):
    """Fresh scaffold creates all expected files and directories."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        # These unit tests exercise scaffold transactions independently of packaging.
        probe = mock.patch("_firstproject.require_html", autospec=True)
        probe.start()
        self.addCleanup(probe.stop)
        self.cad = os.path.join(self.root, ".codearbiter")

    def tearDown(self):
        self.tmp.cleanup()

    def test_codearbiter_dir_created(self):
        ic.main(["--root", self.root])
        self.assertTrue(os.path.isdir(self.cad))

    def test_all_expected_files_created(self):
        ic.main(["--root", self.root])
        for fname in EXPECTED_FILES:
            path = os.path.join(self.cad, fname)
            self.assertTrue(os.path.isfile(path),
                            f"expected {fname} to be created")
        self.assertFalse(os.path.lexists(os.path.join(self.cad, "open-tasks.md")))
        self.assertFalse(os.path.lexists(os.path.join(self.cad, "done-tasks.md")))

    def test_explicit_markdown_retains_legacy_owner(self):
        ic.main(["--root", self.root, "--format", "markdown"])
        self.assertTrue(os.path.isfile(os.path.join(self.cad, "open-tasks.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.cad, "done-tasks.md")))

    def test_runtime_markers_do_not_block_greenfield_init(self):
        markers = os.path.join(self.cad, ".markers")
        os.makedirs(markers)
        expected = {
            "dev-session-owner.json": b'{"session_id":"session-1","ts":1}\n',
            "mode-session-seen.json": b'{"sessions":{"session-1":1}}\n',
        }
        for name, content in expected.items():
            with open(os.path.join(markers, name), "wb") as handle:
                handle.write(content)

        ic.main(["--root", self.root])

        self.assertTrue(os.path.isfile(os.path.join(self.cad, "CONTEXT.md")))
        for name, content in expected.items():
            with open(os.path.join(markers, name), "rb") as handle:
                self.assertEqual(handle.read(), content)

    def test_unknown_runtime_marker_still_blocks_greenfield_init(self):
        markers = os.path.join(self.cad, ".markers")
        os.makedirs(markers)
        with open(os.path.join(markers, "unrecognized.json"), "w", encoding="utf-8") as handle:
            handle.write("{}\n")

        with self.assertRaisesRegex(SystemExit, "existing state without a scaffold"):
            ic.main(["--root", self.root])

        self.assertFalse(os.path.lexists(os.path.join(self.cad, "CONTEXT.md")))

    def test_non_file_runtime_marker_still_blocks_greenfield_init(self):
        marker = os.path.join(self.cad, ".markers", "mode-session-seen.json")
        os.makedirs(marker)

        with self.assertRaisesRegex(SystemExit, "existing state without a scaffold"):
            ic.main(["--root", self.root])

        self.assertFalse(os.path.lexists(os.path.join(self.cad, "CONTEXT.md")))

    def test_linked_runtime_marker_directory_still_blocks_greenfield_init(self):
        os.makedirs(self.cad)
        marker_target = os.path.join(self.root, "marker-target")
        os.makedirs(marker_target)
        try:
            os.symlink(marker_target, os.path.join(self.cad, ".markers"), target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"directory symlinks unavailable: {exc}")

        with self.assertRaisesRegex(SystemExit, "existing state without a scaffold"):
            ic.main(["--root", self.root])

        self.assertFalse(os.path.lexists(os.path.join(self.cad, "CONTEXT.md")))

    def test_runtime_marker_directory_swap_still_blocks_greenfield_init(self):
        markers = os.path.join(self.cad, ".markers")
        os.makedirs(markers)
        marker_target = os.path.join(self.root, "marker-target")
        os.makedirs(marker_target)
        probe = os.path.join(self.root, "symlink-probe")
        try:
            os.symlink(marker_target, probe, target_is_directory=True)
            os.unlink(probe)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"directory symlinks unavailable: {exc}")
        original = ic._runtime_marker_snapshot
        calls = 0

        def swap_after_snapshot(path):
            nonlocal calls
            snapshot = original(path)
            calls += 1
            if calls == 1:
                os.rmdir(markers)
                os.symlink(marker_target, markers, target_is_directory=True)
            return snapshot

        with mock.patch.object(ic, "_runtime_marker_snapshot", side_effect=swap_after_snapshot):
            with self.assertRaisesRegex(SystemExit, "existing state without a scaffold"):
                ic.main(["--root", self.root])

        self.assertFalse(os.path.lexists(os.path.join(self.cad, "CONTEXT.md")))

    def test_runtime_marker_injection_after_snapshot_still_blocks_init(self):
        markers = os.path.join(self.cad, ".markers")
        os.makedirs(markers)
        original = ic._runtime_marker_snapshot
        calls = 0

        def inject_after_snapshot(path):
            nonlocal calls
            snapshot = original(path)
            calls += 1
            if calls == 1:
                injected = os.path.join(markers, "security-gate-passed")
                with open(injected, "w", encoding="utf-8") as handle:
                    handle.write("injected\n")
            return snapshot

        with mock.patch.object(ic, "_runtime_marker_snapshot", side_effect=inject_after_snapshot):
            with self.assertRaisesRegex(SystemExit, "existing state without a scaffold"):
                ic.main(["--root", self.root])

        self.assertFalse(os.path.lexists(os.path.join(self.cad, "CONTEXT.md")))

    def test_unrelated_project_state_still_blocks_greenfield_init(self):
        os.makedirs(self.cad)
        with open(os.path.join(self.cad, "unrecognized.json"), "w", encoding="utf-8") as handle:
            handle.write("{}\n")

        with self.assertRaisesRegex(SystemExit, "existing state without a scaffold"):
            ic.main(["--root", self.root])

        self.assertFalse(os.path.lexists(os.path.join(self.cad, "CONTEXT.md")))

    def test_partial_legacy_board_recovers_as_markdown_under_new_default(self):
        os.mkdir(self.cad)
        board = os.path.join(self.cad, "open-tasks.md")
        with open(board, "w", encoding="utf-8") as handle:
            handle.write(ic.OPEN_TASKS)
        before = _read_text(board)
        ic.main(["--root", self.root])
        self.assertEqual(_read_text(board), before)
        self.assertNotIn("context-format: html", _read_text(os.path.join(self.cad, "CONTEXT.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.cad, "done-tasks.md")))

    def test_interrupted_native_scaffold_retries_without_legacy_board(self):
        original = ic._create_scaffold_file
        failed = False
        def interrupt(path, content, *, newline=None):
            nonlocal failed
            if not failed and os.path.basename(path) == "open-questions.md":
                failed = True
                raise OSError("simulated interruption")
            return original(path, content, newline=newline)
        with mock.patch.object(ic, "_create_scaffold_file", side_effect=interrupt):
            with self.assertRaises(OSError):
                ic.main(["--root", self.root])
        markers = os.path.join(self.cad, ".markers")
        os.makedirs(markers)
        marker = os.path.join(markers, "mode-session-seen.json")
        with open(marker, "wb") as handle:
            handle.write(b'{"sessions":{"session-1":1}}\n')
        ic.main(["--root", self.root])
        self.assertFalse(os.path.lexists(os.path.join(self.cad, "open-tasks.md")))
        self.assertFalse(os.path.lexists(os.path.join(self.cad, "done-tasks.md")))
        with open(marker, "rb") as handle:
            self.assertEqual(handle.read(), b'{"sessions":{"session-1":1}}\n')

    def test_context_md_has_arbiter_enabled(self):
        ic.main(["--root", self.root])
        with open(os.path.join(self.cad, "CONTEXT.md"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn("arbiter: enabled", content)

    def test_context_md_no_initialized_sentinel(self):
        """Fresh scaffold must NOT write the <!--INITIALIZED--> sentinel."""
        ic.main(["--root", self.root])
        with open(os.path.join(self.cad, "CONTEXT.md"), encoding="utf-8") as f:
            content = f.read()
        # The word INITIALIZED must not appear — even in any form — per the
        # module-level comment in init-codearbiter.py.
        self.assertNotIn("INITIALIZED", content)

    def test_stage_default_is_1(self):
        ic.main(["--root", self.root])
        with open(os.path.join(self.cad, "CONTEXT.md"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn("stage: 1", content)


class TestStageFlag(unittest.TestCase):
    """--stage N writes stage: N in CONTEXT.md."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        # These unit tests exercise scaffold transactions independently of packaging.
        probe = mock.patch("_firstproject.require_html", autospec=True)
        probe.start()
        self.addCleanup(probe.stop)
        self.cad = os.path.join(self.root, ".codearbiter")

    def tearDown(self):
        self.tmp.cleanup()

    def test_stage_3_written(self):
        ic.main(["--root", self.root, "--stage", "3"])
        with open(os.path.join(self.cad, "CONTEXT.md"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn("stage: 3", content)

    def test_stage_2_written(self):
        ic.main(["--root", self.root, "--stage", "2"])
        with open(os.path.join(self.cad, "CONTEXT.md"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn("stage: 2", content)

    def test_stage_3_no_initialized_sentinel(self):
        ic.main(["--root", self.root, "--stage", "3"])
        with open(os.path.join(self.cad, "CONTEXT.md"), encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("INITIALIZED", content)


class TestIdempotencyGuard(unittest.TestCase):
    """Re-run without --check raises SystemExit (idempotency guard)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        # These unit tests exercise scaffold transactions independently of packaging.
        probe = mock.patch("_firstproject.require_html", autospec=True)
        probe.start()
        self.addCleanup(probe.stop)
        # First scaffold
        ic.main(["--root", self.root])

    def tearDown(self):
        self.tmp.cleanup()

    def test_rerun_raises_system_exit(self):
        with self.assertRaises(SystemExit):
            ic.main(["--root", self.root])

    def test_rerun_exit_message_mentions_refusing(self):
        try:
            ic.main(["--root", self.root])
        except SystemExit as e:
            self.assertIn("REFUSING", str(e))

    def test_existing_files_unchanged_after_failed_rerun(self):
        cad = os.path.join(self.root, ".codearbiter")
        ctx_before = _read_text(os.path.join(cad, "CONTEXT.md"))
        try:
            ic.main(["--root", self.root])
        except SystemExit:
            pass
        ctx_after = _read_text(os.path.join(cad, "CONTEXT.md"))
        self.assertEqual(ctx_before, ctx_after)


class TestCheckMode(unittest.TestCase):
    """--check on scaffolded vs un-scaffolded dirs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        # These unit tests exercise scaffold transactions independently of packaging.
        probe = mock.patch("_firstproject.require_html", autospec=True)
        probe.start()
        self.addCleanup(probe.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _run_check(self, argv):
        """Run main with --check, capture stdout, return (stdout_str, exit_code)."""
        captured = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = captured
        exit_code = 0
        try:
            ic.main(argv)
        except SystemExit as e:
            exit_code = e.code if e.code is not None else 0
        finally:
            sys.stdout = old_stdout
        return captured.getvalue(), exit_code

    def test_check_on_scaffolded_exits_0(self):
        ic.main(["--root", self.root])
        _, code = self._run_check(["--root", self.root, "--check"])
        self.assertEqual(code, 0)

    def test_check_on_scaffolded_reports_already_scaffolded(self):
        ic.main(["--root", self.root])
        output, _ = self._run_check(["--root", self.root, "--check"])
        self.assertIn("ALREADY SCAFFOLDED", output)

    def test_check_on_scaffolded_reports_enabled(self):
        ic.main(["--root", self.root])
        output, _ = self._run_check(["--root", self.root, "--check"])
        self.assertIn("enabled", output)

    def test_check_on_scaffolded_reports_uninitialized(self):
        """Fresh scaffold has no INITIALIZED sentinel; --check should say so."""
        ic.main(["--root", self.root])
        output, _ = self._run_check(["--root", self.root, "--check"])
        self.assertIn("no", output.lower())

    def test_check_on_nonscaffolded_exits_0_and_reports_not_scaffolded(self):
        """--check on a dir that has never been scaffolded exits 0 and says NOT SCAFFOLDED."""
        output, code = self._run_check(["--root", self.root, "--check"])
        self.assertEqual(code, 0)
        self.assertIn("NOT SCAFFOLDED", output)

    def test_check_does_not_create_files(self):
        """--check must never create any files."""
        output, _ = self._run_check(["--root", self.root, "--check"])
        cad = os.path.join(self.root, ".codearbiter")
        self.assertFalse(os.path.exists(cad),
                         "--check must not create .codearbiter/")


if __name__ == "__main__":
    unittest.main()
