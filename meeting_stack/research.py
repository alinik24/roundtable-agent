"""Bounded, asynchronous research alongside the live transcript.

Each explicit request owns a durable job and independent retrieval branches.
Only the user's typed query is sent to public search endpoints. Retrieved
metadata is a source lead, never an independently verified factual verdict.
"""
from __future__ import annotations

import asyncio
import time
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .config import PolicyError
from .store import has_processing_consent


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request: str = Field(min_length=1, max_length=4000)
    public_web: bool = False


async def papers(query):
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        response = await client.get('https://api.crossref.org/works', params={
            'query.bibliographic': query, 'rows': 4, 'select': 'DOI,title,published',
        })
        response.raise_for_status()
        items = response.json()['message']['items']
    return [{'title': item['title'][0], 'url': 'https://doi.org/' + quote(item['DOI'], safe='/'),
             'kind': 'paper_metadata'} for item in items if item.get('title') and item.get('DOI')]


async def repositories(query):
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        response = await client.get('https://api.github.com/search/repositories', params={
            'q': query, 'per_page': 4,
        }, headers={'Accept': 'application/vnd.github+json'})
        response.raise_for_status()
        items = response.json()['items']
    return [{'title': item['full_name'], 'url': 'https://github.com/' + quote(item['full_name'], safe='/'),
             'description': (item.get('description') or '')[:500], 'kind': 'repository_metadata'}
            for item in items if item.get('full_name') and not item.get('private')]


def local_matches(store, mid, query):
    # FTS's quoted terms are intentionally exact. Include matching approved
    # series memories using the existing source-revision eligibility rules.
    rows = {line['id']: line for line in store.transcript(mid)}
    results = []
    for match in store.search(query, mid):
        line = rows.get(match['id'])
        if line:
            results.append({'title': line['speaker_name'], 'text': line['text'][:600],
                            'kind': 'transcript', 'meeting_id': mid,
                            'segment_id': line['id'], 'revision': line['revision']})
        else:
            results.append({'title': match.get('kind', 'meeting record'), 'text': match['text'][:600],
                            'kind': 'record', 'record_id': match['id']})
    words = query.casefold().split()[:12]
    for memory in store.series_memories(mid):
        if words and all(word in memory['body'].casefold() for word in words):
            results.append({'title': 'Approved series memory', 'text': memory['body'][:600],
                            'kind': 'series_memory', 'record_id': memory['id'],
                            'source_revisions': memory['source_segment_revisions']})
    return results[:24]


def install_research_routes(app, store, broker, *, paper_search=papers, repo_search=repositories, graph=None):
    running = {}

    def permitted(mid):
        meeting = store.meeting(mid)
        if meeting.get('closed') or meeting.get('archived') or not has_processing_consent(meeting):
            raise PolicyError('research_processing_no_longer_allowed')

    def update(job, **fields):
        result = store.put(job['meeting_id'], 'job', {**job, **fields}, job['id'])
        broker.publish(job['meeting_id'])
        return result

    async def execute(job):
        mid, query = job['meeting_id'], job['text']
        branches = {}
        try:
            permitted(mid)
            update(job, status='running')
            branches['Meeting evidence'] = asyncio.create_task(asyncio.to_thread(local_matches, store, mid, query))
            if graph is not None and graph.url:
                branches['Temporal memory'] = asyncio.create_task(graph.search(mid, query))
            if job['public_web']:
                branches['Papers'] = asyncio.create_task(paper_search(query))
                branches['Repositories'] = asyncio.create_task(repo_search(query))
            failed = []
            remaining = set(branches.values())
            while remaining:
                done, remaining = await asyncio.wait(remaining, return_when=asyncio.FIRST_COMPLETED)
                for name, task in branches.items():
                    if task not in done:
                        continue
                    permitted(mid)
                    try:
                        sources = task.result()
                    except Exception:
                        failed.append(name)
                        continue
                    lines = [source['title'] + (': ' + source['text'] if source.get('text') else '')
                             for source in sources]
                    urls = [source['url'] for source in sources if source.get('url')]
                    citations = {source['segment_id']: source['revision'] for source in sources
                                 if source.get('segment_id')}
                    store.put(mid, 'review', {'body': name + '\n' + ('\n'.join(lines) or 'No matching sources.'),
                        'source': 'background_research', 'job_id': job['id'], 'status': 'draft',
                        'public_web': name in ('Papers', 'Repositories'), 'retrieved_urls': urls,
                        'research_sources': sources, 'input_segment_revisions': citations,
                        'input_segment_ids': list(citations), 'retrieved_at': time.time(),
                        'verdict': 'insufficient_evidence'})
                    broker.publish(mid)
            update(job, status='blocked' if len(failed) == len(branches) else 'completed',
                   failed_branches=failed, error='research_partial_failure' if failed else None)
        except asyncio.CancelledError:
            update(job, status='cancelled')
            raise
        except PolicyError as exc:
            update(job, status='blocked', error=str(exc))
        except Exception:
            update(job, status='failed', error='research_failed')
        finally:
            for task in branches.values():
                if not task.done():
                    task.cancel()
            await asyncio.gather(*branches.values(), return_exceptions=True)
            running.pop(job['id'], None)

    @app.post('/api/meetings/{mid}/agents/research')
    @app.post('/api/meetings/{mid}/agents/hermes', include_in_schema=False)
    async def start(mid: str, body: ResearchRequest):
        permitted(mid)
        if len(running) >= 3:
            raise PolicyError('research_queue_full')
        query = body.request.strip()
        if not query:
            raise PolicyError('research_query_required')
        if body.public_web and len(query) > 250:
            raise PolicyError('public_research_query_too_long')
        job = store.put(mid, 'job', {'command': 'background_research', 'status': 'queued',
                                    'text': query, 'public_web': body.public_web})
        running[job['id']] = asyncio.create_task(execute(job))
        broker.publish(mid)
        return job

    @app.post('/api/meetings/{mid}/agents/{job_id}/cancel')
    async def cancel(mid: str, job_id: str):
        job = store.get(job_id, 'job')
        if job['meeting_id'] != mid:
            raise PolicyError('cross_meeting_job')
        task = running.get(job_id)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if store.get(job_id, 'job')['status'] == 'queued':
                update(job, status='cancelled')
                running.pop(job_id, None)
        return {'status': store.get(job_id, 'job')['status']}

    async def shutdown():
        tasks = list(running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app.state.shutdown_agents = shutdown
