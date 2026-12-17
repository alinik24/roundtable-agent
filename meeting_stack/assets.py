"""Download pinned public speech assets only when explicitly requested."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import httpx

BASE = {'sortformer': 'https://huggingface.co/trishtan/nemotron-3-diarization-onnx/resolve/363f3c09898d45cfe3adbded4bf3f09f9ed4383a',
        'qwen': 'https://huggingface.co/mccma/sherpa-onnx-qwen3-asr-0.6B-q8-2026-12-11/resolve/b1f0cd6f992d8ab43abac98980b0dcee7992e9a1'}
SHA = {
    "qwen/conv_frontend.onnx": "d22dc4423e0940e49884e903d2ea2f7e5567c14fc1aed97e4e26d6b8f208ef9e",
    "qwen/encoder.int8.onnx": "60748d3e6744a57c9c91e1b17424a6c2990567e8adceb0783940c03ed98fa9d9",
    "qwen/decoder.int8.onnx": "05b74e04457ca5147745a277c3fa5c94fe49c73e8b023fb8c877584cfebf738a",
    "qwen/decoder.q8a4g4.onnx.data": "d6f221d906b2eb47d775777c5c2007d1c47062e0dd032618b257fcb15fdca847",
    "qwen/tokenizer/merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
    "qwen/tokenizer/tokenizer_config.json": "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c",
    "qwen/tokenizer/vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "sortformer/sortformer.onnx": "b87e1ee58d2c57869ed076de064a10971186a4cbcb099df67e8f84b5867fd62f",
    "sortformer/sortformer_stream.py": "15a93a8d7c85ad0f8c6091d8550f087e2e1a3e995b762f1110a798d6e324f625"
}


def verify(path, name):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != SHA[name]:
            raise ValueError(f'Unexpected model revision: {name}')


def prepare(root, download=False):
    for name in SHA:
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('Asset outside model directory')
        if not path.exists() and download:
            folder, file = name.split('/', 1)
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                part = Path(tmp) / 'asset'
                with httpx.stream('GET', BASE[folder]+'/'+file, trust_env=False,
                                  follow_redirects=True, timeout=90) as response:
                    response.raise_for_status()
                    with part.open('xb') as out:
                        for chunk in response.iter_bytes():
                            out.write(chunk)
                verify(part, name)
                path.hardlink_to(part)
        verify(path, name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models', type=Path)
    parser.add_argument('--download', action='store_true')
    args = parser.parse_args()
    prepare(args.models, args.download)
    print(f'Verified {len(SHA)} assets')
