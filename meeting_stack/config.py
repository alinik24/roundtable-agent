from __future__ import annotations
import json
import os
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_KEYS_FILE = str(ROOT / '.env')

class PolicyError(ValueError):
    """An intentionally non-secret error safe for CLI and API responses."""

def check_local_model(provider, name):
    if provider == 'ollama' and any(tag in name.strip().lower() for tag in (':cloud', '-cloud')):
        raise PolicyError('remote_model_on_local_route')

def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding='utf-8-sig'))

def load_identity_state(state: Path) -> dict:
    path = state / 'model-identities.json'
    if path.is_file():
        value = read_json(path)
        return value if isinstance(value, dict) else {}
    # One-time compatibility for the initial journal format. Subsequent reads
    # use the bounded snapshot; the original journal is retained for recovery.
    records = {}
    journal = state / 'model-identities.jsonl'
    if journal.is_file():
        with journal.open(encoding='utf-8') as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    key = row['model_key']
                    prior = records.get(key, {})
                    identity = {**prior.get('identity', {}), **row['identity']}
                    visible = bool(identity.get('served_model'))
                    records[key] = {'identity': identity,
                                    'served_visible': prior.get('served_visible', False) or visible,
                                    'visibility_lost': prior.get('served_visible', False) and not visible}
                except (ValueError, KeyError, TypeError):
                    continue
        temporary = path.with_suffix('.migration.tmp')
        temporary.write_text(json.dumps(records), encoding='utf-8')
        os.replace(temporary, path)
    return records

def check_endpoint(name, value):
    try:
        url = urlsplit(value)
        valid = (url.hostname and url.username is None and url.password is None
                 and not url.query and not url.fragment and chr(92) not in value
                 and not any(c.isspace() for c in value) and url.port != 0)
    except ValueError:
        raise PolicyError('unsafe_provider_url') from None
    if name in ('ollama','llamacpp','localasr','openasr'):
        valid = valid and url.scheme == 'http' and url.hostname == '127.0.0.1' and url.port is not None
    else:
        valid = valid and url.scheme == 'https'
    if not valid:
        raise PolicyError('unsafe_provider_url')


class Registry:
    def __init__(self, root: Path = ROOT, keys_file: str | None = None):
        self.root = root
        self.config_dir = Path(os.getenv('MEETING_CONFIG_DIR', str(root / 'config')))
        self.catalog = read_json(self.config_dir / 'model_catalog.json')
        self.routes = read_json(self.config_dir / 'routes.json')
        self.runtime = read_json(self.config_dir / 'runtime.json')
        self.providers = self.catalog['providers']
        self.models = {x['key']: x for x in self.catalog['models']}
        self.disabled_models = set()
        self.keys_file = Path(keys_file or os.getenv('MEETING_KEYS_FILE', DEFAULT_KEYS_FILE))
        # Parse, never execute or interpolate. Import only permitted providers' keys.
        allowed = {p['key_env'] for p in self.providers.values() if p.get('key_env')}
        values = dotenv_values(self.keys_file, interpolate=False) if self.keys_file.is_file() else {}
        self._secrets = {k: os.environ.get(k) or values.get(k) for k in allowed}
        self.state = Path(os.getenv('MEETING_STATE_DIR', str(root / 'state')))
        saved = self.state / 'local-chat.json'
        if saved.is_file():
            entry = read_json(saved)
            local = entry['model']
            check_local_model(local['provider'], local['model'])
            key = local['key']
            if local['provider'] not in ('ollama','llamacpp') or not self.providers[local['provider']]['base_url'].startswith('http://127.0.0.1:'):
                raise PolicyError('local_provider_required')
            self.catalog['models'].append(local)
            self.models[key] = local
            self.routes['chat'] = key
            if entry['vision']:
                self.runtime['vision_model'] = key
        self.validate()

    def validate(self) -> None:
        if len(self.models) != len(self.catalog['models']):
            raise PolicyError('duplicate_model_key')
        for name, p in self.providers.items():
            if 'azure' in name.lower() or 'azure' in p['base_url'].lower():
                raise PolicyError('azure_provider_forbidden')
            check_endpoint(name, p['base_url'])
        for m in self.models.values():
            if m['provider'] not in self.providers:
                raise PolicyError('unknown_provider')
            if m['provider'] == 'kit' and (not (m['model'].startswith('kit.') or m['model'] in {
                    'alias.simple-local', 'alias.medium-local', 'alias.complex-local', 'standard-local'
                }) or any(name in m['model'].lower() for name in ('claude', 'gemini', 'gpt'))):
                raise PolicyError('kit_nonlocal_forbidden')
        for task,key in self.routes.items():
            if key not in self.models or self.models[key]['capability'] != 'chat':
                raise PolicyError('invalid_task_route')
            if self.models[key]['status'] != 'reported_working':
                raise PolicyError('task_route_not_reported_working')
            benchmark=self.models[key].get('meeting_benchmark',{})
            if (benchmark.get('status') not in ('qualified','partial')
                    or benchmark.get('cases',0)<7 or task not in benchmark.get('commands',[])):
                raise PolicyError('task_route_not_meeting_benchmarked')

    def model(self, key: str) -> dict:
        if key not in self.models:
            raise PolicyError('model_not_catalogued')
        return self.models[key]

    def secret(self, provider: str) -> str | None:
        p = self.providers[provider]
        if not p['key_env']:
            return None
        key = self._secrets.get(p['key_env'])
        if not key:
            raise PolicyError('provider_key_missing:' + provider)
        return key

    def key_status(self) -> dict:
        return {name: ('not_required' if not p['key_env'] else
                       'present' if self._secrets.get(p['key_env']) else 'missing')
                for name, p in self.providers.items()}

    def model_identity(self, key: str) -> dict:
        m = self.model(key)
        return {'provider': m['provider'],
                'endpoint': self.providers[m['provider']]['base_url'].rstrip('/'),
                'requested_model': m['model']}

    def qualified_identity(self, key: str) -> dict:
        """Only benchmark evidence can establish a qualified backing model."""
        explicit = self.model(key).get('meeting_benchmark', {}).get('identity')
        if isinstance(explicit, dict):
            return explicit
        # Older qualifications recorded identity in their checked-in receipt.
        path = Path(os.getenv('MEETING_QUALIFICATION_FILE', str(self.root / 'evidence/MODEL_QUALIFICATION_20261015.json')))
        if path.is_file():
            for result in read_json(path).get('results', []):
                if result.get('model_key') == key:
                    served = {c.get('served_model') for c in result.get('cases', [])
                              if isinstance(c.get('served_model'), str) and c['served_model']}
                    if len(served) == 1:
                        return {'provider': result.get('provider'), 'endpoint': result.get('endpoint'),
                                'requested_model': result.get('wire_model'), 'served_model': served.pop()}
        return {}

    def observe_identity(self, key: str, **fields) -> dict:
        """Keep a bounded latest snapshot; observations never qualify a new model."""
        import time
        records = load_identity_state(self.state)
        previous = records.get(key, {})
        identity = {**previous.get('identity', {}), **self.model_identity(key), **fields}
        baseline = self.qualified_identity(key)
        signature = json.dumps(baseline, sort_keys=True)
        bound = previous.get('bound_metadata', {}) if previous.get('qualification') == signature else {}
        visible_before = previous.get('served_visible', False)
        visible_now = isinstance(identity.get('served_model'), str) and bool(identity['served_model'])
        lost = previous.get('visibility_lost', False)
        if 'served_model' in fields:
            lost = visible_before and not visible_now
        # Anchor available metadata only while the response identifies the
        # already qualified backing. A discovery listing alone cannot qualify it.
        if baseline.get('served_model') and identity.get('served_model') == baseline['served_model']:
            for field in ('root', 'created', 'owned_by', 'revision'):
                if field in identity and identity[field] is not None and field not in bound:
                    bound[field] = identity[field]
        records[key] = {'identity': identity, 'at': time.time(), 'qualification': signature,
                        'bound_metadata': bound, 'served_visible': visible_before or visible_now,
                        'visibility_lost': lost}
        self.state.mkdir(parents=True, exist_ok=True)
        import uuid
        target = self.state / 'model-identities.json'
        temporary = target.with_name(target.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            temporary.write_text(json.dumps(records), encoding='utf-8')
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return identity

    def observed_identity(self, key: str) -> dict:
        return load_identity_state(self.state).get(key, {}).get('identity', {})

    def check_qualified_identity(self, key: str) -> None:
        baseline = self.qualified_identity(key)
        if not baseline:
            return  # Legacy receipts without identity remain explicitly unbound.
        record = load_identity_state(self.state).get(key, {})
        if record.get('visibility_lost'):
            raise PolicyError('model_identity_visibility_lost_requalification_required')
        bound = record.get('bound_metadata', {}) if record.get('qualification') == json.dumps(baseline, sort_keys=True) else {}
        expected = {**bound, **baseline}
        for observed in (self.model_identity(key), record.get('identity', {})):
            if any(value is not None and field in observed and observed[field] is not None
                   and observed[field] != value for field, value in expected.items()):
                raise PolicyError('model_identity_changed_requalification_required')

    def authorize(self, key: str, capability: str, *, allowed_providers: list[str] | None = None,
                  allow_billed: bool = False, recheck: bool = False,
                  meeting_use: bool = False, meeting_task: str | None = None) -> dict:
        m = self.model(key)
        if key in self.disabled_models:raise PolicyError('model_disabled_in_workspace')
        p = self.providers[m['provider']]
        if m['capability'] != capability:
            raise PolicyError('wrong_modality')
        if allowed_providers is not None and m['provider'] not in allowed_providers:
            raise PolicyError('provider_not_approved_for_meeting')
        if p['billed'] and not allow_billed:
            raise PolicyError('billed_provider_requires_explicit_approval')
        if m['status'] == 'quarantined' and not recheck:
            raise PolicyError('quarantined_requires_explicit_recheck')
        if m['status'] == 'contract_required':
            raise PolicyError('missing_typed_api_contract')
        if meeting_use:
            self.check_qualified_identity(key)
            benchmark=m.get('meeting_benchmark',{})
            if (capability!='chat' or benchmark.get('status') not in ('qualified','partial')
                    or benchmark.get('cases',0)<7 or meeting_task not in benchmark.get('commands',[])):
                raise PolicyError('model_not_qualified_for_meeting_task')
        return m
