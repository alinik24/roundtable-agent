import pytest
pytest.importorskip("jiwer")
from scripts.score_session import score


def test_reference_is_scoring_only():
    reference = """WEBVTT

00:00:00.000 --> 00:00:01.000
HOST: Four clear words here.

00:00:01.000 --> 00:00:02.000
[INAUDIBLE]
"""
    result=score(reference,['four clear words', 'here twice'],1)
    assert result['wer']==.25 and result['insertions']==1 and result['excluded_cues']==1
    with pytest.raises(ValueError):
        score(reference,['four clear words'],1)
