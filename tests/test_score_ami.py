import pytest
pytest.importorskip('scipy')
pytest.importorskip('rapidfuzz')
pytest.importorskip('jiwer')
from scripts.score_ami import score, overlap


def test_speaker_permutation_and_collapsed_cluster():
    ref = [(0, 1, 'A', 'one'), (.5, 2, 'B', 'two')]
    hyp = [(0, 1, '2', 'one'), (.5, 2, '1', 'two')]
    assert score(ref, hyp)['cpwer'] == 0
    merged = [(a,b,'1',t) for a,b,_,t in hyp]
    assert score(ref, merged)['wer'] == 0
    assert score(ref, merged)['cpwer'] == 1
    assert overlap(ref, hyp)['word_overlap_seconds'] == .5
    assert overlap(ref, merged)['overlap_recall'] == 0
    assert overlap(ref, hyp)['overlap_precision'] == 1
    with pytest.raises(ValueError):
        score(ref, [])
