"""Local project folders and reversible meeting history management."""
from pydantic import BaseModel, ConfigDict, Field
from .config import PolicyError


class FolderInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)


class HistoryInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    folder_id: str | None = None
    archived: bool | None = None


def install_history_routes(app, store, broker, active_captures):
    @app.get('/api/folders')
    async def folders():
        return store.objects('_local', 'meeting_folder')

    @app.post('/api/folders')
    async def create_folder(body: FolderInput):
        return store.put('_local', 'meeting_folder', body.model_dump())

    @app.patch('/api/folders/{fid}')
    async def rename_folder(fid: str, body: FolderInput):
        folder = store.get(fid, 'meeting_folder')
        return store.put('_local', 'meeting_folder', {**folder, **body.model_dump()}, fid)

    @app.delete('/api/folders/{fid}')
    async def delete_folder(fid: str):
        store.delete_folder(fid)
        return {'deleted': True, 'folder_id': fid}

    @app.patch('/api/meetings/{mid}/history')
    async def edit_history(mid: str, body: HistoryInput):
        meeting = store.meeting(mid)
        changes = body.model_dump(exclude_unset=True)
        if any(value is None for value in changes.values()):
            raise PolicyError('history_fields_cannot_be_null')
        if changes.get('folder_id'):
            store.get(changes['folder_id'], 'meeting_folder')
        if changes.get('archived'):
            if any(c['id'] in active_captures for c in store.objects(mid, 'capture')):
                raise PolicyError('stop_audio_before_removing_meeting')
            if any(j.get('status') in ('queued', 'running') for j in store.objects(mid, 'job')):
                raise PolicyError('wait_for_meeting_jobs_before_removing')
            if not meeting.get('closed'):
                raise PolicyError('complete_meeting_before_removing')
        result = store.put(mid, 'meeting', {**meeting, **changes}, mid)
        broker.publish(mid)
        return result
