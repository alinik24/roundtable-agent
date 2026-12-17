"""Run the browser application with local model files and a loopback-only listener."""
import argparse
import importlib.util
from pathlib import Path
import shutil
from meeting_stack.assets import prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models', type=Path)
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    root = args.models.resolve(strict=True)
    if not shutil.which('ffmpeg'):
        parser.error('FFmpeg is missing from PATH')
    for package in ('numpy', 'onnxruntime', 'sherpa_onnx'):
        if importlib.util.find_spec(package) is None:
            parser.error('Missing local dependency: '+package)
    prepare(root)
    import uvicorn
    from meeting_stack.app import create_app
    from meeting_stack.config import Registry
    registry = Registry()
    registry.runtime.update(asr_backend='local_turns',speaker_runtime=str(root),port=args.port)
    uvicorn.run(create_app(registry),host='127.0.0.1',port=args.port,access_log=False)


if __name__ == '__main__':
    main()
