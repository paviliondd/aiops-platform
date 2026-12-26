import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from app.outbox import entry,drain,clock
from app.notifications import Notifier,DeliveryRetryable
from app.audit import AuditService,InMemoryAuditStore
from .test_clusters import incident_store,reader,config

ROW={'id':'outbox-incident','occurrences':1,'fingerprint':'outbox-fixture','first_seen':clock().isoformat(),'last_seen':clock().isoformat(),'cluster_id':'local','namespace':'shop','pod':'web','signals':['OOMKilled'],'severity':'critical','evidence':{'logs':'NEVER_STORE_RAW_LOGS'}}
ENV={'TELEGRAM_BOT_TOKEN':'123:test_private','TELEGRAM_CHAT_ID':'123'}


def setup(store,post=None,revision='reviewed-v1'):
    notifier=Notifier([{'type':'telegram'}],True,ENV,post=post or (lambda *args:None),outbox_enabled=True,revision=revision)
    store.upsert(copy.deepcopy(ROW),notifications=notifier.plan(ROW))
    return notifier,AuditService(InMemoryAuditStore())


def test_incident_and_outbox_are_atomic_and_deduplicated(incident_store):
    n,audit=setup(incident_store)
    incident_store.upsert(copy.deepcopy(ROW),notifications=n.plan(ROW))
    assert incident_store.outbox.counts().get('pending')==1
    row=incident_store.outbox.claim(clock()+timedelta(seconds=1))
    assert 'NEVER_STORE' not in str(row) and 'test_private' not in str(row) and 'chat_id' not in str(row)
    assert incident_store.outbox.claim(clock()+timedelta(seconds=1)) is None


def test_claim_is_exclusive_between_workers(incident_store):
    setup(incident_store);at=clock()+timedelta(seconds=1)
    with ThreadPoolExecutor(max_workers=4) as pool:claims=list(pool.map(lambda _:incident_store.outbox.claim(at),range(4)))
    assert sum(r is not None for r in claims)==1


def test_delivery_survives_collector_restart_and_never_resends_sent(incident_store):
    calls=[];n,audit=setup(incident_store,lambda *args:calls.append(1))
    # A new worker drains the committed queue without needing another incident insert.
    drain(incident_store,n,audit,at=clock()+timedelta(seconds=1));drain(incident_store,n,audit,at=clock()+timedelta(seconds=10))
    assert len(calls)==1 and incident_store.outbox.counts().get('sent')==1
    assert audit.verify().ok


def test_only_explicit_throttle_retries_three_times(incident_store):
    calls=[]
    def throttle(*args):calls.append(1);raise DeliveryRetryable(10)
    n,audit=setup(incident_store,throttle);at=clock()+timedelta(seconds=1)
    drain(incident_store,n,audit,at=at);assert incident_store.outbox.counts().get('pending')==1
    drain(incident_store,n,audit,at=at+timedelta(seconds=5));assert len(calls)==1
    for offset in (11,22,33):drain(incident_store,n,audit,at=at+timedelta(seconds=offset))
    assert len(calls)==3 and incident_store.outbox.counts().get('failed')==1


def test_lost_response_is_unknown_and_never_retried(incident_store):
    calls=[]
    def ambiguous(*args):calls.append(1);raise TimeoutError('token=private-do-not-log')
    n,audit=setup(incident_store,ambiguous);at=clock()+timedelta(seconds=1)
    drain(incident_store,n,audit,at=at);drain(incident_store,n,audit,at=at+timedelta(hours=1))
    assert len(calls)==1 and incident_store.outbox.counts().get('unknown')==1
    assert 'private-do-not-log' not in str(audit.store.list(100))


def test_crashed_worker_lease_expires_without_retry_or_late_overwrite(incident_store):
    calls=[];n,audit=setup(incident_store,lambda *args:calls.append(1));at=clock()+timedelta(seconds=1)
    row=incident_store.outbox.claim(at)
    drain(incident_store,n,audit,at=at+timedelta(seconds=241))
    assert not incident_store.outbox.finish(row,'sent',at)
    assert not calls and incident_store.outbox.counts().get('unknown')==1


def test_changed_destination_revision_cancels_pending_delivery(incident_store):
    calls=[];n,audit=setup(incident_store,lambda *args:calls.append(1));n.revision='different-reviewed-target'
    drain(incident_store,n,audit,at=clock()+timedelta(seconds=1))
    assert not calls and incident_store.outbox.counts().get('canceled')==1


def test_disabled_delivery_does_not_claim_pending(incident_store):
    n,audit=setup(incident_store);n.enabled=False
    drain(incident_store,n,audit,at=clock()+timedelta(seconds=1))
    assert incident_store.outbox.counts().get('pending')==1


def test_bad_admission_cannot_save_incident(incident_store):
    plan=entry(ROW,'telegram','revision');plan['incident_id']='different'
    with pytest.raises(Exception):incident_store.upsert(copy.deepcopy(ROW),notifications=[plan])
    assert incident_store.get(ROW['id']) is None and not incident_store.outbox.counts().get('pending')


def test_collector_durable_mode_sends_once_without_poll_spam(incident_store,tmp_path):
    from app.incidents import IncidentService
    calls=[];n=Notifier([{'type':'telegram'}],True,ENV,post=lambda *args:calls.append(1),outbox_enabled=True)
    service=IncidentService(incident_store,AuditService(InMemoryAuditStore()),n);r=reader(config(tmp_path))
    service.collect(r,'shop','test');service.collect(r,'shop','test')
    assert len(calls)==1 and incident_store.outbox.counts().get('sent')==1

@pytest.mark.parametrize('code,status',[(429,'retryable'),(400,'failed'),(401,'failed'),(500,'unknown')])
def test_telegram_http_classification_never_exposes_error_url(monkeypatch,code,status):
    import urllib.request
    from urllib.error import HTTPError
    from app.notifications import telegram_post
    class Opener:
        def open(self,*args,**kwargs):raise HTTPError('https://api.telegram.org/bot123:private/sendMessage',code,'private error',{},None)
    monkeypatch.setattr(urllib.request,'build_opener',lambda *args:Opener())
    notifier=Notifier([{'type':'telegram'}],True,ENV,post=telegram_post)
    result=notifier.send(ROW,detailed=True)
    assert result[0]['status']==status
    assert 'private' not in str(result)


def test_outbox_status_is_admin_only_and_aggregate_only(incident_store,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app import routes_clusters
    from .helpers import bearer,make_token
    monkeypatch.setattr(routes_clusters,'get_incident_store',lambda:incident_store)
    setup(incident_store)
    client=TestClient(app)
    assert client.get('/api/notifications/outbox').status_code==401
    assert client.get('/api/notifications/outbox',headers=bearer(make_token(['operator']))).status_code==403
    result=client.get('/api/notifications/outbox',headers=bearer(make_token(['admin'])))
    assert result.status_code==200 and result.json()['counts']['pending']==1
    assert 'test_private' not in result.text and 'outbox-incident' not in result.text


def test_throttle_honors_provider_retry_after(monkeypatch):
    import io,urllib.request
    from urllib.error import HTTPError
    from app.notifications import telegram_post
    class Opener:
        def open(self,*args,**kwargs):raise HTTPError('https://api.telegram.org/bot-private',429,'private',{},io.BytesIO(b'{"parameters":{"retry_after":120}}'))
    monkeypatch.setattr(urllib.request,'build_opener',lambda *args:Opener())
    result=Notifier([{'type':'telegram'}],True,ENV,post=telegram_post).send(ROW,detailed=True)
    assert result==[{'channel':'telegram','status':'retryable','retry_after':120}]
