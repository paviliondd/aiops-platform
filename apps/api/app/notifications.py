"""Opt-in incident alerts; fixed Telegram origin, verified SMTP TLS, no raw evidence.

Best-effort delivery on first detection only. No on-call escalation or auto-approval.
"""
import json
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from functools import lru_cache
from urllib.request import Request, HTTPRedirectHandler
from urllib.error import HTTPError

from aiops_scrubber import scrub_text
from .config import settings

EMAIL = re.compile(r'^[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[^\s@<>\r\n]+$')

class DeliveryRejected(Exception):pass

class DeliveryRetryable(Exception):
    def __init__(self,retry_after=5):self.retry_after=retry_after if type(retry_after) is int else 5


def message(row):
    # No log/manifest/RCA contents or attacker-controlled hyperlinks.
    return scrub_text('AIOps incident\n' + '\n'.join(f'{key}: {row.get(key, "unknown")}'
                     for key in ('id','cluster_id','namespace','pod','severity','signals')))[:3000]


def telegram_post(url, payload):
    req=Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
    # urllib does not emit the bot-token URL to HTTP request logs. Never expose exception text.
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    from urllib.request import build_opener,HTTPSHandler,ProxyHandler
    try:
        with build_opener(ProxyHandler({}),NoRedirect(),HTTPSHandler(context=ssl.create_default_context())).open(req,timeout=10) as response:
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


class Notifier:
    def __init__(self, channels, enabled=False, env=None, post=telegram_post, smtp=smtplib.SMTP_SSL,outbox_enabled=False,revision='initial'):
        self.channels,self.enabled,self.env,self.post,self.smtp=channels,enabled,os.environ if env is None else env,post,smtp
        self.outbox_enabled,self.revision=outbox_enabled,revision
        if not isinstance(channels,list) or len(channels)>2:raise ValueError('invalid_notification_configuration')
        for ch in channels:
            if not isinstance(ch,dict) or ch.get('type') not in ('telegram','email') or set(ch)-{'type'}:
                raise ValueError('invalid_notification_configuration')
        if len({x['type'] for x in channels})!=len(channels):raise ValueError('duplicate_notification_channel')

    def status(self):
        required={'telegram':('TELEGRAM_BOT_TOKEN','TELEGRAM_CHAT_ID'),
                  'email':('SMTP_HOST','SMTP_FROM','ALERT_EMAIL_TO','SMTP_USERNAME','SMTP_PASSWORD')}
        return {'enabled':self.enabled,'delivery':'durable_outbox_bounded_retry' if self.outbox_enabled else 'best_effort_first_detection',
                'channels':[{'type':c['type'],'configured':all(bool(self.env.get(k)) for k in required[c['type']])} for c in self.channels]}

    def plan(self,row):
        from .outbox import entry
        return [entry(row,c['type'],self.revision) for c in self.channels] if self.enabled and self.outbox_enabled else []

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
