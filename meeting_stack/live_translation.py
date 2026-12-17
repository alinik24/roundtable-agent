"""One in-process stable-revision scheduler; uses the existing bounded job queue."""
from __future__ import annotations

import asyncio
import time
from .config import PolicyError
from .store import has_processing_consent
from .transport import TransportError


class TranslationScheduler:
    def __init__(self, store, enqueue, publish, *, clock=time.monotonic, settle=6.5, spacing=5.0):
        self.store,self.enqueue,self.publish=store,enqueue,publish
        self.clock,self.settle,self.spacing=clock,settle,spacing
        self.pending=set()
        self.observed={}
        self.next_at={}
        self.wakeup=asyncio.Event()

    def notify(self, mid):
        self.pending.add(mid)
        self.wakeup.set()

    def _status(self, mid, status, **values):
        ident=mid+':translation-dispatch'
        data={'status':status,**values}
        previous=next((x for x in self.store.objects(mid,'translation_dispatch') if x['id']==ident),{})
        if all(previous.get(k)==v for k,v in data.items()) and previous.get('status')==status:return
        self.store.put(mid,'translation_dispatch',{**data,'updated_at':time.time()},ident)
        self.publish(mid)

    async def tick(self):
        now=self.clock()
        meetings=set(self.observed)|self.pending
        self.pending.clear()
        for mid in meetings:
            try:meeting=self.store.meeting(mid)
            except PolicyError:
                self.observed.pop(mid,None);self.next_at.pop(mid,None);continue
            target=meeting.get('translation_target')
            if meeting.get('closed') or meeting.get('archived') or not target or not has_processing_consent(meeting):
                self.observed.pop(mid,None);self.next_at.pop(mid,None);continue
            rows=self.store.transcript(mid)
            previous=self.observed.get(mid,{})
            observed={row['id']:(row['revision'], previous[row['id']][1]
                        if row['id'] in previous and previous[row['id']][0]==row['revision'] else now)
                      for row in rows}
            self.observed[mid]=observed
            jobs=[j for j in self.store.objects(mid,'job') if j.get('command')=='translate']
            if any(j.get('status') in ('queued','running') for j in jobs) or now<self.next_at.get(mid,0):continue
            attempted={(i,v) for j in jobs if j.get('target_language')==target
                       for i,v in j.get('segment_revisions',{}).items()}
            ready=[row for row in rows if row.get('text') and (row['id'],row['revision']) not in attempted
                   and now-observed[row['id']][1]>=self.settle]
            batch=[];size=0
            for row in ready:
                if len(batch)==4:break
                if size+len(row['text'])>5000:continue
                batch.append(row);size+=len(row['text'])
            if not batch:
                if any(len(row['text'])>5000 for row in ready):
                    self._status(mid,'blocked',error='translation_batch_too_large')
                continue
            self.next_at[mid]=now+self.spacing
            try:
                await self.enqueue(mid,batch,target)
                self._status(mid,'queued',segments=len(batch),target_language=target)
            except (PolicyError,TransportError) as exc:
                # No implicit provider fallback or repeat request for a failed revision.
                self.next_at[mid]=now+30
                self._status(mid,'blocked',error=str(exc))
            except Exception:
                self.next_at[mid]=now+30
                self._status(mid,'blocked',error='translation_dispatch_failed')

    async def run(self):
        # No meeting is enrolled at process startup: settings changes or new
        # speech must notify us. Interrupted paid work is never replayed here.
        while True:
            self.wakeup.clear()
            await self.tick()
            if self.pending:continue
            try:await asyncio.wait_for(self.wakeup.wait(),timeout=2 if self.observed else None)
            except asyncio.TimeoutError:pass
