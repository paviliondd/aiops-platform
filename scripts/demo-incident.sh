#!/usr/bin/env bash
# Runs one real incident from start to finish: deploy a sample app, break it, wait until AIOps finds and
# explains it, repair it, and wait until AIOps confirms the recovery. Uses only the namespace aiops-demo.
#   scripts/demo-incident.sh [--yes] [--keep] [--manual-fix] [--context NAME] [--namespace aiops] [--lang vi|en]
# --manual-fix leaves the broken app for you to repair from the interface (needs ./install.sh fixes on).
set -euo pipefail

NS=aiops; DEMO=aiops-demo; APP=checkout; CONTEXT=""; YES=0; KEEP=0; MANUAL=0; LIMIT=240
case "${AIOPS_LANG:-${LC_ALL:-${LANG:-}}}" in vi*) L="vi" ;; *) L="en" ;; esac
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1 ;; --keep) KEEP=1 ;; --manual-fix) MANUAL=1; KEEP=1 ;;
    --context) CONTEXT=$2; shift ;; --namespace) NS=$2; shift ;; --lang) L=$2; shift ;;
    *) echo "Unknown option $1" >&2; exit 2 ;;
  esac; shift
done
say() { if [ "$L" = vi ]; then printf '%s\n' "$1"; else printf '%s\n' "$2"; fi; }
die() { { printf '✗ '; say "$1" "$2"; } >&2; exit 1; }
# The kubectl that comes with k3s does not read ~/.kube/config by itself.
if [ -z "${KUBECONFIG:-}" ] && [ -s "$HOME/.kube/config" ]; then export KUBECONFIG="$HOME/.kube/config"; fi
k() { if [ -n "$CONTEXT" ]; then kubectl --context "$CONTEXT" "$@"; else kubectl "$@"; fi; }

k -n "$NS" get deploy aiops-api >/dev/null 2>&1 || die "Chưa cài AIOps trong namespace $NS." "AIOps is not installed in namespace $NS."
if k get namespace "$DEMO" >/dev/null 2>&1 && [ "$(k get namespace "$DEMO" -o jsonpath='{.metadata.labels.aiops-sample}')" != true ]; then
  die "Namespace $DEMO đã có và không do script này tạo nên tôi không động vào." "Namespace $DEMO already exists and was not made by this script, so it is left alone."
fi
if [ "$YES" = 0 ]; then
  say "Sẽ tạo namespace $DEMO trên context $(k config current-context 2>/dev/null) rồi cố ý làm hỏng một ứng dụng mẫu trong đó." "This creates namespace $DEMO on context $(k config current-context 2>/dev/null) and breaks a sample application inside it on purpose."
  printf '[y/N] '; read -r reply; case "$reply" in y|Y|c|C) ;; *) exit 0 ;; esac
fi

# Calls the API from inside its own pod, so no port has to be opened. The password goes through stdin.
api() {
  { k -n "$NS" get secret aiops-secrets -o jsonpath='{.data.LOCAL_ADMIN_PASSWORD}'; echo; } | k -n "$NS" exec -i deploy/aiops-api -- python -c '
import base64, json, os, sys, urllib.request as u
def call(path, body=None, token=None):
    head = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    return json.load(u.urlopen(u.Request("http://127.0.0.1:8000" + path, json.dumps(body).encode() if body is not None else None, head), timeout=30))
password = base64.b64decode(sys.stdin.readline()).decode()
token = call("/api/auth/login", {"username": os.environ.get("LOCAL_ADMIN_USERNAME", "admin"), "password": password})["access_token"]
mode, lang, demo = sys.argv[1:4]
rows = call("/api/incidents?namespace=%s&limit=5" % demo, token=token)["items"]
if mode == "found":
    row = next((r for r in rows if r["status"] != "resolved"), None)
    if not row: sys.exit(1)
    row = call("/api/incidents/" + row["id"], token=token)
    findings = (row.get("diagnosis") or {}).get("findings") or []
    if not findings: sys.exit(1)
    print("  [%s] %s" % (row["severity"], row["workload"]["kind"] + "/" + row["workload"]["name"]))
    for f in findings[:2]:
        print("  - %s\n    %s" % (f["title"][lang], f["cause"][lang]))
        for step in f["steps"][:3]: print("      * " + step["title"][lang])
elif mode == "logs":
    items = call("/api/error-logs?namespace=%s&hours=1" % demo, token=token)["items"]
    if not items: sys.exit(1)
    for item in items[:3]: print("  %sx  %s" % (item.get("total") or item.get("count"), item.get("sample") or item.get("template")))
else:
    sys.exit(0 if rows and all(r["status"] == "resolved" for r in rows) else 1)
' "$1" "$L" "$DEMO" 2>/dev/null
}
wait_for() { # wait_for MODE ; prints how long it took
  local start=$SECONDS out
  until out=$(api "$1"); do [ $((SECONDS - start)) -lt "$LIMIT" ] || return 1; sleep 4; done
  [ -z "$out" ] || printf '%s\n' "$out"; TOOK=$((SECONDS - start))
}

finish() { [ "$KEEP" = 1 ] || k delete namespace "$DEMO" --wait=false >/dev/null 2>&1 || true; }
trap finish EXIT

say "1. Triển khai ứng dụng mẫu khỏe mạnh" "1. Deploy a healthy sample application"
IMAGE=$(k -n "$NS" get deploy aiops-api -o jsonpath='{.spec.template.spec.containers[0].image}') # already on the node
PULL=$(k -n "$NS" get deploy aiops-api -o jsonpath='{.spec.template.spec.containers[0].imagePullPolicy}')
manifest() { # manifest DATABASE_URL
  cat <<Y
apiVersion: v1
kind: Namespace
metadata: {name: $DEMO, labels: {aiops-sample: "true"}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: $APP, namespace: $DEMO, annotations: {kubernetes.io/change-cause: "$2"}}
spec:
  replicas: 1
  progressDeadlineSeconds: 60
  selector: {matchLabels: {app: $APP}}
  strategy: {type: Recreate}
  template:
    metadata: {labels: {app: $APP}}
    spec:
      automountServiceAccountToken: false
      terminationGracePeriodSeconds: 1
      securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: app
          image: $IMAGE
          imagePullPolicy: $PULL
          env: [{name: CATALOG_HOST, value: "$1"}]
          command: [python, -u, -c]
          args:
            - |
              import os, socket, sys, time
              host = os.environ["CATALOG_HOST"]
              print("checkout starting, catalog =", host, flush=True)
              try:
                  socket.getaddrinfo(host, 443)
              except OSError as error:
                  print("ERROR cannot reach catalog database at %s: %s" % (host, error), file=sys.stderr, flush=True)
                  time.sleep(1)
                  sys.exit(1)
              print("checkout ready", flush=True)
              while True: time.sleep(60)
          resources: {requests: {cpu: 10m, memory: 32Mi}, limits: {memory: 64Mi}}
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
Y
}
manifest kubernetes.default.svc "sample release" | k apply -f - >/dev/null
k -n "$DEMO" rollout status deploy/$APP --timeout 120s >/dev/null || die "Ứng dụng mẫu không khởi động được." "The sample application did not start."

say "2. Làm hỏng cấu hình: trỏ tới một máy chủ không tồn tại" "2. Break the configuration: point it at a host that does not exist"
manifest catalog-db.missing.svc "point at the new catalog" | k apply -f - >/dev/null

say "3. Chờ AIOps phát hiện và giải thích…" "3. Wait for AIOps to find and explain it…"
wait_for found || die "AIOps chưa phát hiện sự cố sau ${LIMIT}s. Chạy ./install.sh doctor" "AIOps did not find the incident within ${LIMIT}s. Run ./install.sh doctor"
say "   Phát hiện sau ${TOOK}s." "   Found after ${TOOK}s."; FOUND=$TOOK
say "   Log lỗi đã lưu:" "   Error logs kept:"
wait_for logs || die "AIOps chưa lưu log lỗi." "AIOps did not keep the error log."

if [ "$MANUAL" = 1 ]; then say "Ứng dụng vẫn đang hỏng. Hãy mở mục Sự cố trong giao diện để xử lý." "The application is still broken. Open Incidents in the interface to repair it."; exit 0; fi

say "4. Khôi phục bản trước" "4. Return to the previous version"
k -n "$DEMO" rollout undo deploy/$APP >/dev/null 2>&1
k -n "$DEMO" rollout status deploy/$APP --timeout 120s >/dev/null
say "5. Chờ AIOps xác nhận đã phục hồi (cần vài phút chạy ổn định)…" "5. Wait for AIOps to confirm the recovery (it wants a few stable minutes)…"
LIMIT=$(( $(k -n "$NS" get configmap aiops-config -o jsonpath='{.data.AUTO_RESOLVE_MINUTES}' 2>/dev/null | grep -E '^[0-9]+$' || echo 10) * 60 + 180 ))
wait_for recovered || die "Sự cố chưa được đóng sau ${LIMIT}s." "The incident was not closed within ${LIMIT}s."
say "✓ Xong: phát hiện sau ${FOUND}s, xác nhận phục hồi sau ${TOOK}s." "✓ Done: found after ${FOUND}s, recovery confirmed after ${TOOK}s."
