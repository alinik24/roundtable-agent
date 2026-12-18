"""Startup source evidence and immutable browser assets; no private state inputs."""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

DIRECTORIES = ('meeting_stack', 'static', 'config', 'scripts')
DEPENDENCIES = ('requirements.txt', 'requirements-dev.txt', 'pyproject.toml')
SUFFIXES = {'.py', '.ps1', '.sh', '.cmd', '.bat', '.vbs', '.js', '.css', '.html',
            '.json', '.toml', '.yaml', '.yml', '.svg', '.png', '.jpg', '.jpeg',
            '.ico', '.woff', '.woff2'}
ASSETS = {'index.html': 'text/html', 'app.js': 'application/javascript', 'companion.js': 'application/javascript',
          'workspace.js': 'application/javascript', 'workspace.css': 'text/css'}


def digest(files: dict) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def git_metadata(root: Path) -> dict:
    def git(*args):
        return subprocess.check_output(['git', '-C', str(root), *args], text=True,
                                       timeout=3, stderr=subprocess.DEVNULL).strip()
    try:
        commit = git('rev-parse', 'HEAD')
        dirty = bool(git('status', '--porcelain', '--untracked-files=normal', '--',
                         *DIRECTORIES, *DEPENDENCIES))
        return {'commit': commit, 'dirty': dirty}
    except (OSError, subprocess.SubprocessError):
        return {'commit': None, 'dirty': None}


class StartupBuild:
    def __init__(self, root: Path, *, code_root: Path | None = None, config_dir: Path | None = None):
        self.root = root.resolve()
        self.code_root = (code_root or root).resolve()
        self.config_dir = (config_dir or root / "config").resolve()
        captured = self._read_sources()
        if any(value is None for value in captured.values()):
            raise RuntimeError('build_inputs_unreadable')
        self.files = self._hashes(captured)
        self.assets = {name: captured['static/' + name] for name in ASSETS}
        self.components = {name: digest({p: h for p, h in self.files.items()
                                        if p.startswith(name + '/')}) for name in DIRECTORIES}
        self.metadata = {'schema_version': 2, **git_metadata(self.code_root),
                         'source_sha256': digest(self.files), 'started_at': time.time(),
                         'assets_pinned': True, 'source_file_count': len(self.files),
                         'component_sha256': self.components}

    def _read_sources(self) -> dict[str, bytes | None]:
        result = {}
        for directory in DIRECTORIES:
            base = self.code_root if directory == 'meeting_stack' else self.root
            folder = self.config_dir if directory == "config" else base / directory
            for path in sorted(folder.rglob('*')):
                relative = Path(directory) / path.relative_to(folder) if directory == "config" else path.relative_to(base)
                if ('__pycache__' in relative.parts or path.is_symlink()
                        or path.suffix.lower() not in SUFFIXES or not path.is_file()):
                    continue
                try:
                    result[relative.as_posix()] = path.read_bytes()
                except OSError:
                    result[relative.as_posix()] = None
        for name in DEPENDENCIES:
            path = self.root / name
            if path.is_file() and not path.is_symlink():
                try:
                    result[name] = path.read_bytes()
                except OSError:
                    result[name] = None
        return result

    @staticmethod
    def _hashes(contents: dict) -> dict:
        return {path: hashlib.sha256(value).hexdigest() if value is not None else None
                for path, value in contents.items()}

    def report(self, *, full: bool = False) -> dict:
        current = self._hashes(self._read_sources())
        changed = sorted(path for path in self.files.keys() & current.keys()
                         if self.files[path] != current[path])
        missing = sorted(self.files.keys() - current.keys())
        added = sorted(current.keys() - self.files.keys())
        matches = current == self.files
        result = {**self.metadata, 'matches_disk': matches, 'restart_required': not matches,
                  'disk_source_sha256': digest(current),
                  'drift': {'changed': changed, 'missing': missing, 'added': added}}
        if full:
            result.update(files=dict(self.files), disk_files=current,
                          scope={'directories': list(DIRECTORIES), 'dependency_files': list(DEPENDENCIES),
                                 'hashing': 'SHA-256 of raw file bytes; aggregate of sorted JSON path/hash map',
                                 'excludes': 'private state, credentials, caches, vendor models, docs/evidence'})
        return result
