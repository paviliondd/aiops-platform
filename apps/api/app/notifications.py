"""Opt-in incident alerts; fixed provider origins, verified TLS, no raw evidence.

Channels are shared by the team. Pages go to one person (their Telegram chat, email or phone) or to an on-call
platform. Every credential comes from the environment; contact details of people are stored by the platform.
"""
import base64
import hashlib
import hmac
import json
import re
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage
from functools import lru_cache
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, HTTPSHandler, ProxyHandler
from urllib.error import HTTPError

from aiops_scrubber import scrub_text
from .config import settings
from .runtime_env import ENV

EMAIL = re.compile(r'^[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[^\s@<>\r\n]+$')
SLACK_WEBHOOK = re.compile(r'https://hooks\.slack\.com/services/[A-Z0-9]{4,32}/[A-Z0-9]{4,32}/[A-Za-z0-9_-]{16,128}')
TEAMS_WEBHOOK = re.compile(
    r'https://[a-z0-9-]{1,63}(?:\.[0-9]{1,4})?\.environment\.api\.powerplatform\.com(?::443)?'
    r'/powerautomate/automations/direct(?:/cu/[0-9]{1,6})?/workflows/[A-Za-z0-9-]{1,64}'
    r'/triggers/manual/paths/invoke\?[A-Za-z0-9._~%&=+-]{1,1024}'
)
WEBHOOKS = {
    'slack': ('SLACK_WEBHOOK_URL', SLACK_WEBHOOK),
    'teams': ('TEAMS_WEBHOOK_URL', TEAMS_WEBHOOK),
    'lark': ('LARK_WEBHOOK_URL', re.compile(r'https://open\.(?:larksuite|feishu)\.(?:com|cn)/open-apis/bot/v2/hook/[A-Za-z0-9-]{8,128}')),
    'discord': ('DISCORD_WEBHOOK_URL', re.compile(r'https://discord\.com/api/webhooks/[0-9]{5,25}/[A-Za-z0-9_-]{20,128}')),
    'webhook': ('ALERT_WEBHOOK_URL', re.compile(r'https://[A-Za-z0-9.-]{3,253}(?::[0-9]{2,5})?/[A-Za-z0-9._~/%-]{0,512}')),
}
# Environment names each kind needs. The names are shown in the interface; the values never are.
REQUIRED = {
    'telegram': ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID'),
    'email': ('SMTP_HOST', 'SMTP_FROM', 'ALERT_EMAIL_TO', 'SMTP_USERNAME', 'SMTP_PASSWORD'),
    'viber': ('VIBER_AUTH_TOKEN', 'VIBER_RECEIVER_ID'),
    'pagerduty': ('PAGERDUTY_ROUTING_KEY',),
    'incidentio': ('INCIDENTIO_ALERT_URL', 'INCIDENTIO_ALERT_TOKEN'),
    'servicenow': ('SERVICENOW_URL', 'SERVICENOW_USERNAME', 'SERVICENOW_PASSWORD'),
    'twilio': ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER'),
    **{kind: (name,) for kind, (name, _) in WEBHOOKS.items()},
}
CHAT_CHANNELS = ('telegram', 'email', 'slack', 'teams', 'lark', 'discord', 'viber', 'webhook')
ONCALL_PLATFORMS = ('pagerduty', 'incidentio', 'servicenow')
PERSONAL = ('telegram', 'email', 'phone')
PHONE = re.compile(r'\+[1-9][0-9]{7,14}')

class DeliveryRejected(Exception):pass

class DeliveryRetryable(Exception):
    def __init__(self,retry_after=5):self.retry_after=retry_after if type(retry_after) is int else 5


HEADINGS = {'reopened': 'AIOps incident reopened', 'escalated': 'AIOps incident not acknowledged', 'resolved': 'AIOps incident resolved',
            'paged': 'AIOps is paging you', 'test': 'AIOps test message'}


def workload_name(row):
    name = row.get('workload') or ''
    return name if isinstance(name, str) else name['kind'] + '/' + name['name']


def diagnosis_title(row):
    title = row.get('diagnosis') or {}
    if 'findings' in title:
        title = (title['findings'] or [{}])[0].get('title', {})
    return title.get(settings.default_language) or ''


def incident_link(row):
    origin = urlsplit(settings.public_url)
    if origin.scheme == 'https' and origin.hostname and re.fullmatch(r'[a-zA-Z0-9-]{1,64}', str(row.get('id'))):
        door = '/' + settings.panel_entry if re.fullmatch(r'[A-Za-z0-9]{8,64}', settings.panel_entry) else ''
        return f'https://{origin.netloc}{door}/incidents?incident={row["id"]}'
    return ''


TEMPLATE_FIELDS = ('heading', 'id', 'cluster', 'namespace', 'workload', 'pod', 'severity', 'signals', 'diagnosis', 'link')


def render(template, row):
    """Fill {field} placeholders from a fixed list. There is no expression language, so a template cannot read anything else."""
    values = {'heading': HEADINGS.get(row.get('event'), 'AIOps incident'), 'id': row.get('id', ''), 'cluster': row.get('cluster_id', ''),
              'namespace': row.get('namespace', ''), 'workload': workload_name(row), 'pod': row.get('pod', ''), 'severity': row.get('severity', ''),
              'signals': ', '.join(row.get('signals') or []), 'diagnosis': diagnosis_title(row), 'link': incident_link(row)}
    return scrub_text(re.sub(r'\{(\w+)\}', lambda m: str(values.get(m[1], m[0])), template))[:3000]


def message(row):
    # No log/manifest/RCA contents or attacker-controlled hyperlinks.
    heading = HEADINGS.get(row.get('event'), 'AIOps incident')
    lines = [heading, *(f'{key}: {row.get(key, "unknown")}' for key in ('id','cluster_id','namespace','pod','severity','signals'))]
    if row.get('workload'):
        name = row['workload']
        lines.append('workload: ' + (name if isinstance(name, str) else name['kind'] + '/' + name['name']))
    if diagnosis_title(row):
        lines.append('diagnosis: ' + diagnosis_title(row))
    if incident_link(row):
        lines.append(incident_link(row))
    return scrub_text('\n'.join(lines))[:3000]


def json_post(url, payload, headers=None):
    body=payload if isinstance(payload,bytes) else json.dumps(payload).encode()
    req=Request(url,data=body,headers={'Content-Type':'application/json',**(headers or {})},method='POST')
    # urllib does not emit the bot-token URL to HTTP request logs. Never expose exception text.
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    return urllib.request.build_opener(ProxyHandler({}),NoRedirect(),HTTPSHandler(context=ssl.create_default_context())).open(req,timeout=10)


def telegram_post(url, payload):
    try:
        with json_post(url, payload) as response:
            data=response.read(4097)
            if len(data)>4096:raise ValueError('delivery_unknown')
            body=json.loads(data)
            if body.get('ok') is not True:
                if body.get('error_code')==429:raise DeliveryRetryable(body.get('parameters',{}).get('retry_after',5))
                raise DeliveryRejected()
    except HTTPError as error:
        if error.code==429:
            retry_after=5
            try:
                raw=error.read(4097)
                if len(raw)<=4096:retry_after=json.loads(raw).get('parameters',{}).get('retry_after',5)
            except Exception:pass
            finally:error.close()
            raise DeliveryRetryable(retry_after) from None
        if 400<=error.code<500:raise DeliveryRejected() from None
        raise


def webhook_post(url, payload, accepted, headers=None):
    try:
        with (json_post(url, payload, headers) if headers else json_post(url, payload)) as response:
            if not accepted(response):
                raise ValueError('delivery_unknown')
    except HTTPError as error:
        with error:
            if error.code == 429:
                retry = error.headers.get('Retry-After', '')
                raise DeliveryRetryable(int(retry) if retry.isascii() and retry.isdecimal() and len(retry) <= 5 else 5) from None
            if 400 <= error.code < 500:
                raise DeliveryRejected() from None
        raise


def slack_post(url, payload):
    webhook_post(url, payload, lambda response: response.status == 200 and response.read(16).strip() == b'ok')


def teams_post(url, payload):
    # A 2xx confirms trigger admission. Teams delivery is handled by the workflow.
    webhook_post(url, payload, lambda response: response.status in (200, 202, 204))


def provider_post(url, payload, headers=None):
    webhook_post(url, payload, lambda response: 200 <= response.status < 300, headers)


def lark_post(url, payload, headers=None):
    # Lark answers 200 even when it refuses the message; the body carries the real result.
    webhook_post(url, payload, lambda response: response.status == 200 and json.loads(response.read(4096)).get('code', 0) == 0)


def viber_post(url, payload, headers=None):
    webhook_post(url, payload, lambda response: response.status == 200 and json.loads(response.read(4096)).get('status') == 0, headers)


def teams_card(row, text=None):
    return {
        'type': 'message',
        'attachments': [{
            'contentType': 'application/vnd.microsoft.card.adaptive',
            'content': {
                '$schema': 'http://adaptivecards.io/schemas/adaptive-card.json',
                'type': 'AdaptiveCard',
                'version': '1.2',
                'body': [{'type': 'TextBlock', 'text': text or message(row), 'wrap': True}],
            },
        }],
    }


class Notifier:
    def __init__(self, channels, enabled=False, env=None, post=telegram_post, smtp=smtplib.SMTP_SSL,outbox_enabled=False,revision='initial',
                 slack=slack_post,teams=teams_post,providers=None,contacts=None,templates=None,suppressor=None):
        self.channels,self.enabled,self.env,self.post,self.smtp=channels,enabled,ENV if env is None else env,post,smtp
        self.slack,self.teams=slack,teams
        self.providers={'lark':lark_post,'viber':viber_post,**(providers or {})}
        self.outbox_enabled,self.revision=outbox_enabled,revision
        # contacts(username) -> contact document, templates() -> {channel: text}, suppressor: see noise.py
        self.contacts,self.templates,self.suppressor=contacts or (lambda name:None),templates or (lambda:{}),suppressor
        if not isinstance(channels,list) or len(channels)>len(REQUIRED):raise ValueError('invalid_notification_configuration')
        for ch in channels:
            if not isinstance(ch,dict) or ch.get('type') not in REQUIRED or set(ch)-{'type'}:
                raise ValueError('invalid_notification_configuration')
        if len({x['type'] for x in channels})!=len(channels):raise ValueError('duplicate_notification_channel')

    def webhook_url(self, kind):
        name, pattern = WEBHOOKS[kind]
        value = self.env.get(name, '')
        if not pattern.fullmatch(value):
            return None
        if kind == 'teams':
            signatures = parse_qs(urlsplit(value).query, keep_blank_values=True).get('sig', [])
            if len(signatures) != 1 or not signatures[0]:
                return None
        return value

    def configured(self, kind):
        return bool(self.webhook_url(kind)) if kind in WEBHOOKS else all(bool(self.env.get(name)) for name in REQUIRED[kind])

    def status(self):
        return {'enabled':self.enabled,'delivery':'durable_outbox_bounded_retry' if self.outbox_enabled else 'best_effort_first_detection',
                'channels':[{'type':c['type'],'configured':self.configured(c['type'])} for c in self.channels]}

    def available(self):
        """Every kind of channel with what it still needs. Names only, never values."""
        active={c['type'] for c in self.channels}
        return [{'type':kind,'enabled':kind in active,'configured':self.configured(kind),'needs':[n for n in names if not self.env.get(n)],
                 'role':'platform' if kind in ONCALL_PLATFORMS else 'phone' if kind=='twilio' else 'chat'} for kind,names in REQUIRED.items()]

    def shared(self):
        # The phone provider only calls the person on duty; it never receives team-wide alerts.
        return [c['type'] for c in self.channels if c['type']!='twilio']

    def held(self,row,event):
        return self.suppressor.check(row,event) if self.suppressor is not None else None

    def plan(self,row,event='detected'):
        from .outbox import entry
        if not self.enabled or not self.outbox_enabled or self.held(row,event):return []
        return [entry(row,kind,self.revision,event) for kind in self.shared()]

    def text(self,kind,row):
        template=self.templates().get(kind)
        return render(template,row) if template else message(row)

    def email(self,recipient,text,subject):
        host=self.env.get('SMTP_HOST','');sender=self.env.get('SMTP_FROM','')
        user=self.env.get('SMTP_USERNAME','');password=self.env.get('SMTP_PASSWORD','')
        if not host or any(c.isspace() for c in host) or not EMAIL.fullmatch(sender) or not EMAIL.fullmatch(recipient) or not user or not password:raise DeliveryRejected()
        mail=EmailMessage();mail['From']=sender;mail['To']=recipient;mail['Subject']=subject;mail.set_content(text)
        with self.smtp(host,int(self.env.get('SMTP_PORT','465')),timeout=10,context=ssl.create_default_context()) as client:
            client.login(user,password);client.send_message(mail)

    def telegram(self,chat,text):
        token=self.env.get('TELEGRAM_BOT_TOKEN','')
        if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'-?[0-9]{1,20}',str(chat)):raise DeliveryRejected()
        self.post('https://api.telegram.org/bot'+token+'/sendMessage',{'chat_id':str(chat),'text':text,'link_preview_options':{'is_disabled':True}})

    def call(self,number,row):
        sid,token,sender=(self.env.get(k,'') for k in REQUIRED['twilio'])
        if not re.fullmatch(r'AC[0-9a-f]{32}',sid) or not token or not PHONE.fullmatch(sender) or not PHONE.fullmatch(number):raise DeliveryRejected()
        # Spoken words come from fixed text and a validated workload name, so an alert cannot inject call instructions.
        name=re.sub(r'[^A-Za-z0-9 ]',' ',workload_name(row).partition('/')[2])[:60]
        speech=(f'Có sự cố nghiêm trọng ở dịch vụ {name}. Hãy mở AIOps để nhận xử lý.','vi-VN') if settings.default_language=='vi' else \
               (f'Critical incident in service {name}. Open AIOps to acknowledge it.','en-US')
        twiml=f'<Response><Say language="{speech[1]}" loop="2">{speech[0]}</Say></Response>'
        body=urlencode({'To':number,'From':sender,'Twiml':twiml}).encode()
        self._provider('twilio')(f'https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json',body,
                                 {'Content-Type':'application/x-www-form-urlencoded','Authorization':'Basic '+base64.b64encode(f'{sid}:{token}'.encode()).decode()})

    def _provider(self,kind):
        return self.providers.get(kind,provider_post)

    def platform(self,kind,row):
        """On-call platforms own rotation and acknowledgement; they get one event per incident and one when it is over."""
        resolved,summary=row.get('event')=='resolved',self.text(kind,row)
        title=f"{row.get('severity','warning')}: {workload_name(row)} ({row.get('namespace','')}) {', '.join(row.get('signals') or [])}"[:250]
        if kind=='pagerduty':
            key=self.env.get('PAGERDUTY_ROUTING_KEY','')
            if not re.fullmatch(r'[A-Za-z0-9]{32}',key):raise DeliveryRejected()
            event={'routing_key':key,'event_action':'resolve' if resolved else 'trigger','dedup_key':row['id']}
            if not resolved:
                event['payload']={'summary':title,'source':'aiops/'+str(row.get('cluster_id','')),'severity':'critical' if row.get('severity')=='critical' else 'warning',
                                  'custom_details':{'message':summary}}
                if incident_link(row):event['links']=[{'href':incident_link(row),'text':'AIOps'}]
            self._provider(kind)('https://events.pagerduty.com/v2/enqueue',event,{})
        elif kind=='incidentio':
            url,token=self.env.get('INCIDENTIO_ALERT_URL',''),self.env.get('INCIDENTIO_ALERT_TOKEN','')
            if not re.fullmatch(r'https://api\.incident\.io/v2/alert_events/http/[A-Za-z0-9]{10,64}',url) or not token:raise DeliveryRejected()
            self._provider(kind)(url,{'title':title,'description':summary,'deduplication_key':row['id'],'status':'resolved' if resolved else 'firing',
                                      'metadata':{'severity':row.get('severity'),'namespace':row.get('namespace')}},{'Authorization':'Bearer '+token})
        else:
            url,user,password=(self.env.get(k,'') for k in REQUIRED['servicenow'])
            if not re.fullmatch(r'https://[a-z0-9-]{1,63}\.service-now\.com',url.rstrip('/')) or not user or not password:raise DeliveryRejected()
            if resolved:return  # Records are closed by the team in ServiceNow; closing codes differ between companies.
            self._provider(kind)(url.rstrip('/')+'/api/now/table/incident',{'short_description':title,'description':summary,'correlation_id':row['id'],
                                 'urgency':'1' if row.get('severity')=='critical' else '2'},{'Authorization':'Basic '+base64.b64encode(f'{user}:{password}'.encode()).decode()})

    def deliver(self,kind,row,text=None):
        """One delivery. kind is a channel, or page:<telegram|email|phone>:<username>."""
        if kind.startswith('page:'):
            _,how,username=kind.split(':',2)
            contact=self.contacts(username) or {}
            if how=='telegram':return self.telegram(contact.get('telegram_chat_id',''),message(row))
            if how=='email':return self.email(contact.get('email',''),message(row),'AIOps is paging you')
            if how=='phone':return self.call(contact.get('phone',''),row)
            raise DeliveryRejected()
        if kind in ONCALL_PLATFORMS and text is None:return self.platform(kind,row)
        text=text or self.text(kind,row)
        if kind=='telegram':self.telegram(self.env.get('TELEGRAM_CHAT_ID',''),text)
        elif kind=='email':self.email(self.env.get('ALERT_EMAIL_TO',''),text,'AIOps incident alert')
        elif kind=='viber':
            token,receiver=(self.env.get(k,'') for k in REQUIRED['viber'])
            if not token or not receiver:raise DeliveryRejected()
            self._provider(kind)('https://chatapi.viber.com/pa/send_message',{'receiver':receiver,'type':'text','sender':{'name':'AIOps'},'text':text},{'X-Viber-Auth-Token':token})
        elif kind in WEBHOOKS:
            url=self.webhook_url(kind)
            if not url:raise DeliveryRejected()
            if kind=='slack':
                self.slack(url,{'text':'AIOps incident','blocks':[{'type':'section','text':{'type':'plain_text','text':text}}],'unfurl_links':False,'unfurl_media':False})
            elif kind=='teams':self.teams(url,teams_card(row,text))
            elif kind=='lark':self._provider(kind)(url,{'msg_type':'text','content':{'text':text}},{})
            elif kind=='discord':self._provider(kind)(url,{'content':text[:1900],'allowed_mentions':{'parse':[]}},{})
            else:
                body=json.dumps({'event':row.get('event','detected'),'text':text,'incident':{k:row.get(k) for k in ('id','cluster_id','namespace','pod','severity','signals')}}).encode()
                key=self.env.get('ALERT_WEBHOOK_SECRET','')
                self._provider(kind)(url,body,{'X-AIOps-Signature':'sha256='+hmac.new(key.encode(),body,hashlib.sha256).hexdigest()} if key else {})
        else:raise DeliveryRejected()

    def attempt(self,kind,row,detailed=False,text=None):
        try:
            self.deliver(kind,row,text)
            return {'channel':kind,'status':'sent'}
        except DeliveryRetryable as error:
            return {'channel':kind,'status':'retryable','retry_after':error.retry_after} if detailed else {'channel':kind,'status':'failed'}
        except DeliveryRejected:
            return {'channel':kind,'status':'failed'}
        except Exception:
            # Tokens, recipients, SMTP credentials and transport errors never reach logs/audit.
            return {'channel':kind,'status':'unknown' if detailed else 'failed'}

    def send(self,row,only=None,detailed=False):
        if not self.enabled:return []
        if only is not None:return [self.attempt(only,row,detailed)] if only.startswith('page:') or only in {c['type'] for c in self.channels} else []
        return [] if self.held(row,row.get('event','detected')) else [self.attempt(kind,row,detailed) for kind in self.shared()]

    def broadcast(self,text,only=None):
        """A message that belongs to no incident, such as the daily report. On-call platforms are left out."""
        if not self.enabled:return []
        return [self.attempt(kind,{'id':'','event':'report'},text=text) for kind in self.shared() if kind not in ONCALL_PLATFORMS and only in (None,kind)]


@lru_cache
def get_notifier():
    from .deps import get_documents
    from .noise import Suppressor
    documents=get_documents()
    return Notifier(json.loads(settings.notification_channels),settings.notifications_enabled,outbox_enabled=settings.notification_outbox_enabled,
                    revision=settings.notification_config_revision,contacts=lambda name:documents.get('contact',name),
                    templates=lambda:documents.get('settings','templates',{}),suppressor=Suppressor(documents))
