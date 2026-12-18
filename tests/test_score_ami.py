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


def test_multilingual_words_and_diarization():
    from scripts.score_ami import diarization_error
    ref = [(0, 1, 'A', 'Guten Morgen'), (.5, 2, 'B', 'سلام دنیا')]
    hyp = [(0, 1, '2', 'guten morgen'), (.5, 2, '1', 'سلام دنيا')]
    result = score(ref, hyp, multilingual=True)
    assert result['reference_words'] == 4 and result['wer'] == result['cpwer'] == 0
    assert score(ref, [(0, 1, '2', 'guten morgen'), (.5, 2, '1', 'سلام')], multilingual=True)['wer'] == .25
    ref_rttm = [(a,b,s) for a,b,s,_ in ref]
    hyp_rttm = [(a,b,s) for a,b,s,_ in hyp]
    assert diarization_error(ref_rttm, hyp_rttm)['der'] == 0
    merged = [(0, 2, 'one')]
    result = diarization_error(ref_rttm, merged)
    assert result['der'] == .4 and result['der_overlap_included']
