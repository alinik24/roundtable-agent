import pytest
from scripts.consensus import consensus


def test_anchor_vote():
    pytest.importorskip('rapidfuzz')
    result = consensus(['go left today today', 'go right today', 'go right today'])
    assert result == dict(text='go right today', anchor_words=4, passes=3, changed=2)
    assert consensus(['go left today today', 'go right today', 'go right today now'])['text'] == 'go right today today'
    assert consensus(['red', 'green', 'blue'])['text'] == 'red'
    with pytest.raises(ValueError):
        consensus(['red', '', 'green'])
