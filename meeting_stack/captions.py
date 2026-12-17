"""Import one timed caption track into an empty meeting without guessing identities."""
import hashlib
import re
from .config import PolicyError


def parse_captions(text):
    import webvtt
    try:
        captions = webvtt.from_string(text.lstrip('\ufeff'))
    except (ValueError, webvtt.errors.MalformedCaptionError, webvtt.errors.MalformedFileError):
        raise PolicyError('invalid_webvtt') from None
    if not captions or len(captions)>5000 or len(captions)!=text.count('-->'):
        raise PolicyError('invalid_or_incomplete_webvtt')
    lines=[]
    label=None
    for cue in captions:
        words = cue.text.strip()
        if len(re.findall(r'<v(?:\s|\.)',cue.raw_text))>1:
            raise PolicyError('split_multiple_voices_per_cue')
        if cue.voice:
            label=cue.voice.strip()
        else:
            match=re.match(r"^([A-Z][A-Z0-9 ._-]{1,60}):\s+",words)
            if match:
                label=match[1]
                words=words[match.end():]
            elif lines and lines[-1]['source_voice']:
                label=None
        if not words or len(words)>6000 or len(label or '')>120:
            raise PolicyError('invalid_caption')
        lines.append(dict(start=cue.start,end=cue.end,text=words,speaker=label or 'unknown',
                          source_voice=bool(cue.voice),raw_caption=cue.raw_text))
    return lines,hashlib.sha256(text.encode('utf8')).hexdigest()
