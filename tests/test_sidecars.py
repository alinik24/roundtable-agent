import time

import pytest

from meeting_stack.memory_graph import episode, group_id
from meeting_stack.sidecar import loopback_url
from meeting_stack.store import Store


@pytest.mark.parametrize('bad', ['https://example.com/mcp', 'http://127.0.0.1:8770@example.com/mcp',
                                 'http://127.0.0.1:8770/mcp?token=sample', 'http://localhost/mcp'])
def test_sidecar_rejects_nonlocal_or_ambiguous_endpoint(bad):
    with pytest.raises(ValueError):
        loopback_url(bad)


def test_graph_episode_contains_reviewed_current_source_only(tmp_path):
    store = Store(tmp_path / 'meeting.sqlite3')
    mid = 'fixture'
    meeting = {'title': 'test', 'series_key': 'weekly', 'processing_consent_confirmed': True,
               'capture_consent_confirmed': True, 'started_at': time.time(), 'closed': False}
    store.put(mid, 'meeting', meeting, mid)
    cap = store.capture(mid)['id']
    store.ingest(mid, cap, [{'text': 'Use the smaller model', 'start': '0:00:00', 'end': '0:00:03'}])
    line = store.transcript(mid)[0]
    item = {'source': 'owner', 'category': 'decision', 'state': 'confirmed', 'body': 'Choose smaller model',
            'revision': 1, 'source_revisions': {line['id']: line['revision']}}
    store.put(mid, 'meeting_item', item, 'decision')
    store.put(mid, 'meeting_item', {**item, 'state': 'proposed', 'body': 'Never project this'}, 'proposal')
    assert episode(store, mid) is None
    store.put(mid, 'meeting', {**meeting, 'closed': True}, mid)
    result = episode(store, mid)
    assert result['group_id'] == group_id(meeting)
    assert 'Use the smaller model' in result['episode_body']
    assert 'Never project this' not in result['episode_body']
    assert result['uuid'] == episode(store, mid)['uuid']
    store.put(mid, 'meeting', {**meeting, 'closed': True, 'processing_consent_confirmed': False}, mid)
    assert episode(store, mid) is None
