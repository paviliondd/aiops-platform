import copy
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from app import main
from app.clusters import ClusterError,KubeReader,Registry
from app.explorer import inventory,investigate,workload_view
from app.routes_clusters import get_registry
from .test_clusters import config
from .helpers import bearer,make_token

DEPLOY={'kind':'Deployment','metadata':{'name':'web','namespace':'shop','uid':'dep-1','generation':2,'creationTimestamp':'2026-11-07T00:00:00Z',
        'annotations':{'password':'never-return-this','kubectl.kubernetes.io/last-applied-configuration':'secret-blob'},
        'labels':{'argocd.argoproj.io/instance':'shop','app.kubernetes.io/managed-by':'Helm'}},
        'spec':{'replicas':2,'template':{'spec':{'containers':[{'name':'web','image':'nginx:stable','env':[{'name':'PASSWORD','value':'not-for-client'}],
                  'command':['dangerous-untrusted-content'],'resources':{'requests':{'cpu':'50m','memory':'64Mi'}}}]}}},
        'status':{'observedGeneration':2,'readyReplicas':1}}

def rs(uid='rs-1',revision='2',owner='dep-1'):
    return {'metadata':{'uid':uid,'name':uid,'namespace':'shop','creationTimestamp':'2026-11-07T01:00:00Z',
                        'annotations':{'deployment.kubernetes.io/revision':revision,'password':'never-return-this'},
                        'ownerReferences':[{'controller':True,'uid':owner,'kind':'Deployment'}]},
            'spec':copy.deepcopy(DEPLOY['spec'])}

def pod(uid='pod-1',owner='rs-1',namespace='shop',controller=True):
    return {'metadata':{'uid':uid,'name':uid,'namespace':namespace,'ownerReferences':[{'controller':controller,'uid':owner,'kind':'ReplicaSet'}]},
            'status':{'containerStatuses':[{'ready':False,'restartCount':3,'state':{'waiting':{'reason':'CrashLoopBackOff'}}}]}}

class Reader:
    cfg=SimpleNamespace(id='local')
    def __init__(self):self.sets=[rs(),rs('old','1'),rs('unrelated','99','other')];self.pod_list=[pod(),pod('other','unrelated')]
    def namespace(self,ns):
        if ns!='shop':raise ClusterError('namespace_forbidden',403)
    def name(self,name):KubeReader.name(name)
    def workloads(self,ns,kind):return [copy.deepcopy(DEPLOY)] if kind=='Deployment' else []
    def workload(self,ns,kind,name):return copy.deepcopy(DEPLOY)
    def replicasets(self,ns):return self.sets
    def pods(self,ns):return self.pod_list


def test_inventory_is_bounded_projection_not_a_raw_manifest():
    result=inventory(Reader(),'shop')
    assert not result['partial']
    item=result['items'][0]
    assert item['state']=='needs_attention' and item['ready']==1 and item['desired']==2
    assert item['gitops']==['ArgoCD'] and item['helm_managed']
    body=json.dumps(result)
    assert 'not-for-client' not in body and 'never-return-this' not in body and 'secret-blob' not in body and 'command' not in body

@pytest.mark.parametrize('status,expected', [({},'unknown'),({'observedGeneration':1,'readyReplicas':2},'progressing'),({'observedGeneration':2,'readyReplicas':2},'ready')])
def test_missing_or_stale_data_is_not_healthy(status,expected):
    item=copy.deepcopy(DEPLOY);item['status']=status
    assert workload_view(item,'Deployment')['state']==expected


def test_owner_uid_graph_and_revision_order():
    detail=investigate(Reader(),'shop','Deployment','web')
    assert [r['revision'] for r in detail['revisions']]==[2,1]
    assert {n['uid'] for n in detail['graph']['nodes']}=={'dep-1','rs-1','old','pod-1'}
    assert len(detail['graph']['edges'])==3
    assert 'not-for-client' not in json.dumps(detail)


def test_cross_namespace_and_noncontroller_relations_not_inferred_from_names():
    reader=Reader();reader.pod_list += [pod('cross-ns','rs-1','private'),pod('not-controller','rs-1',controller=False)]
    reader.sets += [{**rs('cross-set','5'), 'metadata':{**rs('cross-set','5')['metadata'],'namespace':'private'}}]
    result=investigate(reader,'shop','Deployment','web')
    assert not {'cross-ns','not-controller','cross-set'} & {n['uid'] for n in result['graph']['nodes']}


def test_collection_access_failure_is_visible_partial_not_empty_healthy():
    class Restricted(Reader):
        def workloads(self,ns,kind):
            if kind=='DaemonSet':raise ClusterError('kubernetes_request_denied',502)
            return super().workloads(ns,kind)
        def replicasets(self,ns):raise ClusterError('kubernetes_request_denied',502)
    result=inventory(Restricted(),'shop')
    assert result['partial'] and result['coverage']['DaemonSet']=='kubernetes_request_denied'
    detail=investigate(Restricted(),'shop','Deployment','web')
    assert detail['partial'] and detail['history_status']=='partial'
    assert len(detail['graph']['nodes'])==1


def test_output_truncation_does_not_create_dangling_edges():
    reader=Reader();reader.pod_list=[pod('pod-'+str(i)) for i in range(300)]
    result=investigate(reader,'shop','Deployment','web')
    ids={n['uid'] for n in result['graph']['nodes']}
    assert len(ids)==200 and result['graph']['omitted_nodes']==103
    assert all(e['from'] in ids and e['to'] in ids for e in result['graph']['edges'])


def test_reader_allowlist_and_pagination(tmp_path):
    cfg=config(tmp_path);calls=[]
    def handle(req):
        calls.append(req)
        if not req.url.params.get('continue'):return httpx.Response(200,json={'items':[DEPLOY],'metadata':{'continue':'page-2'}})
        return httpx.Response(200,json={'items':[]})
    reader=KubeReader(cfg,httpx.MockTransport(handle))
    assert len(reader.workloads('shop','Deployment'))==1
    assert len(calls)==2 and calls[1].url.params['continue']=='page-2'
    for ns,kind in [('private','Deployment'),('shop','Secret'),('shop','Namespace')]:
        with pytest.raises(ClusterError):reader.workloads(ns,kind)
    assert len(calls)==2


def test_reader_collection_too_large_fails_closed(tmp_path):
    reader=KubeReader(config(tmp_path),httpx.MockTransport(lambda req:httpx.Response(200,json={'items':[],'metadata':{'continue':'more'}})))
    with pytest.raises(ClusterError) as e:reader.replicasets('shop')
    assert e.value.code=='collection_too_large'


def test_target_mismatch_and_namespace_rejected():
    with pytest.raises(ClusterError):investigate(Reader(),'private','Deployment','web')
    with pytest.raises(ClusterError):investigate(Reader(),'shop','Deployment','../secrets')
    with pytest.raises(ClusterError):investigate(Reader(),'shop','Deployment','wrong-name')


def test_explorer_routes_require_auth_and_cluster_acl(tmp_path,monkeypatch):
    cfg=config(tmp_path)
    main.app.dependency_overrides[get_registry]=lambda:Registry(json.dumps([cfg.model_dump(mode='json')]))
    monkeypatch.setattr(KubeReader,'workloads',lambda self,ns,kind:Reader().workloads(ns,kind))
    client=TestClient(main.app)
    assert client.get('/api/clusters/local/workloads?namespace=shop').status_code==401
    outside=bearer(make_token(['viewer'],username='outside'))
    assert client.get('/api/clusters/local/workloads?namespace=shop',headers=outside).status_code==403
    inside=bearer(make_token(['viewer']))
    assert client.get('/api/clusters/local/workloads?namespace=shop',headers=inside).status_code==200
    assert client.get('/api/clusters/local/workloads?namespace=private',headers=inside).status_code==403
    assert client.get('/api/clusters/local/investigate?namespace=shop&kind=Secret&name=key',headers=inside).status_code==422

@pytest.mark.parametrize('items',['not-a-list',[{}]*101])
def test_reader_rejects_invalid_collection_pages(tmp_path,items):
    reader=KubeReader(config(tmp_path),httpx.MockTransport(lambda req:httpx.Response(200,json={'items':items})))
    with pytest.raises(ClusterError) as error:reader.workloads('shop','Deployment')
    assert error.value.code=='invalid_collection_page'
