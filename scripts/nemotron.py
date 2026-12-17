"""Run the optional NVIDIA CPU backend and TurnCite on loopback. Windows x64 only."""
import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import zipfile

import httpx

ASSETS = {
    'cpu.zip': ('https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.3.1/nemo-speech-0.3.1-windows-x86_64-cpu.zip',
                '18b422adc6866fcc0778c6505a5ea0bd5d4e10e4916cde6b8687b63ac25ae3c8'),
    'asr.gguf': ('https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b/resolve/ea30d66debe3740a08b573244286791d423d6b3e/nemotron-3.5-asr-streaming-0.6b.q8_0.gguf',
                 '3fc991d3badad7277c11030a7519832cddaf2057aafed6d4b25147e953a070b1'),
    'diar.gguf': ('https://huggingface.co/nvidia/Nemotron-3-Diarization/resolve/52a432672732425e4c19765b9fec9b5810e6f4ba/Nemotron-3-Diarization.q8_0.gguf',
                  '08456d9e22cd9a323c0364d98375f3746d6e68507ebb705cd46438c534c7a3a1'),
}


def verify(path, digest):
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            raise ValueError(f'Unexpected revision of {path.name}')


def prepare(root, download=False):
    for name, (url, digest) in ASSETS.items():
        path = root / name
        if path.is_symlink():
            raise ValueError('Use regular local files')
        if not path.exists() and download:
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                part = Path(tmp)/'download'
                with httpx.stream('GET', url, trust_env=False, follow_redirects=True, timeout=120) as r:
                    r.raise_for_status()
                    with part.open('xb') as f:
                        for chunk in r.iter_bytes():
                            f.write(chunk)
                verify(part, digest)
                path.hardlink_to(part)
        verify(path, digest)


@contextlib.contextmanager
def serve(root):
    root = root.resolve()
    prepare(root)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(root/'cpu.zip') as archive:
            archive.extractall(tmp)
        exe, = Path(tmp).rglob('nemo-speech.exe')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        args = [str(exe), 'serve', '--host', '127.0.0.1', '--port', str(port),
                '--asr-model', str(root/'asr.gguf'), '--diar-model', str(root/'diar.gguf'),
                '--device', 'cpu', '--no-ui']
        proc = subprocess.Popen(args, cwd=tmp, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                env=dict(os.environ, OMP_NUM_THREADS='4', OPENBLAS_NUM_THREADS='1'))
        try:
            with httpx.Client(trust_env=False, timeout=2) as client:
                deadline = time.monotonic()+90
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError('Native speech server exited')
                    try:
                        response = client.get(f'http://127.0.0.1:{port}/v1/models')
                        if response.is_success and proc.poll() is None:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.25)
                else:
                    raise TimeoutError('Speech startup timed out')
            yield f'ws://127.0.0.1:{port}/v1/audio/transcriptions/realtime'
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models', type=Path)
    parser.add_argument('--download', action='store_true', help='Fetch and verify only, then exit')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    if args.download:
        prepare(args.models, True)
        return
    import uvicorn
    from meeting_stack.app import create_app
    from meeting_stack.config import Registry
    registry = Registry()
    with serve(args.models) as url:
        registry.runtime.update(asr_backend='nemo', nemo_ws=url, native_v3=True, port=args.port)
        uvicorn.run(create_app(registry), host='127.0.0.1', port=args.port, access_log=False)


if __name__ == '__main__':
    main()
