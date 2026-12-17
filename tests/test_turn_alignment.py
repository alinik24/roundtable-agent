import pytest
from meeting_stack.replay_turns import align

A = [.9, .1] + [0]*6
B = [.1, .9] + [0]*6
AB = [.9, .9] + [0]*6
LINE = dict(start=0, end=.32, text='test the circuit')


@pytest.mark.parametrize('frames,who', [
    ([A]*4, 'speaker_0'), ([B]*4, 'speaker_1'), ([A, B]*2, 'unknown'),
    ([AB]*4, 'unknown'), ([[0]*8]*4, 'unknown'), ([A]*3+[AB], 'speaker_0')])
def test_acoustic_evidence(frames, who):
    row, = align([LINE], frames)
    assert row['speaker'] == who
    assert row['overlap_frames'] == frames.count(AB)
    assert row['text'] == LINE['text'] and 'agreement' not in row


def test_disagreement_is_preserved():
    rows = [LINE, dict(LINE, start=.32, end=.64)]
    lines = align(rows, [A]*4+[B]*4, [LINE, dict(rows[1], text='a different claim')])
    assert [x['disputed'] for x in lines] == [False, True]
    assert [x['speaker'] for x in lines] == ['speaker_0','speaker_1']
    assert lines[1]['text'] == LINE['text']
    assert align([LINE], [A]*4, [])[0]['disputed']


@pytest.mark.parametrize('frames', [[], [[0]], [[float('nan')]*8], [[1.1]*8]])
def test_bad_frames(frames):
    with pytest.raises(ValueError):
        align([LINE], frames)


def test_wrong_timeline():
    with pytest.raises(ValueError):
        align([dict(LINE, end=2)], [A]*4)


def test_replay_quote_must_be_unique_and_visible():
    from meeting_stack.panel import resolve_quote
    rows = [LINE, dict(LINE, text='test the circuit twice'), dict(LINE, text='missing detail')]
    assert resolve_quote(rows, {3}, 'circuit twice') == 2
    for quote in ('missing detail', 'test the circuit', 'test', 'made up phrase', None):
        with pytest.raises(ValueError):
            resolve_quote(rows, {3}, quote)
