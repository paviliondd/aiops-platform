"""Durable alert admission and one-attempt leases. No raw evidence or credentials.

Only explicit provider throttling can be retried. Lost/ambiguous sends become unknown,
including leases left by a crashed worker: never repeat an unconfirmed external send.
"""
import copy
import json
import threading
import uuid
from datetime import datetime,timedelta,timezone
from . import db
from aiops_scrubber import scrub_text


def clock():return datetime.now(timezone.utc)


def entry(incident,channel,revision,event='detected',key=''):
    metadata=json.loads(scrub_text(json.dumps({k:incident.get(k) for k in ('id','cluster_id','namespace','pod','severity','signals')})))
    # Rule titles are fixed text from this repository, so they are safe to show in a chat channel.
    titles=((incident.get('diagnosis') or {}).get('findings') or [{}])[0].get('title')
    if titles:metadata['diagnosis']=titles
    if incident.get('workload'):metadata['workload']=incident['workload']['kind']+'/'+incident['workload']['name']
    suffix=''
    if event!='detected':
        # Each reopening or escalation is a separate delivery; retries of the same one stay idempotent.
        metadata['event']=event;suffix=':'+event+':'+str(incident.get('reopened_count',0))+(':'+key if key else '')
    return {'id':str(uuid.uuid5(uuid.NAMESPACE_URL,incident['id']+':'+channel+':'+revision+suffix)),
            'incident_id':incident['id'],'channel':channel,'revision':revision,'metadata':metadata}


class MemoryOutbox:
    def __init__(self,lock=None):self.rows={};self.lock=lock or threading.RLock()
    def insert(self,items):
        with self.lock:
            prepared=[{**copy.deepcopy(item),'state':'pending','attempts':0,'next_at':clock(),'lease_until':None} for item in items]
            for item in prepared:self.rows.setdefault(item['id'],item)
    def expire(self,at):
        with self.lock:
            expired=[]
            for row in self.rows.values():
                if row['state']=='sending' and row['lease_until']<=at:row['state']='unknown';expired.append(copy.deepcopy(row))
            return expired
    def claim(self,at):
        with self.lock:
            for row in self.rows.values():
                if row['state']=='pending' and row['next_at']<=at:
                    row.update(state='sending',attempts=row['attempts']+1,lease_until=at+timedelta(seconds=240));return copy.deepcopy(row)
    def finish(self,row,state,next_at):
        with self.lock:
            current=self.rows[row['id']]
            if current['state']=='sending' and current['attempts']==row['attempts']:
                current.update(state=state,next_at=next_at);return True
            return False
    def counts(self):
        with self.lock:return {s:sum(r['state']==s for r in self.rows.values()) for s in ('pending','sending','sent','failed','unknown','canceled')}


class PostgresOutbox:
    def __init__(self,url):self.url=url
    def conn(self):db.ensure_schema(self.url);return db.connect(self.url)
    def insert(self,items,conn):
        for item in items:
            conn.execute("INSERT INTO notification_outbox(id,incident_id,document,state,attempts,next_at) VALUES(%s,%s,%s::jsonb,'pending',0,now()) ON CONFLICT DO NOTHING",(item['id'],item['incident_id'],json.dumps(item)))
    @staticmethod
    def hydrate(row):return {**row['document'],**{k:row[k] for k in ('state','attempts','next_at','lease_until')}}
    def expire(self,at):
        with self.conn() as c:return [self.hydrate(r) for r in c.execute("UPDATE notification_outbox SET state='unknown' WHERE state='sending' AND lease_until<=%s RETURNING *",(at,)).fetchall()]
    def claim(self,at):
        with self.conn() as c:
            row=c.execute("""WITH candidate AS (SELECT id FROM notification_outbox WHERE state='pending' AND next_at<=%s
                ORDER BY next_at,id FOR UPDATE SKIP LOCKED LIMIT 1)
                UPDATE notification_outbox SET state='sending',attempts=attempts+1,lease_until=%s
                WHERE id IN (SELECT id FROM candidate) RETURNING *""",(at,at+timedelta(seconds=240))).fetchone()
            return self.hydrate(row) if row else None
    def finish(self,row,state,next_at):
        with self.conn() as c:return bool(c.execute("UPDATE notification_outbox SET state=%s,next_at=%s WHERE id=%s AND state='sending' AND attempts=%s RETURNING id",(state,next_at,row['id'],row['attempts'])).fetchone())
    def counts(self):
        with self.conn() as c:return {r['state']:r['count'] for r in c.execute('SELECT state,count(*) FROM notification_outbox GROUP BY state').fetchall()}


def drain(store,notifier,audit,actor='notification-worker',at=None):
    if not notifier.enabled or not notifier.outbox_enabled:return
    at=at or clock();queue=store.outbox
    for expired in queue.expire(at):audit.record(actor,'notification.unknown',expired['incident_id'],{'channel':expired['channel'],'reason':'expired_delivery_lease'})
    for _ in range(20):
        row=queue.claim(at)
        if row is None:break
        if row['revision']!=notifier.revision or not (row['channel'].startswith('page:') or row['channel'] in {c['type'] for c in notifier.channels}):
            state='canceled';delay=0
        else:
            audit.record(actor,'notification.delivery_started',row['incident_id'],{'channel':row['channel'],'attempt':row['attempts']})
            result=notifier.send(row['metadata'],only=row['channel'],detailed=True)[0]
            status=result['status'];delay=max(5,result.get('retry_after',5))
            state='pending' if status=='retryable' and row['attempts']<3 and delay<=86400 else ('failed' if status=='retryable' else status)
        saved=queue.finish(row,state,at+timedelta(seconds=min(delay,86400)))
        audit.record(actor,'notification.'+(state if saved else 'late_result'),row['incident_id'],{'channel':row['channel'],'attempt':row['attempts']})
