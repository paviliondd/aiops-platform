import json
from io import BytesIO
from urllib.error import HTTPError
import pytest
from app import notifications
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


SLACK_URL = 'https://hooks.slack.com/services/T00000000/B00000000/synthetic-key-123456789'


def test_slack_uses_only_plain_metadata_and_queue_records_exclude_webhook():
    calls = []
    notifier = Notifier([{'type':'slack'}], True, {'SLACK_WEBHOOK_URL': SLACK_URL},
                        slack=lambda *args: calls.append(args), outbox_enabled=True)
    assert notifier.send(ROW, only='slack', detailed=True) == [{'channel':'slack','status':'sent'}]
    url, body = calls[0]
    assert url == SLACK_URL
    assert body['blocks'][0]['text']['type'] == 'plain_text'
    assert 'OOMKilled' in body['blocks'][0]['text']['text'] and 'NEVER_SEND' not in str(body)
    assert SLACK_URL not in str(notifier.status()) + str(notifier.plan(ROW))


@pytest.mark.parametrize('url', [
    SLACK_URL.replace('https://', 'http://'),
    SLACK_URL.replace('hooks.slack.com', 'hooks.slack.com.evil.example'),
    SLACK_URL.replace('hooks.slack.com', 'hooks.slack.com@evil.example'),
    SLACK_URL + '?target=other',
])
def test_slack_refuses_non_allowlisted_destinations(url):
    notifier = Notifier([{'type':'slack'}], True, {'SLACK_WEBHOOK_URL':url},
                        slack=lambda *_: pytest.fail('sent to a rejected URL'))
    assert notifier.status()['channels'] == [{'type':'slack','configured':False}]
    assert notifier.send(ROW) == [{'channel':'slack','status':'failed'}]


@pytest.mark.parametrize(('code', 'expected'), [
    (429, {'status':'retryable','retry_after':12}),
    (403, {'status':'failed'}),
    (500, {'status':'unknown'}),
])
def test_slack_delivery_only_retries_explicit_throttling(monkeypatch, code, expected):
    def respond(url, _):
        raise HTTPError(url, code, 'test', {'Retry-After':'12'}, BytesIO(b'private response'))

    monkeypatch.setattr(notifications, 'json_post', respond)
    notifier = Notifier([{'type':'slack'}], True, {'SLACK_WEBHOOK_URL': SLACK_URL})
    assert notifier.send(ROW, detailed=True) == [{'channel':'slack', **expected}]


TEAMS_URL = (
    'https://defaultabcdef.34.environment.api.powerplatform.com:443'
    '/powerautomate/automations/direct/cu/20/workflows/01234567/triggers/manual/paths/invoke'
    '?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=synthetic-signature'
)


@pytest.mark.parametrize('url', [TEAMS_URL, TEAMS_URL.replace('/cu/20', '')])
def test_teams_workflow_gets_one_card_without_incident_evidence(url):
    calls = []
    notifier = Notifier([{'type': 'teams'}], True, {'TEAMS_WEBHOOK_URL': url},
                        teams=lambda *args: calls.append(args), outbox_enabled=True)

    assert notifier.status()['channels'] == [{'type': 'teams', 'configured': True}]
    assert notifier.send(ROW, only='teams', detailed=True) == [{'channel': 'teams', 'status': 'sent'}]
    [(destination, payload)] = calls
    assert destination == url and payload['type'] == 'message'
    [attachment] = payload['attachments']
    assert attachment['contentType'] == 'application/vnd.microsoft.card.adaptive'
    assert 'OOMKilled' in attachment['content']['body'][0]['text']
    assert 'NEVER_SEND' not in json.dumps(payload)
    assert 'synthetic-signature' not in json.dumps([notifier.status(), notifier.plan(ROW)])


@pytest.mark.parametrize('url', [
    '',
    TEAMS_URL.replace('https://', 'http://'),
    TEAMS_URL.replace('.com:443', '.com.evil.example:443'),
    TEAMS_URL.replace('.com:443', '.com@evil.example:443'),
    TEAMS_URL.replace(':443', ':8443'),
    TEAMS_URL.replace('/triggers/manual/', '/triggers/other/'),
    TEAMS_URL.replace('&sig=synthetic-signature', ''),
    TEAMS_URL + '&sig=duplicate',
    TEAMS_URL + '#fragment',
])
def test_teams_workflow_rejects_unconfigured_or_untrusted_endpoint(url):
    notifier = Notifier([{'type': 'teams'}], True, {'TEAMS_WEBHOOK_URL': url},
                        teams=lambda *_: pytest.fail('sent to a rejected URL'))
    assert notifier.status()['channels'] == [{'type': 'teams', 'configured': False}]
    assert notifier.send(ROW) == [{'channel': 'teams', 'status': 'failed'}]


@pytest.mark.parametrize(('code', 'expected'), [
    (202, {'status': 'sent'}),
    (302, {'status': 'unknown'}),
    (403, {'status': 'failed'}),
    (429, {'status': 'retryable', 'retry_after': 12}),
    (500, {'status': 'unknown'}),
])
def test_teams_classifies_trigger_admission_and_http_failures(monkeypatch, code, expected):
    def respond(url, _):
        if code == 202:
            response = BytesIO(b'')
            response.status = code
            return response
        raise HTTPError(url, code, 'test', {'Retry-After': '12'}, BytesIO(b'private response'))

    monkeypatch.setattr(notifications, 'json_post', respond)
    notifier = Notifier([{'type': 'teams'}], True, {'TEAMS_WEBHOOK_URL': TEAMS_URL})
    assert notifier.send(ROW, detailed=True) == [{'channel': 'teams', **expected}]
