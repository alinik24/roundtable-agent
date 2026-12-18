"""Optional Graphiti projection of reviewed, source-linked series records."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
import uuid

from .config import PolicyError
from .sidecar import call, session
from .store import has_processing_consent


def group_id(meeting):
    series = meeting.get('series_key')
    if not series:
        return None
    return 'turncite-' + hashlib.sha256(series.encode()).hexdigest()[:32]


def episode(store, mid):
    meeting = store.meeting(mid)
    group = group_id(meeting)
    if not group or not meeting.get('closed') or meeting.get('archived') or not has_processing_consent(meeting):
        return None
    rows = {line['id']: line for line in store.transcript(mid)}
    records = []
    approved_states = {'decision': {'confirmed', 'withdrawn'}, 'action': {'accepted', 'in_progress', 'done', 'cancelled'},
                       'question': {'answered', 'deferred'}}
    for item in store.objects(mid, 'meeting_item'):
        refs = item.get('source_revisions', {})
        if (item.get('source') != 'owner' or item.get('state') not in approved_states.get(item.get('category'), set())
                or not refs or any(ident not in rows or rows[ident]['revision'] != revision for ident, revision in refs.items())):
            continue
        records.append({'id': item['id'], 'revision': item['revision'], 'category': item['category'], 'state': item['state'],
                        'body': item['body'], 'sources': [{'segment_id': ident, 'revision': rev, 'quote': rows[ident]['text']}
                                                          for ident, rev in refs.items()]})
    if not records:
        return None
    body = json.dumps({'meeting_id': mid, 'records': records}, ensure_ascii=False, sort_keys=True)
    ident = str(uuid.uuid5(uuid.NAMESPACE_URL, 'turncite:' + group + ':' + body))
    return {'uuid': ident, 'group_id': group, 'name': 'TurnCite reviewed meeting ' + mid,
            'episode_body': body, 'source': 'json', 'source_description': 'Reviewed TurnCite meeting records with exact transcript revisions',
            'reference_time': datetime.fromtimestamp(meeting['started_at'], timezone.utc).isoformat()}


def payload(result):
    data = result.structured_content
    if data is None:
        text = next((x.text for x in result.content if x.type == 'text'), '{}')
        data = json.loads(text)
    if not isinstance(data, dict) or data.get('error'):
        raise RuntimeError('Graphiti returned an error')
    return data


class GraphProjector:
    def __init__(self, store, broker, url=None):
        self.store = store
        self.broker = broker
        self.url = url or os.environ.get('MEETING_GRAPHITI_URL')
        self.tasks = set()

    def schedule(self, mid):
        if not self.url:
            return None
        data = episode(self.store, mid)
        if data is None:
            return None
        ident = 'graph-projection:' + data['uuid']
        old = next((job for job in self.store.objects(mid, 'job') if job['id'] == ident), None)
        if old:
            return old
        job = self.store.put(mid, 'job', {'command': 'graph_projection', 'status': 'queued',
            'episode_uuid': data['uuid'], 'group_id': data['group_id']}, ident)
        task = asyncio.create_task(self.project(job, data))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return job

    async def project(self, job, data):
        mid = job['meeting_id']
        try:
            if episode(self.store, mid) != data:
                raise PolicyError('graph_projection_sources_changed')
            self.store.put(mid, 'job', {**job, 'status': 'running'}, job['id'])
            async with session(self.url, 'MEETING_GRAPHITI_TOKEN') as client:
                result = payload(await call(client, 'add_memory', data))
            if not result.get('message'):
                raise RuntimeError('Graphiti acknowledgement missing')
            # Graphiti queues ingest asynchronously. A queue receipt never
            # establishes that an episode has been successfully materialized.
            self.store.put(mid, 'job', {**job, 'status': 'awaiting_graph'}, job['id'])
        except asyncio.CancelledError:
            self.store.put(mid, 'job', {**job, 'status': 'interrupted'}, job['id'])
            raise
        except Exception:
            self.store.put(mid, 'job', {**job, 'status': 'blocked', 'error': 'graph_projection_unconfirmed'}, job['id'])
        finally:
            self.broker.publish(mid)

    async def search(self, mid, query):
        group = group_id(self.store.meeting(mid))
        if not self.url or not group:
            return []
        async with session(self.url, 'MEETING_GRAPHITI_TOKEN') as client:
            data = payload(await call(client, 'search_memory_facts', {'query': query, 'group_ids': [group], 'max_facts': 8}))
        eligible = set()
        for meeting in self.store.objects(kind='meeting'):
            if group_id(meeting) == group:
                candidate = episode(self.store, meeting['id'])
                if candidate:
                    eligible.add(candidate['uuid'])
        # Graph facts are leads. Their inferred time intervals and episode IDs
        # are retained, but they do not establish verified meeting facts.
        return [{'kind': 'temporal_memory', 'title': 'Graphiti fact lead', 'text': str(item.get('fact', ''))[:800],
                 'valid_at': item.get('valid_at'), 'invalid_at': item.get('invalid_at'),
                 'episode_ids': item['episodes']} for item in data.get('facts', [])
                if item.get('fact') and item.get('episodes') and set(item['episodes']) <= eligible]

    async def shutdown(self):
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
