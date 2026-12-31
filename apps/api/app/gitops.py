"""Content-bound GitHub PRs for allowlisted JSON and YAML Kubernetes manifests.

No shell/git commands, no main-branch writes, no cluster mutation, no raw manifests in DB.
"""
import base64
import copy
import json
import re
from datetime import datetime,timezone
from hashlib import sha256
from io import StringIO
from pathlib import PurePosixPath
from urllib.parse import quote,urlsplit
import httpx
from aiops_actions import parse_action,content_hash
from aiops_scrubber import scrub_text
from ruamel.yaml import YAML
from ruamel.yaml.tokens import AliasToken, AnchorToken, DirectiveToken, ScalarToken, TagToken
from .clusters import ClusterError,KubeReader
from .execution import target_identity
from .incident_history import conclusion
from .ownership import check_incident_target
from .runtime_env import ENV
from .explorer import containers


def yaml_manifest(path):
    return path.endswith((".yaml", ".yml"))


def is_helm_values(path):
    return path.endswith(("values.yaml", "values.yml"))


def _helm_containers(document):
    return [{"name": "default", "image": str(document.get("image", {}).get("repository", "chart")),
             "resources": document.get("resources", {})}]


def load_yaml_manifest(raw):
    text = raw.decode("utf-8")
    if scrub_text(text) != text:
        raise ValueError("sensitive manifest")
    yaml = YAML()
    yaml.max_depth = 40
    yaml.preserve_quotes = True
    for token in yaml.scan(text):
        if isinstance(token, (AliasToken, AnchorToken, DirectiveToken, TagToken)):
            raise ValueError("unsupported YAML syntax")
        if isinstance(token, ScalarToken) and token.plain and token.value == "<<":
            raise ValueError("YAML merge key")
    document = yaml.load(text)
    pending = [document]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if any(not isinstance(key, str) for key in node):
                raise ValueError("non-string YAML key")
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return document


def manifest_bytes(target, document):
    if not yaml_manifest(target["path"]):
        return (json.dumps(document, indent=2) + "\n").encode()
    stream = StringIO()
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.dump(document, stream)
    raw = stream.getvalue().encode()
    if len(raw) > 64000:
        raise ClusterError("gitops_manifest_invalid", 409)
    return raw


def targets(raw):
    try:
        rows=json.loads(raw)
        if not isinstance(rows,list) or len(rows)>100:raise ValueError()
        result={}
        for row in rows:
            if set(row)!={'id','cluster_id','namespace','kind','name','path','base_branch'}:raise ValueError()
            if not all(isinstance(v,str) for v in row.values()):raise ValueError()
            parse_action({'type':'scale','kind':row['kind'],'namespace':row['namespace'],'name':row['name'],'replicas':1})
            if row['kind']!='Deployment' or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}',row['id']) or row['id'] in result:raise ValueError()
            path=PurePosixPath(row['path'])
            if path.is_absolute() or '..' in path.parts or str(path)!=row['path'] or not row['path'].endswith(('.json','.yaml','.yml')) or len(row['path'])>250:raise ValueError()
            branch=row['base_branch']
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}',branch) or '..' in branch or '//' in branch or branch.endswith('/'):raise ValueError()
            result[row['id']]=row
        return result
    except Exception:raise ClusterError('invalid_gitops_targets',503) from None


class GitHub:
    def __init__(self,repository,token_env='GITHUB_APP_TOKEN',transport=None,env=None):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository):raise ClusterError('gitops_not_configured',503)
        if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}',token_env):raise ClusterError('gitops_not_configured',503)
        self.repository,self.token_env,self.env=repository,token_env,ENV if env is None else env
        self.client=httpx.Client(timeout=15,trust_env=False,follow_redirects=False,transport=transport)

    def request(self,method,path,body=None):
        token=self.env.get(self.token_env)
        if not token:raise ClusterError('github_credential_not_configured',503)
        try:
            with self.client.stream(method,'https://api.github.com/repos/'+self.repository+path,
                   headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'},json=body) as response:
                if response.status_code>=300:raise ValueError()
                data=bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data)>400000:raise ValueError()
            return json.loads(data)
        except Exception:raise ClusterError('github_request_failed',502) from None

    def read(self,target):
        head=self.request('GET','/git/ref/heads/'+quote(target['base_branch'],safe=''))['object']['sha']
        item=self.request('GET','/contents/'+quote(target['path'],safe='/')+'?ref='+quote(head,safe=''))
        if item.get('type')!='file' or item.get('encoding')!='base64' or not re.fullmatch(r'[0-9a-f]{40,64}',head):raise ClusterError('gitops_manifest_invalid',409)
        try:
            raw=base64.b64decode(''.join(item['content'].split()),validate=True)
            if len(raw)>64000:raise ValueError()
            is_yaml=yaml_manifest(target['path'])
            helm_vals=is_helm_values(target['path'])
            document=load_yaml_manifest(raw) if is_yaml else json.loads(raw)
            if not isinstance(document,dict):raise ValueError()
            if helm_vals:
                if not isinstance(document.get('replicaCount'),int):raise ValueError()
            else:
                if is_yaml and document.get('apiVersion')!='apps/v1':raise ValueError()
            serialized=json.dumps(document,allow_nan=False)
            if scrub_text(serialized)!=serialized:raise ValueError()
            if not helm_vals:
                pod_spec = document['spec']['template']['spec']
                for container in pod_spec['containers'] + (pod_spec.get('initContainers') or []):
                    for env in container.get('env',[]):
                        if 'value' in env and re.search(r'PASS|SECRET|TOKEN|CREDENTIAL|API.?KEY',env.get('name',''),re.I):raise ValueError()
            if not re.fullmatch(r'[0-9a-f]{40,64}',item['sha']):raise ValueError()
        except Exception:raise ClusterError('gitops_manifest_invalid_or_sensitive',409) from None
        source={'base_commit':head,'file_sha':item['sha'],'content_hash':content_hash(document)}
        if is_yaml:
            source['file_sha256']=sha256(raw).hexdigest()
        return source,document

    def create_pr(self,target,source,raw,approval,incident_url,rca):
        branch='codex/aiops-'+approval.id
        self.request('POST','/git/refs',{'ref':'refs/heads/'+branch,'sha':source['base_commit']})
        self.request('PUT','/contents/'+quote(target['path'],safe='/'),{'message':'AIOps approved change '+approval.id,'branch':branch,'sha':source['file_sha'],
            'content':base64.b64encode(raw).decode()})
        # RCA is untrusted; indent every line so it cannot inject links or HTML.
        explanation='\n'.join('    '+line for line in scrub_text(rca).splitlines())
        pr=self.request('POST','/pulls',{'title':'AIOps: approved '+approval.doc()['actions'][0]['type']+' for '+target['name'],
            'head':branch,'base':target['base_branch'],'body':'Incident: '+incident_url+'\n\nApproval hash: '+approval.action_hash+'\n\nRCA (untrusted evidence summary):\n\n'+explanation+'\n\nNo cluster mutation or auto-merge was requested.'})
        number=pr.get('number');link=pr.get('html_url')
        if type(number) is not int or number<=0 or link!=f'https://github.com/{self.repository}/pull/{number}':raise ClusterError('github_pr_response_invalid',502)
        return {'branch':branch,'number':number,'url':link}


def apply_action(action,document,target):
    parsed=parse_action(action)
    if parsed.type not in ('scale','patch_resource') or parsed.kind!='Deployment':raise ClusterError('gitops_action_not_supported',422)
    if any(getattr(parsed,k)!=target[k] for k in ('kind','namespace','name')):raise ClusterError('gitops_target_mismatch',409)
    if is_helm_values(target['path']):
        proposed=copy.deepcopy(document)
        if parsed.type=='scale':
            proposed['replicaCount']=parsed.replicas
        else:
            updates=[c.resources.model_dump(mode='json',exclude_none=True) for c in parsed.patch.spec.template.spec.containers]
            for res_patch in updates:
                for category,value in res_patch.items():
                    proposed.setdefault('resources',{}).setdefault(category,{}).update(value)
        return proposed
    if document.get('kind')!=target['kind'] or document.get('metadata',{}).get('namespace')!=target['namespace'] or document.get('metadata',{}).get('name')!=target['name']:raise ClusterError('gitops_manifest_target_mismatch',409)
    proposed=copy.deepcopy(document)
    if parsed.type=='scale':proposed['spec']['replicas']=parsed.replicas
    else:
        updates={c.name:c.resources.model_dump(mode='json',exclude_none=True) for c in parsed.patch.spec.template.spec.containers}
        existing={c['name'] for c in proposed['spec']['template']['spec']['containers']}
        if not set(updates)<=existing:raise ClusterError('container_not_found',422)
        for container in proposed['spec']['template']['spec']['containers']:
            for category,value in updates.get(container['name'],{}).items():container.setdefault('resources',{}).setdefault(category,{}).update(value)
    return proposed


class GitLab:
    def __init__(self, repository, token_env='GITLAB_TOKEN', transport=None, env=None):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+', repository):
            raise ClusterError('gitops_not_configured', 503)
        if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', token_env):
            raise ClusterError('gitops_not_configured', 503)
        self.repository, self.token_env, self.env = repository, token_env, ENV if env is None else env
        self.client = httpx.Client(timeout=15, trust_env=False, follow_redirects=False, transport=transport)

    def _project_path(self):
        return quote(self.repository, safe='')

    def request(self, method, path, body=None):
        token = self.env.get(self.token_env)
        if not token:
            raise ClusterError('gitlab_credential_not_configured', 503)
        try:
            url = f"https://gitlab.com/api/v4/projects/{self._project_path()}{path}"
            with self.client.stream(method, url, headers={'PRIVATE-TOKEN': token}, json=body) as response:
                if response.status_code >= 300:
                    raise ValueError()
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 400000:
                        raise ValueError()
            return json.loads(data)
        except Exception:
            raise ClusterError('gitlab_request_failed', 502) from None

    def read(self, target):
        branch_info = self.request('GET', '/repository/branches/' + quote(target['base_branch'], safe=''))
        head = branch_info.get('commit', {}).get('id', '')
        item = self.request('GET', '/repository/files/' + quote(target['path'], safe='') + '?ref=' + quote(head, safe=''))
        if item.get('encoding') != 'base64' or not re.fullmatch(r'[0-9a-f]{40,64}', head):
            raise ClusterError('gitops_manifest_invalid', 409)
        raw = base64.b64decode(''.join(item['content'].split()), validate=True)
        is_yaml = yaml_manifest(target['path'])
        document = load_yaml_manifest(raw) if is_yaml else json.loads(raw)
        blob_id = item.get('blob_id') or sha256(raw).hexdigest()[:40]
        source = {'base_commit': head, 'file_sha': blob_id, 'content_hash': content_hash(document)}
        if is_yaml:
            source['file_sha256'] = sha256(raw).hexdigest()
        return source, document

    def create_pr(self, target, source, raw, approval, incident_url, rca):
        branch = 'codex/aiops-' + approval.id
        self.request('POST', '/repository/branches', {'branch': branch, 'ref': source['base_commit']})
        self.request('PUT', '/repository/files/' + quote(target['path'], safe=''), {
            'branch': branch,
            'commit_message': 'AIOps approved change ' + approval.id,
            'encoding': 'base64',
            'content': base64.b64encode(raw).decode(),
            'last_commit_id': source['base_commit'],
        })
        explanation = '\n'.join('    ' + line for line in scrub_text(rca).splitlines())
        mr = self.request('POST', '/merge_requests', {
            'source_branch': branch,
            'target_branch': target['base_branch'],
            'title': 'AIOps: approved ' + approval.doc()['actions'][0]['type'] + ' for ' + target['name'],
            'description': 'Incident: ' + incident_url + '\n\nApproval hash: ' + approval.action_hash + '\n\nRCA (untrusted evidence summary):\n\n' + explanation,
        })
        iid = mr.get('iid')
        web_url = mr.get('web_url')
        if type(iid) is not int or iid <= 0 or web_url != f"https://gitlab.com/{self.repository}/-/merge_requests/{iid}":
            raise ClusterError('gitlab_mr_response_invalid', 502)
        return {'branch': branch, 'number': iid, 'url': web_url}


class GitOpsService:
    def __init__(self,approvals,registry,store,audit,github,target_map,public_url,reader_factory=KubeReader):
        origin=urlsplit(public_url)
        if origin.scheme!='https' or not origin.hostname or origin.username or origin.password or origin.path not in ('','/') or origin.query or origin.fragment:raise ClusterError('public_url_not_configured',503)
        self.approvals,self.registry,self.store,self.audit=approvals,registry,store,audit
        self.github,self.targets,self.public_url,self.reader_factory=github,target_map,public_url.rstrip('/'),reader_factory

    def propose(self,target_id,action,incident,user):
        target=self.targets.get(target_id)
        if not target:raise ClusterError('gitops_target_not_found',404)
        cfg=self.registry.get(target['cluster_id'],user)
        if user.role not in ('operator','approver','admin'):raise ClusterError('role_forbidden',403)
        if incident['cluster_id']!=cfg.id or incident['namespace']!=target['namespace']:raise ClusterError('incident_proposal_scope_mismatch',409)
        reader=self.reader_factory(cfg);reader.namespace(target['namespace'])
        current=reader.workload(target['namespace'],target['kind'],target['name'])
        check_incident_target(incident.get("evidence", {}), current, target["kind"], target["name"])
        source,document=self.github.read(target);proposed=apply_action(action,document,target)
        is_yaml=yaml_manifest(target['path'])
        helm_vals=is_helm_values(target['path'])
        c_before = _helm_containers(document) if helm_vals else containers(document)
        c_after = _helm_containers(proposed) if helm_vals else containers(proposed)
        r_before = document.get('replicaCount') if helm_vals else document['spec'].get('replicas')
        r_after = proposed.get('replicaCount') if helm_vals else proposed['spec'].get('replicas')
        binding={'route':'gitops_pr','cluster_id':cfg.id,'registry_hash':content_hash(cfg.model_dump(mode='json')),'target':target_identity(current),
                 'incident_id':incident['id'],'gitops_target_id':target_id,'target_config_hash':content_hash(target), 'repository':self.github.repository,'public_url':self.public_url,
                 'source':source,'proposed_hash':content_hash(proposed),'preview':{'validation':('YAML' if is_yaml else 'JSON')+' syntax and typed patch only; no Kubernetes dry-run',
                 'before_hash':content_hash(document),'after_hash':content_hash(proposed),'containers_before':c_before,'containers_after':c_after,
                 'replicas_before':r_before,'replicas_after':r_after},
                 'rca':scrub_text(json.dumps(conclusion(incident) or {'root_cause':'RCA not available'},ensure_ascii=False))[:4000]}
        if is_yaml:
            binding['proposed_file_sha256']=sha256(manifest_bytes(target,proposed)).hexdigest()
        return self.approvals.create(requested_by=user.username,role=user.role,environment=cfg.environment,actions=[action],binding=binding)

    def execute(self,approval_id,expected_hash,user):
        a=self.approvals.get(approval_id);binding=a.doc().get('binding',{})
        if binding.get('route')!='gitops_pr' or a.action_hash!=expected_hash:raise ClusterError('bound_gitops_approval_required',409)
        cfg=self.registry.get(binding['cluster_id'],user)
        if user.role not in ('approver','admin'):raise ClusterError('role_forbidden',403)
        self.approvals._require_open(a,datetime.now(timezone.utc),expect='approved')
        target=self.targets.get(binding['gitops_target_id'])
        if binding.get('public_url')!=self.public_url:raise ClusterError('gitops_configuration_changed',409)
        if not target or content_hash(target)!=binding['target_config_hash'] or self.github.repository!=binding['repository'] or content_hash(cfg.model_dump(mode='json'))!=binding['registry_hash']:raise ClusterError('gitops_configuration_changed',409)
        reader=self.reader_factory(cfg);reader.namespace(target['namespace']);current=reader.workload(target['namespace'],target['kind'],target['name'])
        if target_identity(current)!=binding['target']:raise ClusterError('target_changed',409)
        source,document=self.github.read(target)
        proposed=apply_action(a.doc()['actions'][0],document,target)
        if source!=binding['source'] or content_hash(proposed)!=binding['proposed_hash']:raise ClusterError('gitops_source_changed',409)
        raw=manifest_bytes(target,proposed)
        if yaml_manifest(target['path']) and sha256(raw).hexdigest()!=binding.get('proposed_file_sha256'):
            raise ClusterError('gitops_source_changed',409)
        row={'approval_id':a.id,'cluster_id':cfg.id,'state':'claimed','result':None,'route':'gitops_pr','branch':'codex/aiops-'+a.id}
        if not self.store.claim(a.id,row):raise ClusterError('execution_already_claimed',409)
        try:
            self.approvals.consume(a.id,user=user.username,role=user.role,expected_hash=expected_hash)
            self.audit.record(user.username,'gitops.pr_started',a.id,{'repository':self.github.repository,'base_commit':source['base_commit']})
            row['result']=self.github.create_pr(target,source,raw,a,self.public_url+'/incidents#'+quote(binding['incident_id'],safe=''),binding['rca'])
            row['state']='succeeded';self.store.save(a.id,row)
            self.audit.record(user.username,'gitops.pr_created',a.id,{'repository':self.github.repository,'number':row['result']['number']})
            return row
        except Exception:
            row['state']='unknown';self.store.save(a.id,row)
            self.audit.record(user.username,'gitops.pr_unknown',a.id,{'repository':self.github.repository,'branch':row['branch']})
            raise ClusterError('gitops_outcome_unknown_do_not_retry',409) from None
