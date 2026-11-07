import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone

import pytest
from fastapi.testclient import TestClient
from app import main
from app.audit import AuditService,InMemoryAuditStore
from app.clusters import ClusterError,Registry
from app.incident_history import IncidentQuery,history_view,observe,pod_observation
from app.incidents import IncidentService
from app.routes_clusters import get_registry,get_incident_store
from .test_clusters import incident_store,config,reader,POD
from .helpers import make_token,bearer

BASE=datetime(2026,11,7,0,0,tzinfo=timezone.utc)
def at(n):return (BASE+timedelta(seconds=n)).isoformat()

def document(key,cluster='local',namespace='shop',n=0,observation='observed'):
    return {'id':key,'fingerprint':'fingerprint-'+key,'cluster_id':cluster,'namespace':namespace,'pod':'web-'+key,
            'signals':['CrashLoopBackOff'],'severity':'warning','analysis_status':'not_started','plan':None,
            'first_seen':at(n),'last_seen':at(n),'occurrences':1,'evidence_hash':'fixed-'+key,
            'evidence':{'pod':{'metadata':{'uid':'uid-'+key}}},
            'observation':{'state':observation,'checked_at':at(n),'changed_at':at(n)},
            'timeline':[{'id':'event-'+key,'at':at(n),'kind':'detected'}],'timeline_omitted':0}


def test_scope_is_applied_before_counts_and_pagination(incident_store):
    for i in range(205):incident_store.upsert(document('hidden-'+str(i),cluster='other',n=i+10))
    for i in range(3):incident_store.upsert(document(str(i),n=i))
    result=incident_store.search({'local':{'shop'}},IncidentQuery(limit=2))
    assert result['total']==3 and [x['id'] for x in result['items']]==['2','1']
    assert result['next_offset']==2
    last=incident_store.search({'local':{'shop'}},IncidentQuery(limit=2,offset=2))
    assert [x['id'] for x in last['items']]==['0'] and last['next_offset'] is None
    assert incident_store.search({},IncidentQuery())['total']==0


def test_registry_namespace_shrink_hides_old_data(incident_store):
    incident_store.upsert(document('visible'))
    incident_store.upsert(document('hidden',namespace='private'))
    assert incident_store.search({'local':{'shop'}},IncidentQuery())['total']==1
    assert incident_store.search({'local':{'shop'}},IncidentQuery(namespace='private'))['total']==0


def test_literal_search_filters_match_on_both_stores(incident_store):
    a=document('a');a['signals'].append('OOMKilled');a['severity']='critical'
    incident_store.upsert(a);incident_store.upsert(document('b',cluster='another',observation='unknown'))
    allowed={'local':{'shop'},'another':{'shop'}}
    assert incident_store.search(allowed,IncidentQuery(q='crashloopbackoff OOMKilled'))['total']==1
    assert incident_store.search(allowed,IncidentQuery(cluster_id='another'))['total']==1
    assert incident_store.search(allowed,IncidentQuery(q="' OR 1=1 --"))['total']==0
    assert incident_store.search(allowed,IncidentQuery(q='%'))['total']==0
    assert incident_store.search(allowed,IncidentQuery(severity='critical'))['items'][0]['id']=='a'
    assert incident_store.search(allowed,IncidentQuery(observation='unknown'))['items'][0]['id']=='b'


def test_observation_transitions_keep_evidence_and_plan(incident_store):
    source=document('a');source['plan']={'root_cause':'original'}
    incident_store.upsert(source)
    assert incident_store.observe_scope('local','shop',{'uid-a':'not_observed'},at(1))==[{'id':'a','state':'not_observed'}]
    assert incident_store.observe_scope('local','shop',{'uid-a':'not_observed'},at(2))==[]
    assert incident_store.observe_scope('local','shop',{'uid-a':'observed'},at(3))==[{'id':'a','state':'observed'}]
    row=incident_store.get('a')
    assert row['evidence']==source['evidence'] and row['evidence_hash']==source['evidence_hash'] and row['plan']==source['plan']
    assert [x['kind'] for x in row['timeline']]==['detected','observation_changed','observation_changed']
    assert row['observation']['checked_at']==at(3)


def test_missing_pod_becomes_unknown_not_resolved(incident_store):
    incident_store.upsert(document('a'))
    incident_store.observe_scope('local','shop',{},at(1))
    assert incident_store.get('a')['observation']['state']=='unknown'
    assert incident_store.get('a')['last_seen']==at(0)


def test_stale_scan_cannot_overwrite_newer_observation(incident_store):
    incident_store.upsert(document('a'))
    incident_store.observe_scope('local','shop',{'uid-a':'not_observed'},at(20))
    incident_store.observe_scope('local','shop',{'uid-a':'observed'},at(10))
    row=incident_store.get('a')
    assert row['observation']['state']=='not_observed' and len(row['timeline'])==2
    old=document('a',n=-1);incident_store.upsert(old)
    assert incident_store.get('a')['last_seen']==at(0)


def test_concurrent_observation_and_analysis_claim_preserve_history(incident_store):
    incident_store.upsert(document('a'))
    def apply(i):
        if i%2: return incident_store.claim_rca('a')
        incident_store.observe_scope('local','shop',{'uid-a':'not_observed'},at(1));return False
    with ThreadPoolExecutor(6) as pool:assert sum(pool.map(apply,range(12)))==1
    row=incident_store.get('a')
    assert len(row['timeline'])==3 and row['analysis_status']=='running' and row['observation']['state']=='not_observed'


def test_timeline_bounded_and_legacy_compatible(incident_store):
    source=document('a');source.pop('observation');source.pop('timeline');source.pop('timeline_omitted')
    incident_store.upsert(source)
    assert incident_store.search({'local':{'shop'}},IncidentQuery(observation='unknown'))['total']==1
    for i in range(1,115):incident_store.observe_scope('local','shop',{'uid-a':'observed' if i%2 else 'not_observed'},at(i))
    row=incident_store.get('a')
    assert len(row['timeline'])==100 and row['timeline_omitted']==15
    assert row['timeline'][0]['kind']=='detected' and row['evidence']==source['evidence']


def test_failed_collection_does_not_clear_incidents(incident_store,tmp_path):
    svc=IncidentService(incident_store,AuditService(InMemoryAuditStore()))
    row=svc.collect(reader(config(tmp_path)),'shop','operator')[0]
    class Fails:
        cfg=config(tmp_path)
        def pods(self,ns):raise ClusterError('kubernetes_unavailable',502)
    with pytest.raises(ClusterError):svc.collect(Fails(),'shop','operator')
    assert incident_store.get(row['id'])['observation']['state']=='observed'


def test_ready_pod_does_not_reopen_from_old_oom_event(incident_store,tmp_path):
    svc=IncidentService(incident_store,AuditService(InMemoryAuditStore()))
    row=svc.collect(reader(config(tmp_path)),'shop','operator')[0]
    healthy=copy.deepcopy(POD);healthy['status']['phase']='Running';healthy['status']['conditions']=[{'type':'Ready','status':'True'}]
    healthy['status']['containerStatuses'][0].update({'name':'web','ready':True,'state':{'running':{}}})
    r=reader(config(tmp_path));r.pods=lambda ns:[healthy]
    assert svc.collect(r,'shop','operator')==[]
    assert incident_store.get(row['id'])['observation']['state']=='not_observed'
    assert len(incident_store.list())==1


def test_observation_validation_and_readiness_missing_data():
    with pytest.raises(ValueError):observe(document('a'),'resolved',at(1))
    with pytest.raises(ValueError):observe(document('a'),'unknown','bad-time')
    assert pod_observation({'status':{'phase':'Running'}},[])=='unknown'
    assert pod_observation(POD,['OOMKilled'])=='observed'


def test_history_routes_auth_scope_validation_and_timeline(incident_store,tmp_path):
    cfg=config(tmp_path)
    main.app.dependency_overrides[get_registry]=lambda:Registry(json.dumps([cfg.model_dump(mode='json')]))
    main.app.dependency_overrides[get_incident_store]=lambda:incident_store
    incident_store.upsert(document('allowed'));incident_store.upsert(document('hidden',namespace='private'))
    client=TestClient(main.app);headers=bearer(make_token(['viewer']))
    assert client.get('/api/incidents').status_code==401
    result=client.get('/api/incidents?limit=1&offset=0&cluster_id=local',headers=headers)
    assert result.status_code==200,result.text
    assert result.json()['total']==1 and result.json()['items'][0]['id']=='allowed'
    assert client.get('/api/incidents/hidden',headers=headers).status_code==403
    assert client.get('/api/incidents/hidden/timeline',headers=headers).status_code==403
    assert client.get('/api/incidents/allowed/timeline',headers=headers).json()['items'][0]['kind']=='detected'
    outsider=bearer(make_token(['viewer'],username='outside'))
    assert client.get('/api/incidents',headers=outsider).json()['total']==0
    assert client.get('/api/incidents?cluster_id=local',headers=outsider).status_code==403
    for query in ['limit=101','limit=true','limit=1.5','offset=-1','q='+('x'*201),'observation=resolved','unknown_field=x']:
        assert client.get('/api/incidents?'+query,headers=headers).status_code==422



def test_query_scrubbing_and_access_log_preserve_no_raw_search_secret():
    import logging
    from app.access_log import QueryRedactionFilter
    query=IncidentQuery(q='password=do-not-log-this')
    assert 'do-not-log-this' not in query.q
    filt=QueryRedactionFilter()
    record=logging.LogRecord('uvicorn.access',logging.INFO,'',1,'%s %s %s %s %s',('client','GET','/api/incidents?q=password=do-not-log-this','HTTP/1.1',200),None)
    assert filt.filter(record) and 'do-not-log-this' not in record.getMessage()
    plain=logging.LogRecord('uvicorn.access',logging.INFO,'',1,'%s %s %s %s %s',('client','GET','/health','HTTP/1.1',200),None)
    assert filt.filter(plain) and '/health' in plain.getMessage()


def test_legacy_rca_history_keeps_detection_and_original_context(incident_store):
    source=document('legacy');source.pop('timeline');source.pop('observation')
    incident_store.upsert(source)
    assert incident_store.claim_rca('legacy')
    incident_store.finish_rca('legacy',{'root_cause':'bounded analysis'},'complete')
    row=incident_store.get('legacy')
    assert [entry['kind'] for entry in row['timeline']]==['detected','analysis_started','analysis_complete']
    assert row['evidence']==source['evidence'] and row['evidence_hash']==source['evidence_hash']


@pytest.mark.parametrize('ready,expected',[('True','not_observed'),('False','unknown'),(None,'unknown')])
def test_container_readiness_alone_does_not_override_pod_readiness_gate(ready,expected):
    pod={'spec':{'containers':[{'name':'web'}]},'status':{'phase':'Running','containerStatuses':[{'name':'web','ready':True}],
           'conditions':([{'type':'Ready','status':ready}] if ready is not None else [])}}
    assert pod_observation(pod,['OOMKilled'])==expected


def test_completed_pod_does_not_reopen_historical_failure():
    assert pod_observation({'status':{'phase':'Succeeded'}},['OOMKilled'])=='not_observed'
