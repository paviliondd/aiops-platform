"""Opt-in incident alerts; fixed Telegram origin, verified SMTP TLS, no raw evidence.

Best-effort delivery on first detection only. No on-call escalation or auto-approval.
"""
import json
import os
import re
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage
from functools import lru_cache
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, HTTPRedirectHandler, HTTPSHandler, ProxyHandler
from urllib.error import HTTPError

from aiops_scrubber import scrub_text
from .config import settings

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
}

class DeliveryRejected(Exception):pass

class DeliveryRetryable(Exception):
    def __init__(self,retry_after=5):self.retry_after=retry_after if type(retry_after) is int else 5


def message(row):
    # No log/manifest/RCA contents or attacker-controlled hyperlinks.
    heading = {'reopened': 'AIOps incident reopened', 'escalated': 'AIOps incident not acknowledged'}.get(row.get('event'), 'AIOps incident')
    lines = [heading, *(f'{key}: {row.get(key, "unknown")}' for key in ('id','cluster_id','namespace','pod','severity','signals'))]
    if row.get('workload'):
        name = row['workload']
        lines.append('workload: ' + (name if isinstance(name, str) else name['kind'] + '/' + name['name']))
    title = row.get('diagnosis') or {}
    if 'findings' in title:
        title = (title['findings'] or [{}])[0].get('title', {})
    if title.get(settings.default_language):
        lines.append('diagnosis: ' + title[settings.default_language])
    origin = urlsplit(settings.public_url)
    if origin.scheme == 'https' and origin.hostname and re.fullmatch(r'[a-zA-Z0-9-]{1,64}', str(row.get('id'))):
        lines.append(f'https://{origin.netloc}/incidents?incident={row["id"]}')
    return scrub_text('\n'.join(lines))[:3000]


def json_post(url, payload):
    req=Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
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


def webhook_post(url, payload, accepted):
    try:
        with json_post(url, payload) as response:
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


def teams_card(row):
    return {
        'type': 'message',
        'attachments': [{
            'contentType': 'application/vnd.microsoft.card.adaptive',
            'content': {
                '$schema': 'http://adaptivecards.io/schemas/adaptive-card.json',
                'type': 'AdaptiveCard',
                'version': '1.2',
                'body': [{'type': 'TextBlock', 'text': message(row), 'wrap': True}],
            },
        }],
    }


class Notifier:
    def __init__(self, channels, enabled=False, env=None, post=telegram_post, smtp=smtplib.SMTP_SSL,outbox_enabled=False,revision='initial',slack=slack_post,teams=teams_post):
        self.channels,self.enabled,self.env,self.post,self.smtp=channels,enabled,os.environ if env is None else env,post,smtp
        self.slack=slack
        self.teams=teams
        self.outbox_enabled,self.revision=outbox_enabled,revision
        if not isinstance(channels,list) or len(channels)>4:raise ValueError('invalid_notification_configuration')
        for ch in channels:
            if not isinstance(ch,dict) or ch.get('type') not in ('telegram','email','slack','teams') or set(ch)-{'type'}:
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

    def status(self):
        required={'telegram':('TELEGRAM_BOT_TOKEN','TELEGRAM_CHAT_ID'),
                  'email':('SMTP_HOST','SMTP_FROM','ALERT_EMAIL_TO','SMTP_USERNAME','SMTP_PASSWORD')}
        return {'enabled':self.enabled,'delivery':'durable_outbox_bounded_retry' if self.outbox_enabled else 'best_effort_first_detection',
                'channels':[{'type':c['type'],'configured':(
                    bool(self.webhook_url(c['type'])) if c['type'] in WEBHOOKS
                    else all(bool(self.env.get(k)) for k in required[c['type']])
                )} for c in self.channels]}

    def plan(self,row,event='detected'):
        from .outbox import entry
        return [entry(row,c['type'],self.revision,event) for c in self.channels] if self.enabled and self.outbox_enabled else []

    def send(self,row,only=None,detailed=False):
        if not self.enabled:return []
        results=[]
        for channel in self.channels:
            kind=channel['type']
            if only is not None and kind!=only:continue
            try:
                if kind=='telegram':
                    token=self.env.get('TELEGRAM_BOT_TOKEN','');chat=self.env.get('TELEGRAM_CHAT_ID','')
                    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'-?[0-9]{1,20}',chat):raise DeliveryRejected()
                    self.post('https://api.telegram.org/bot'+token+'/sendMessage',
                              {'chat_id':chat,'text':message(row),'link_preview_options':{'is_disabled':True}})
                elif kind=='slack':
                    url=self.webhook_url(kind)
                    if not url:raise DeliveryRejected()
                    self.slack(url, {
                        'text':'AIOps incident',
                        'blocks':[{'type':'section','text':{'type':'plain_text','text':message(row)}}],
                        'unfurl_links':False,'unfurl_media':False,
                    })
                elif kind=='teams':
                    url=self.webhook_url(kind)
                    if not url:raise DeliveryRejected()
                    self.teams(url, teams_card(row))
                else:
                    host=self.env.get('SMTP_HOST','');sender=self.env.get('SMTP_FROM','');recipient=self.env.get('ALERT_EMAIL_TO','')
                    user=self.env.get('SMTP_USERNAME','');password=self.env.get('SMTP_PASSWORD','')
                    if not host or any(c.isspace() for c in host) or not EMAIL.fullmatch(sender) or not EMAIL.fullmatch(recipient) or not user or not password:raise DeliveryRejected()
                    mail=EmailMessage();mail['From']=sender;mail['To']=recipient;mail['Subject']='AIOps incident alert';mail.set_content(message(row))
                    with self.smtp(host,int(self.env.get('SMTP_PORT','465')),timeout=10,context=ssl.create_default_context()) as client:
                        client.login(user,password);client.send_message(mail)
                results.append({'channel':kind,'status':'sent'})
            except DeliveryRetryable as error:
                results.append({'channel':kind,'status':'retryable','retry_after':error.retry_after} if detailed else {'channel':kind,'status':'failed'})
            except DeliveryRejected:
                results.append({'channel':kind,'status':'failed'})
            except Exception:
                # Tokens, recipients, SMTP credentials and transport errors never reach logs/audit.
                results.append({'channel':kind,'status':'unknown' if detailed else 'failed'})
        return results


@lru_cache
def get_notifier():
    return Notifier(json.loads(settings.notification_channels),settings.notifications_enabled,outbox_enabled=settings.notification_outbox_enabled,revision=settings.notification_config_revision)
