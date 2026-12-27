"""Deployment permission boundary, public auth config, and secret persistence."""
import importlib.util
import json
from pathlib import Path
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('render_minikube', ROOT / 'scripts/render_minikube.py')
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


def build(**overrides):
    args = dict(domain='aiops.linuxunity.com', target='default', node='minikube', node_ip='192.168.49.2', tag='012345abcdef')
    args.update(overrides)
    return renderer.render(**args)


def test_bundle_read_only_namespace_and_projected_credentials():
    bundle, _ = build()
    items = bundle['items']
    assert not any(x['kind'] == 'Secret' for x in items)
    # Cluster-wide access is limited to listing nodes and reading their figures; nodes/proxy could run commands.
    wide = {x['metadata']['name']: [(r['resources'], r['verbs']) for r in x['rules']] for x in items if x['kind'] == 'ClusterRole'}
    assert wide == {'aiops-nodes': [(['nodes'], ['list'])] * 2, 'aiops-node-stats': [(['nodes/stats'], ['get'])]}
    accounts = {x['metadata']['name']: x['subjects'][0]['name'] for x in items if x['kind'] == 'ClusterRoleBinding'}
    assert accounts == {'aiops-nodes': 'aiops-reader', 'aiops-node-stats': 'aiops-node-stats'}
    token = next(x for x in items if x['kind'] == 'Role' and x['metadata']['name'] == 'aiops-node-stats-token')
    assert token['rules'] == [{'apiGroups': [''], 'resources': ['serviceaccounts/token'], 'resourceNames': ['aiops-node-stats'], 'verbs': ['create']}]
    role = next(x for x in items if x['kind'] == 'Role')
    assert role['metadata']['namespace'] == 'default'
    for rule in role['rules']:
        assert set(rule['verbs']) <= {'get', 'list'}
        assert not set(rule['resources']) & {'*', 'secrets', 'pods/exec', 'serviceaccounts/token'}
    binding = next(x for x in items if x['kind'] == 'RoleBinding')
    assert binding['subjects'] == [{'kind': 'ServiceAccount', 'name': 'aiops-reader', 'namespace': 'aiops'}]
    pods = {x['metadata']['name']: x['spec']['template']['spec'] for x in items if x['kind'] == 'Deployment'}
    assert all(p['automountServiceAccountToken'] is False for p in pods.values())
    assert all(not p.get('hostNetwork') and not p.get('hostPID') for p in pods.values())
    api = pods['aiops-api']
    assert api['serviceAccountName'] == 'aiops-reader'
    assert api['volumes'][0]['projected']['sources'][0]['serviceAccountToken']['expirationSeconds'] == 600
    assert not any('hostPath' in v for p in pods.values() for v in p.get('volumes', []))
    config = next(x['data'] for x in items if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'aiops-api')
    from app.clusters import Registry
    cfg = Registry(config['K8S_CLUSTERS']).get('vps-minikube')
    assert cfg.namespaces == ('default',)
    assert cfg.subjects == () and cfg.write_token_file is None
    assert config['LLM_PROVIDERS'] == '[]'
    assert 'KC_DB_USERNAME' not in {x['name'] for x in pods['aiops-keycloak']['containers'][0]['env']}
    sso_secret = next(x for x in renderer.secret_bundle()['items'] if x['metadata']['name'] == 'aiops-sso')
    assert sso_secret['stringData']['KC_DB_USERNAME'] == 'keycloak'
    assert set(pods) == {'aiops-api', 'aiops-collector', 'aiops-web', 'aiops-keycloak', 'aiops-postgres', 'aiops-sso-postgres', 'aiops-opa', 'aiops-redis'}
    assert pods['aiops-collector']['containers'][0]['command'] == ['python', '-m', 'app.watcher']
    redis_security = pods['aiops-redis']['containers'][0]['securityContext']
    assert redis_security['runAsNonRoot'] and redis_security['runAsUser'] == 999
    assert redis_security['capabilities']['drop'] == ['ALL']
    assert redis_security['allowPrivilegeEscalation'] is False


def test_public_auth_has_no_demo_users_and_exact_redirects():
    bundle, caddy = build()
    realm = json.loads(next(x['data']['realm-aiops.json'] for x in bundle['items'] if x['metadata']['name'] == 'aiops-realm'))
    assert 'users' not in realm
    assert realm['sslRequired'] == 'external'
    client = realm['clients'][0]
    assert client['redirectUris'] == ['https://aiops.linuxunity.com/callback']
    assert client['webOrigins'] == ['https://aiops.linuxunity.com']
    assert client['attributes']['pkce.code.challenge.method'] == 'S256'
    assert not client['directAccessGrantsEnabled']
    assert '/api/*' in caddy and '/auth/*' in caddy and 'handle_path' not in caddy
    services = [x for x in bundle['items'] if x['kind'] == 'Service' and x['spec'].get('type') == 'NodePort']
    assert {x['metadata']['name'] for x in services} == {'aiops-api', 'aiops-web', 'aiops-keycloak'}
    for pvc in [x for x in bundle['items'] if x['kind'] == 'Deployment' and 'postgres' in x['metadata']['name']]:
        assert pvc['spec']['template']['spec']['nodeSelector'] == {'kubernetes.io/hostname': 'minikube'}


@pytest.mark.parametrize('overrides', [
    {'target': 'kube-system'}, {'target': 'aiops'}, {'target': '../other'},
    {'domain': 'example.com\n:80 { respond hi }'}, {'domain': 'https://example.com'},
    {'node_ip': '8.8.8.8'}, {'node_ip': '127.0.0.1'}, {'node_ip': '192.168.49.2:80'},
    {'node': '*'}, {'tag': 'latest'}, {'tag': 'abc;id'},
])
def test_invalid_configuration_rejected(overrides):
    with pytest.raises(ValueError):
        build(**overrides)


def test_secrets_private_reused_and_not_public(tmp_path):
    bundle, caddy = build()
    (ROOT / '.local').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / '.local') as directory:
        out = Path(directory)
        renderer.write_outputs(out, bundle, caddy)
        first = (out / 'secrets.json').read_bytes()
        assert (out / 'secrets.json').stat().st_mode & 0o777 == 0o600
        renderer.write_outputs(out, bundle, caddy)
        assert (out / 'secrets.json').read_bytes() == first
        values = json.loads(first)['items']
        assert len(values) == 4
        for entry in values:
            for key, value in entry['stringData'].items():
                if 'PASSWORD' in key:
                    assert len(value) == 64
                    assert value not in (out / 'manifests.json').read_text()
        (out / 'secrets.json').chmod(0o644)
        with pytest.raises(ValueError):
            renderer.write_outputs(out, bundle, caddy)
    with pytest.raises(ValueError):
        renderer.write_outputs(tmp_path, bundle, caddy)


def test_every_workload_has_a_liveness_check_that_ignores_dependencies():
    bundle, _ = build()
    for item in (x for x in bundle['items'] if x['kind'] == 'Deployment'):
        live = item['spec']['template']['spec']['containers'][0]['livenessProbe']
        assert live.get('httpGet', {}).get('path') != '/ready'
        assert {'httpGet', 'tcpSocket', 'exec'} & set(live)


def test_data_services_accept_only_their_own_callers():
    bundle, _ = build()
    policies = {x['metadata']['name']: x['spec'] for x in bundle['items'] if x['kind'] == 'NetworkPolicy'}
    assert set(policies) == {'aiops-postgres', 'aiops-sso-postgres', 'aiops-redis', 'aiops-opa'}
    assert [f['podSelector']['matchLabels']['app'] for f in policies['aiops-sso-postgres']['ingress'][0]['from']] == ['aiops-keycloak']


def test_the_chart_ships_the_tested_policy():
    assert (ROOT / 'packages/policies/aiops.rego').read_text() == (ROOT / 'deploy/helm/aiops/policies/aiops.rego').read_text()


def test_opa_loads_every_runtime_policy_and_no_tests():
    bundle, _ = build()
    shipped = next(x['data'] for x in bundle['items'] if x['metadata']['name'] == 'aiops-policy')
    assert {'aiops.rego', 'iac_plan.rego', 'iac_role.rego'} <= set(shipped) and not any('test' in name for name in shipped)
    opa = next(x for x in bundle['items'] if x['kind'] == 'Deployment' and x['metadata']['name'] == 'aiops-opa')
    args = opa['spec']['template']['spec']['containers'][0]['args']
    assert {a.removeprefix('/policies/') for a in args if a.startswith('/policies/')} == set(shipped)
