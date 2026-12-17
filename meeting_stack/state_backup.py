"""Local SQLite snapshot and disposable restore drill; never restore over live state.

map:memory.recovery
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import math
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _ordinary_path(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and getattr(part.stat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('backup_link_not_allowed')


def _readonly(path: Path, timeout: float):
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=timeout)
    db.execute('PRAGMA query_only=ON')
    return db


def _sha256(path: Path, check_deadline=lambda: None) -> str:
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            check_deadline()
            result.update(chunk)
    return result.hexdigest()


def database_fingerprint(db: sqlite3.Connection, check_deadline=lambda: None) -> dict:
    """Hash schema and all row values without returning transcript text or IDs."""
    schema = [tuple(row) for row in db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name')]
    schema_hash = hashlib.sha256(repr(schema).encode('utf-8')).hexdigest()
    tables = {}
    for kind, name, _, _ in schema:
        check_deadline()
        if kind != 'table':
            continue
        columns = [item[1] for item in db.execute(f'PRAGMA table_info({_quote(name)})')]
        order = ','.join(_quote(column) for column in columns)
        cursor = db.execute(f'SELECT * FROM {_quote(name)}' + (f' ORDER BY {order}' if order else ''))
        row_hash = hashlib.sha256()
        count = 0
        for row in cursor:
            check_deadline()
            encoded = repr(tuple(row)).encode('utf-8')
            row_hash.update(len(encoded).to_bytes(8, 'big'))
            row_hash.update(encoded)
            count += 1
        tables[name] = {'rows': count, 'sha256': row_hash.hexdigest()}
    return {'schema_sha256': schema_hash, 'tables': tables}


def backup_database(source: Path, destination: Path, *, timeout_seconds: float = 30) -> dict:
    """Back up one consistent WAL-aware read snapshot and verify a restored copy.

    The destination must be a new direct child of the source's backups folder.
    External documents, credentials and browser storage are outside this scope.
    """
    if not math.isfinite(timeout_seconds) or timeout_seconds < 0:
        raise ValueError('backup_timeout_invalid')
    deadline = time.monotonic() + timeout_seconds

    def check_deadline(*_):
        if time.monotonic() >= deadline:
            raise TimeoutError('backup_deadline_exceeded')

    def sql_progress():
        check_deadline()
        return 0

    check_deadline()
    source, destination = Path(source).absolute(), Path(destination).absolute()
    _ordinary_path(source)
    _ordinary_path(destination)
    if not source.is_file():
        raise FileNotFoundError('backup_source_missing')
    source = source.resolve(strict=True)
    parent = source.parent / 'backups'
    if destination.parent.resolve() != parent.resolve() or destination == source:
        raise ValueError('backup_destination_must_be_private_backups_child')
    if destination.exists():
        raise FileExistsError('backup_destination_exists')
    parent.mkdir(exist_ok=True)
    destination = parent / destination.name
    # Only files in this unique tool-owned temporary directory are cleaned up.
    with tempfile.TemporaryDirectory(prefix='.restore-check-', dir=parent) as scratch:
        partial = Path(scratch) / 'snapshot.sqlite3'
        restored = Path(scratch) / 'restored.sqlite3'
        fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(_readonly(source, min(timeout_seconds, 5))) as original:
            original.set_progress_handler(sql_progress, 1000)
            original.execute('BEGIN')
            expected = database_fingerprint(original, check_deadline)
            with closing(sqlite3.connect(partial)) as target:
                original.backup(target, pages=128, progress=check_deadline, sleep=0.05)
            check_deadline()
        with closing(_readonly(partial, 5)) as snapshot:
            snapshot.set_progress_handler(sql_progress, 1000)
            if snapshot.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('backup_integrity_failed')
            if database_fingerprint(snapshot, check_deadline) != expected:
                raise ValueError('backup_snapshot_mismatch')
        shutil.copyfile(partial, restored)
        with closing(_readonly(restored, 5)) as recovered:
            recovered.set_progress_handler(sql_progress, 1000)
            if recovered.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('backup_restore_integrity_failed')
            if database_fingerprint(recovered, check_deadline) != expected:
                raise ValueError('backup_restore_mismatch')
        check_deadline()
        digest = _sha256(partial, check_deadline)
        if _sha256(restored, check_deadline) != digest:
            raise ValueError('backup_restore_bytes_mismatch')
        check_deadline()
        # A hard link publishes without overwriting, even if another task won a race.
        os.link(partial, destination)
    return {'schema': 1, 'restore_verified': True, 'backup_sha256': digest,
            **expected, 'scope': 'SQLite only; excludes external documents, credentials and browser storage',
            'source_opened_readonly': True, 'source_restored_over': False}
