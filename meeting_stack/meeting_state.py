"""Typed meeting outcomes and a single active agenda timer, in the existing store."""
import time
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from .config import PolicyError

STATES={'goal':('open','achieved','dropped'),'agenda':('queued','active','paused','done','skipped'),
        'question':('open','answered','deferred'),'decision':('proposed','confirmed','withdrawn'),
        'action':('proposed','accepted','in_progress','done','cancelled'),
        'risk':('open','mitigated','closed'),'topic':('open','discussed')}

class StateItemInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    category: Literal['goal','agenda','question','decision','action','risk','topic']
    body: str=Field(min_length=1,max_length=10000)
    expected_minutes: int | None=Field(default=None,ge=1,le=480)
    source_revisions: dict[str,int]=Field(default_factory=dict,max_length=2000)
    transcript_layer: Literal['original','refined']='original'
    owner_participant_id: str | None=None

class StateItemUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int=Field(ge=1)
    state: str


def install_meeting_state(app,store,broker):
    @app.post('/api/meetings/{mid}/state-items')
    async def create(mid: str, body: StateItemInput):
        if store.meeting(mid).get('closed'):raise PolicyError('meeting_closed')
        if not body.body.strip():raise PolicyError('empty_meeting_item')
        if body.expected_minutes is not None and body.category!='agenda':raise PolicyError('duration_only_for_agenda')
        if body.owner_participant_id and store.get(body.owner_participant_id,'participant')['meeting_id']!=mid:raise PolicyError('cross_meeting_owner')
        rows={x['id']:x for x in store.transcript(mid)}
        if any(i not in rows or rows[i]['revision']!=v for i,v in body.source_revisions.items()):raise PolicyError('source_revision_changed')
        result=store.put(mid,'meeting_item',{**body.model_dump(),'state':STATES[body.category][0],'revision':1,
            'source_text':{i:rows[i]['text'] for i in body.source_revisions},'source':'owner','created_at':time.time()})
        broker.publish(mid);return result

    @app.patch('/api/meetings/{mid}/state-items/{ident}')
    async def update(mid: str,ident: str,body: StateItemUpdate):
        store.meeting(mid)
        item=store.get(ident,'meeting_item')
        if item['meeting_id']!=mid:raise PolicyError('wrong_meeting')
        if item['revision']!=body.revision:raise PolicyError('meeting_item_changed')
        if body.state not in STATES[item['category']]:raise PolicyError('invalid_item_state')
        if body.state==item['state']:return item
        timing={}
        if item['category']=='agenda':
            if body.state=='active':
                if store.meeting(mid).get('closed'):raise PolicyError('meeting_closed')
                if any(x['id']!=ident and x.get('category')=='agenda' and x.get('state')=='active' for x in store.objects(mid,'meeting_item')):raise PolicyError('finish_active_agenda_first')
                timing['started_at']=time.time()
            if item['state']=='active':timing.update(started_at=None,elapsed_seconds=item.get('elapsed_seconds',0)+max(0,time.time()-item['started_at']))
        result=store.put(mid,'meeting_item',{**item,**timing,'state':body.state,'revision':item['revision']+1,'updated_at':time.time()},ident)
        broker.publish(mid);return result
