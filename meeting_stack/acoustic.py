"""Pinned upstream Sortformer runtime for streaming and offline use."""
import hashlib
import importlib.util
import sys
from .assets import SHA, verify
from functools import lru_cache


@lru_cache(maxsize=1)
def runtime(directory):
    import onnxruntime as ort

    model = directory / 'sortformer.onnx'
    helper = directory / 'sortformer_stream.py'
    verify(model, 'sortformer/sortformer.onnx')
    source = helper.read_bytes()
    if hashlib.sha256(source).hexdigest() != SHA['sortformer/sortformer_stream.py']:
        raise ValueError('Unexpected helper revision')
    spec = importlib.util.spec_from_file_location('_replay_sortformer', helper)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    exec(compile(source, str(helper), 'exec'), module.__dict__)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    session = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
    config = module.SortformerConfig.from_meta(session.get_modelmeta().custom_metadata_map[module.META_KEY])
    names = [x.name for x in session.get_inputs()]

    def step(*args):
        return session.run(None, dict(zip(names, args, strict=True)))

    return module, module.SortformerStreamer(step, config), config


class SpeakerStream:
    """One cache per capture. The stateless inference session is shared."""
    def __init__(self, directory):
        import numpy as np
        self.module, self.stream, self.config = runtime(directory)
        blank = np.zeros((0, self.config.emb_dim), np.float32)
        self.state = self.module.StreamState(blank, None, blank.copy(), None)

    def push(self, pcm):
        import numpy as np
        samples = np.frombuffer(pcm, dtype='<i2').astype('float32') / 32768
        features = self.module.log_mel(samples, self.config)
        if not len(features):
            return []
        def pair(x):
            return x[None], np.array([len(x)], np.int64)
        preds, embeddings, _ = self.stream.step(
            *pair(features), *pair(self.state.spkcache), *pair(self.state.fifo))
        self.state, activity = self.stream._update(self.state, embeddings[0], preds[0], 0, 0)
        return activity.tolist()
