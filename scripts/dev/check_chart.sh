#!/usr/bin/env bash
# Lints the chart, renders its variants and checks what must hold in each. HELM may be a longer command.
set -euo pipefail
cd "$(dirname "$0")/../.."; CHART=$PWD/deploy/helm/aiops; OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT
${HELM:-helm} lint --strict "$CHART"
render() { local name=$1; shift; ${HELM:-helm} template aiops "$CHART" -n aiops "$@" > "$OUT/$name"; }
has()  { grep -E -- "$2" "$OUT/$1" >/dev/null || { echo "FAIL  $1 lacks: $2"; exit 1; }; }
hasnt(){ if grep -E -- "$2" "$OUT/$1"; then echo "FAIL  $1 must not contain: $2"; exit 1; fi; }
render default & render limited --set 'cluster.namespaces={shop,api}' --set executor.enabled=true --set openshift=true --set collector.readNodes=false &
render ingress --set persistence.enabled=false --set backup.enabled=false --set ingress.enabled=true --set ingress.host=aiops.example.com &
render nodeport --set panel.expose=NodePort --set panel.nodePort=31281 --set 'panel.addresses={203.0.113.7,aiops.example.com}' & render balancer --set panel.expose=LoadBalancer &
wait
for f in default limited ingress nodeport balancer; do [ -s "$OUT/$f" ] || { echo "FAIL  $f did not render"; exit 1; }; hasnt $f 'nodes/proxy|resources: *\[?"?secrets'; has $f 'name: PANEL_ENTRY'; done
# Nothing is reachable from outside the cluster unless it was asked for.
for f in default limited ingress; do hasnt $f 'type: (NodePort|LoadBalancer)'; hasnt $f 'aiops-panel-tls'; done
has nodeport 'type: NodePort'; has nodeport 'nodePort: 31281'; has nodeport 'aiops-panel-tls'; has balancer 'type: LoadBalancer'
# The web server itself only listens inside its pod: every visitor passes the secret address first.
has nodeport '127\.0\.0\.1'; has default 'nodes/stats'; hasnt limited 'nodes/stats|stats_account'
echo "the chart is fine"
