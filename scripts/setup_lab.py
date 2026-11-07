"""Set up only the dedicated kind lab. Never selects the user's current context."""
import base64
import json
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
LOCAL=ROOT/'.local';LOCAL.mkdir(exist_ok=True);LOCAL.chmod(0o700)
ARGS=['kubectl','--kubeconfig',str(LOCAL/'kind-config'),'--context','kind-aiops-phase2']
def kube(*args):
    p=subprocess.run([*ARGS,*args],capture_output=True,text=True,check=True)
    return p.stdout
# Kubeconfig contains a test cluster administrator certificate: never print it.
kube('create','namespace','aiops-lab','--dry-run=client','-o','yaml')
for path in ('namespace-reader.yaml','lab-executor.yaml','lab-workloads.yaml'):
    if path=='namespace-reader.yaml':
        p=subprocess.run([*ARGS,'create','namespace','aiops-lab'],capture_output=True)
        if p.returncode and b'AlreadyExists' not in p.stderr: raise RuntimeError('Lab namespace creation failed')
    kube('apply','-f',str(ROOT/'deploy/k8s-rbac'/path))
cfg=json.loads(kube('config','view','--raw','-o','json'))
ca=base64.b64decode(cfg['clusters'][0]['cluster']['certificate-authority-data'])
(LOCAL/'ca.crt').write_bytes(ca)
for account,filename in [('aiops-reader','reader-token'),('aiops-executor','writer-token')]:
    token=kube('-n','aiops-lab','create','token',account,'--duration=10m')
    p=LOCAL/filename;p.write_text(token.strip());p.chmod(0o600)
registry=[{'id':'lab','display_name':'Dedicated kind lab','environment':'dev','server':cfg['clusters'][0]['cluster']['server'],
           'sandbox_proxy':'http://aiops-lab-proxy:3128','sandbox_server':'https://aiops-phase2-control-plane:6443','ca_file':str(LOCAL/'ca.crt'),
           'token_file':str(LOCAL/'reader-token'),'write_token_file':str(LOCAL/'writer-token'),
           'namespaces':['aiops-lab'],'subjects':['lab-operator','lab-approver']}]
p=LOCAL/'clusters.json';p.write_text(json.dumps(registry));p.chmod(0o600)
checks={}
for verb,res,expected in [('get','pods',True),('get','pods/log',True),('get','secrets',False),('patch','deployments',False),('delete','namespaces',False)]:
    result=subprocess.run([*ARGS,'auth','can-i',verb,res,'-n','aiops-lab','--as=system:serviceaccount:aiops-lab:aiops-reader'],capture_output=True,text=True)
    allowed=result.stdout.strip()=='yes';checks[f'{verb} {res}']={'expected_allowed':expected,'actual_allowed':allowed,'passed':allowed==expected}
assert all(c['passed'] for c in checks.values()),checks
print(json.dumps({'cluster':'aiops-phase2','namespace':'aiops-lab','rbac_checks':checks,'credentials':'short-lived files under ignored .local; refresh after 10 minutes'}))
