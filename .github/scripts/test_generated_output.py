"""Fault injection against the actual bounded generated-output publisher."""
import importlib.util
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import os
import sys
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from owned_output import publish_files, assert_complete, output_reader, output_writer

class GeneratedOutputTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.a=self.root/'a';self.b=self.root/'b'
        self.a.write_bytes(b'old-a');self.b.write_bytes(b'old-b')
    def test_late_stage_failure_preserves_old_complete_set(self):
        with self.assertRaises(TypeError): publish_files(self.root,'test',{self.a:b'new',self.b:None})
        self.assertEqual(self.a.read_bytes(),b'old-a');self.assertEqual(self.b.read_bytes(),b'old-b')
        assert_complete(self.root,'test')
    def test_late_rename_failure_rolls_back_and_clean_rerun_converges(self):
        real=os.replace
        def fail(src,dst):
            if Path(dst)==self.b and str(src).endswith('.new'):raise OSError('controlled rename')
            return real(src,dst)
        with mock.patch('os.replace',side_effect=fail),self.assertRaisesRegex(OSError,'controlled'):
            publish_files(self.root,'test',{self.a:b'new-a',self.b:b'new-b'})
        self.assertEqual(self.a.read_bytes(),b'old-a');self.assertEqual(self.b.read_bytes(),b'old-b')
        assert_complete(self.root,'test')
        publish_files(self.root,'test',{self.a:b'new-a',self.b:b'new-b'})
        self.assertEqual(self.a.read_bytes(),b'new-a');self.assertEqual(self.b.read_bytes(),b'new-b')
    def test_rollback_failure_retains_explicit_unusable_marker_and_journal(self):
        real=os.replace
        def fail(src,dst):
            if Path(dst)==self.b or Path(src).name=='rollback':raise OSError('controlled recovery failure')
            return real(src,dst)
        with mock.patch('os.replace',side_effect=fail),self.assertRaises(OSError):
            publish_files(self.root,'test',{self.a:b'new-a',self.b:b'new-b'})
        with self.assertRaisesRegex(OSError,'incomplete'): assert_complete(self.root,'test')
        journal=Path((self.root/'.generated-test.lock').read_text())
        self.assertTrue((journal/'journal.json').is_file())
    def test_concurrent_writer_refuses_without_deleting_other_marker(self):
        marker=self.root/'.generated-test.lock';marker.write_text('other owner')
        with self.assertRaises(FileExistsError): publish_files(self.root,'test',{self.a:b'new'})
        self.assertEqual(marker.read_text(),'other owner');self.assertEqual(self.a.read_bytes(),b'old-a')

    def test_surface_excludes_competing_writer_before_delta_publication(self):
        spec = importlib.util.spec_from_file_location('surface_race', ROOT / 'tools/build-surface.py')
        surface = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(surface)
        host = SimpleNamespace(name='fixture', plugin_dir='plugin', managed_subtrees=(), catalog=None)
        generated = self.root / 'plugin/generated'
        generated.mkdir(parents=True)
        a, b = generated / 'a', generated / 'b'
        a.write_bytes(b'old-a')
        b.write_bytes(b'old-b')
        first = {'generated/a': b'first-a', 'generated/b': b'old-b'}
        second = {'generated/a': b'next-a', 'generated/b': b'next-b'}
        enumerate_outputs = surface._disk_files
        attempted = []
        refusal = []

        def overlap(repo, descriptor):
            # A has selected just a. B now wants to replace a and b. If B
            # can finish here, A's stale delta will overwrite only half of B.
            files = enumerate_outputs(repo, descriptor)
            if not attempted:
                attempted.append(True)
                try:
                    surface.write_all(repo)
                except OSError as error:
                    refusal.append(str(error))
            return files

        with mock.patch.object(surface, 'load_host_descriptors', return_value=(host,)), \
             mock.patch.object(surface, 'render_all', side_effect=[first, second, second]), \
             mock.patch.object(surface, '_disk_files', side_effect=overlap):
            self.assertEqual(surface.write_all(self.root), 1)
            self.assertEqual(attempted, [True])
            self.assertEqual((a.read_bytes(), b.read_bytes()), (b'first-a', b'old-b'))
            self.assertRegex(' '.join(refusal), 'incomplete|concurrent|exists')
            assert_complete(self.root, 'surface')
            self.assertEqual(surface.write_all(self.root), 2)
            self.assertEqual((a.read_bytes(), b.read_bytes()), (b'next-a', b'next-b'))
            self.assertEqual(surface.check_all(self.root), [])

    def test_core_excludes_competing_writer_before_delta_publication(self):
        spec = importlib.util.spec_from_file_location('core_race', ROOT / 'tools/sync-core.py')
        sync = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sync)
        core = self.root / 'core/pysrc'
        core.mkdir(parents=True)
        hooks = self.root / 'plugin/hooks'
        hooks.mkdir(parents=True)
        for name in sync.NOTICE_FILES:
            (self.root / name).write_bytes(b'notice')
            (hooks.parent / name).write_bytes(b'notice')
        a, b = hooks / 'a.py', hooks / 'b.py'
        a.write_bytes(b'old-a')
        b.write_bytes(b'old-b')
        (core / 'a.py').write_bytes(b'first-a')
        (core / 'b.py').write_bytes(b'old-b')
        read = sync.read_bytes
        attempted = []
        competitor = []

        def overlap(path):
            data = read(path)
            if not attempted and Path(path) == hooks.parent / sync.NOTICE_FILES[-1]:
                # The last comparison has finished. A computed just one
                # change, but a new read of the sources would change both.
                attempted.append(True)
                (core / 'a.py').write_bytes(b'next-a')
                (core / 'b.py').write_bytes(b'next-b')
                competitor.append(sync.main([]))
            return data

        host = SimpleNamespace(hooks_dir='plugin/hooks')
        errors = io.StringIO()
        with mock.patch.object(sync, 'REPO', str(self.root)), mock.patch.object(sync, 'CORE', core), \
             mock.patch.object(sync, 'load_host_descriptors', return_value=(host,)), \
             mock.patch.object(sync, 'read_bytes', side_effect=overlap), \
             redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(sync.main([]), 0)
            self.assertEqual(attempted, [True])
            self.assertEqual((a.read_bytes(), b.read_bytes()), (b'first-a', b'old-b'))
            self.assertEqual(competitor, [1])
            self.assertRegex(errors.getvalue(), 'incomplete|concurrent|exists')
            assert_complete(self.root, 'core')
            self.assertEqual(sync.main([]), 0)
            self.assertEqual((a.read_bytes(), b.read_bytes()), (b'next-a', b'next-b'))
            self.assertEqual(sync.main(['--check']), 0)

    def test_writer_covers_first_cli_read_and_releases_after_discovery_fault(self):
        for namespace, script, reader in (('surface', 'build-surface.py', 'load_host_descriptors'),
                                           ('core', 'sync-core.py', 'core_files')):
            with self.subTest(namespace=namespace):
                spec = importlib.util.spec_from_file_location('early_' + namespace, ROOT / 'tools' / script)
                generator = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(generator)

                def fail_discovery(*unused):
                    with self.assertRaisesRegex(OSError, 'incomplete'):
                        assert_complete(self.root, namespace)
                    raise OSError('controlled discovery failure')

                errors = io.StringIO()
                with mock.patch.object(generator, reader, side_effect=fail_discovery), \
                     mock.patch.object(generator, 'REPO', str(self.root)), redirect_stderr(errors):
                    args = {'repo': str(self.root)} if namespace == 'surface' else {}
                    self.assertNotEqual(generator.main([], **args), 0)
                self.assertIn('controlled discovery failure', errors.getvalue())
                assert_complete(self.root, namespace)
                self.assertFalse(list(self.root.glob('.generated-*')))

    def test_writer_cannot_overlap_input_owner_or_publish_after_release(self):
        with output_writer(self.root, 'artifact-manifest-contract') as owner:
            marker = self.root / '.generated-artifact-manifest-contract.lock'
            before = marker.read_bytes()
            with self.assertRaisesRegex(OSError, 'incomplete'):
                publish_files(self.root, 'core', {self.a: b'wrong'})
            self.assertEqual(marker.read_bytes(), before)
            self.assertEqual(self.a.read_bytes(), b'old-a')
            self.assertFalse((self.root / '.generated-core.lock').exists())
        with self.assertRaisesRegex(RuntimeError, 'no longer active'):
            owner.publish({self.a: b'late'})
        self.assertEqual(self.a.read_bytes(), b'old-a')
        assert_complete(self.root, 'core')

    def _publish_after_first_read(self, namespace, read, a, b):
        # Neither the old (A, old-B) nor the new (next-A, B) projection is
        # (A, B). A writer finishing between comparisons used to fool both
        # marker checks into reporting a generation that never existed.
        outcome = []

        def interrupt(path):
            data = read(path)
            if Path(path) == a and not outcome:
                try:
                    publish_files(self.root, namespace, {a: b'next-A', b: b'B'})
                except OSError as error:
                    outcome.append(str(error))
                else:
                    outcome.append('published')
            return data

        return interrupt, outcome

    def test_surface_check_refuses_mixed_publication(self):
        spec = importlib.util.spec_from_file_location('surface_reader', ROOT / 'tools/build-surface.py')
        surface = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(surface)
        host = SimpleNamespace(name='fixture', plugin_dir='plugin', managed_subtrees=(), catalog=None)
        generated = self.root / 'plugin/generated'
        generated.mkdir(parents=True)
        a, b = generated / 'a', generated / 'b'
        expected = {'generated/a': b'A', 'generated/b': b'B'}
        with mock.patch.object(surface, 'load_host_descriptors', return_value=(host,)), \
             mock.patch.object(surface, 'render_all', return_value=expected):
            for direct in (True, False):
                with self.subTest(direct=direct):
                    a.write_bytes(b'A')
                    b.write_bytes(b'old-B')
                    read, outcome = self._publish_after_first_read('surface', surface._read_bytes, a, b)
                    output = io.StringIO()
                    with mock.patch.object(surface, '_read_bytes', side_effect=read), redirect_stdout(output):
                        if direct:
                            drift = surface.check_all(self.root)
                            self.assertTrue(drift, f'mixed surface passed after writer {outcome}')
                            self.assertIn('generated/b', drift[0])
                        else:
                            self.assertEqual(surface.main(['--check'], repo=self.root), 1,
                                             f'mixed surface passed after writer {outcome}')
                            self.assertIn('generated/b', output.getvalue())
                    self.assertRegex(' '.join(outcome), 'concurrent|incomplete')
                    self.assertEqual((a.read_bytes(), b.read_bytes()), (b'A', b'old-B'))
                    publish_files(self.root, 'surface', {b: b'B'})
                    self.assertEqual(surface.check_all(self.root), [])

    def test_core_check_refuses_mixed_publication(self):
        spec = importlib.util.spec_from_file_location('core_reader', ROOT / 'tools/sync-core.py')
        sync = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sync)
        core = self.root / 'core/pysrc'
        core.mkdir(parents=True)
        hooks = self.root / 'plugin/hooks'
        hooks.mkdir(parents=True)
        for name in sync.NOTICE_FILES:
            (self.root / name).write_bytes(b'notice')
            (hooks.parent / name).write_bytes(b'notice')
        a, b = hooks / 'a.py', hooks / 'b.py'
        a.write_bytes(b'A')
        b.write_bytes(b'old-B')
        (core / 'a.py').write_bytes(b'A')
        (core / 'b.py').write_bytes(b'B')
        read, outcome = self._publish_after_first_read('core', sync.read_bytes, a, b)
        host = SimpleNamespace(hooks_dir='plugin/hooks')
        output = io.StringIO()
        with mock.patch.object(sync, 'REPO', str(self.root)), mock.patch.object(sync, 'CORE', core), \
             mock.patch.object(sync, 'load_host_descriptors', return_value=(host,)), redirect_stdout(output):
            with mock.patch.object(sync, 'read_bytes', side_effect=read):
                self.assertEqual(sync.main(['--check']), 1, f'mixed core passed after writer {outcome}')
                self.assertIn('plugin/hooks/b.py', output.getvalue())
            self.assertRegex(' '.join(outcome), 'concurrent|incomplete')
            self.assertEqual((a.read_bytes(), b.read_bytes()), (b'A', b'old-B'))
            publish_files(self.root, 'core', {b: b'B'})
            self.assertEqual(sync.main(['--check']), 0)

    def test_readers_share_without_new_paths_and_release_on_failure(self):
        child = """
from pathlib import Path
import sys
import os
if 'CA_TEST_PARENT_ONLY' in os.environ:
    raise RuntimeError('parent environment reached a reader probe')
sys.path.insert(0, sys.argv[1])
from owned_output import output_reader, publish_files
root, independent = map(Path, sys.argv[2:])
with output_reader(root, 'surface'):
    if {p.name for p in root.iterdir()} != {'a', 'b'}:
        raise RuntimeError('a reader created a path')
try:
    publish_files(root, 'surface', {root / 'b': b'interleaved'})
except OSError as error:
    if 'concurrent' not in str(error):
        raise
else:
    raise RuntimeError('competing writer entered the checked root')
publish_files(independent, 'core', {independent / 'file': b'independent'})
"""
        with tempfile.TemporaryDirectory() as other:
            independent = Path(other).resolve()
            with self.assertRaisesRegex(RuntimeError, 'controlled reader failure'):
                with output_reader(self.root, 'core'):
                    with output_reader(self.root, 'surface'):
                        self.assertEqual(set(self.root.iterdir()), {self.a, self.b})
                        self.assertEqual(self.a.read_bytes(), b'old-a')
                    with mock.patch.dict(os.environ, {'CA_TEST_PARENT_ONLY': 'sentinel'}):
                        result = subprocess.run(
                            [sys.executable, '-I', '-B', '-c', child, str(ROOT / 'tools'),
                             str(self.root), str(independent)],
                            env={key: os.environ[key] for key in ('SystemRoot', 'WINDIR', 'ComSpec', 'PATHEXT')
                                 if key in os.environ},
                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual((independent / 'file').read_bytes(), b'independent')
                    self.assertEqual(self.b.read_bytes(), b'old-b')
                    self.assertEqual(set(self.root.iterdir()), {self.a, self.b})
                    raise RuntimeError('controlled reader failure')
        publish_files(self.root, 'core', {self.b: b'after failure'})
        self.assertEqual(self.b.read_bytes(), b'after failure')
        self.assertEqual(set(self.root.iterdir()), {self.a, self.b})

    def test_checks_preserve_pending_input_owner_before_discovery(self):
        marker = self.root / '.generated-artifact-manifest-contract.lock'
        marker.write_bytes(b'other recovery journal')
        for namespace, script, reader, status in (('surface', 'build-surface.py', 'load_host_descriptors', 2),
                                                   ('core', 'sync-core.py', 'core_files', 1)):
            with self.subTest(namespace=namespace):
                spec = importlib.util.spec_from_file_location('check_' + namespace, ROOT / 'tools' / script)
                generator = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(generator)
                errors = io.StringIO()
                with mock.patch.object(generator, reader, side_effect=AssertionError('read while pending')), \
                     mock.patch.object(generator, 'REPO', str(self.root)), redirect_stderr(errors):
                    args = {'repo': str(self.root)} if namespace == 'surface' else {}
                    self.assertEqual(generator.main(['--check'], **args), status)
                    with self.assertRaisesRegex(OSError, 'incomplete'):
                        if namespace == 'surface':
                            generator.check_all(self.root)
                        else:
                            generator._run(None)
                self.assertIn(marker.name, errors.getvalue())
                self.assertEqual(marker.read_bytes(), b'other recovery journal')
                self.assertEqual(set(self.root.iterdir()), {self.a, self.b, marker})

    def test_foreign_target_refuses_and_handwritten_files_survive(self):
        with self.assertRaisesRegex(OSError,'escapes'): publish_files(self.root,'test',{self.root.parent/'foreign':b'bad'})
        publish_files(self.root,'test',{self.a:b'new'})
        self.assertEqual(self.b.read_bytes(),b'old-b')
    @unittest.skipUnless(os.name == 'nt', 'requires a real Windows junction')
    def test_windows_junction_ancestor_and_owner_refuse_before_any_effect(self):
        outside = tempfile.TemporaryDirectory();self.addCleanup(outside.cleanup)
        foreign = Path(outside.name)/'keep';foreign.write_bytes(b'outside')
        linked = self.root/'linked'
        subprocess.run(['cmd','/d','/c','mklink','/J',str(linked),outside.name],capture_output=True,check=True)
        self.assertFalse(linked.is_symlink(), 'fixture must cover junctions missed by is_symlink')
        for owner, target in [(self.root,linked/'keep'), (linked,linked/'keep')]:
            with self.subTest(owner=owner), self.assertRaisesRegex(OSError, 'reparse'):
                publish_files(owner,'test',{target:b'bad'})
            self.assertEqual(foreign.read_bytes(),b'outside')
            self.assertFalse((Path(outside.name)/'.generated-test.lock').exists())
        # Remove only the link itself; do not walk its destination at cleanup.
        linked.rmdir()

    def test_contract_generator_rename_failure_preserves_importable_canonical_helper(self):
        spec=importlib.util.spec_from_file_location('manifest_generator',ROOT/'tools/build-artifact-manifest-contract.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        contract=self.root/'core/artifact-release-manifest.json';contract.parent.mkdir()
        import json
        value=json.loads((ROOT/'core/artifact-release-manifest.json').read_text(encoding='utf8'))
        value['workflow']='changed-workflow';contract.write_text(json.dumps(value),encoding='utf8')
        target=self.root/'core/pysrc/_artifactmanifestlib.py';target.parent.mkdir()
        target.write_bytes((ROOT/'core/pysrc/_artifactmanifestlib.py').read_bytes())
        previous=target.read_bytes()
        real=os.replace
        def fail(src,dst):
            if Path(dst)==target:raise OSError('controlled contract rename failure')
            return real(src,dst)
        with mock.patch.object(module,'ROOT',self.root),mock.patch.object(sys,'argv',['generator']),mock.patch('os.replace',side_effect=fail):
            with self.assertRaisesRegex(OSError,'controlled contract'):module.main()
        self.assertEqual(target.read_bytes(),previous)
        with mock.patch.object(module,'ROOT',self.root),mock.patch.object(sys,'argv',['generator']):
            self.assertEqual(module.main(),0)
        compile(target.read_bytes(),str(target),'exec')
        self.assertNotEqual(target.read_bytes(),previous)

    def test_consumers_refuse_any_pending_contract_publication(self):
        (self.root/'.generated-artifact-manifest-contract.lock').write_text('interrupted')
        for consumer in ['core','surface']:
            with self.assertRaisesRegex(OSError,'incomplete'):assert_complete(self.root,consumer)

    def test_surface_write_success_changes_only_owned_drift_and_preserves_equal_files(self):
        spec=importlib.util.spec_from_file_location('surface_success',ROOT/'tools/build-surface.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        # Supply the already-rendered map at the rendering boundary; ownership
        # enumeration, equality checks, transactional publication and deletion
        # below are the real implementations operating on private files.
        descriptor=SimpleNamespace(name='fixture',plugin_dir='plugin',
            managed_subtrees=('generated',),catalog=None)
        plugin=self.root/'plugin';generated=plugin/'generated';generated.mkdir(parents=True)
        changed=generated/'changed.md';equal=generated/'equal.md';orphan=generated/'orphan.md'
        changed.write_bytes(b'old changed');equal.write_bytes(b'keep equal');orphan.write_bytes(b'owned orphan')
        handwritten=plugin/'handwritten.md';handwritten.write_bytes(b'handwritten keep')
        foreign=self.root/'foreign'/'generated'/'keep.md';foreign.parent.mkdir(parents=True);foreign.write_bytes(b'foreign keep')
        same=equal.stat();equal_identity=(same.st_dev,same.st_ino,same.st_mtime_ns,same.st_size)
        expected={'generated/changed.md':b'new changed','generated/equal.md':b'keep equal'}
        with mock.patch.object(module,'load_host_descriptors',return_value=(descriptor,)), \
             mock.patch.object(module,'render_all',return_value=expected) as render:
            self.assertEqual(module.write_all(str(self.root),hosts=('fixture',)),2)
        render.assert_called_once_with(str(self.root),'fixture',descriptors=(descriptor,))
        self.assertEqual(changed.read_bytes(),b'new changed')
        self.assertEqual(equal.read_bytes(),b'keep equal')
        same=equal.stat();self.assertEqual((same.st_dev,same.st_ino,same.st_mtime_ns,same.st_size),equal_identity)
        self.assertFalse(orphan.exists())
        self.assertEqual(handwritten.read_bytes(),b'handwritten keep')
        self.assertEqual(foreign.read_bytes(),b'foreign keep')
        self.assertEqual({p.relative_to(self.root).as_posix() for p in self.root.rglob('*') if p.is_file()},
            {'a','b','plugin/generated/changed.md','plugin/generated/equal.md',
             'plugin/handwritten.md','foreign/generated/keep.md'})
        assert_complete(self.root,'surface')

    def test_second_host_render_failure_has_no_first_host_effect(self):
        spec=importlib.util.spec_from_file_location('surface_fault',ROOT/'tools/build-surface.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        hosts=[SimpleNamespace(name=n,plugin_dir=n) for n in ['one','two']]
        target=self.root/'one/page';target.parent.mkdir();target.write_bytes(b'old')
        with mock.patch.object(module,'load_host_descriptors',return_value=hosts), mock.patch.object(module,'_disk_files',return_value={'page'}), mock.patch.object(module,'render_all',side_effect=[{'page':b'new'},module.SurfaceError('late render')]):
            with self.assertRaisesRegex(module.SurfaceError,'late render'):module.write_all(str(self.root))
        self.assertEqual(target.read_bytes(),b'old')

    def test_package_source_gate_refuses_pending_publication_before_git(self):
        spec = importlib.util.spec_from_file_location(
            'owned_package_generation_gate', ROOT / 'tools/build-host-packages.py')
        package = importlib.util.module_from_spec(spec)
        previous = sys.modules.get(spec.name)
        sys.modules[spec.name] = package
        self.addCleanup(lambda: sys.modules.pop(spec.name, None) if previous is None
                        else sys.modules.__setitem__(spec.name, previous))
        spec.loader.exec_module(package)
        for namespace in ('core', 'surface', 'artifact-manifest-contract'):
            marker = self.root / ('.generated-' + namespace + '.lock')
            with marker.open('x', encoding='utf8') as stream:
                stream.write('owned interrupted publication fixture')
            before = {p.relative_to(self.root).as_posix(): p.read_bytes()
                      for p in self.root.rglob('*') if p.is_file()}
            try:
                with self.subTest(namespace=namespace), \
                     mock.patch.object(package, '_git_package_output',
                                       side_effect=AssertionError('Git must not run for pending output')) as git:
                    with self.assertRaisesRegex(OSError, 'incomplete'):
                        package._source_identity(self.root, 'a' * 40)
                    git.assert_not_called()
                self.assertEqual(before, {p.relative_to(self.root).as_posix(): p.read_bytes()
                                          for p in self.root.rglob('*') if p.is_file()})
            finally:
                marker.unlink()

if __name__=='__main__':unittest.main()
