import base64
import copy
import json
from hashlib import sha256
from types import SimpleNamespace
import httpx
import pytest
from app.gitops import GitHub,GitOpsService,load_yaml_manifest,targets
from app.clusters import ClusterError
from .test_execution import svc,execution_store,FakeReader,ACTION,OP,AP,CURRENT

TARGET={'id':'shop-web','cluster_id':'local','namespace':'shop','kind':'Deployment','name':'web','path':'deploy/gitops/shop/web.json','base_branch':'main'}
MANIFEST={'apiVersion':'apps/v1','kind':'Deployment','metadata':{'namespace':'shop','name':'web'},'spec':copy.deepcopy(CURRENT['spec'])}
HEAD='a'*40;BLOB='b'*40
YAML_MANIFEST = b"""# Managed by the platform team
apiVersion: apps/v1
kind: Deployment
metadata:
  namespace: shop
  name: "web"
spec:
  replicas: 1 # keep this explanation
  template:
    spec:
      containers:
        - name: web
          image: "nginx:1.27"
          resources:
            limits:
              memory: 64Mi
"""

class Network:
    def __init__(self):self.calls=[];self.head=HEAD;self.manifest=copy.deepcopy(MANIFEST);self.lose=False;self.raw=None
    def __call__(self,request):
        self.calls.append(request)
        assert request.url.host=='api.github.com' and request.headers['Authorization']=='Bearer test-private-key'
        if request.method=='GET' and '/git/ref/' in request.url.path:return httpx.Response(200,json={'object':{'sha':self.head}})
        if request.method=='GET':return httpx.Response(200,json={'type':'file','sha':BLOB,'encoding':'base64','content':base64.b64encode(self.raw if self.raw is not None else json.dumps(self.manifest).encode()).decode()})
        if self.lose:raise httpx.ReadTimeout('test-private-key',request=request)
        if request.url.path.endswith('/pulls'):return httpx.Response(201,json={'number':7,'html_url':'https://github.com/owner/repo/pull/7'})
        return httpx.Response(201,json={})

@pytest.fixture
def gitops(svc):
    network=Network();github=GitHub('owner/repo',transport=httpx.MockTransport(network),env={'GITHUB_APP_TOKEN':'test-private-key'})
    service=GitOpsService(svc.approvals,svc.registry,svc.store,svc.audit,github,targets(json.dumps([TARGET])),'https://aiops.example',FakeReader)
    return service,network,svc


def proposal(gitops):
    service,network,hotfix=gitops
    a=service.propose('shop-web',ACTION,{'id':'incident','cluster_id':'local','namespace':'shop','plan':{'root_cause':'<script>untrusted</script>'},'evidence':{'owner':{'status':'available','workload':{'kind':'Deployment','name':'web','uid':'uid-web'}}}},OP)
    service.approvals.approve(a.id,user=AP.username,role=AP.role)
    return a


def test_gitops_approved_branch_file_and_pr_not_main(gitops):
    service,net,hotfix=gitops;a=proposal(gitops)
    result=service.execute(a.id,a.action_hash,AP)
    assert result['state']=='succeeded' and result['result']['number']==7
    writes=[(r.method,r.url.path,json.loads(r.content)) for r in net.calls if r.method!='GET']
    assert len(writes)==3
    assert writes[0][2]['ref']=='refs/heads/codex/aiops-'+a.id
    assert writes[1][2]['branch'].startswith('codex/') and writes[1][2]['sha']==BLOB
    assert json.loads(base64.b64decode(writes[1][2]['content']))['spec']['replicas']==2
    assert writes[2][2]['base']=='main' and 'https://aiops.example/incidents#incident' in writes[2][2]['body']
    assert '\n    ' in writes[2][2]['body']
    with pytest.raises(Exception):service.execute(a.id,a.action_hash,AP)
    assert len([r for r in net.calls if r.method!='GET'])==3


def test_gitops_approval_cannot_be_used_as_hotfix(gitops):
    service,net,hotfix=gitops;a=proposal(gitops)
    with pytest.raises(ClusterError) as error:hotfix.execute(a.id,a.action_hash,AP)
    assert error.value.code=='use_gitops_execution'
    assert service.approvals.get(a.id).status=='approved'

@pytest.mark.parametrize('change',['hash','head','file','target','configuration','role'])
def test_gitops_revalidates_all_bound_inputs_before_writes(gitops,change):
    service,net,hotfix=gitops;a=proposal(gitops);digest=a.action_hash;actor=AP
    if change=='hash':digest='0'*64
    if change=='head':net.head='c'*40
    if change=='file':net.manifest['spec']['replicas']=8
    if change=='target':FakeReader.current['metadata']['uid']='replacement'
    if change=='configuration':service.targets['shop-web']={**TARGET,'path':'other.json'}
    if change=='role':actor=OP
    with pytest.raises(Exception):service.execute(a.id,digest,actor)
    assert all(r.method=='GET' for r in net.calls)


def test_gitops_lost_response_is_unknown_and_never_replayed(gitops):
    service,net,hotfix=gitops;a=proposal(gitops);net.lose=True
    with pytest.raises(ClusterError):service.execute(a.id,a.action_hash,AP)
    assert service.store.get(a.id)['state']=='unknown'
    count=len(net.calls)
    with pytest.raises(Exception):service.execute(a.id,a.action_hash,AP)
    assert len(net.calls)==count


def test_sensitive_manifest_refused_without_approval(gitops):
    service,net,hotfix=gitops
    net.manifest['spec']['template']['spec']['containers'][0]['env']=[{'name':'DATABASE_PASSWORD','value':'raw-private'}]
    with pytest.raises(ClusterError):service.propose('shop-web',ACTION,{'id':'incident','cluster_id':'local','namespace':'shop'},OP)
    assert service.approvals.store.list(200)==[]

@pytest.mark.parametrize('path',['../secret.json','/absolute.yaml','deploy/../../secret.yml','deploy/file.toml'])
def test_gitops_paths_require_an_allowed_relative_manifest(path):
    with pytest.raises(ClusterError):targets(json.dumps([{**TARGET,'path':path}]))


def test_gitops_rejects_replaced_incident_workload_before_github_reads(gitops):
    service, network, hotfix = gitops
    incident = {
        "id": "incident", "cluster_id": "local", "namespace": "shop",
        "evidence": {"owner": {"status": "available", "workload": {
            "kind": "Deployment", "name": "web", "uid": "old-uid",
        }}},
    }
    with pytest.raises(ClusterError, match="incident_workload_changed"):
        service.propose("shop-web", ACTION, incident, OP)
    assert not network.calls
    assert hotfix.approvals.store.list(200) == []


def test_gitops_yaml_preserves_comments_and_binds_exact_pr_content(gitops):
    service, network, _ = gitops
    target = {**TARGET, "path": "deploy/gitops/shop/web.yml"}
    service.targets = targets(json.dumps([target]))
    network.raw = YAML_MANIFEST
    approval = proposal(gitops)
    binding = approval.doc()["binding"]
    assert binding["source"]["file_sha256"] == sha256(YAML_MANIFEST).hexdigest()
    service.execute(approval.id, approval.action_hash, AP)
    write = next(request for request in network.calls if request.method == "PUT")
    body = json.loads(write.content)
    raw = base64.b64decode(body["content"])
    assert write.url.path.endswith("/contents/" + target["path"])
    assert body["branch"] == "codex/aiops-" + approval.id
    assert sha256(raw).hexdigest() == binding["proposed_file_sha256"]
    assert raw == YAML_MANIFEST.replace(b"replicas: 1", b"replicas: 2")
    assert load_yaml_manifest(raw)["spec"]["replicas"] == 2


def test_gitops_yaml_source_comment_changes_invalidate_approval(gitops):
    service, network, _ = gitops
    service.targets["shop-web"] = {**TARGET, "path": "deploy/gitops/shop/web.yaml"}
    network.raw = YAML_MANIFEST
    approval = proposal(gitops)
    network.raw += b"# new comment\n"
    with pytest.raises(ClusterError, match="gitops_source_changed"):
        service.execute(approval.id, approval.action_hash, AP)
    assert all(request.method == "GET" for request in network.calls)


@pytest.mark.parametrize("extra", [
    b"---\napiVersion: v1\nkind: Secret\n",
    b"kind: Service\n",
    b"extra: &anchor 1\ncopy: *anchor\n",
    b"extra: !custom thing\n",
    b"<<: {other: value}\n",
    b"123: numeric mapping key\n",
    b"# password=synthetic-secret\n",
])
def test_gitops_refuses_ambiguous_or_sensitive_yaml_before_approval(gitops, extra):
    service, network, hotfix = gitops
    service.targets["shop-web"] = {**TARGET, "path": "deploy/gitops/shop/web.yaml"}
    network.raw = YAML_MANIFEST + extra
    with pytest.raises(ClusterError, match="gitops_manifest_invalid_or_sensitive"):
        proposal(gitops)
    assert hotfix.approvals.store.list(200) == []
    assert all(request.method == "GET" for request in network.calls)
