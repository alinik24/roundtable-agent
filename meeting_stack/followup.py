"""Portable, source-linked email/calendar drafts. No sending or connector credentials."""
from __future__ import annotations
from datetime import datetime, timezone
from email.message import EmailMessage
from email.policy import SMTP
import hashlib
import json
from typing import Literal
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from .config import PolicyError


class FollowupInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    source_revisions: dict[str,int]=Field(default_factory=dict,max_length=2000)
    starts_at: datetime | None=None
    ends_at: datetime | None=None


def validate_sources(store, mid, draft):
    rows={x['id']:x for x in store.transcript(mid)}
    if any(i not in rows or rows[i]['revision']!=v for i,v in draft['source_revisions'].items()):
        raise PolicyError('source_revision_changed')
    current={x['id']:x for x in store.objects(mid,'meeting_item')}
    if any(i not in current or current[i].get('revision')!=v for i,v in draft['item_revisions'].items()):
        raise PolicyError('meeting_item_changed')


def prepare_followup(store,mid,body):
    meeting=store.meeting(mid)
    if meeting.get('archived'):raise PolicyError('meeting_in_trash')
    if bool(body.starts_at)!=bool(body.ends_at):raise PolicyError('calendar_requires_start_and_end')
    if body.starts_at and (body.starts_at.utcoffset() is None or body.ends_at.utcoffset() is None
                          or not 0<(body.ends_at-body.starts_at).total_seconds()<=86400):
        raise PolicyError('calendar_requires_valid_timezone_and_duration')
    rows={x['id']:x for x in store.transcript(mid)}
    if any(type(v) is not int or i not in rows or rows[i]['revision']!=v for i,v in body.source_revisions.items()):
        raise PolicyError('source_revision_changed')
    # Proposals never become commitments merely because an export was requested.
    items=[x for x in store.objects(mid,'meeting_item') if
           (x.get('category')=='decision' and x.get('state')=='confirmed') or
           (x.get('category')=='action' and x.get('state') in ('accepted','in_progress','done')) or
           (x.get('category')=='question' and x.get('state')=='open')]
    if not items and not body.source_revisions:raise PolicyError('select_sources_or_record_outcomes_first')
    revisions=dict(body.source_revisions)
    for item in items:
        for ident,revision in item.get('source_revisions',{}).items():
            if type(revision) is not int or ident not in rows or rows[ident]['revision']!=revision:
                raise PolicyError('source_revision_changed')
            revisions[ident]=revision
    lines=['Meeting: '+meeting['title'],'','Review this draft before sending.']
    for item in items:
        lines+=['',item['category'].capitalize()+' ('+item['state']+'): '+item['body'],
                'Record: '+item['id']+' v'+str(item['revision'])]
    if revisions:lines+=['','Source excerpts (not additional confirmed outcomes):']
    for ident,revision in revisions.items():lines+=['['+ident+' v'+str(revision)+'] '+rows[ident]['text']]
    data={'title':meeting['title'],'body':'\n'.join(lines),'source_revisions':revisions,
          'item_revisions':{x['id']:x['revision'] for x in items},
          'starts_at':body.starts_at.isoformat() if body.starts_at else None,
          'ends_at':body.ends_at.isoformat() if body.ends_at else None}
    digest=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    ident='followup:'+mid+':'+digest[:24]
    existing=next((x for x in store.objects(mid,'followup_draft') if x['id']==ident),None)
    return existing or store.put(mid,'followup_draft',{**data,'status':'draft','external_writes':0},ident)


def email_bytes(draft):
    message=EmailMessage(policy=SMTP)
    message['Subject']='Follow-up: '+' '.join(draft['title'].splitlines())
    message['X-Unsent']='1'
    message.set_content(draft['body'])
    return message.as_bytes()


def calendar_bytes(draft):
    if not draft['starts_at']:raise PolicyError('calendar_time_not_selected')
    def stamp(value):return datetime.fromisoformat(value).astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    def escape(value):return value.replace('\\','\\\\').replace('\r\n','\n').replace('\r','\n').replace('\n','\\n').replace(';','\\;').replace(',','\\,')
    values=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Meeting Stack//Reviewed draft//EN','METHOD:PUBLISH',
            'BEGIN:VEVENT','UID:'+draft['id'].replace(':','-')+'@meeting-stack.local',
            'DTSTAMP:'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
            'DTSTART:'+stamp(draft['starts_at']),'DTEND:'+stamp(draft['ends_at']),
            'SUMMARY:'+escape(draft['title']),'DESCRIPTION:'+escape(draft['body']),
            'STATUS:TENTATIVE','END:VEVENT','END:VCALENDAR']
    # RFC 5545 line folding counts UTF-8 octets, never split a code point.
    folded=[]
    for value in values:
        line=''
        for char in value:
            if len((line+char).encode('utf-8'))>75:folded.append(line);line=' '
            line+=char
        folded.append(line)
    return ('\r\n'.join(folded)+'\r\n').encode('utf-8')


def install_followup(app,store,broker):
    @app.post('/api/meetings/{mid}/followup-drafts')
    async def create(mid: str,body: FollowupInput):
        result=prepare_followup(store,mid,body);broker.publish(mid);return result

    @app.get('/api/meetings/{mid}/followup-drafts/{ident}/download')
    async def download(mid: str,ident: str,format: Literal['eml','ics']='eml'):
        if store.meeting(mid).get('archived'):raise PolicyError('meeting_in_trash')
        draft=store.get(ident,'followup_draft')
        if draft['meeting_id']!=mid:raise PolicyError('wrong_meeting')
        validate_sources(store,mid,draft)
        content=email_bytes(draft) if format=='eml' else calendar_bytes(draft)
        return Response(content,media_type='message/rfc822' if format=='eml' else 'text/calendar',
                        headers={'Content-Disposition':'attachment; filename="meeting-followup.'+format+'"'})
