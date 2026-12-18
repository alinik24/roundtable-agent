from __future__ import annotations
import asyncio
import json
import math
import re
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any
import httpx
from .config import Registry, PolicyError, load_identity_state

class TransportError(RuntimeError):
    def __init__(self, code: str, http_status: int | None = None, retry_after: int | None = None):
        self.code, self.http_status, self.retry_after = code, http_status, retry_after
        super().__init__(code)  # Never include raw response bodies or request headers.

class ModelClient:
    def __init__(self, registry: Registry, http: httpx.AsyncClient | None = None):
        self.r = registry
        self.http = http or httpx.AsyncClient(follow_redirects=False, trust_env=False)
        self.owned_http = http is None
        self.calls: dict[str, deque] = defaultdict(deque)
        self.cooldown: dict[str, float] = {}
        self.gates = {p: asyncio.Semaphore(v['concurrency']) for p, v in registry.providers.items()}

    async def close(self) -> None:
        if self.owned_http:
            await self.http.aclose()

    def payload(self, key: str, messages: list[dict], tokens: int = 1200,
                effort: str | None = None) -> dict:
        m = self.r.model(key)
        if m['capability'] not in ('chat', 'pii'):
            raise PolicyError('wrong_modality')
        data: dict[str, Any] = {'model': m['model'], 'messages': messages,
                                'max_tokens': max(300, tokens)}
        # No global effort, temperature, response_format, or guessed provider flags.
        if effort:
            if effort in m.get('rejected_efforts', []):
                raise PolicyError('unsupported_reasoning_effort')
            if m.get('accepted_efforts') and effort not in m['accepted_efforts']:
                raise PolicyError('unsupported_reasoning_effort')
            data['reasoning_effort'] = effort
        return data

    def _reserve(self, provider: str, bucket: str) -> None:
        key = provider + ':' + bucket
        now = time.monotonic()
        if now < self.cooldown.get(provider, 0):
            raise TransportError('provider_cooldown', 429, math.ceil(self.cooldown[provider] - now))
        cap = self.r.providers[provider].get('requests_per_minute', {}).get(bucket)
        if cap:
            recent = self.calls[key]
            while recent and recent[0] <= now - 60:
                recent.popleft()
            if len(recent) >= cap:
                raise TransportError('local_rate_limit', 429, math.ceil(60 - now + recent[0]))
            recent.append(now)

    async def _request(self, provider: str, path: str, *, timeout: float = 30,
                       bucket: str = 'default', method: str = 'POST', **kwargs) -> httpx.Response:
        key = self.r.secret(provider)
        headers = {'Authorization': 'Bearer ' + key} if key else {}
        async with self.gates[provider]:
            self._reserve(provider, bucket)
            try:
                response = await self.http.request(
                    method, self.r.providers[provider]['base_url'].rstrip('/') + path,
                    headers=headers, follow_redirects=False, timeout=httpx.Timeout(timeout, connect=min(10, timeout)), **kwargs)
            except httpx.TimeoutException:
                raise TransportError('timeout') from None
            except httpx.HTTPError:
                raise TransportError('transport_error') from None
        if response.status_code == 429:
            try:
                retry = max(60, min(3600, int(response.headers.get('retry-after', '60'))))
            except ValueError:
                retry = 60
            self.cooldown[provider] = time.monotonic() + retry
            raise TransportError('rate_limited', 429, retry)
        if response.status_code >= 300:
            raise TransportError('http_' + str(response.status_code), response.status_code)
        return response

    async def discover(self, provider: str) -> dict:
        if provider not in self.r.providers:
            raise PolicyError('provider_not_allowed')
        response = await self._request(provider, '/models', method='GET')
        try:
            entries = response.json()['data']
            ids = sorted({x['id'] for x in entries if isinstance(x.get('id'), str)})
        except (ValueError, KeyError, TypeError):
            raise TransportError('invalid_models_response') from None
        # Preserve IDs but do not auto-route, classify, or activate discoveries.
        eligible, excluded = ids, []
        metadata = {x['id']: {field: x[field] for field in ('root', 'created', 'owned_by', 'revision')
                             if field in x and isinstance(x[field], (str, int, float, type(None)))}
                    for x in entries if isinstance(x.get('id'), str)}
        for key, model in self.r.models.items():
            if model['provider'] == provider and model['model'] in metadata:
                self.r.observe_identity(key, **metadata[model['model']])
        return {'provider': provider, 'listed_ids': eligible, 'excluded_ids': excluded,
                'model_metadata': metadata,
                'listing_is_not_a_probe': True, 'activation': 'manual_review_required', 'at': time.time()}

    async def chat(self, key: str, messages: list[dict], *, tokens: int = 1200,
                   effort: str | None = None, timeout: float = 30,
                   allowed_providers: list[str] | None = None, allow_billed: bool = False,
                   recheck: bool = False, tools: list[dict] | None = None, tool_choice: str | None = None) -> dict:
        m = self.r.authorize(key, 'chat', allowed_providers=allowed_providers,
                             allow_billed=allow_billed, recheck=recheck)
        data = self.payload(key, messages, tokens, effort)
        if tools:
            data['tools'] = tools
            if tool_choice is not None:data['tool_choice']=tool_choice
        start = time.monotonic()
        response = await self._request(m['provider'], '/chat/completions', json=data,
                                       timeout=timeout, bucket=m['bucket'])
        try:
            body = response.json()
            message = body['choices'][0]['message']
            text = message.get('content') or ''
            if not isinstance(text, str):
                raise ValueError()
            text = re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
            if '<think>' in text:
                raise TransportError('unclosed_reasoning_content')
            if not text and not message.get('tool_calls'):
                raise TransportError('empty_completion_reasoning_budget')
        except (KeyError, ValueError, TypeError, IndexError):
            raise TransportError('invalid_chat_response') from None
        served = body.get('model')
        if not isinstance(served, str) or not served:
            served = None
        # Record after completion: a newly observed rotation gates subsequent
        # meeting requests without discarding the response already in flight.
        identity = self.r.observe_identity(key, served_model=served)
        return {'text': text, 'tool_calls': message.get('tool_calls', []),
                'usage': body.get('usage', {}), 'seconds': round(time.monotonic()-start, 3),
                'model_key': key, 'served_model': served, 'identity': identity}

    async def probe(self, key: str, *, capability: str | None = None, allow_billed: bool = False,
                    recheck: bool = False, fixture: Path | None = None, timeout: float = 45) -> dict:
        m = self.r.model(key)
        kind = capability or m['capability']
        start = time.monotonic()
        result = {'model_key': key, 'capability': kind, 'at': time.time(), 'ok': False,
                  'identity': self.r.model_identity(key)}
        try:
            if kind in ('chat', 'tools', 'json'):
                prompt = 'Reply with exactly PROBE_OK.'
                tools = None
                if kind == 'tools':
                    prompt = 'Call probe_echo with marker PROBE_OK. Do not answer in prose.'
                    tools = [{'type': 'function', 'function': {'name': 'probe_echo',
                        'description': 'Echo an inert test marker. No side effects.',
                        'parameters': {'type':'object','properties':{'marker':{'type':'string'}},
                                       'required':['marker'],'additionalProperties':False}}}]
                elif kind == 'json':
                    prompt = 'Return only a JSON object: {"marker":"PROBE_OK"}.'
                output = await self.chat(key, [{'role':'user','content':prompt}], tokens=768,
                                          allow_billed=allow_billed, recheck=recheck, tools=tools,
                                          timeout=timeout)
                if kind == 'tools':
                    calls = output['tool_calls']
                    ok = bool(calls) and calls[0].get('function', {}).get('name') == 'probe_echo'
                    if ok:
                        ok = json.loads(calls[0]['function']['arguments']).get('marker') == 'PROBE_OK'
                elif kind == 'json':
                    ok = json.loads(output['text']).get('marker') == 'PROBE_OK'
                else:
                    ok = output['text'].strip() == 'PROBE_OK'
                result.update(ok=ok, usage=output['usage'], served_model=output.get('served_model'),
                              identity=output.get('identity', self.r.model_identity(key)))
            else:
                self.r.authorize(key, m['capability'], allow_billed=allow_billed, recheck=recheck)
                if kind != m['capability']:
                    raise PolicyError('wrong_modality')
                if kind == 'embeddings':
                    res = await self._request(m['provider'], '/embeddings',
                        json={'model':m['model'],'input':['meeting probe']}, timeout=timeout)
                    vec = res.json()['data'][0]['embedding']
                    result.update(ok=isinstance(vec,list) and len(vec)==m.get('dimensions',len(vec))
                                  and bool(vec) and all(isinstance(v,(int,float)) and math.isfinite(v) for v in vec), dimensions=len(vec))
                elif kind == 'tts':
                    # Use the provider default voice.
                    res = await self._request(m['provider'], '/audio/speech',
                        json={'model':m['model'],'input':'This is a meeting audio test.'},timeout=timeout)
                    content_type = res.headers.get('content-type','')
                    result.update(ok=len(res.content)>256 and (content_type.startswith('audio/') or
                        res.content[:4] in (b'RIFF',b'OggS',b'fLaC') or res.content[:3]==b'ID3'),
                        audio_bytes=len(res.content))
                elif kind == 'stt':
                    if not fixture or not fixture.is_file():
                        raise PolicyError('real_speech_fixture_required')
                    if fixture.stat().st_size > 20*1024*1024:
                        raise PolicyError('fixture_too_large')
                    with fixture.open('rb') as fh:
                        parameters = {'model':m['model']}
                        if m.get('speaker_diarization'):
                            parameters.update(response_format='verbose_json', diarize='true')
                        res = await self._request(m['provider'], '/audio/transcriptions',
                            data=parameters,files={'file':(fixture.name,fh)},timeout=timeout,
                            bucket=m.get('bucket','default'))
                    payload = res.json()
                    text = payload.get('text','')
                    result.update(ok=bool(text.strip()), human_transcript_review_required=True)
                    if m.get('speaker_diarization'):
                        speaker_labels = {row['speaker'] for row in payload.get('segments', [])
                                          if isinstance(row, dict) and isinstance(row.get('speaker'), str)
                                          and row['speaker'] not in ('', 'unknown')}
                        result.update(ok=result['ok'] and bool(speaker_labels), speaker_groups=len(speaker_labels))
                else:
                    raise PolicyError('modality_adapter_not_implemented')
        except (PolicyError, TransportError) as exc:
            result['error'] = str(exc)
            if isinstance(exc, TransportError):
                result.update(http_status=exc.http_status, retry_after=exc.retry_after)
        except (ValueError, KeyError, TypeError, IndexError):
            result['error'] = 'unexpected_probe_response'
        result['seconds'] = round(time.monotonic()-start,3)
        return result

def record_probe(state: Path, result: dict) -> None:
    state.mkdir(parents=True,exist_ok=True)
    with (state/'probes.jsonl').open('a',encoding='utf-8') as f:
        f.write(json.dumps(result)+'\n')

def recent_probe(state: Path, key: str, capability: str = 'chat', ttl: int = 86400) -> bool:
    p=state/'probes.jsonl'
    if not p.exists():
        return False
    last=None
    for line in p.read_text(encoding='utf-8').splitlines():
        try:
            r=json.loads(line)
            if r['model_key']==key and r['capability']==capability:
                last=r
        except (ValueError,KeyError):
            continue
    if not (last and last.get('ok') and time.time()-last['at']<ttl):
        return False
    identity = last.get('identity', {})
    record = load_identity_state(state).get(key, {})
    if record.get('visibility_lost'):
        return False
    latest = record.get('identity', {})
    if any(value is not None and field in latest and latest[field] != value
           for field, value in identity.items()):
        return False
    return True
