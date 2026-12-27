#!/usr/bin/env bash
# Deploys the current commit to the AIOps installation on this VPS (minikube).
#   scripts/dev/deploy_vps.sh plan | apply | rollback | docs
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
CTX=${AIOPS_CONTEXT:-minikube}; NS=aiops; HOME_DIR=${AIOPS_HOME:-/opt/aiops}; TARGET=${AIOPS_TARGET_NAMESPACE:-aiops-demo}
k() { kubectl --context "$CTX" "$@"; }
say() { printf '%s\n' "$*"; }
running() { k -n $NS get deploy aiops-api -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://'; }
site() { k -n $NS get cm aiops-api -o jsonpath='{.data.CORS_ORIGINS}' | cut -d, -f1; }
render() { # TAG FILE
  python3 - "$1" "$2" "$(site)" "$TARGET" "$CTX" "$(k get node "$CTX" -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}')" <<'P'
import json, sys
sys.path.insert(0, "scripts")
from render_minikube import render
tag, out, origin, target, node, ip = sys.argv[1:]
json.dump(render(origin.removeprefix("https://"), target, node, ip, tag)[0], open(out, "w"))
P
}
roll() { # FILE
  k apply -f "$1" | grep -v unchanged || true
  local d
  for d in aiops-api aiops-collector aiops-web; do k -n $NS rollout status "deploy/$d" --timeout=90s | tail -1; done
}
verify() { # TAG
  local bad=0 url code; url=$(site)
  [ "$(running)" = "$1" ] || { say "FAIL  the API does not run $1"; bad=1; }
  k -n $NS exec deploy/aiops-api -- python -c "import urllib.request as u; assert u.urlopen('http://127.0.0.1:8000/ready', timeout=8).status == 200" 2>/dev/null || { say "FAIL  the API is not ready"; bad=1; }
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$url/now"); [ "$code" = 200 ] || { say "FAIL  the website answers $code"; bad=1; }
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$url/api/incidents"); [ "$code" = 401 ] || { say "FAIL  an anonymous API call answers $code instead of 401"; bad=1; }
  k -n $NS get pods --no-headers | awk '$3 != "Running" && $3 != "Completed" {print "FAIL  pod " $1 " is " $3; bad = 1} END {exit bad}' || bad=1
  [ $bad = 0 ] && say "ok    $1 is live and healthy"; return $bad
}
[ -z "$(git status --porcelain)" ] || [ "${1:-}" = rollback ] || { say "commit your changes first"; exit 1; }
SHA=$(git rev-parse --short=12 HEAD); WORK=$ROOT/.local/deploy/$SHA; mkdir -p "$WORK"

case ${1:-} in
  plan)
    rm -rf "$WORK/src"; mkdir -p "$WORK/src"; git archive HEAD | tar -xf - -C "$WORK/src"
    pids=(); for part in api web; do
      context=$WORK/src; [ $part = web ] && context=$WORK/src/apps/web
      docker image inspect "aiops-$part:$SHA" >/dev/null 2>&1 && continue
      docker build -q -t "aiops-$part:$SHA" -f "$WORK/src/apps/$part/Dockerfile" "$context" >"$WORK/build-$part.log" 2>&1 & pids+=($!)
    done
    for p in "${pids[@]}"; do wait "$p" || { tail -n 25 "$WORK"/build-*.log; exit 1; }; done
    render "$SHA" "$WORK/manifests.json"; k diff -f "$WORK/manifests.json" >"$WORK/diff" || [ $? = 1 ]
    say "running now: $(running)   planned: $SHA"
    grep -E '^[+-] ' "$WORK/diff" | grep -vE '^[+-] +(generation|image: aiops-(api|web)):?' | sort | uniq -c | head -40 || true
    grep -E '^[+-] +image:' "$WORK/diff" | sort | uniq -c || true
    df -h --output=avail,pcent / | tail -1;;
  apply)
    [ -s "$WORK/manifests.json" ] || { say "run plan first"; exit 1; }
    before=$(running); [ "$before" = "$SHA" ] || echo "$before" >"$ROOT/.local/deploy/previous"
    /usr/local/lib/aiops/backup.sh >"$WORK/backup.log" 2>&1 || { tail -n 5 "$WORK/backup.log"; say "backup failed, nothing was changed"; exit 1; }
    docker save "aiops-api:$SHA" "aiops-web:$SHA" | docker exec -i "$CTX" ctr -n k8s.io images import - >/dev/null
    release=$HOME_DIR/releases/${SHA:0:7}; mkdir -p "$release"; cp -a "$WORK/src/." "$release/"
    roll "$WORK/manifests.json"; ln -sfn "$release" "$HOME_DIR/current"; verify "$SHA";;
  rollback)
    before=$(cat "$ROOT/.local/deploy/previous" 2>/dev/null) || { say "no earlier version is recorded"; exit 1; }
    render "$before" "$ROOT/.local/deploy/rollback.json"; roll "$ROOT/.local/deploy/rollback.json"
    [ -d "$HOME_DIR/releases/${before:0:7}" ] && ln -sfn "$HOME_DIR/releases/${before:0:7}" "$HOME_DIR/current"; verify "$before";;
  docs)
    out=/var/www/aiops-docs; new=$WORK/site; mkdir -p "$new"
    docker run --rm -v "$ROOT:/d:ro" -v "$new:/out" python:3.12-slim sh -c 'cp -r /d/docs /d/mkdocs.yml /d/scripts /d/docs-requirements.txt /tmp && cd /tmp && pip -q install --root-user-action=ignore -r docs-requirements.txt && python -m mkdocs build --strict -q -d /tmp/site && cp -r /tmp/site/. /out/'
    [ -s "$new/index.html" ] || { say "the site is empty, nothing was changed"; exit 1; }
    tar -czf "/var/backups/aiops/aiops-docs-before-$SHA.tgz" -C "$out" .; rsync -a --delete "$new/" "$out/"; say "ok    documentation published";;
  *) sed -n '2,3p' "$0"; exit 2;;
esac
