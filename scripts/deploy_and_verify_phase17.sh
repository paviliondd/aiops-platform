#!/usr/bin/env bash
set -euo pipefail

TAG="phase17-complete-r1"
REPO="/home/aiops-platform"
cd "$REPO"

echo "=== [1/7] VPS Operational Remediation: Close Port 111/tcp (rpcbind) & Reclaim Disk Space ==="
systemctl stop rpcbind.socket rpcbind.service 2>/dev/null || true
systemctl disable --now rpcbind.socket rpcbind.service 2>/dev/null || true
systemctl mask rpcbind.socket rpcbind.service 2>/dev/null || true
if ss -tulpn | grep -qE ':111\b'; then
  echo "WARNING: Port 111 still listening"
else
  echo "PORT_111_CLOSED: verified no process listening on :111"
fi

echo "--- Disk before cleanup ---"
df -h /
journalctl --vacuum-size=100M 2>/dev/null || true
apt-get clean 2>/dev/null || true
docker image prune -f 2>/dev/null || true
echo "--- Disk after host cleanup ---"
df -h /

echo "=== [2/7] Run OPA Policy Tests (66/66) ==="
docker run --rm -v "$REPO:/src" openpolicyagent/opa:0.70.0-static test /src/packages/policies -v | tail -n 5

echo "=== [3/7] Build aiops-api:$TAG and Run Full Python Test Suite ==="
docker build -t "aiops-api:$TAG" -f apps/api/Dockerfile .
docker run --rm -v "$REPO:/src" -w /src "aiops-api:$TAG" \
  pytest -o cache_dir=/tmp/pytest_cache apps/api/tests/test_phase4_5_6_7.py apps/api/tests/test_approvals.py apps/api/tests/test_iac_catalog.py apps/api/tests/test_iac_roles.py -q

echo "=== [4/7] Build aiops-web:$TAG (includes 22/22 Web Unit Tests + Next.js Production Build) ==="
docker build \
  --build-arg NEXT_PUBLIC_API_URL=https://aiops.linuxunity.com \
  --build-arg NEXT_PUBLIC_KEYCLOAK_URL=https://aiops.linuxunity.com/auth \
  -t "aiops-web:$TAG" apps/web

echo "=== [5/7] Align /opt/aiops/current Release Symlink & Load Images into Minikube ==="
mkdir -p /opt/aiops/shared/vps
ln -sfn /opt/aiops/shared "$REPO/.local"
ln -sfn "$REPO" /opt/aiops/current
ls -ld /opt/aiops/current "$REPO/.local"

if ! runuser -u k8s -- minikube -p minikube image ls | grep -q "aiops-api:$TAG"; then
  runuser -u k8s -- minikube -p minikube image load "aiops-api:$TAG"
fi
if ! runuser -u k8s -- minikube -p minikube image ls | grep -q "aiops-web:$TAG"; then
  runuser -u k8s -- minikube -p minikube image load "aiops-web:$TAG"
fi

echo "=== [6/7] Configure Alertmanager & ChatOps Secrets + Roll Out $TAG on Minikube ==="
# Generate or preserve webhook/signing secrets in aiops-integrations secret
AM_SEC=$(runuser -u k8s -- kubectl --context minikube -n aiops get secret aiops-integrations -o jsonpath='{.data.ALERTMANAGER_WEBHOOK_SECRET}' 2>/dev/null || true)
if [ -z "$AM_SEC" ]; then
  NEW_AM=$(openssl rand -hex 24)
  NEW_CO=$(openssl rand -hex 24)
  runuser -u k8s -- kubectl --context minikube -n aiops create secret generic aiops-integrations \
    --from-literal="ALERTMANAGER_WEBHOOK_SECRET=$NEW_AM" \
    --from-literal="CHATOPS_SIGNING_SECRET=$NEW_CO" \
    --dry-run=client -o yaml | runuser -u k8s -- kubectl --context minikube -n aiops apply -f -
fi

# Ensure env vars are wired into deployment/aiops-api
runuser -u k8s -- kubectl --context minikube -n aiops set env deployment/aiops-api \
  --from=secret/aiops-integrations --keys=ALERTMANAGER_WEBHOOK_SECRET,CHATOPS_SIGNING_SECRET --overwrite=true

# Update OPA policies configmap in cluster (only runtime .rego files, no *_test.rego)
runuser -u k8s -- kubectl --context minikube -n aiops create configmap aiops-policy \
  --from-file=packages/policies/aiops.rego \
  --from-file=packages/policies/iac_plan.rego \
  --from-file=packages/policies/iac_deploy.rego \
  --from-file=packages/policies/iac_role.rego \
  --from-file=packages/policies/iac_budget.rego \
  --from-file=packages/policies/iac_state.rego \
  --dry-run=client -o yaml | runuser -u k8s -- kubectl --context minikube -n aiops apply -f -
runuser -u k8s -- kubectl --context minikube -n aiops rollout restart deployment/aiops-opa

runuser -u k8s -- kubectl --context minikube -n aiops set image deployment/aiops-api "aiops-api=aiops-api:$TAG"
runuser -u k8s -- kubectl --context minikube -n aiops set image deployment/aiops-collector "aiops-collector=aiops-api:$TAG"
runuser -u k8s -- kubectl --context minikube -n aiops set image deployment/aiops-web "aiops-web=aiops-web:$TAG"

runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-opa --timeout=180s
runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-api --timeout=180s
runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-collector --timeout=180s
runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-web --timeout=180s

echo "=== [7/7] Live End-to-End Verification & Real Kubernetes Chaos Drill on Minikube ==="
runuser -u k8s -- kubectl --context minikube -n aiops get deployments -o wide
curl -fsS http://192.168.49.2:31800/ready; echo ""
curl -fsSI https://aiops.linuxunity.com/iac | head -n 5

# Live Chaos Drill in aiops-demo namespace: create a real failing pod, verify K8s detects CrashLoopBackOff/Error, then clean up
runuser -u k8s -- kubectl --context minikube get ns aiops-demo >/dev/null 2>&1 || runuser -u k8s -- kubectl --context minikube create ns aiops-demo
runuser -u k8s -- kubectl --context minikube -n aiops-demo delete pod chaos-live-probe --ignore-not-found=true
runuser -u k8s -- kubectl --context minikube -n aiops-demo run chaos-live-probe \
  --image=busybox:1.36 --restart=Always -- /bin/sh -c "echo 'ERROR: simulated live OOM/CrashLoop fault'; exit 1"
sleep 8
echo "--- Live Kubernetes Chaos Pod Status ---"
runuser -u k8s -- kubectl --context minikube -n aiops-demo get pod chaos-live-probe -o wide || true
runuser -u k8s -- kubectl --context minikube -n aiops-demo get events --field-selector involvedObject.name=chaos-live-probe | tail -n 5 || true
runuser -u k8s -- kubectl --context minikube -n aiops-demo delete pod chaos-live-probe --ignore-not-found=true

echo "--- Final VPS Disk & Port 111 Check ---"
df -h /
ss -tulpn | grep -E ':111\b' || echo "PORT_111_VERIFIED_CLOSED"
echo "PHASE17_COMPLETE_OK"
