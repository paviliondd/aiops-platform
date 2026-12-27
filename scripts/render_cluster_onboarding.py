"""Render namespace-scoped onboarding files. Does not contact or mutate a cluster."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

LABEL = re.compile(r'^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$')
PROTECTED = {'kube-system','kube-public','kube-node-lease'}


# Service map, autoscaler limits, usage and certificate expiry. A cluster without one of these APIs still works.
OPTIONAL_READS=(('','services'),('networking.k8s.io','ingresses'),('autoscaling','horizontalpodautoscalers'),('metrics.k8s.io','pods'),('cert-manager.io','certificates'))

def render(cluster_id, namespace, server, environment, subjects, workload=None, identity_namespace=None):
    if not LABEL.fullmatch(cluster_id) or not LABEL.fullmatch(namespace) or namespace in PROTECTED:
        raise ValueError('Invalid cluster ID or protected namespace')
    origin = urlsplit(server)
    if origin.scheme != 'https' or not origin.hostname or origin.username or origin.password or origin.path not in ('','/') or origin.query or origin.fragment:
        raise ValueError('API server must be a verified HTTPS origin')
    if environment not in ('dev','staging','production') or len(subjects) > 100 or any(not s or len(s)>200 for s in subjects):
        raise ValueError('Invalid environment or OIDC subjects')
    if workload is not None and not re.fullmatch(r'^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$',workload):
        raise ValueError('Invalid Deployment name')
    identity_namespace = identity_namespace or namespace
    if not LABEL.fullmatch(identity_namespace) or identity_namespace in PROTECTED:
        raise ValueError('Invalid identity namespace')
    items=[]
    def identity(name,rules):
        items.extend([
            {'apiVersion':'v1','kind':'ServiceAccount','metadata':{'name':name,'namespace':identity_namespace},'automountServiceAccountToken':False},
            {'apiVersion':'rbac.authorization.k8s.io/v1','kind':'Role','metadata':{'name':name,'namespace':namespace},'rules':rules},
            {'apiVersion':'rbac.authorization.k8s.io/v1','kind':'RoleBinding','metadata':{'name':name,'namespace':namespace},
             'subjects':[{'kind':'ServiceAccount','name':name,'namespace':identity_namespace}],
             'roleRef':{'apiGroup':'rbac.authorization.k8s.io','kind':'Role','name':name}}])
    identity('aiops-reader',[
        {'apiGroups':[''],'resources':['pods','pods/log','events'],'verbs':['get','list','watch']},
        {'apiGroups':['apps'],'resources':['deployments','statefulsets','daemonsets','replicasets'],'verbs':['get','list','watch']},
        *({'apiGroups':[group],'resources':[resource],'verbs':['list']} for group,resource in OPTIONAL_READS)])
    if workload:
        identity('aiops-executor',[
            {'apiGroups':['apps'],'resources':['deployments'],'resourceNames':[workload],'verbs':['get','patch']},
            {'apiGroups':['apps'],'resources':['deployments/scale'],'resourceNames':[workload],'verbs':['get','update','patch']}])
    entry={'id':cluster_id,'display_name':cluster_id,'environment':environment,'server':server,
           'ca_file':f'/run/aiops/{cluster_id}/ca.crt','token_file':f'/run/aiops/{cluster_id}/reader-token',
           'namespaces':[namespace],'subjects':subjects}
    return {'apiVersion':'v1','kind':'List','items':items}, entry


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cluster-id',required=True);p.add_argument('--namespace',required=True)
    p.add_argument('--server',required=True);p.add_argument('--environment',required=True,choices=['dev','staging','production'])
    p.add_argument('--subject',action='append',default=[]);p.add_argument('--executor-deployment');p.add_argument('--identity-namespace')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    try: manifest,entry=render(args.cluster_id,args.namespace,args.server,args.environment,args.subject,args.executor_deployment,args.identity_namespace)
    except ValueError as e:p.error(str(e))
    if any((args.output/name).exists() for name in ('rbac.json','registry-entry.json')):
        p.error('Output already exists; use a new directory to preserve customized configuration')
    args.output.mkdir(parents=True,exist_ok=True)
    for name,value in [('rbac.json',manifest),('registry-entry.json',entry)]:
        target=args.output/name
        # Refuse replacement; registry/config may have been customized after first render.
        with target.open('x') as f:json.dump(value,f,indent=2);f.write('\n')
    print('Rendered RBAC and read-only registry template. Nothing applied; no credentials generated.')
    if args.executor_deployment:print('Executor RBAC included for one named Deployment; registry stays read-only until separately configured.')

if __name__=='__main__':main()
