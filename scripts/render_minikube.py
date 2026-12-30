"""Render a read-only personal VPS pilot; never contacts Kubernetes or executes commands.

Public manifests and generated secrets are separate. Output must remain under .local/.
Existing credentials are reused, never silently rotated on a second render.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets

ROOT = Path(__file__).resolve().parents[1]
NS = 'aiops'
# The collector touches this file after every round.
COLLECTOR_ALIVE = ['python', '-c', "import os,sys,time; sys.exit(time.time()-os.path.getmtime('/tmp/aiops-collector-alive')>600)"]


def obj(kind, name, spec=None, namespace=NS, api='v1', **extra):
    result = {'apiVersion': api, 'kind': kind, 'metadata': {'name': name}}
    if namespace is not None:
        result['metadata']['namespace'] = namespace
    if spec is not None:
        result['spec'] = spec
    result.update(extra)
    return result


def validate(domain, target, node, node_ip, tag):
    if not re.fullmatch(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', domain):
        raise ValueError('domain must be a bare DNS hostname')
    for value in (target, node):
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', value):
            raise ValueError('namespace/node must be a DNS label')
    if target in {NS, 'kube-system', 'kube-public', 'kube-node-lease'}:
        raise ValueError('choose a separate application namespace')
    address = ipaddress.ip_address(node_ip)
    if address.version != 4 or not address.is_private or address.is_loopback or address.is_unspecified or address.is_multicast:
        raise ValueError('node IP must be a private, reachable IPv4 address')
    if not re.fullmatch(r'[0-9a-f]{12,40}', tag):
        raise ValueError('image tag must be a 12-40 character Git commit SHA')


def render(domain, target, node, node_ip, tag):
    validate(domain, target, node, node_ip, tag)
    origin = f'https://{domain}'
    items = [obj('Namespace', NS, namespace=None),
             obj('ServiceAccount', 'aiops-reader', automountServiceAccountToken=False)]
    rules = [{'apiGroups': [''], 'resources': ['pods', 'pods/log', 'events'], 'verbs': ['get', 'list']},
             {'apiGroups': ['apps'], 'resources': ['deployments', 'statefulsets', 'daemonsets', 'replicasets'], 'verbs': ['get', 'list']},
             # Optional reads: service map, autoscaler limits, usage and certificate expiry. Missing APIs are reported, not fatal.
             {'apiGroups': [''], 'resources': ['services', 'persistentvolumeclaims', 'resourcequotas'], 'verbs': ['list']},
             {'apiGroups': ['batch'], 'resources': ['jobs', 'cronjobs'], 'verbs': ['list']},
             {'apiGroups': ['networking.k8s.io'], 'resources': ['ingresses'], 'verbs': ['list']},
             {'apiGroups': ['autoscaling'], 'resources': ['horizontalpodautoscalers'], 'verbs': ['list']},
             {'apiGroups': ['metrics.k8s.io'], 'resources': ['pods'], 'verbs': ['list']},
             {'apiGroups': ['cert-manager.io'], 'resources': ['certificates'], 'verbs': ['list']}]
    items += [obj('Role', 'aiops-reader', namespace=target, api='rbac.authorization.k8s.io/v1', rules=rules),
              obj('RoleBinding', 'aiops-reader', namespace=target, api='rbac.authorization.k8s.io/v1',
                  subjects=[{'kind': 'ServiceAccount', 'name': 'aiops-reader', 'namespace': NS}],
                  roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': 'aiops-reader'})]
    # Nodes belong to no namespace: one role lists them, and an account that can do nothing else reads their figures.
    rbac = 'rbac.authorization.k8s.io/v1'
    items.append(obj('ServiceAccount', 'aiops-node-stats', automountServiceAccountToken=False))
    for name, account, node_rules in (
            ('aiops-nodes', 'aiops-reader', [{'apiGroups': [group], 'resources': ['nodes'], 'verbs': ['list']} for group in ('', 'metrics.k8s.io')]),
            ('aiops-node-stats', 'aiops-node-stats', [{'apiGroups': [''], 'resources': ['nodes/stats'], 'verbs': ['get']}])):
        items += [obj('ClusterRole', name, namespace=None, api=rbac, rules=node_rules),
                  obj('ClusterRoleBinding', name, namespace=None, api=rbac, subjects=[{'kind': 'ServiceAccount', 'name': account, 'namespace': NS}],
                      roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'ClusterRole', 'name': name})]
    items += [obj('Role', 'aiops-node-stats-token', api=rbac, rules=[
                  {'apiGroups': [''], 'resources': ['serviceaccounts/token'], 'resourceNames': ['aiops-node-stats'], 'verbs': ['create']}]),
              obj('RoleBinding', 'aiops-node-stats-token', api=rbac, subjects=[{'kind': 'ServiceAccount', 'name': 'aiops-reader', 'namespace': NS}],
                  roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': 'aiops-node-stats-token'})]
    registry = [{'id': 'vps-minikube', 'display_name': 'VPS minikube', 'environment': 'production',
                 'server': 'https://kubernetes.default.svc', 'namespaces': [target], 'subjects': [],
                 'ca_file': '/run/aiops-reader/ca.crt', 'token_file': '/run/aiops-reader/token', 'stats_account': f'{NS}/aiops-node-stats'}]
    config = {'OPA_URL': 'http://aiops-opa:8181', 'REDIS_URL': 'redis://aiops-redis:6379/0',
              'OIDC_ISSUER': origin + '/auth/realms/aiops',
              'OIDC_JWKS_URL': 'http://aiops-keycloak:8080/auth/realms/aiops/protocol/openid-connect/certs',
              'OIDC_CLIENT_ID': 'aiops-web', 'CORS_ORIGINS': origin,
              'K8S_CLUSTERS': json.dumps(registry), 'LLM_PROVIDERS': '[]'}
    items.append(obj('ConfigMap', 'aiops-api', data=config))
    realm = json.loads((ROOT / 'deploy/keycloak/realm-aiops.json').read_text())
    realm.pop('users', None)
    realm.update(sslRequired='external', registrationAllowed=False, bruteForceProtected=True)
    client = realm['clients'][0]
    client.update(redirectUris=[origin + '/callback'], webOrigins=[origin])
    client['attributes']['post.logout.redirect.uris'] = origin
    items.append(obj('ConfigMap', 'aiops-realm', data={'realm-aiops.json': json.dumps(realm)}))
    policies = {p.name: p.read_text() for p in sorted((ROOT / 'packages/policies').glob('*.rego')) if not p.name.endswith('_test.rego')}
    items.append(obj('ConfigMap', 'aiops-policy', data=policies))

    def service(name, port, nodeport=None):
        spec = {'selector': {'app': name}, 'ports': [{'port': port, 'targetPort': port}]}
        if nodeport:
            spec.update(type='NodePort', externalTrafficPolicy='Cluster')
            spec['ports'][0]['nodePort'] = nodeport
        items.append(obj('Service', name, spec))

    def deploy(name, image, port, memory, request, env=None, volumes=None, mounts=None,
               secret=None, configmap=None, command=None, args=None, probe=None, pinned=False, reader=False, live=None):
        c = {'name': name, 'image': image, 'imagePullPolicy': 'IfNotPresent', 'ports': [{'containerPort': port}],
             'resources': {'requests': {'cpu': '100m', 'memory': request}, 'limits': {'cpu': '2', 'memory': memory}},
             'securityContext': {'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']}}}
        if env:
            c['env'] = [{'name': k, 'value': v} for k, v in env.items()]
        c['envFrom'] = ([{'configMapRef': {'name': configmap}}] if configmap else []) + ([{'secretRef': {'name': secret}}] if secret else [])
        if mounts:
            c['volumeMounts'] = mounts
        if command:
            c['command'] = command
        if args:
            c['args'] = args
        ready = {'httpGet': {'path': probe, 'port': port}} if probe else {'tcpSocket': {'port': port}}
        c['readinessProbe'] = {**ready, 'periodSeconds': 10, 'timeoutSeconds': 5}
        c['startupProbe'] = {**ready, 'periodSeconds': 5, 'timeoutSeconds': 5, 'failureThreshold': 120}
        # Liveness checks the process itself, never its dependencies, so a database outage cannot restart everything.
        c['livenessProbe'] = {**(live or ready), 'periodSeconds': 20, 'timeoutSeconds': 5, 'failureThreshold': 6}
        spec = {'automountServiceAccountToken': False, 'containers': [c],
                'securityContext': {'seccompProfile': {'type': 'RuntimeDefault'}}}
        if volumes:
            spec['volumes'] = volumes
        if pinned:
            spec['nodeSelector'] = {'kubernetes.io/hostname': node}
        if reader:
            spec['serviceAccountName'] = 'aiops-reader'
        items.append(obj('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'},
            'selector': {'matchLabels': {'app': name}}, 'template': {'metadata': {'labels': {'app': name}}, 'spec': spec}}, api='apps/v1'))

    for name, db, secret in [('aiops-postgres', 'aiops', 'aiops-db'), ('aiops-sso-postgres', 'keycloak', 'aiops-sso-db')]:
        items.append(obj('PersistentVolumeClaim', name, {'accessModes': ['ReadWriteOnce'], 'storageClassName': 'standard',
                     'resources': {'requests': {'storage': '5Gi'}}}))
        deploy(name, 'pgvector/pgvector:0.8.7-pg16' if db == 'aiops' else 'postgres:16-alpine', 5432, '768Mi', '192Mi',
               env={'POSTGRES_DB': db, 'POSTGRES_USER': db, 'PGDATA': '/var/lib/postgresql/data/pgdata'}, secret=secret,
               volumes=[{'name': 'data', 'persistentVolumeClaim': {'claimName': name}}],
               mounts=[{'name': 'data', 'mountPath': '/var/lib/postgresql/data'}], pinned=True,
               live={'exec': {'command': ['pg_isready', '-U', db, '-d', db]}})
        # Postgres init starts as root to prepare PVC ownership, then drops to postgres.
        items[-1]['spec']['template']['spec']['containers'][0]['securityContext']['capabilities']['drop'] = []
        service(name, 5432)
    deploy('aiops-redis', 'redis:7-alpine', 6379, '192Mi', '64Mi',
           args=['redis-server', '--save', '', '--appendonly', 'no', '--maxmemory', '128mb', '--maxmemory-policy', 'noeviction'])
    # Run directly as the image's redis user: dropping all capabilities prevents
    # the root entrypoint from switching uid via setpriv on current Redis images.
    items[-1]['spec']['template']['spec']['containers'][0]['securityContext'].update(
        runAsUser=999, runAsGroup=999, runAsNonRoot=True)
    service('aiops-redis', 6379)
    deploy('aiops-opa', 'openpolicyagent/opa:1.23.3-static', 8181, '192Mi', '64Mi',
           args=['run', '--server', '--addr=0.0.0.0:8181', *(f'/policies/{name}' for name in policies)], probe='/health',
           volumes=[{'name': 'policy', 'configMap': {'name': 'aiops-policy'}}],
           mounts=[{'name': 'policy', 'mountPath': '/policies', 'readOnly': True}])
    service('aiops-opa', 8181)
    deploy('aiops-keycloak', 'quay.io/keycloak/keycloak:26.8.2', 8080, '1536Mi', '512Mi',
           env={'KC_DB': 'postgres', 'KC_DB_URL': 'jdbc:postgresql://aiops-sso-postgres:5432/keycloak',
                # The address comes from the host proxy (one fixed domain) or from an SSH tunnel to localhost,
                # so administration works through the tunnel while the proxy keeps it off the internet.
                'KC_HOSTNAME_STRICT': 'false', 'KC_HTTP_RELATIVE_PATH': '/auth',
                'KC_HTTP_ENABLED': 'true', 'KC_PROXY_HEADERS': 'xforwarded'}, secret='aiops-sso',
           args=['start', '--import-realm'], volumes=[{'name': 'realm', 'configMap': {'name': 'aiops-realm'}}],
           mounts=[{'name': 'realm', 'mountPath': '/opt/keycloak/data/import', 'readOnly': True}],
           probe='/auth/realms/aiops/.well-known/openid-configuration', live={'tcpSocket': {'port': 8080}})
    service('aiops-keycloak', 8080, 31808)
    projected = {'name': 'reader', 'projected': {'defaultMode': 292, 'sources': [
        {'serviceAccountToken': {'path': 'token', 'expirationSeconds': 600}},
        {'configMap': {'name': 'kube-root-ca.crt', 'items': [{'key': 'ca.crt', 'path': 'ca.crt'}]}}]}}
    deploy('aiops-api', f'aiops-api:{tag}', 8000, '768Mi', '192Mi', secret='aiops-api-db', configmap='aiops-api',
           volumes=[projected], mounts=[{'name': 'reader', 'mountPath': '/run/aiops-reader', 'readOnly': True}],
           reader=True, probe='/ready', live={'httpGet': {'path': '/health', 'port': 8000}})
    service('aiops-api', 8000, 31800)
    deploy('aiops-collector', f'aiops-api:{tag}', 8000, '384Mi', '96Mi', secret='aiops-api-db', configmap='aiops-api',
           volumes=[projected], mounts=[{'name': 'reader', 'mountPath': '/run/aiops-reader', 'readOnly': True}],
           reader=True, command=['python', '-m', 'app.watcher'])
    worker = items[-1]['spec']['template']['spec']['containers'][0]
    for key in ('ports', 'startupProbe', 'readinessProbe'):
        worker.pop(key)
    worker['livenessProbe'] = {'exec': {'command': COLLECTOR_ALIVE}, 'initialDelaySeconds': 60, 'periodSeconds': 30, 'timeoutSeconds': 10, 'failureThreshold': 4}
    deploy('aiops-web', f'aiops-web:{tag}', 3000, '512Mi', '128Mi',
           env={'API_INTERNAL_URL': 'http://aiops-api:8000', 'AIOPS_PUBLIC_API_URL': origin, 'AIOPS_PUBLIC_KEYCLOAK_URL': origin + '/auth',
                'AIOPS_PUBLIC_KEYCLOAK_REALM': 'aiops', 'AIOPS_PUBLIC_KEYCLOAK_CLIENT_ID': 'aiops-web'}, probe='/runtime-config.js')
    service('aiops-web', 3000, 31300)
    # Data services answer only the workloads that use them. The host proxy reaches the other three.
    for name, port, callers in [('aiops-postgres', 5432, ['aiops-api', 'aiops-collector']), ('aiops-sso-postgres', 5432, ['aiops-keycloak']),
                                ('aiops-redis', 6379, ['aiops-api', 'aiops-collector']), ('aiops-opa', 8181, ['aiops-api', 'aiops-collector'])]:
        items.append(obj('NetworkPolicy', name, {'podSelector': {'matchLabels': {'app': name}}, 'policyTypes': ['Ingress'], 'ingress': [
            {'from': [{'podSelector': {'matchLabels': {'app': caller}}} for caller in callers], 'ports': [{'port': port}]}]}, api='networking.k8s.io/v1'))
    caddy = f'''# Merge this site into the host Caddy configuration; do not replace other sites.
{domain} {{
    @api path /api /api/*
    handle @api {{
        reverse_proxy {node_ip}:31800
    }}
    @sso path /auth /auth/*
    handle @sso {{
        reverse_proxy {node_ip}:31808
    }}
    handle {{
        reverse_proxy {node_ip}:31300
    }}
}}
'''
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}, caddy


def secret_bundle():
    password, sso_password, admin_password = (secrets.token_hex(32) for _ in range(3))
    values = [('aiops-db', {'POSTGRES_PASSWORD': password}),
              ('aiops-sso-db', {'POSTGRES_PASSWORD': sso_password}),
              ('aiops-api-db', {'DATABASE_URL': f'postgresql://aiops:{password}@aiops-postgres:5432/aiops'}),
              ('aiops-sso', {'KC_DB_USERNAME': 'keycloak', 'KC_DB_PASSWORD': sso_password, 'KC_BOOTSTRAP_ADMIN_USERNAME': 'bootstrap-admin',
                            'KC_BOOTSTRAP_ADMIN_PASSWORD': admin_password})]
    return {'apiVersion': 'v1', 'kind': 'List', 'items': [obj('Secret', n, type='Opaque', stringData=v) for n, v in values]}


def write_outputs(out, bundle, caddy):
    out = Path(out).resolve()
    if not out.is_relative_to((ROOT / '.local').resolve()):
        raise ValueError('output must be under ignored .local directory')
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    out.chmod(0o700)
    secret_path = out / 'secrets.json'
    # Exclusive creation avoids accidental password rotation on an existing PVC.
    try:
        fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if secret_path.is_symlink() or secret_path.stat().st_mode & 0o077:
            raise ValueError('existing secrets must be a private regular file')
    else:
        with os.fdopen(fd, 'w') as f:
            json.dump(secret_bundle(), f, indent=2)
    (out / 'manifests.json').write_text(json.dumps(bundle, indent=2) + '\n')
    (out / 'Caddyfile').write_text(caddy)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--domain', default='aiops.linuxunity.com')
    parser.add_argument('--target-namespace', required=True)
    parser.add_argument('--data-node', default='minikube')
    parser.add_argument('--node-ip', default='192.168.49.2')
    parser.add_argument('--image-tag', required=True)
    parser.add_argument('--out', default=str(ROOT / '.local/vps'))
    args = parser.parse_args()
    try:
        bundle, caddy = render(args.domain, args.target_namespace, args.data_node, args.node_ip, args.image_tag)
        write_outputs(args.out, bundle, caddy)
    except ValueError as exc:
        parser.error(str(exc))
    print('Rendered under .local; secrets excluded from console. No cluster changes performed.')


if __name__ == '__main__':
    main()
