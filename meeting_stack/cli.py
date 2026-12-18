from __future__ import annotations
import argparse
import asyncio
import json
import os
import platform
import shutil
import sys
import subprocess
from urllib.parse import urlsplit
from pathlib import Path
from .config import Registry, PolicyError
from .transport import ModelClient, TransportError, record_probe

RECOMMENDED=[]

def recommended_probe_keys(registry: Registry) -> list[str]:
    """Skip retired deployments even when an older recommendation survives."""
    return [key for key in RECOMMENDED if key in registry.models
            and registry.models[key]['status']=='reported_working'
            and registry.models[key]['capability']=='chat']

def eligible_probe_keys(registry: Registry, *, allow_billed: bool = False) -> list[str]:
    """Return one probe per distinct chat deployment, retaining self-canonical endpoints."""
    return [m['key'] for m in registry.models.values()
        if m['status']=='reported_working' and m['capability']=='chat'
        and (not m.get('canonical') or m.get('canonical')==m['model'])
        and (allow_billed or not registry.providers[m['provider']]['billed'])]

def emit(obj):print(json.dumps(obj,indent=2,ensure_ascii=False))

async def execute(args):
    r=Registry(keys_file=args.keys_file)
    if args.command=='doctor':
        report={'python':sys.version.split()[0],'platform':platform.platform(),'cpu_threads':os.cpu_count(),
                'keys_file_exists':r.keys_file.is_file(),'credentials':r.key_status(),
                'executables':{x:(bool(shutil.which(x)) or
                    (x=='wlk' and (r.root/'.venv-asr/Scripts/wlk.exe').is_file()))
                    for x in ['ffmpeg','hermes','wlk','ollama','nvidia-smi']},
                'catalog_entries':len(r.models),'providers':list(r.providers),
                'azure_present':False,'network_probes_performed':False,
                'warnings':['Doctor does not verify keys or models. Probes are explicit.',
                  'Keep WLK, the bridge, and existing Hermes in separate environments.',
                  'Do not upgrade Hermes v0.19.0 or overwrite its global config during setup.']}
        r.state.mkdir(parents=True,exist_ok=True)
        (r.state/'doctor.json').write_text(json.dumps(report,indent=2),encoding='utf-8');emit(report);return 0
    if args.command=='catalog':
        emit({'models':list(r.models.values()),'unresolved':r.catalog['unresolved_identities']});return 0
    client=ModelClient(r)
    try:
        if args.command=='discover':
            providers=list(r.providers) if args.provider=='all' else [args.provider]
            reports=[]
            for provider in providers:
                try:
                    report=await client.discover(provider)
                    dest=r.state/'discovery';dest.mkdir(parents=True,exist_ok=True)
                    (dest/(provider+'.json')).write_text(json.dumps(report,indent=2),encoding='utf-8')
                    reports.append({'provider':provider,'count':len(report['listed_ids']),
                                    'activation':'manual_review_required'})
                except (PolicyError,TransportError) as e:reports.append({'provider':provider,'error':str(e)})
            emit(reports);return int(any('error' in x for x in reports))
        if args.command=='probe':
            if args.recommended:keys=recommended_probe_keys(r)
            elif args.all_eligible:
                keys=eligible_probe_keys(r,allow_billed=args.allow_billed)
            else:keys=args.model
            if args.provider:keys=[k for k in keys if r.model(k)['provider']==args.provider]
            if not keys:raise PolicyError('no_models_selected')
            reports=[]
            for key in keys:
                result=await client.probe(key,capability=args.capability,allow_billed=args.allow_billed,
                    recheck=args.recheck_quarantined,fixture=Path(args.fixture) if args.fixture else None,
                    timeout=args.timeout)
                record_probe(r.state,result);reports.append(result)
                # Sequential by design; no retry storms, no self-spawned agents.
                if result.get('http_status')==429:break
                if len(keys)>1:await asyncio.sleep(6.2)
            emit(reports);return int(any(not x['ok'] for x in reports))
    finally:await client.close()
    return 1

def run_speech(args):
    root = Path(__file__).resolve().parents[1]
    if args.keys_file:
        os.environ['MEETING_KEYS_FILE'] = args.keys_file
    if args.backend == 'wlk':
        shell = shutil.which('powershell') or shutil.which('pwsh')
        if not shell:
            raise PolicyError('wlk_windows_launcher_requires_powershell')
        command = [shell, '-NoProfile', '-File', str(root / 'scripts/Start-MeetingStack.ps1'),
                   '-Port', str(args.port), '-Model', args.model, '-NoBrowser']
        return subprocess.call(command, cwd=root)
    if args.backend in ('nemo', 'local-turns'):
        module = 'scripts.nemotron' if args.backend == 'nemo' else 'scripts.local_meeting'
        if not args.models:
            raise PolicyError('speech_backend_requires_model_directory')
        return subprocess.call([sys.executable, '-m', module, str(Path(args.models).resolve()),
                                '--port', str(args.port)], cwd=root)
    # A bridge may already serve WhisperLiveKit's encoded WebSocket protocol.
    # It must be reached through a verified loopback endpoint.
    target = urlsplit(args.asr_url or '')
    if (target.scheme != 'ws' or target.hostname not in ('127.0.0.1', 'localhost', '::1')
            or target.username or target.password or target.query or target.fragment):
        raise PolicyError('bridge_requires_loopback_encoded_asr_url')
    import uvicorn
    from .app import create_app
    registry = Registry(keys_file=args.keys_file)
    registry.runtime.update(asr_backend='wlk', asr_ws=args.asr_url, port=args.port)
    uvicorn.run(create_app(registry), host='127.0.0.1', port=args.port, access_log=False)
    return 0


def main():
    p=argparse.ArgumentParser(description='Meeting model inventory and safe capability probes')
    p.add_argument('--keys-file',help='Local env file path; values are never printed or copied')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('doctor');sub.add_parser('catalog')
    launch=sub.add_parser('run', help='Start the selected existing speech runtime')
    launch.add_argument('--backend', choices=['wlk','nemo','local-turns','bridge'], default='wlk')
    launch.add_argument('--port', type=int, default=8765)
    launch.add_argument('--models', help='Prepared model folder (nemo or local-turns)')
    launch.add_argument('--model', default='large-v3-turbo', help='WLK model')
    launch.add_argument('--asr-url', help='Loopback WebSocket for a running encoded WLK-compatible service')
    d=sub.add_parser('discover');d.add_argument('--provider',default='all',choices=['all','ollama','llamacpp'])
    q=sub.add_parser('probe');selection=q.add_mutually_exclusive_group(required=True)
    selection.add_argument('--recommended',action='store_true')
    selection.add_argument('--all-eligible',action='store_true')
    selection.add_argument('--model',action='append',help='Exact provider::model key; repeatable')
    q.add_argument('--provider',choices=['ollama','llamacpp'])
    q.add_argument('--capability',choices=['chat','tools','json','embeddings','tts','stt','image','rerank','typed_decision','pii'])
    q.add_argument('--allow-billed',action='store_true');q.add_argument('--recheck-quarantined',action='store_true')
    q.add_argument('--fixture');q.add_argument('--timeout',type=float,default=45)
    args=p.parse_args()
    try:code=run_speech(args) if args.command=='run' else asyncio.run(execute(args))
    except PolicyError as e:emit({'error':str(e)});code=1
    except KeyboardInterrupt:code=130
    raise SystemExit(code)
if __name__=='__main__':main()
