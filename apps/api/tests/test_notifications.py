import json
import pytest
from app.notifications import Notifier
from app.incidents import IncidentService
from app.audit import AuditService, InMemoryAuditStore
from .test_clusters import incident_store,reader,config

ROW={'id':'incident','cluster_id':'cluster-a','namespace':'shop','pod':'web','severity':'critical','signals':['OOMKilled'],
     'evidence':{'logs':'NEVER_SEND_LOGS'},'plan':{'explanation':'NEVER_SEND_RCA'}}


def test_notifications_disabled_by_default():
    calls=[];n=Notifier([{'type':'telegram'}],post=lambda *x:calls.append(x))
    assert n.send(ROW)==[] and calls==[]


def test_telegram_fixed_destination_plain_text_and_no_evidence():
    calls=[];env={'TELEGRAM_BOT_TOKEN':'123:private_token','TELEGRAM_CHAT_ID':'-12345'}
    n=Notifier([{'type':'telegram'}],True,env,post=lambda *x:calls.append(x))
    assert n.send(ROW)==[{'channel':'telegram','status':'sent'}]
    url,body=calls[0]
    assert url=='https://api.telegram.org/bot123:private_token/sendMessage'
    assert body['chat_id']=='-12345' and 'parse_mode' not in body
    assert 'NEVER_SEND' not in str(body) and body['link_preview_options']['is_disabled']


def test_failed_delivery_never_exposes_transport_secrets():
    def fail(*args):raise RuntimeError('token=private_token receiver=private@example.com')
    n=Notifier([{'type':'telegram'}],True,{'TELEGRAM_BOT_TOKEN':'123:private_token','TELEGRAM_CHAT_ID':'123'},post=fail)
    assert n.send(ROW)==[{'channel':'telegram','status':'failed'}]


def test_email_tls_and_fixed_headers():
    calls=[]
    class SMTP:
        def __init__(self,host,port,timeout,context):
            assert host=='smtp.example.com' and port==465 and context.check_hostname
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def login(self,user,password):assert user=='user' and password=='private'
        def send_message(self,mail):calls.append(mail)
    env={'SMTP_HOST':'smtp.example.com','SMTP_FROM':'aiops@example.com','ALERT_EMAIL_TO':'oncall@example.com','SMTP_USERNAME':'user','SMTP_PASSWORD':'private'}
    n=Notifier([{'type':'email'}],True,env,smtp=SMTP)
    assert n.send(ROW)==[{'channel':'email','status':'sent'}]
    assert calls[0]['Subject']=='AIOps incident alert' and 'NEVER_SEND' not in calls[0].get_content()
    env['ALERT_EMAIL_TO']='oncall@example.com\r\nBcc: other@example.com'
    assert n.send(ROW)==[{'channel':'email','status':'failed'}] and len(calls)==1

@pytest.mark.parametrize('config',[[{'type':'telegram','url':'https://evil.example'}],[{'type':'sms'}],[{'type':'telegram'},{'type':'telegram'}]])
def test_notification_config_rejects_arbitrary_destinations(config):
    with pytest.raises(ValueError):Notifier(config)


def test_collector_only_sends_on_first_incident_not_every_poll(incident_store,tmp_path):
    calls=[]
    class Sender:
        def send(self,row):calls.append(row['id']);return [{'channel':'telegram','status':'sent'}]
    service=IncidentService(incident_store,AuditService(InMemoryAuditStore()),Sender())
    r=reader(config(tmp_path))
    service.collect(r,'shop','test');service.collect(r,'shop','test')
    assert len(calls)==1


def test_status_never_exposes_delivery_credentials_or_destinations():
    n=Notifier([{'type':'telegram'}],True,{'TELEGRAM_BOT_TOKEN':'123:private_token','TELEGRAM_CHAT_ID':'123'})
    status=n.status()
    assert status['channels']==[{'type':'telegram','configured':True}]
    assert 'private_token' not in str(status) and 'CHAT_ID' not in str(status)
