"""Real Temporal timer + TLS Prometheus + approved resource rollback, localhost kind only."""
import asyncio
import copy
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.request import urlopen

from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from temporalio.client import Client

from aiops_actions import content_hash
from app.auth import User
from app.clusters import Registry,KubeReader
from app.execution import ExecutionService,PostgresExecutionStore
from app.approvals import ApprovalService,PostgresApprovalStore
from app.audit import AuditService,PostgresAuditStore
from app.policy import PolicyClient
from app.temporal_worker import ExecuteWorkflow
from app.watchdog import prometheus_values,validate_rollback,verify_execution
from verify_chaos_lab import validate_scope

ROOT=Path(__file__).resolve().parents[1]

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def run(args,**kwargs):return subprocess.run(args,check=True,capture_output=True,**kwargs)

async def main():
    nonce=uuid.uuid4().hex[:8];folder=ROOT/'.local'/('prometheus-verification-'+nonce);folder.mkdir(mode=0o700)
    text=folder/'text';text.mkdir(mode=0o755)
    k=['kubectl','--kubeconfig',str(ROOT/'.local/kind-config'),'--context','kind-aiops-phase2','-n','aiops-lab']
    origin=json.loads(subprocess.check_output(k+['config','view','--minify','-o','json']))['clusters'][0]['cluster']['server']
    original=Registry((ROOT/'.local/clusters.json').read_text()).get('lab');validate_scope(origin,original)
    reader=KubeReader(original);before=reader.workload('aiops-lab','Deployment','web');baseline=copy.deepcopy(before['spec']['template'])
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'localhost')])
    import ipaddress
    cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(datetime.now(timezone.utc)-timedelta(minutes=1)).not_valid_after(datetime.now(timezone.utc)+timedelta(days=1))
          .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'),x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False)
          .add_extension(x509.BasicConstraints(ca=True,path_length=None),True)
          .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(key,hashes.SHA256()))
    (folder/'server.key').write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()));(folder/'server.key').chmod(0o600)
    (folder/'server.crt').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder/'web.json').write_text(json.dumps({'tls_server_config':{'cert_file':'/lab/server.crt','key_file':'/lab/server.key'}}))
    exporter='aiops-prom-exporter-'+nonce;prom='aiops-prometheus-'+nonce;network='aiops-prom-net-'+nonce
    (folder/'prometheus.json').write_text(json.dumps({'global':{'scrape_interval':'2s','evaluation_interval':'2s'},'scrape_configs':[{'job_name':'lab-http-probe','static_configs':[{'targets':[exporter+':8000']}]}]}))
    (text/'exporter.py').write_text('''from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  if self.path!='/metrics':self.send_error(404);return
  body=Path('/text/metrics').read_bytes();self.send_response(200);self.send_header('Content-Type','text/plain; version=0.0.4');self.end_headers();self.wfile.write(body)
 def log_message(self,*args):pass
HTTPServer(('0.0.0.0',8000),Handler).serve_forever()
''')
    stop=threading.Event();probe_port=port();prom_port=port();forward=None;worker=None;handle=None
    counters={'ok':0,'error':0};bounds=[.01,.05,.1,.5,1.,5.,float('inf')];buckets=[0]*len(bounds);total=0.
    def sample():
        nonlocal total
        while not stop.is_set():
            start=time.monotonic();outcome='error'
            try:
                with urlopen(f'http://127.0.0.1:{probe_port}/',timeout=1) as response:
                    if response.status==200:outcome='ok'
            except Exception:pass
            elapsed=time.monotonic()-start;counters[outcome]+=1;total+=elapsed
            for i,bound in enumerate(bounds):
                if elapsed<=bound:buckets[i]+=1
            lines=['# TYPE aiops_lab_http_requests_total counter']+[f'aiops_lab_http_requests_total{{outcome="{name}"}} {value}' for name,value in counters.items()]
            lines+=['# TYPE aiops_lab_http_request_seconds histogram']+[f'aiops_lab_http_request_seconds_bucket{{le="{bound if bound!=float("inf") else "+Inf"}"}} {buckets[i]}' for i,bound in enumerate(bounds)]
            lines += [f'aiops_lab_http_request_seconds_sum {total}',f'aiops_lab_http_request_seconds_count {sum(counters.values())}']
            temporary=text/'next';temporary.write_text('\n'.join(lines)+'\n');temporary.replace(text/'metrics')
            stop.wait(1)
    sampler=threading.Thread(target=sample,daemon=True);sampler.start()
    prom_url=f'https://127.0.0.1:{prom_port}'
    error_query='sum(rate(aiops_lab_http_requests_total{outcome="error"}[20s])) / clamp_min(sum(rate(aiops_lab_http_requests_total[20s])),0.001)'
    latency_query='histogram_quantile(0.95,sum(rate(aiops_lab_http_request_seconds_bucket[20s])) by(le))'
    cfg=original.model_copy(update={'prometheus_url':prom_url,'prometheus_ca_file':str(folder/'server.crt'),'error_rate_query':error_query,'latency_query':latency_query,'max_error_rate':.05,'max_latency_seconds':1.0})
    registry=Registry(json.dumps([cfg.model_dump(mode='json')]));url='postgresql://aiops:aiops_dev_only@localhost:5432/aiops'
    audit=AuditService(PostgresAuditStore(url));approvals=ApprovalService(PostgresApprovalStore(url),audit,PolicyClient('http://localhost:8181').evaluate)
    service=ExecutionService(approvals,registry,PostgresExecutionStore(url),audit)
    op=User('lab-operator','lab-operator',None,['operator'],'operator');ap=User('lab-approver','lab-approver',None,['approver'],'approver')
    container=baseline['spec']['containers'][0]['name']
    def patch(request,limit):return {'type':'patch_resource','kind':'Deployment','namespace':'aiops-lab','name':'web','patch':{'spec':{'template':{'spec':{'containers':[{'name':container,'resources':{'requests':{'memory':request},'limits':{'memory':limit}}}]}}}}}
    def approve(action):
        a=service.propose('lab',action,op);approvals.approve(a.id,user=ap.username,role=ap.role);return a
    def settle():run(k+['rollout','status','deployment/web','--timeout=120s'])
    result={}
    try:
        run(['docker','network','create','--internal',network])
        run(['docker','run','-d','--name',exporter,'--network',network,'--read-only','--user','65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges','--memory=64m','--pids-limit=64','-v',str(text)+':/text:ro','python:3.12-alpine','python','/text/exporter.py'])
        run(['docker','run','-d','--name',prom,'--network','bridge','--read-only','--user',f'{os.getuid()}:{os.getgid()}','--cap-drop=ALL','--security-opt=no-new-privileges','--memory=512m','--pids-limit=128','--tmpfs','/tmp:rw,nosuid,nodev,size=128m,mode=1777','-p',f'127.0.0.1:{prom_port}:9090','-v',str(folder)+':/lab:ro','prom/prometheus:v3.16.0','--config.file=/lab/prometheus.json','--web.config.file=/lab/web.json','--storage.tsdb.path=/tmp/data'])
        run(['docker','network','connect',network,prom])
        forward=subprocess.Popen(k+['port-forward','deployment/web',f'{probe_port}:80','--address=127.0.0.1'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        fixture=approve(patch('32Mi','128Mi'));assert service.execute(fixture.id,fixture.action_hash,ap)['state']=='succeeded';settle()
        # Rebind to a ready baseline Pod after the fixture resource rollout.
        forward.terminate();forward.wait(timeout=5)
        forward=subprocess.Popen(k+['port-forward','deployment/web',f'{probe_port}:80','--address=127.0.0.1'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(40):
            metrics=prometheus_values(cfg,'aiops-lab','web')
            if metrics['status']=='available' and metrics['error_rate']<=.05 and metrics['latency_seconds']<=1:break
            await asyncio.sleep(2)
        else:raise RuntimeError('TLS Prometheus probe metrics not healthy')
        result['initial_metrics']=metrics
        queue='aiops-verify-'+nonce
        env={**os.environ,'K8S_CLUSTERS':json.dumps([cfg.model_dump(mode='json')]),'DATABASE_URL':url,'EXECUTION_TASK_QUEUE':queue,'NOTIFICATIONS_ENABLED':'false','LLM_PROVIDERS':'[]',
             'PYTHONPATH':os.pathsep.join(str(ROOT/x) for x in ('apps/api','packages/actions-schema','packages/scrubber','workers/sandbox-runner'))}
        worker=subprocess.Popen([sys.executable,'-m','app.temporal_worker'],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        client=await Client.connect('localhost:7233')
        primary=approve(patch('1Mi','1Mi'))
        started=time.monotonic()
        handle=await client.start_workflow(ExecuteWorkflow.run,{'approval_id':primary.id,'expected_hash':primary.action_hash,'actor':asdict(ap)},id='execution-'+primary.id,task_queue=queue)
        for _ in range(120):
            if worker.poll() is not None:raise RuntimeError('Lab Temporal worker exited')
            row=service.store.get(primary.id)
            if row and row['state'] in ('succeeded','failed','unknown'):break
            await asyncio.sleep(.5)
        assert row and row['state']=='succeeded'
        inverse=approve(patch('32Mi','128Mi'))
        validate_rollback(service,primary.id,inverse.id,ap,inverse.action_hash)
        await handle.signal(ExecuteWorkflow.attach_rollback,{'approval_id':inverse.id,'expected_hash':inverse.action_hash,'actor':asdict(ap)})
        attached=await handle.query(ExecuteWorkflow.rollback_attachment)
        assert attached['expected_hash']==inverse.action_hash
        result['rollback_attached_after_forward']=True
        outcome=await asyncio.wait_for(handle.result(),timeout=240)
        result['workflow_elapsed_seconds']=round(time.monotonic()-started,2)
        assert outcome['recovery']['verdict']=='degraded' and outcome['rollback']['state']=='succeeded'
        settle()
        # Old probe Pod may be replaced; create a fresh read-only HTTP port-forward.
        if forward.poll() is None:forward.terminate();forward.wait(timeout=5)
        forward=subprocess.Popen(k+['port-forward','deployment/web',f'{probe_port}:80','--address=127.0.0.1'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(30):
            recovered=verify_execution(service,inverse.id)
            if recovered['recovery']['verdict']=='healthy':break
            await asyncio.sleep(2)
        else:raise RuntimeError('Approved inverse not verified healthy')
        result.update({'forward_recovery':outcome['recovery'],'automatic_approved_rollback':'succeeded','inverse_recovery':recovered['recovery'],'durable_rollback_link':service.store.get(primary.id).get('rollback'),'audit_valid':audit.verify().ok,'cluster':'aiops-phase2','scope':'real HTTP probe, real TLS Prometheus and 180s Temporal timer; dedicated lab only'})
        assert result['audit_valid'] and result['durable_rollback_link']['approval_id']==inverse.id
    finally:
        if handle is not None:
            try:await handle.cancel()
            except Exception:pass
        if worker is not None:
            worker.terminate()
            try:worker.wait(timeout=10)
            except subprocess.TimeoutExpired:worker.kill();worker.wait(timeout=5)
        # Explicit fresh approval for cleanup, never repeat an uncertain original write.
        try:
            current=reader.workload('aiops-lab','Deployment','web')
            if current['metadata']['uid']!=before['metadata']['uid']:raise RuntimeError('Lab target replaced')
            if current['spec']['template']!=baseline:
                candidates=[]
                for rs in reader.replicasets('aiops-lab'):
                    if not any(o.get('uid')==before['metadata']['uid'] and o.get('controller') is True for o in rs['metadata'].get('ownerReferences',[])):continue
                    template=copy.deepcopy(rs['spec']['template']);template.get('metadata',{}).get('labels',{}).pop('pod-template-hash',None)
                    if template==baseline:candidates.append(int(rs['metadata']['annotations']['deployment.kubernetes.io/revision']))
                assert len(candidates)==1
                cleanup=approve({'type':'rollout_undo','kind':'Deployment','namespace':'aiops-lab','name':'web','to_revision':candidates[0]})
                assert service.execute(cleanup.id,cleanup.action_hash,ap)['state']=='succeeded';settle()
            result['baseline_restored']=reader.workload('aiops-lab','Deployment','web')['spec']['template']==baseline
        finally:
            stop.set();sampler.join(timeout=3)
            if forward is not None and forward.poll() is None:forward.terminate();forward.wait(timeout=5)
            for name in (prom,exporter):subprocess.run(['docker','rm','-f',name],capture_output=True)
            subprocess.run(['docker','network','rm',network],capture_output=True)
    assert result.get('automatic_approved_rollback')=='succeeded' and result.get('baseline_restored')
    print(json.dumps(result,indent=2))

if __name__=='__main__':asyncio.run(main())
