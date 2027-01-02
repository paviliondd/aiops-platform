"""Bounded, automatic observation history. Never implies service recovery or approval.

This is collector telemetry; no endpoint can acknowledge, resolve, delete, mutate
cluster resources or approve actions through this module.
"""
import copy
import uuid
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from aiops_scrubber import scrub_text

STATES=('observed','not_observed','unknown')
LIFECYCLE_DEFAULTS={'status':'open','assignee':None,'acknowledged_at':None,'acknowledged_by':None,'resolved_at':None,
                    'resolved_by':None,'resolution':None,'escalated_at':None,'reopened_count':0,'notes':[],
                    'analysis_attempts':0,'analysis_started_at':None,'diagnosis':None,'workload':None,
                    'alerts':[],'previous_incident':None,'superseded_by':None}


class IncidentQuery(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    cluster_id: str | None = Field(default=None,pattern=r'^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$')
    q: str = Field(default='',max_length=200)
    namespace: str | None = Field(default=None,pattern=r'^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$')
    severity: Literal['critical','warning'] | None = None
    observation: Literal['observed','not_observed','unknown'] | None = None
    analysis_status: Literal['not_started','running','complete','failed'] | None = None
    status: Literal['open','acknowledged','resolved','active'] | None = None  # active = open or acknowledged
    limit: int = Field(default=50,ge=1,le=100)
    offset: int = Field(default=0,ge=0,le=10000)

    @field_validator('limit','offset',mode='before')
    @classmethod
    def query_integer(cls,value):
        if isinstance(value,str) and value.isascii() and value.isdigit() and len(value)<=5:
            return int(value)
        return value

    @field_validator('q')
    @classmethod
    def scrub_query(cls,value):
        return scrub_text(value)


def _time(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        return result if result.tzinfo else None
    except (ValueError,AttributeError,TypeError):
        return None


def history_view(document):
    doc=copy.deepcopy(document)
    # Legacy records remain readable without silently claiming a current observation.
    doc.setdefault('observation',{'state':'unknown','checked_at':None,'changed_at':None})
    doc.setdefault('timeline',[{'id':'legacy-detected','at':doc['first_seen'],'kind':'detected'}])
    doc.setdefault('timeline_omitted',0)
    # Lifecycle fields were added later; incidents recorded before that are open until someone closes them.
    for key,value in LIFECYCLE_DEFAULTS.items():doc.setdefault(key,copy.copy(value))
    if doc.get('workload') is None:
        owner=(doc.get('evidence') or {}).get('owner') or {}
        found=owner.get('workload')
        doc['workload']={'kind':found['kind'],'name':found['name']} if found else {'kind':'Pod','name':doc.get('pod','unknown')}
    return doc


def event(doc,kind,at,**details):
    item={'id':str(uuid.uuid4()),'at':at,'kind':kind,**details}
    timeline=doc.setdefault('timeline',[])
    timeline.append(item)
    if len(timeline)>100:
        dropped=len(timeline)-100
        doc['timeline']=[timeline[0],*timeline[-99:]]
        doc['timeline_omitted']=doc.get('timeline_omitted',0)+dropped


def observe(document,state,at):
    if state not in STATES or _time(at) is None:
        raise ValueError('Invalid observation')
    doc=history_view(document)
    previous=doc['observation']
    checked=_time(previous.get('checked_at'))
    if checked and _time(at)<=checked:
        return doc,False
    changed=previous['state']!=state
    doc['observation']={'state':state,'checked_at':at,'changed_at':at if changed else previous.get('changed_at')}
    if changed:
        event(doc,'observation_changed',at,previous=previous['state'],state=state)
    return doc,changed


STEADY=timedelta(minutes=5)  # Kubernetes waits at most this long before it starts a crashing container again


def settling(pod,now):
    """Ready, but a container was started again after it ended less than STEADY ago: perhaps only between two crashes."""
    for c in pod.get('status',{}).get('containerStatuses') or []:
        started=_time(((c.get('state') or {}).get('running') or {}).get('startedAt'))
        if (c.get('restartCount') or 0)>0 and (c.get('lastState') or {}).get('terminated') and started and now-started<STEADY:return True
    return False


def pod_observation(pod,reasons):
    status=pod.get('status',{})
    desired={c['name'] for c in pod.get('spec',{}).get('containers',[]) if 'name' in c}
    current={c.get('name'):c for c in status.get('containerStatuses',[])}
    if status.get('phase')=='Succeeded':return 'not_observed'
    if status.get('phase')=='Running' and desired and all(current.get(name,{}).get('ready') is True for name in desired):
        ready=next((c for c in status.get('conditions',[]) if c.get('type')=='Ready'),{})
        return 'not_observed' if ready.get('status')=='True' else 'unknown'
    return 'observed' if reasons else 'unknown'


def search_memory(rows,allowed,query):
    items=[]
    needle=query.q.strip().casefold()
    for source in rows:
        # Authorization precedes search, counts and pagination.
        if source['cluster_id'] not in allowed or source['namespace'] not in allowed[source['cluster_id']]:continue
        if query.cluster_id and source['cluster_id']!=query.cluster_id:continue
        row=history_view(source)
        if query.namespace and row['namespace']!=query.namespace:continue
        if query.severity and row['severity']!=query.severity:continue
        if query.observation and row['observation']['state']!=query.observation:continue
        if query.analysis_status and row['analysis_status']!=query.analysis_status:continue
        if query.status and not (row['status']!='resolved' if query.status=='active' else row['status']==query.status):continue
        haystack=' '.join([row['id'],row['pod'],row['workload']['name'],*row['signals']]).casefold()
        if needle and needle not in haystack:continue
        items.append(row)
    items.sort(key=lambda x:(x['last_seen'],x['id']),reverse=True)
    total=len(items);page=items[query.offset:query.offset+query.limit]
    return {'items':page,'total':total,'limit':query.limit,'offset':query.offset,
            'next_offset':query.offset+query.limit if query.offset+query.limit<total else None}


def conclusion(row) -> dict | None:
    """The AI conclusion that may be repeated elsewhere. One without any verified evidence stays on the incident page only."""
    plan = row.get("plan")
    return plan if plan and not plan.get("rejected") else None
