#!/usr/bin/env bash
# Makes the namespace and the two Secrets that Argo CD must not know. Existing Secrets are kept, so it is safe to run again.
#   deploy/argocd/prepare.sh --context NAME [--namespace aiops]
set -euo pipefail
context=""; namespace=aiops
while [ $# -gt 0 ]; do case $1 in --context) context=${2:?}; shift 2;; --namespace) namespace=${2:?}; shift 2;; *) echo "unknown option: $1" >&2; exit 2;; esac; done
[ -n "$context" ] || { echo "Say which cluster: --context NAME. Yours are:" >&2; kubectl config get-contexts -o name >&2; exit 2; }
k() { kubectl --context "$context" "$@"; }
random() { LC_ALL=C tr -dc 'a-zA-Z0-9' < <(head -c 4096 /dev/urandom) | cut -c "1-$1"; }
missing() { ! k -n "$namespace" get secret "$1" >/dev/null 2>&1; }
k get namespace "$namespace" >/dev/null 2>&1 || k create namespace "$namespace"
# Values go through standard input, never through arguments: other people on this machine can read those.
if missing aiops-secrets; then
  database=$(random 40)
  k -n "$namespace" create -f - >/dev/null <<EOF
{"apiVersion":"v1","kind":"Secret","type":"Opaque","metadata":{"name":"aiops-secrets","labels":{"app.kubernetes.io/part-of":"aiops"}},"stringData":{
"POSTGRES_PASSWORD":"$database","DATABASE_URL":"postgresql://aiops:$database@aiops-postgres:5432/aiops","LOCAL_AUTH_SECRET":"$(random 64)",
"CONNECTIONS_KEY":"$(random 64)","LOCAL_ADMIN_PASSWORD":"$(random 20)-$(random 4)"}}
EOF
  echo "made the Secret aiops-secrets"
else echo "kept the Secret aiops-secrets"; fi
if missing aiops-panel; then
  k -n "$namespace" create -f - >/dev/null <<EOF
{"apiVersion":"v1","kind":"Secret","type":"Opaque","metadata":{"name":"aiops-panel","labels":{"app.kubernetes.io/part-of":"aiops"}},"stringData":{"PANEL_ENTRY":"$(random 16)"}}
EOF
  echo "made the Secret aiops-panel"
else echo "kept the Secret aiops-panel"; fi
cat <<EOF

The first password of the account "admin", and the secret part of the address (https://YOUR-HOST/THAT-PART):
  kubectl --context $context -n $namespace get secret aiops-secrets -o jsonpath='{.data.LOCAL_ADMIN_PASSWORD}' | base64 -d; echo
  kubectl --context $context -n $namespace get secret aiops-panel -o jsonpath='{.data.PANEL_ENTRY}' | base64 -d; echo
Keep a copy of both Secrets outside the cluster: without aiops-secrets a backup of the database cannot be read completely.
EOF
