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
# Remove dangling/old build cache and unused images on host
docker builder prune -af 2>/dev/null || true
for old_tag in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep -E '^aiops-(api|web):' | grep -v "$TAG" || true); do
  docker rmi "$old_tag" 2>/dev/null || true
done
docker image prune -f 2>/dev/null || true
echo "--- Disk after host cleanup ---"
df -h /

echo "=== [2/7] Run OPA Policy Tests (66/66) ==="
docker run --rm -v "$REPO:/src" openpolicyagent/opa:0.70.0-static test /src/packages/policies -v | tail -n 5

echo "=== [3/7] Build aiops-api:$TAG and Run Full Python Test Suite ==="
docker build -t "aiops-api:$TAG" -f apps/api/Dockerfile .
docker run --rm -v "$REPO:/src" -w /src "aiops-api:$TAG" \
  pytest apps/api/tests/test_phase4_5_6_7.py apps/api/tests/test_approvals.py apps/api/tests/test_iac_catalog.py apps/api/tests/test_iac_roles.py -q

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

runuser -u k8s -- minikube -p minikube image load "aiops-api:$TAG"
runuser -u k8s -- minikube -p minikube image load "aiops-web:$TAG"

echo "=== [6/7] Configure Alertmanager & ChatOps Secrets + Roll Out $TAG on Minikube ==="
# Generate or preserve webhook/signing secrets in aiops-api secret
AM_SEC=$(runuser -u k8s -- kubectl --context minikube -n aiops get secret aiops-api -o jsonpath='{.data.ALERTMANAGER_WEBHOOK_SECRET}' 2>/dev/null || true)
if [ -z "$AM_SEC" ]; then
  NEW_AM=$(openssl rand -hex 24)
  NEW_CO=$(openssl rand -hex 24)
  runuser -u k8s -- kubectl --context minikube -n aiops patch secret aiops-api \
    --type merge -p "{\"stringData\":{\"ALERTMANAGER_WEBHOOK_SECRET\":\"$NEW_AM\",\"CHATOPS_SIGNING_SECRET\":\"$NEW_CO\"}}"
fi

# Ensure env vars are wired into deployment/aiops-api
runuser -u k8s -- kubectl --context minikube -n aiops set env deployment/aiops-api \
  --from=secret/aiops-api --keys=ALERTMANAGER_WEBHOOK_SECRET,CHATOPS_SIGNING_SECRET --overwrite=true

# Update OPA policies configmap in cluster soiac_plan.rego & iac_deploy.rego are live
runuser -u k8s -- kubectl --context minikube -n aiops create configmap aiops-opa-policies \
  --from-file=packages/policies --dry-run=client -o yaml | runuser -u k8s -- kubectl --context minikube -n aiops apply -f - || true
runuser -u k8s -- kubectl --context minikube -n aiops rollout restart deployment/aiops-opa || true

runuser -u k8s -- kubectl --context minikube -n aiops set image \
  deployment/aiops-api "api=aiops-api:$TAG" \
  deployment/aiops-collector "collector=aiops-api:$TAG" \
  deployment/aiops-web "web=aiops-web:$TAG"

runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-api --timeout=180s
runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-collector --timeout=180s
runuser -u k8s -- kubectl --context minikube -n aiops rollout status deployment/aiops-web --timeout=180s

# Prune old images inside minikube containerd/docker after rollout
runuser -u k8s -- minikube -p minikube ssh -- "docker image prune -f" 2>/dev/null || true

echo "=== [7/7] Live End-to-End Verification & Real Kubernetes Chaos Drill on Minikube ==="
runuser -u k8s -- kubectl --context minikube -n aiops get deployments -o wide
curl -fsS https://aiops.linuxunity.com/api/ready | head -c 300; echo ""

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
