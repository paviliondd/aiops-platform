import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('onboarding',Path(__file__).resolve().parents[3]/'scripts/render_cluster_onboarding.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_reader_onboarding_has_no_writer_or_credentials():
    manifest,entry=module.render('cluster-a','shop','https://api.example:6443','production',['user-sub'])
    assert len(manifest['items']) == 3 and entry['subjects']==['user-sub']
    assert 'write_token_file' not in entry and 'password' not in str(manifest)
    assert all(item['metadata']['namespace']=='shop' for item in manifest['items'])
    role=next(x for x in manifest['items'] if x['kind']=='Role')
    assert all(v in ('get','list','watch') for rule in role['rules'] for v in rule['verbs'])
    assert 'secrets' not in str(role).lower() and 'ClusterRole' not in str(manifest)


def test_executor_is_scoped_to_one_deployment_and_opt_in():
    manifest,entry=module.render('cluster-a','shop','https://api.example','staging',[],workload='web')
    role=next(x for x in manifest['items'] if x['kind']=='Role' and x['metadata']['name']=='aiops-executor')
    assert all(r['resourceNames']==['web'] for r in role['rules'])
    assert '*' not in str(manifest) and 'write_token_file' not in entry
    assert 'delete' not in str(role) and 'pods/exec' not in str(manifest)

@pytest.mark.parametrize('field,value',[('namespace','kube-system'),('namespace','../private'),('server','http://api.example'),
    ('server','https://user:password@api.example'),('server','https://api.example/path'),('cluster_id','bad/name'),('workload','--all')])
def test_bad_onboarding_rejected(field,value):
    args=dict(cluster_id='cluster-a',namespace='shop',server='https://api.example',environment='production',subjects=[])
    args[field]=value
    with pytest.raises(ValueError):module.render(**args)


def test_identity_namespace_can_differ_without_widening_role_scope():
    manifest,entry=module.render('cluster-a','shop','https://api.example','production',[],identity_namespace='aiops')
    sa=next(x for x in manifest['items'] if x['kind']=='ServiceAccount')
    binding=next(x for x in manifest['items'] if x['kind']=='RoleBinding')
    assert sa['metadata']['namespace']=='aiops'
    assert binding['metadata']['namespace']=='shop' and binding['subjects'][0]['namespace']=='aiops'
    assert entry['namespaces']==['shop']
