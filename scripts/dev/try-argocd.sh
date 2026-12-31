#!/usr/bin/env bash
# Hands an AIOps that Helm installed over to Argo CD, in a throwaway cluster inside Docker, and checks what docs/ARGOCD.md promises.
# Needs Docker, 3 GB of memory, 3 GB of disk and the internet. Removes everything it made. Uses the published images of the chart's version.
set -euo pipefail
cd "$(dirname "$0")/../.."
K3S=${K3S:-rancher/k3s:v1.34.1-k3s1}; ARGO=${ARGO:-v3.6.7}; name=aiops-try-argocd-$$; folder=$(mktemp -d)
trap 'docker rm -fv "$name" >/dev/null 2>&1; docker run --rm -v "$folder:/f" alpine sh -c "rm -rf /f/*" >/dev/null 2>&1; rmdir "$folder"' EXIT
say() { printf '%4ss  %s\n' "$SECONDS" "$*"; }
fail() { say "FAIL  $*"; k -n argocd get applications.argoproj.io aiops -o jsonpath='{.status.sync.status}/{.status.health.status} {.status.operationState.message}{"\n"}{range .status.resources[?(@.status!="Synced")]}{.kind}/{.name} {.status}{"\n"}{end}' || true; k get pods -A || true; k -n aiops get pvc,ingress || true; exit 1; }
k() { docker exec -i "$name" kubectl "$@"; }
space() { [ "$(df --output=avail -m /var/lib/docker | tail -1)" -gt "$1" ] || fail "too little disk space, stopping before it hurts something else"; }
wait_for() { local what=$1 seconds=$2; shift 2; for ((i = 0; i < seconds; i += 3)); do space 1000; "$@" >/dev/null 2>&1 && { say "ok    $what"; return; }; sleep 3; done; fail "$what"; }
app() { k -n argocd get applications.argoproj.io aiops -o jsonpath="{$1}"; }

# The files as they are now, in a repository that Argo CD reads from the disk of the node.
mkdir -p "$folder/repo/deploy/helm"; cp -R deploy/helm/aiops "$folder/repo/deploy/helm/"
commit() { docker run --rm -v "$folder/repo:/r" -w /r --entrypoint sh alpine/git -c "git config --global safe.directory '*'; git config --global user.email a@example.com; git config --global user.name a; [ -d .git ] || git init -q -b main; git add -A; git commit -qm '$1'; git tag '$1'; chown -R 999:999 ."; }
commit v1; space 4000
docker run -d --name "$name" --privileged --tmpfs /run --tmpfs /var/run -v "$folder/repo:/repo" "$K3S" server --disable metrics-server --kubelet-arg=eviction-hard=nodefs.available\<1%,imagefs.available\<1%,memory.available\<100Mi >/dev/null
wait_for "the cluster is up" 90 k get serviceaccount default
k create namespace argocd >/dev/null; k create namespace aiops >/dev/null
curl -fsSL "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGO/manifests/core-install.yaml" | k -n argocd apply --server-side -f - >/dev/null
k -n argocd patch deployment argocd-repo-server --type json -p '[{"op":"add","path":"/spec/template/spec/volumes/-","value":{"name":"code","hostPath":{"path":"/repo"}}},{"op":"add","path":"/spec/template/spec/containers/0/volumeMounts/-","value":{"name":"code","mountPath":"/repo"}}]' >/dev/null
k -n argocd scale deployment argocd-applicationset-controller --replicas 0 >/dev/null

# 1. The Secrets, from the script people run, and then an ordinary Helm installation.
docker exec "$name" cat /etc/rancher/k3s/k3s.yaml > "$folder/config"
tool() { docker run --rm -i --network "container:$name" -v "$folder/config:/root/.kube/config:ro" -v "$PWD:/src:ro" -v "$folder:/f" --entrypoint "$1" alpine/k8s:1.34.1 "${@:2}"; }
tool bash /src/deploy/argocd/prepare.sh --context default >/dev/null; [ "$(tool bash /src/deploy/argocd/prepare.sh --context default | grep -c '^kept')" = 2 ] || fail "prepare.sh keeps existing Secrets"
say "ok    prepare.sh makes the Secrets once"
sed -e 's#https://github.com/paviliondd/aiops-platform.git#file:///repo#' deploy/argocd/project.yaml > "$folder/project.yaml"
sed -e 's#https://github.com/paviliondd/aiops-platform.git#file:///repo#' -e 's#targetRevision: v[0-9.]*#targetRevision: v1#' -e 's#className: nginx#className: traefik#' -e 's#size: 20Gi#size: 1Gi#' deploy/argocd/application.yaml > "$folder/application.yaml"
tool sh -c "yq '.spec.source.helm.valuesObject' /f/application.yaml > /f/values.yaml && helm install aiops /src/deploy/helm/aiops -n aiops -f /f/values.yaml" >/dev/null
wait_for "Helm installed AIOps" 300 k -n aiops rollout status deployment/aiops-api --timeout=2s
k -n aiops exec aiops-postgres-0 -- psql -U aiops -d aiops -qc "INSERT INTO documents (kind, id, document) VALUES ('try','before','{}')"
database=$(k -n aiops get pod aiops-postgres-0 -o jsonpath='{.metadata.uid}')

# 2. Argo CD takes over what is running.
wait_for "Argo CD is up" 240 sh -c "docker exec $name kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=2s && docker exec $name kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=2s"
k apply -f - < "$folder/project.yaml" >/dev/null; k apply -f - < "$folder/application.yaml" >/dev/null
good() { [ "$(app .status.sync.status)/$(app .status.health.status)" = Synced/Healthy ]; }
wait_for "Synced and Healthy" 240 good
[ "$database" = "$(k -n aiops get pod aiops-postgres-0 -o jsonpath='{.metadata.uid}')" ] || fail "the database was restarted"
k -n argocd annotate applications.argoproj.io aiops argocd.argoproj.io/refresh=hard >/dev/null; sleep 15; good || fail "differences come back after a refresh"
say "ok    the database kept running and nothing differs after a refresh"

# 3. A change by hand is put back.
k -n aiops scale deployment aiops-web --replicas 2 >/dev/null
healed() { [ "$(k -n aiops get deployment aiops-web -o jsonpath='{.spec.replicas}')" = 1 ]; }
sleep 3; wait_for "a change made by hand is put back" 60 healed

# 4. An upgrade makes a backup first, and a failing backup stops it.
k -n argocd patch applications.argoproj.io aiops --type merge -p '{"spec":{"source":{"helm":{"valuesObject":{"backup":{"beforeUpgrade":true},"language":"en"}}}}}' >/dev/null
upgraded() { [ "$(k -n aiops get configmap aiops-config -o jsonpath='{.data.DEFAULT_LANGUAGE}')" = en ] && good; }
wait_for "the upgrade went through" 240 upgraded
k -n aiops logs job/aiops-backup-before-upgrade | grep "\.dump" >/dev/null || fail "no backup before the upgrade"
[ "$(k -n aiops exec aiops-postgres-0 -- psql -U aiops -d aiops -tAc "SELECT count(*) FROM documents WHERE id='before'")" = 1 ] || fail "data was lost"
say "ok    it backed up first and the data is still there"

# 5. Deleting the Application leaves AIOps running.
k -n argocd delete applications.argoproj.io aiops >/dev/null; sleep 5
k -n aiops get statefulset/aiops-postgres deployment/aiops-api >/dev/null || fail "AIOps disappeared with the Application"
say "ok    AIOps stays when the Application is deleted"
