from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import import_wiednik as importer


class ImportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source, self.target = self.root / 'source', self.root / 'target'
        for repo in (self.source, self.target):
            repo.mkdir()
            self.git(repo, 'init', '-q')
        self.base = self.commit(self.target)
        self.source_commit = self.commit_source({'scripts/runner.py': b'original\n'})
        self.row = self.entry('scripts/runner.py', b'original\n')
        self.manifest = {
            'schema_version': 1,
            'source_commit': self.source_commit,
            'target_base_commit': self.base,
            'app_root': importer.APP_ROOT,
            'supported_mode': 'native-retrieval',
            'previous_import': None,
            'policy': {'approved_symlinks': []},
            'protected_paths': {'files': ['README.md'], 'prefixes': ['docs/']},
            'runtime_files': [self.row],
            'bootstrap_files': [],
            'verification_files': [],
            'external_artifacts': [],
        }
        self.manifest_path = self.target / importer.MANIFEST
        self.receipt_path = self.target / importer.RECEIPT

    def git(self, root, *args):
        return subprocess.check_output(['git', '-C', str(root), *args],
                                       stderr=subprocess.PIPE).decode().strip()

    def commit(self, root):
        self.git(root, 'add', '--all')
        self.git(root, '-c', f'core.hooksPath={os.devnull}', '-c', 'user.name=Fixture',
                 '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false',
                 'commit', '-qm', 'fixture', '--allow-empty')
        return self.git(root, 'rev-parse', 'HEAD')

    @staticmethod
    def write(root, path, data):
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return file

    def commit_source(self, files):
        for path, data in files.items():
            self.write(self.source, path, data)
        return self.commit(self.source)

    def entry(self, path, data, update='managed', **options):
        return dict(source=path, target=f'{importer.APP_ROOT}/{path}',
                    sha256=hashlib.sha256(data).hexdigest(), previous_target_sha256=None,
                    update=update, owner='home-rag' if update == 'managed' else 'home-rag-public',
                    **options)

    def save_manifest(self):
        self.write(self.target, importer.MANIFEST, json.dumps(self.manifest).encode())

    def run_cli(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            status = importer.main(['--source-repo', str(self.source),
                                    '--target-repo', str(self.target), *args])
        return status, output.getvalue() + errors.getvalue()

    def tree(self):
        return {path.relative_to(self.target).as_posix(): (
            'symlink', os.readlink(path)) if path.is_symlink() else (
            'dir', None) if path.is_dir() else ('file', path.read_bytes())
            for path in self.target.rglob('*') if '.git' not in path.relative_to(self.target).parts}

    def assert_refused(self, message, *args):
        self.save_manifest()
        before = self.tree()
        status, output = self.run_cli('--apply', *args)
        self.assertEqual(status, 1, output)
        self.assertIn(message, output)
        self.assertEqual(self.tree(), before)

    def first_apply(self):
        self.save_manifest()
        status, output = self.run_cli('--apply')
        self.assertEqual(status, 0, output)
        return self.receipt_path.read_bytes()

    def prepare_update(self):
        receipt = self.first_apply()
        self.manifest['previous_import'] = hashlib.sha256(receipt).hexdigest()
        self.row['previous_target_sha256'] = self.row['sha256']
        self.row['sha256'] = hashlib.sha256(b'updated\n').hexdigest()
        self.manifest['source_commit'] = self.commit_source({'scripts/runner.py': b'updated\n'})
        return receipt

    def test_apply_uses_pinned_git_blob_and_records_receipt_after_base_commit(self):
        self.save_manifest()
        self.assertNotEqual(self.commit(self.target), self.base)
        self.commit_source({'scripts/runner.py': b'new HEAD\n'})
        self.write(self.source, 'scripts/runner.py', b'dirty source\n')
        manifest_bytes = self.manifest_path.read_bytes()
        status, output = self.run_cli('--apply')
        self.assertEqual(status, 0, output)
        self.assertEqual((self.target / self.row['target']).read_bytes(), b'original\n')
        self.assertEqual(self.manifest_path.read_bytes(), manifest_bytes)
        receipt = json.loads(self.receipt_path.read_bytes())
        self.assertEqual(receipt['manifest_sha256'], hashlib.sha256(manifest_bytes).hexdigest())
        self.assertEqual(receipt['source_commit'], self.source_commit)
        self.assertEqual(receipt['files'][self.row['target']]['sha256'], self.row['sha256'])
        self.assertEqual(receipt['copied'], [self.row['target']])

    def test_dry_run_has_diff_and_no_writes(self):
        self.save_manifest()
        before = self.tree()
        status, output = self.run_cli()
        self.assertEqual(status, 0, output)
        self.assertIn('+original\n', output)
        self.assertIn('Dry-run', output)
        self.assertEqual(self.tree(), before)

    def test_wrong_hash_refuses_entire_plan(self):
        extra = self.entry('scripts/extra.py', b'wrong\n')
        self.manifest['source_commit'] = self.commit_source({'scripts/extra.py': b'actual\n'})
        self.manifest['runtime_files'].append(extra)
        self.assert_refused('Source SHA256 mismatch')

    def test_missing_blob(self):
        self.row['source'] = 'scripts/missing.py'
        self.assert_refused('Missing source')

    def test_first_import_refuses_existing_target_even_with_matching_content(self):
        self.write(self.target, self.row['target'], b'original\n')
        self.assert_refused('Expected absent target')

    def test_managed_file_changed_since_receipt(self):
        self.prepare_update()
        self.write(self.target, self.row['target'], b'user edit\n')
        self.assert_refused('Managed target differs')

    def test_managed_update_checks_receipt_and_succeeds(self):
        previous = self.prepare_update()
        reference = self.manifest['previous_import']
        self.manifest['previous_import'] = '0' * 64
        self.assert_refused('receipt SHA256 mismatch')
        self.manifest['previous_import'] = reference
        self.save_manifest()
        status, output = self.run_cli('--apply')
        self.assertEqual(status, 0, output)
        self.assertEqual((self.target / self.row['target']).read_bytes(), b'updated\n')
        self.assertNotEqual(self.receipt_path.read_bytes(), previous)

    def test_bootstrap_file_is_never_overwritten_or_reclassified(self):
        ui = self.entry('web/wiednik.html', b'first\n', 'bootstrap-only')
        self.manifest['bootstrap_files'] = [ui]
        self.manifest['source_commit'] = self.commit_source({'web/wiednik.html': b'first\n'})
        self.write(self.target, ui['target'], b'user file\n')
        self.assert_refused('Expected absent target')
        (self.target / ui['target']).unlink()
        receipt = self.first_apply()
        self.manifest['previous_import'] = hashlib.sha256(receipt).hexdigest()
        self.row['previous_target_sha256'] = self.row['sha256']
        self.write(self.target, ui['target'], b'public UI edit\n')
        self.save_manifest()
        status, output = self.run_cli('--apply')
        self.assertEqual(status, 0, output)
        self.assertIn('KEEP bootstrap-only', output)
        self.assertEqual((self.target / ui['target']).read_bytes(), b'public UI edit\n')
        self.manifest['previous_import'] = hashlib.sha256(self.receipt_path.read_bytes()).hexdigest()
        ui['distribution'] = 'pending'
        self.assert_refused('pending')
        del ui['distribution']
        self.manifest['bootstrap_files'] = []
        self.manifest['runtime_files'].append({**ui, 'owner': 'home-rag', 'update': 'managed'})
        self.assert_refused('Ownership changed')

    def test_protected_and_external_paths(self):
        for path in ('README.md', f'{importer.APP_ROOT}/private/asset'):
            with self.subTest(path=path):
                self.row['target'] = path
                self.manifest['external_artifacts'] = [
                    {'target': f'{importer.APP_ROOT}/private', 'distribution': 'pending'}]
                self.assert_refused('Protected or out-of-scope')

    def test_path_traversal_and_absolute_source(self):
        for target in ('runtime/wiednik/../../README.md', '/tmp/file', 'runtime//wiednik/file'):
            with self.subTest(target=target):
                self.row['target'] = target
                self.assert_refused('Invalid path')
        self.row['target'] = f'{importer.APP_ROOT}/runner.py'
        self.row['source'] = '../runner.py'
        self.assert_refused('Invalid path')

    def test_source_symlink_is_not_a_regular_git_blob(self):
        (self.source / 'scripts/alias.py').symlink_to('runner.py')
        self.manifest['source_commit'] = self.commit(self.source)
        self.row['source'] = 'scripts/alias.py'
        self.row['sha256'] = hashlib.sha256(b'runner.py').hexdigest()
        self.assert_refused('not a regular Git blob')

    def test_target_symlink_in_parent_or_final_component(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (self.target / 'runtime').symlink_to(outside, target_is_directory=True)
        self.assert_refused('Unsafe target component')
        (self.target / 'runtime').unlink()
        target = self.target / self.row['target']
        target.parent.mkdir(parents=True)
        target.symlink_to(outside / 'not-present')
        self.assert_refused('Unsafe target component')
        self.assertEqual(list(outside.iterdir()), [])

    def test_manifest_and_existing_case_collisions(self):
        second = self.entry('scripts/extra.py', b'extra')
        self.manifest['runtime_files'].append(second)
        for path in (self.row['target'], f'{importer.APP_ROOT}/scripts/RUNNER.py',
                     f'{importer.APP_ROOT}/SCRIPTS/extra.py'):
            with self.subTest(path=path):
                second['target'] = path
                self.assert_refused('collision')
        self.manifest['runtime_files'].pop()
        self.write(self.target, f'{importer.APP_ROOT}/scripts/Runner.py', b'local\n')
        self.assert_refused('Existing path collides')

    def test_pending_blocks_apply_but_dry_run_displays_blocker(self):
        self.row.update(distribution='pending', pending_reason='awaiting approval')
        self.save_manifest()
        before = self.tree()
        status, output = self.run_cli()
        self.assertEqual(status, 0, output)
        self.assertIn('BLOCKED:', output)
        self.assertEqual(self.tree(), before)
        self.assert_refused('awaiting approval')

    def test_scopes_and_excluded_artifacts(self):
        verify = self.entry('tests/fixture.py', b'fixture\n', requires=[self.row['target']])
        self.manifest['source_commit'] = self.commit_source({'tests/fixture.py': b'fixture\n'})
        self.manifest['verification_files'] = [verify]
        self.manifest['external_artifacts'] = [
            {'target': f'{importer.APP_ROOT}/data/local.dat', 'distribution': 'pending'}]
        self.assert_refused('required by selected scope', '--scope', 'verification')
        verify['distribution'] = 'pending'
        self.assert_refused('pending', '--scope', 'all')
        self.first_apply()
        self.assertFalse((self.target / verify['target']).exists())
        self.assertFalse((self.target / self.manifest['external_artifacts'][0]['target']).exists())
        self.manifest['previous_import'] = hashlib.sha256(self.receipt_path.read_bytes()).hexdigest()
        self.assert_refused('pending', '--scope', 'verification')
        verify['distribution'] = 'approved'
        self.save_manifest()
        status, output = self.run_cli('--apply', '--scope', 'verification')
        self.assertEqual(status, 0, output)
        self.assertEqual((self.target / verify['target']).read_bytes(), b'fixture\n')
        self.assertEqual(len(json.loads(self.receipt_path.read_bytes())['files']), 2)

    def test_write_failure_restores_updated_file_and_receipt_and_removes_new_paths(self):
        self.prepare_update()
        fresh = self.entry('lib/fresh.py', b'fresh\n')
        self.manifest['runtime_files'].append(fresh)
        self.manifest['source_commit'] = self.commit_source({'lib/fresh.py': b'fresh\n'})
        self.write(self.target, 'README.md', b'user file\n')
        original_publish = importer.publish

        def fail_at_receipt(staged, path, before):
            original_publish(staged, path, before)
            if path == self.receipt_path:
                raise OSError('injected late failure')

        with patch.object(importer, 'publish', side_effect=fail_at_receipt):
            self.assert_refused('changes rolled back')

    def test_rollback_preserves_concurrent_user_file(self):
        self.save_manifest()
        original_publish = importer.publish
        user_file = self.target / importer.APP_ROOT / 'scripts/user.py'

        def fail_with_unrelated_file(staged, path, before):
            if path == self.receipt_path:
                user_file.write_bytes(b'user work\n')
                raise OSError('injected failure')
            original_publish(staged, path, before)

        with patch.object(importer, 'publish', side_effect=fail_with_unrelated_file):
            status, output = self.run_cli('--apply')
        self.assertEqual(status, 1, output)
        self.assertIn('rolled back', output)
        self.assertEqual(user_file.read_bytes(), b'user work\n')
        self.assertFalse((self.target / self.row['target']).exists())
        self.assertFalse(self.receipt_path.exists())

    def test_change_between_plan_and_apply_is_rejected(self):
        self.save_manifest()
        plan = importer.build_plan(self.source, self.target, 'runtime')
        self.write(self.target, self.row['target'], b'new user file\n')
        before = self.tree()
        with self.assertRaisesRegex(importer.ImportProblem, 'changed after preflight'):
            importer.apply_plan(self.target, plan)
        self.assertEqual(self.tree(), before)


if __name__ == '__main__':
    unittest.main()
