"""Plan or apply a pinned Wiednik import from a local Git repository."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import difflib
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata


APP_ROOT = 'runtime/wiednik'
MANIFEST = 'imports/wiednik-pl.json'
RECEIPT = 'imports/wiednik-pl.receipt.json'
GROUPS = {
    'runtime_files': ('home-rag', 'managed', 'runtime'),
    'bootstrap_files': ('home-rag-public', 'bootstrap-only', 'runtime'),
    'verification_files': ('home-rag', 'managed', 'verification'),
}
REGULAR_GIT_MODES = {'100644': 0o644, '100755': 0o755}


class ImportProblem(ValueError):
    pass


@dataclass(frozen=True)
class Snapshot:
    data: bytes
    mode: int
    identity: tuple[int, int]


@dataclass(frozen=True)
class Entry:
    source: str
    target: str
    sha256: str
    previous_sha256: str | None
    update: str
    scope: str
    pending: str | None
    requires: tuple[str, ...]


@dataclass(frozen=True)
class Write:
    target: str
    data: bytes
    mode: int
    before: Snapshot | None


@dataclass
class Plan:
    changes: list[Write]
    receipt: Write
    checked: dict[str, Snapshot | None]
    blockers: list[str]
    retained: list[str]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identifier(value: object, length: int, name: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(f'[0-9a-f]{{{length}}}', value):
        raise ImportProblem(f'Invalid {name}')
    return value


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ImportProblem('Duplicate JSON key')
    return data


def json_object(data: bytes) -> dict:
    value = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ImportProblem('Expected JSON object')
    return value


def path_parts(value: str) -> tuple[str, ...]:
    if (not isinstance(value, str) or not value
            or any(char in '\\:*?[]' or ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ImportProblem(f'Invalid path: {value!r}')
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or '..' in path.parts or path.as_posix() != value:
        raise ImportProblem(f'Invalid path: {value!r}')
    return path.parts


def fold(value: str) -> str:
    return unicodedata.normalize('NFC', value).casefold()


def overlaps(left: str, right: str) -> bool:
    left, right = fold(left), fold(right)
    return left == right or left.startswith(right + '/') or right.startswith(left + '/')


def check_collisions(paths: list[str]) -> None:
    full = {fold(path) for path in paths}
    if len(full) != len(paths):
        raise ImportProblem('Duplicate or case-insensitive path collision')
    parents = {}
    for path in paths:
        parts = path_parts(path)
        for end in range(1, len(parts)):
            parent = '/'.join(parts[:end])
            key = fold(parent)
            if key in full or parents.setdefault(key, parent) != parent:
                raise ImportProblem(f'Path collision: {path}')


def target_path(root: Path, relative: str) -> Path:
    """Check all existing components without following symlinks."""
    path = root
    parts = path_parts(relative)
    for index, part in enumerate(parts):
        try:
            for child in path.iterdir():
                if child.name != part and fold(child.name) == fold(part):
                    raise ImportProblem(f'Existing path collides with {relative}: {child.name}')
        except FileNotFoundError:
            return root / relative
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            return root / relative
        expected_type = stat.S_ISREG if index == len(parts) - 1 else stat.S_ISDIR
        if not expected_type(info.st_mode):
            raise ImportProblem(f'Unsafe target component (symlink or wrong type): {path}')
    return path


def snapshot(path: Path) -> Snapshot | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ImportProblem(f'Expected regular file: {path}')
        return Snapshot(handle.read(), stat.S_IMODE(info.st_mode), (info.st_dev, info.st_ino))


def git(root: Path, *args: str) -> bytes:
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1',
               GIT_ALLOW_PROTOCOL='', GIT_TERMINAL_PROMPT='0')
    result = subprocess.run(['git', '--no-optional-locks', '-C', str(root), *args],
                            capture_output=True, env=env)
    if result.returncode:
        raise ImportProblem(f'Git {args[0]} failed: {result.stderr.decode(errors="replace").strip()}')
    return result.stdout


def repository(path: Path) -> Path:
    root = path.resolve(strict=True)
    if Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel').rstrip(b'\n'))).resolve() != root:
        raise ImportProblem(f'Expected repository root: {root}')
    return root


def manifest_entries(manifest: dict) -> dict[str, Entry]:
    if (type(manifest['schema_version']) is not int or manifest['schema_version'] != 1
            or manifest['app_root'] != APP_ROOT or manifest['supported_mode'] != 'native-retrieval'
            or manifest['policy']['approved_symlinks'] != []):
        raise ImportProblem('Unsupported manifest schema, app root, mode or symlink policy')
    protection = manifest['protected_paths']
    protected = [*protection['files'], MANIFEST, RECEIPT]
    for prefix in protection['prefixes']:
        if not prefix.endswith('/'):
            raise ImportProblem(f'Invalid protected prefix: {prefix!r}')
        protected.append(prefix[:-1])
    protected.extend(row['target'] for row in manifest['external_artifacts'] if row['target'] is not None)
    for path in protected:
        path_parts(path)

    entries = []
    for group, (owner, update, scope) in GROUPS.items():
        for row in manifest[group]:
            source, target = row['source'], row['target']
            path_parts(source)
            path_parts(target)
            if not target.startswith(APP_ROOT + '/') or any(overlaps(target, p) for p in protected):
                raise ImportProblem(f'Protected or out-of-scope target: {target}')
            if (row['owner'], row['update']) != (owner, update):
                raise ImportProblem(f'Invalid ownership for {target}')
            previous = row['previous_target_sha256']
            if previous is not None:
                identifier(previous, 64, 'previous_target_sha256')
                if update == 'bootstrap-only':
                    raise ImportProblem(f'Cannot overwrite bootstrap-only path: {target}')
            status = row.get('distribution', 'approved')
            if status not in {'approved', 'pending'}:
                raise ImportProblem(f'Invalid distribution status for {target}')
            pending = (row.get('pending_reason') or 'approval required') if status == 'pending' else None
            entries.append(Entry(source, target, identifier(row['sha256'], 64, 'sha256'),
                                 previous, update, scope, pending, tuple(row.get('requires', []))))
    check_collisions([entry.source for entry in entries])
    check_collisions([entry.target for entry in entries])
    targets = {entry.target: entry for entry in entries}
    for entry in entries:
        for dependency in entry.requires:
            path_parts(dependency)
            if dependency not in targets:
                raise ImportProblem(f'Undeclared dependency for {entry.target}: {dependency}')
    return targets


def previous_files(manifest: dict, receipt: Snapshot | None) -> dict:
    previous = manifest['previous_import']
    if receipt is None:
        if previous is not None:
            raise ImportProblem('Previous import receipt is missing')
        return {}
    if identifier(previous, 64, 'previous_import (receipt SHA256)') != digest(receipt.data):
        raise ImportProblem('Previous import receipt SHA256 mismatch')
    value = json_object(receipt.data)
    if value['schema_version'] != 1:
        raise ImportProblem('Unsupported receipt schema')
    files = value['files']
    check_collisions(list(files))
    for path, record in files.items():
        if not path.startswith(APP_ROOT + '/') or record['update'] not in {'managed', 'bootstrap-only'}:
            raise ImportProblem(f'Invalid receipt entry: {path}')
        identifier(record['sha256'], 64, 'receipt file SHA256')
    return files


def source_tree(root: Path, commit: str) -> dict[str, tuple[str, str, str]]:
    if git(root, 'cat-file', '-t', commit).strip() != b'commit':
        raise ImportProblem('source_commit must identify a Git commit')
    tree = {}
    for record in git(root, 'ls-tree', '-rz', commit).split(b'\0'):
        if record:
            metadata, path = record.split(b'\t', 1)
            mode, kind, oid = metadata.decode('ascii').split()
            tree[os.fsdecode(path)] = (mode, kind, oid)
    return tree


def build_plan(source: Path, target: Path, scope: str) -> Plan:
    manifest_input = snapshot(target_path(target, MANIFEST))
    if manifest_input is None:
        raise ImportProblem(f'Manifest missing: {MANIFEST}')
    manifest = json_object(manifest_input.data)
    commit = identifier(manifest['source_commit'], 40, 'source_commit')
    identifier(manifest['target_base_commit'], 40, 'target_base_commit')
    entries = manifest_entries(manifest)
    current_receipt = snapshot(target_path(target, RECEIPT))
    files = previous_files(manifest, current_receipt)
    for path, record in files.items():
        if path in entries and record['update'] != entries[path].update:
            raise ImportProblem(f'Ownership changed since previous import: {path}')
    # Also catch aliases of paths omitted from the new manifest.
    check_collisions(list(entries.keys() | files.keys()))
    selected = {path: entry for path, entry in entries.items() if scope in ('all', entry.scope)}
    if not selected:
        raise ImportProblem(f'Empty selected scope: {scope}')
    tree = source_tree(source, commit)
    checked = {MANIFEST: manifest_input, RECEIPT: current_receipt}
    changes, blockers, retained = [], [], []
    copied = []
    for path, entry in selected.items():
        before = checked[path] = snapshot(target_path(target, path))
        prior = files.get(path)
        if entry.pending:
            blockers.append(f'{path}: pending ({entry.pending})')
        if prior and entry.update == 'bootstrap-only':
            if before is None:
                raise ImportProblem(f'Previously imported bootstrap-only file is missing: {path}')
            retained.append(path)
            continue
        if entry.previous_sha256 is None:
            if before is not None or prior is not None:
                raise ImportProblem(f'Expected absent target: {path}')
        elif (prior is None or prior['sha256'] != entry.previous_sha256
              or before is None or digest(before.data) != entry.previous_sha256):
            raise ImportProblem(f'Managed target differs from previous import: {path}')
        mode, kind, oid = tree.get(entry.source, (None, None, None))
        if mode not in REGULAR_GIT_MODES or kind != 'blob':
            raise ImportProblem(f'Missing source or not a regular Git blob: {entry.source}')
        data = git(source, 'cat-file', 'blob', oid)
        if digest(data) != entry.sha256:
            raise ImportProblem(f'Source SHA256 mismatch: {entry.source}')
        file_mode = REGULAR_GIT_MODES[mode]
        if before is not None and before.data == data and before.mode == file_mode:
            continue
        changes.append(Write(path, data, file_mode, before))
        copied.append(path)
        files[path] = dict(source=entry.source, sha256=entry.sha256, git_mode=mode, update=entry.update)

    for dependency in sorted({p for entry in selected.values() for p in entry.requires} - selected.keys()):
        entry = entries[dependency]
        before = checked[dependency] = snapshot(target_path(target, dependency))
        recorded = files.get(dependency)
        if (before is None or recorded is None
                or (entry.update == 'managed' and digest(before.data) != entry.sha256)):
            blockers.append(f'{dependency}: required by selected scope; import matching runtime first')

    receipt = dict(schema_version=1, source_commit=commit, manifest_sha256=digest(manifest_input.data),
                   previous_import=manifest['previous_import'], scope=scope, copied=copied, files=files)
    receipt_data = (json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()
    return Plan(changes, Write(RECEIPT, receipt_data, 0o644, current_receipt), checked, blockers, retained)


def show_plan(plan: Plan) -> None:
    for path in plan.retained:
        print(f'KEEP bootstrap-only {path}')
    for change in [*plan.changes, plan.receipt]:
        before = change.before
        print(f'{"UPDATE" if before else "ADD"} {change.target} ({change.mode:04o}, SHA256 {digest(change.data)})')
        old = before.data if before else b''
        try:
            old_lines = old.decode().splitlines(keepends=True)
            new_lines = change.data.decode().splitlines(keepends=True)
        except UnicodeDecodeError:
            print('  Binary content: SHA256 only')
            continue
        if b'\0' in old or b'\0' in change.data:
            print('  Binary content: SHA256 only')
            continue
        for line in difflib.unified_diff(old_lines, new_lines,
                                         'a/' + change.target if before else '/dev/null',
                                         'b/' + change.target):
            sys.stdout.write(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n')
    for blocker in plan.blockers:
        print(f'BLOCKED: {blocker}')


def ensure_parents(root: Path, path: Path, created: list[tuple[Path, tuple[int, int]]]) -> None:
    parent = root
    for part in path.parent.relative_to(root).parts:
        parent /= part
        try:
            parent.mkdir()
        except FileExistsError:
            if not stat.S_ISDIR(parent.lstat().st_mode):
                raise ImportProblem(f'Unsafe target directory: {parent}')
        else:
            info = parent.lstat()
            created.append((parent, (info.st_dev, info.st_ino)))


def publish(staged: Path, path: Path, before: Snapshot | None) -> None:
    if before is None:
        os.link(staged, path)
    else:
        os.replace(staged, path)


def rollback(root: Path, started: list[tuple[Write, Snapshot, Path]],
             created: list[tuple[Path, tuple[int, int]]]) -> list[str]:
    failures = []
    for change, published, backup in reversed(started):
        try:
            path = target_path(root, change.target)
            now = snapshot(path)
            if now == change.before:
                continue
            if now != published:
                raise ImportProblem(f'File changed while applying; retained: {path}')
            if change.before is None:
                path.unlink()
            else:
                os.replace(backup, path)
        except (OSError, ImportProblem) as error:
            failures.append(str(error))
    for directory, identity in reversed(created):
        try:
            info = directory.lstat()
            if stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == identity:
                if not any(directory.iterdir()):
                    directory.rmdir()
        except FileNotFoundError:
            pass
        except OSError as error:
            failures.append(str(error))
    return failures


def apply_plan(root: Path, plan: Plan) -> None:
    if plan.blockers:
        raise ImportProblem('Selected scope is blocked; see plan')
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path, expected in plan.checked.items():
            if snapshot(target_path(root, path)) != expected:
                raise ImportProblem(f'Target changed after preflight: {path}')
        apply_locked(root, plan)
    finally:
        os.close(fd)


def apply_locked(root: Path, plan: Plan) -> None:
    scratch = Path(tempfile.mkdtemp(prefix='.wiednik-import-', dir=root))
    keep_scratch = False
    created, started = [], []
    try:
        prepared = []
        for index, change in enumerate([*plan.changes, plan.receipt]):
            staged, backup = scratch / f'{index}.new', scratch / f'{index}.old'
            staged.write_bytes(change.data)
            staged.chmod(change.mode)
            if change.before is not None:
                os.link(target_path(root, change.target), backup, follow_symlinks=False)
                if snapshot(backup) != change.before:
                    raise ImportProblem(f'Target changed while preparing backup: {change.target}')
            prepared.append((change, staged, snapshot(staged), backup))
        for change, staged, pending, backup in prepared:
            path = target_path(root, change.target)
            ensure_parents(root, path, created)
            if snapshot(path) != change.before:
                raise ImportProblem(f'Target changed before write: {change.target}')
            started.append((change, pending, backup))
            publish(staged, path, change.before)
    except (Exception, KeyboardInterrupt) as error:
        failures = rollback(root, started, created)
        if failures:
            keep_scratch = True
            raise ImportProblem(f'{error}; rollback incomplete, backups in {scratch}: ' + '; '.join(failures)) from error
        raise ImportProblem(f'Apply failed; changes rolled back: {error}') from error
    finally:
        if not keep_scratch:
            shutil.rmtree(scratch)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-repo', required=True, type=Path)
    parser.add_argument('--target-repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--scope', choices=('runtime', 'verification', 'all'), default='runtime')
    parser.add_argument('--apply', action='store_true', help='Write an already validated plan and receipt')
    args = parser.parse_args(argv)
    try:
        source, target = repository(args.source_repo), repository(args.target_repo)
        if source == target or source in target.parents or target in source.parents:
            raise ImportProblem('Source and target repositories must be separate')
        plan = build_plan(source, target, args.scope)
        show_plan(plan)
        if args.apply:
            apply_plan(target, plan)
            print(f'Imported {len(plan.changes)} file(s); receipt: {RECEIPT}')
        else:
            print('Dry-run: no files written')
        return 0
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        print(f'Import refused: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
