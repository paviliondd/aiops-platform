#!/usr/bin/env bash
# AIOps control panel: installs into whichever Kubernetes cluster kubectl points at, then manages it.
#   ./install.sh                 menu
#   ./install.sh install         detect the cluster, ask what is unclear, install or upgrade
#                                a Linux machine without Kubernetes can get k3s first (asks, or --install-cluster)
#   ./install.sh help            every command and option
# Works with bash 3.2 or newer on Linux and macOS.
set -euo pipefail
umask 077

VERSION="0.6.0" # x-release-please-version
REPO="${AIOPS_REPO:-paviliondd/aiops-platform}"
REF="${AIOPS_REF:-main}"
HELM_VERSION="v3.19.0"
K3S_VERSION="v1.37.4+k3s1" ; K3S_SHA256="ed01f89fd977bf20ac1516bbebf8370bf3ddbaa55dac8aba610956a4c78cc00b" # of its install script
RELEASE="aiops"
NS="aiops"
CONTEXT="" ; CLUSTER_ID="" ; CLUSTER_NAME="" ; ENVIRONMENT="" ; NAMESPACES="" ; STORAGE_CLASS="" ; EPHEMERAL=0 ; ADD_STORAGE=0 ; ADD_CLUSTER=0
REGISTRY="" ; TAG="" ; PUSH=0 ; BUILD="" ; HOST="" ; TLS_SECRET="" ; INGRESS_CLASS="" ; NODE_PORT="" ; PULL_SECRET="" ; PROM_URL=""
YES=0 ; DRY=0 ; DELETE_DATA=0 ; PORT=8080 ; ADDRESS="127.0.0.1" ; FIXES=""
AI_PROVIDER="" ; AI_MODEL="" ; AI_KEY_ENV="" ; AI_URL="" ; AI_PRICE_IN="" ; AI_PRICE_OUT="" ; CHANNEL="" ; LOG_SOURCES="" ; WATCH_CONFIGMAPS=0
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/aiops"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

case "${AIOPS_LANG:-${LC_ALL:-${LANG:-}}}" in vi*) L="vi" ;; *) L="en" ;; esac

# ------------------------------------------------------------------ output and questions
if [ -t 1 ]; then B=$'\033[1m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; D=$'\033[2m'; N=$'\033[0m'; else B=''; G=''; Y=''; R=''; D=''; N=''; fi
m()    { if [ "$L" = vi ]; then printf '%s' "$1"; else printf '%s' "$2"; fi; }
say()  { m "$1" "$2"; printf '\n'; }
ok()   { printf '%s✓%s ' "$G" "$N"; say "$1" "$2"; }
warn() { printf '%s!%s ' "$Y" "$N"; say "$1" "$2"; }
die()  { { printf '%s✗%s ' "$R" "$N"; say "$1" "$2"; } >&2; exit 1; }
title(){ printf '\n%s' "$B"; m "$1" "$2"; printf '%s\n' "$N"; }
row()  { printf '  %s: %s\n' "$(m "$1" "$2")" "$3"; }
have() { command -v "$1" >/dev/null 2>&1; }
tty()  { [ "$YES" = 0 ] && { : </dev/tty; } 2>/dev/null; }

ask() { # ask VAR "vi" "en" default
  local reply=""
  if tty; then printf '%s%s [%s]: ' "$(m "$2" "$3")" "" "$4" >/dev/tty; IFS= read -r reply </dev/tty || true; fi
  printf -v "$1" '%s' "${reply:-$4}"
}
secret() { # secret VAR "vi" "en"   (never echoed)
  local reply=""
  tty || die "Thiếu $1. Hãy đặt biến môi trường rồi chạy lại." "$1 is missing. Set it as an environment variable and run again."
  printf '%s: ' "$(m "$2" "$3")" >/dev/tty; IFS= read -rs reply </dev/tty || true; printf '\n' >/dev/tty
  printf -v "$1" '%s' "$reply"
}
confirm() { # confirm "vi" "en" ; yes without a terminal only with --yes
  [ "$YES" = 1 ] && return 0
  tty || die "Cần xác nhận. Thêm --yes nếu bạn chắc chắn." "Confirmation needed. Add --yes if you are sure."
  local reply; printf '%s [y/N]: ' "$(m "$1" "$2")" >/dev/tty; IFS= read -r reply </dev/tty || true
  case "$reply" in y|Y|yes|c|C|co|có) return 0 ;; *) return 1 ;; esac
}
json() { # JSON string
  local s=$1; s=${s//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\n'/\\n}; s=${s//$'\t'/\\t}; s=${s//$'\r'/}; printf '"%s"' "$s"
}
json_list() { set -f; local out="" item; for item in $(printf '%s' "$1" | tr ',' ' '); do out="$out${out:+,}$(json "$item")"; done; set +f; printf '[%s]' "$out"; }

usage() {
  if [ "$L" = vi ]; then cat <<'U'
AIOps: cài và quản lý trên cụm Kubernetes hiện tại

  ./install.sh [lệnh] [tùy chọn]

Lệnh
  (không có)     mở menu
  detect         xem cụm và những gì sẽ được chọn; không thay đổi gì
  install        cài mới hoặc nâng cấp (giữ nguyên mật khẩu và dữ liệu)
  status         tình trạng hệ thống
  open           mở giao diện qua cổng trên máy này
  password       xem tài khoản quản trị ban đầu
  ai             kết nối nhà cung cấp AI
  notify         gửi cảnh báo tới Telegram, Slack, Teams, email, PagerDuty…
  webhook        lấy địa chỉ và token để Grafana, Sentry, CloudWatch… gửi cảnh báo vào
  fixes on|off   cho phép hoặc tắt việc thực thi thay đổi đã duyệt (mặc định: tắt)
  expose         mở giao diện qua Ingress
  doctor         tìm lỗi thường gặp và cách sửa
  backup         sao lưu database ngay
  uninstall      gỡ cài đặt (giữ dữ liệu, trừ khi thêm --delete-data)

Tùy chọn
  --context TÊN          dùng kubeconfig context này
  --namespace TÊN        namespace để cài (mặc định: aiops)
  --watch a,b            chỉ theo dõi các namespace này (mặc định: tất cả)
  --env dev|staging|production   production cần hai người duyệt mỗi thay đổi
  --name "TÊN"           tên cụm hiển thị
  --storage-class TÊN    StorageClass cho database
  --install-cluster      máy Linux chưa có Kubernetes: cài k3s trước (cần root hoặc sudo)
  --install-storage      cụm chưa có lưu trữ: cài local-path, giữ dữ liệu trên ổ đĩa của một node
  --ephemeral            không lưu dữ liệu; mất hết khi pod khởi động lại
  --host TÊN [--tls-secret TÊN] [--ingress-class TÊN]   mở qua Ingress
  --node-port SỐ         mở qua NodePort
  --prometheus URL       địa chỉ Prometheus (tự tìm nếu bỏ trống)
  --registry KHO [--push] [--tag THẺ] [--pull-secret TÊN]   dùng image từ kho này; --push để build và đẩy lên
  --build | --no-build   luôn build từ mã nguồn, hoặc không bao giờ
  --port SỐ, --address IP   cho lệnh open (mặc định 127.0.0.1:8080)
  --provider, --model, --key-env, --url, --price-in, --price-out   cho lệnh ai
  --channel TÊN          cho lệnh notify: telegram, email, slack, teams, lark, discord, viber, webhook, pagerduty, incidentio, servicenow, twilio
  --log-sources TỆP      JSON khai báo Loki, Elasticsearch, Graylog, Splunk, CloudWatch (xem docs/LOG-SOURCES.md)
  --watch-configmaps     ghi cả thay đổi ConfigMap vào dòng thời gian (cấp thêm quyền liệt kê ConfigMap)
  --lang vi|en   --yes   --dry-run
U
  else cat <<'U'
AIOps: install and manage on the current Kubernetes cluster

  ./install.sh [command] [options]

Commands
  (none)         open the menu
  detect         show the cluster and what would be chosen; changes nothing
  install        install or upgrade (keeps passwords and data)
  status         health of the platform
  open           open the interface through a port on this machine
  password       show the first administrator account
  ai             connect an AI provider
  notify         send alerts to Telegram, Slack, Teams, email, PagerDuty…
  webhook        show the address and token for Grafana, Sentry, CloudWatch… to push alerts in
  fixes on|off   allow or stop running approved changes (default: off)
  expose         publish the interface through an Ingress
  doctor         find common problems and how to fix them
  backup         back up the database now
  uninstall      remove (keeps data unless --delete-data is given)

Options
  --context NAME         use this kubeconfig context
  --namespace NAME       namespace to install into (default: aiops)
  --watch a,b            watch only these namespaces (default: all)
  --env dev|staging|production   production needs two approvers for each change
  --name "NAME"          cluster name to display
  --storage-class NAME   StorageClass for the database
  --install-cluster      a Linux machine without Kubernetes: install k3s first (needs root or sudo)
  --install-storage      cluster without storage: add local-path, which keeps data on one node's disk
  --ephemeral            store nothing; everything is lost when a pod restarts
  --host NAME [--tls-secret NAME] [--ingress-class NAME]   publish through an Ingress
  --node-port NUMBER     publish through a NodePort
  --prometheus URL       Prometheus address (found automatically when omitted)
  --registry REPO [--push] [--tag TAG] [--pull-secret NAME]   use images from this registry; --push builds and pushes
  --build | --no-build   always build from source, or never
  --port NUMBER, --address IP   for open (default 127.0.0.1:8080)
  --provider, --model, --key-env, --url, --price-in, --price-out   for ai
  --channel NAME         for notify: telegram, email, slack, teams, lark, discord, viber, webhook, pagerduty, incidentio, servicenow, twilio
  --log-sources FILE     JSON list of Loki, Elasticsearch, Graylog, Splunk or CloudWatch sources (see docs/LOG-SOURCES.md)
  --watch-configmaps     also record ConfigMap changes in the timeline (grants permission to list ConfigMaps)
  --lang vi|en   --yes   --dry-run
U
  fi
}

# ------------------------------------------------------------------ tools
KUBECTL="" ; HELM=""
k() { if [ -n "$CONTEXT" ]; then $KUBECTL --context "$CONTEXT" "$@"; else $KUBECTL "$@"; fi; }
kn() { k -n "$NS" "$@"; }
h() { if [ -n "$CONTEXT" ]; then "$HELM" --kube-context "$CONTEXT" -n "$NS" "$@"; else "$HELM" -n "$NS" "$@"; fi; }

# ------------------------------------------------------------------ a machine without Kubernetes
port_used() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

cluster_known() { # is there any cluster this account could use? An unreachable one counts: it must not get a second one next to it
  [ -n "$CONTEXT$ADMIN_CONFIG$GIVEN_CONFIG${KUBERNETES_SERVICE_HOST:-}" ] && return 0
  [ -n "$($KUBECTL config get-contexts -o name 2>/dev/null || true)" ]
}

need_cluster() { # need_cluster ask|"" : only installing may add one
  local f
  if [ -n "$KUBECTL" ] && cluster_known; then return; fi
  for f in $ADMIN_CONFIGS; do
    [ ! -e "$f" ] || die "Máy này đã có Kubernetes nhưng tài khoản của bạn không đọc được $f. Chạy lại bằng sudo." "This machine already runs Kubernetes, but your account cannot read $f. Run again with sudo."
  done
  if [ "${1:-}" = ask ]; then add_cluster; return; fi
  [ -n "$KUBECTL" ] || die "Chưa có kubectl. Cài theo https://kubernetes.io/docs/tasks/tools/ rồi chạy lại." "kubectl is missing. Install it from https://kubernetes.io/docs/tasks/tools/ and run again."
  die "kubectl chưa được nối tới cụm nào. Máy chưa có Kubernetes thì chạy: ./install.sh install" "kubectl is not connected to any cluster. If this machine has no Kubernetes yet, run: ./install.sh install"
}

add_cluster() {
  local memory disk exec_args="server" i
  if [ "$(uname -s)" != Linux ]; then
    die "Máy này chưa có Kubernetes. Trên macOS và Windows: cài Docker Desktop, mở Settings > Kubernetes > Enable Kubernetes, đợi chạy xong rồi chạy lại lệnh này." "This machine has no Kubernetes. On macOS and Windows: install Docker Desktop, turn on Settings > Kubernetes > Enable Kubernetes, wait until it runs, then run this command again."
  fi
  case "$(uname -m)" in x86_64|amd64|aarch64|arm64) ;; *) die "Chỉ hỗ trợ máy amd64 và arm64." "Only amd64 and arm64 machines are supported." ;; esac
  [ -d /run/systemd/system ] || have openrc-run || die "Máy này chưa có Kubernetes, và k3s cần systemd hoặc OpenRC. Trên WSL: thêm [boot] systemd=true vào /etc/wsl.conf rồi chạy wsl --shutdown. Trong container: hãy chạy trên máy chủ thật." "This machine has no Kubernetes, and k3s needs systemd or OpenRC. On WSL: add [boot] systemd=true to /etc/wsl.conf and run wsl --shutdown. Inside a container: run on the host instead."
  if port_used 6443; then die "Cổng 6443 đang được dùng, có thể máy này đã chạy Kubernetes. Hãy trỏ KUBECONFIG tới cụm đó." "Port 6443 is in use, so this machine may already run Kubernetes. Point KUBECONFIG at that cluster."; fi
  memory=$(awk '/^MemTotal:/{print int($2/1024)}' /proc/meminfo); disk=$(df -Pm /var/lib 2>/dev/null | awk 'NR==2{print $4}')
  [ "${memory:-0}" -ge 1800 ] || die "Máy chỉ có ${memory:-?} MB RAM. Cần ít nhất 2 GB, nên có 4 GB." "This machine has only ${memory:-?} MB of memory. At least 2 GB is needed, 4 GB is better."
  [ "${disk:-0}" -ge 6000 ] || die "Ổ đĩa chỉ còn ${disk:-?} MB trống. Cần ít nhất 6 GB." "Only ${disk:-?} MB of disk is free. At least 6 GB is needed."
  if [ "$ADD_CLUSTER" = 0 ]; then
    tty || die "Máy này chưa có Kubernetes. Thêm --install-cluster để cài k3s, hoặc trỏ KUBECONFIG tới cụm có sẵn." "This machine has no Kubernetes. Add --install-cluster to install k3s, or point KUBECONFIG at an existing cluster."
    title "Máy này chưa có Kubernetes" "This machine has no Kubernetes"
    say "Có thể cài k3s $K3S_VERSION, một bản Kubernetes gọn chạy như dịch vụ hệ thống. Gỡ bằng: k3s-uninstall.sh" "k3s $K3S_VERSION, a small Kubernetes that runs as a system service, can be installed. Remove it with: k3s-uninstall.sh"
    confirm "Cài k3s?" "Install k3s?" || exit 0
  fi
  [ "$(id -u)" = 0 ] || have sudo || die "Cần quyền root hoặc sudo để cài k3s." "Installing k3s needs root or sudo."
  # Its ingress controller takes ports 80 and 443 of the whole machine, so leave it out when a web server is there.
  if port_used 80 || port_used 443; then exec_args="server --disable traefik"; warn "Cổng 80 hoặc 443 đang được dùng nên không cài Ingress của k3s." "Port 80 or 443 is in use, so the k3s ingress is left out."; fi
  if have ufw && as_root ufw status 2>/dev/null | grep 'Status: active' >/dev/null; then
    warn "Tường lửa ufw đang bật. Nếu pod không nối được với nhau: ufw allow from 10.42.0.0/16; ufw allow from 10.43.0.0/16" "The ufw firewall is on. If pods cannot reach each other: ufw allow from 10.42.0.0/16; ufw allow from 10.43.0.0/16"
  elif have firewall-cmd && as_root firewall-cmd --state >/dev/null 2>&1; then
    warn "firewalld đang bật. Nếu pod không nối được với nhau, hãy thêm 10.42.0.0/16 và 10.43.0.0/16 vào zone trusted." "firewalld is on. If pods cannot reach each other, add 10.42.0.0/16 and 10.43.0.0/16 to the trusted zone."
  fi
  say "Đang cài k3s $K3S_VERSION (1–3 phút)…" "Installing k3s $K3S_VERSION (1–3 minutes)…"
  curl -fsSL --retry 3 -o "$TMP/k3s.sh" "https://raw.githubusercontent.com/k3s-io/k3s/$(printf '%s' "$K3S_VERSION" | sed 's/+/%2B/')/install.sh" || die "Không tải được k3s. Kiểm tra mạng rồi chạy lại." "Could not download k3s. Check the network and run again."
  [ "$(sha256 "$TMP/k3s.sh")" = "$K3S_SHA256" ] || die "Script k3s tải về sai mã kiểm tra nên không dùng." "The k3s script failed its checksum and was not used."
  as_root env INSTALL_K3S_VERSION="$K3S_VERSION" INSTALL_K3S_EXEC="$exec_args" sh "$TMP/k3s.sh" >"$TMP/k3s.log" 2>&1 || { tail -15 "$TMP/k3s.log" >&2; die "Không cài được k3s." "k3s could not be installed."; }
  mkdir -p "$HOME/.kube"; if [ -s "$HOME/.kube/config" ]; then cp "$HOME/.kube/config" "$HOME/.kube/config.before-k3s"; fi
  as_root cat /etc/rancher/k3s/k3s.yaml | sed "s/: default\$/: k3s-$(hostname | tr '[:upper:]' '[:lower:]')/" > "$HOME/.kube/config"
  find_kubectl; [ -n "$KUBECTL" ] || KUBECTL="/usr/local/bin/k3s kubectl"
  for i in $(seq 60); do $KUBECTL get nodes 2>/dev/null | grep ' Ready ' >/dev/null && break; sleep 3; done
  $KUBECTL get nodes 2>/dev/null | grep ' Ready ' >/dev/null || { $KUBECTL get nodes >&2 || true; die "k3s chưa sẵn sàng sau 3 phút. Xem: journalctl -u k3s -n 50" "k3s was not ready after 3 minutes. See: journalctl -u k3s -n 50"; }
  for i in $(seq 40); do $KUBECTL get storageclass 2>/dev/null | grep '(default)' >/dev/null && break; sleep 3; done
  ok "k3s đã chạy." "k3s is running."
  if [ "$(id -u)" != 0 ]; then say "  Để tự dùng kubectl, thêm vào ~/.profile: export KUBECONFIG=\$HOME/.kube/config" "  To use kubectl yourself, add to ~/.profile: export KUBECONFIG=\$HOME/.kube/config"; fi
}

KUBECTL="" ; GIVEN_CONFIG="${KUBECONFIG:-}" ; ADMIN_CONFIG="" ; ADMIN_CONFIGS="/etc/rancher/k3s/k3s.yaml /etc/rancher/rke2/rke2.yaml /etc/kubernetes/admin.conf /var/snap/microk8s/current/credentials/client.config"
find_kubectl() {
  if have kubectl; then KUBECTL=kubectl; elif have oc; then KUBECTL=oc; elif have k3s; then KUBECTL="k3s kubectl"
  elif have microk8s; then KUBECTL="microk8s kubectl"; elif have minikube; then KUBECTL="minikube kubectl --"
  fi
  if [ -z "${KUBECONFIG:-}" ] && [ ! -s "$HOME/.kube/config" ] && [ -z "${KUBERNETES_SERVICE_HOST:-}" ]; then
    local f; for f in $ADMIN_CONFIGS; do
      if [ -r "$f" ]; then export KUBECONFIG="$f"; ADMIN_CONFIG="$f"; break; fi
    done
  fi
  # The kubectl that comes with k3s ignores ~/.kube/config and fails on root's file unless it is told.
  if [ -z "${KUBECONFIG:-}" ] && [ -s "$HOME/.kube/config" ]; then export KUBECONFIG="$HOME/.kube/config"; fi
}

sha256() { if have sha256sum; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

find_helm() {
  if have helm && helm version --short 2>/dev/null | grep -E '^v(3\.(1[4-9]|[2-9][0-9])|[4-9])' >/dev/null; then HELM=helm; return; fi
  HELM="$CACHE/helm-$HELM_VERSION"
  [ -x "$HELM" ] && return
  local os arch want file
  os=$(uname -s | tr '[:upper:]' '[:lower:]'); case "$(uname -m)" in x86_64|amd64) arch=amd64 ;; aarch64|arm64) arch=arm64 ;; *) arch=unknown ;; esac
  case "$os-$arch" in
    linux-amd64)  want=a7f81ce08007091b86d8bd696eb4d86b8d0f2e1b9f6c714be62f82f96a594496 ;;
    linux-arm64)  want=440cf7add0aee27ebc93fada965523c1dc2e0ab340d4348da2215737fc0d76ad ;;
    darwin-amd64) want=09a108c0abda42e45af172be65c49125354bf7cd178dbe10435e94540e49c7b9 ;;
    darwin-arm64) want=31513e1193da4eb4ae042eb5f98ef9aca7890cfa136f4707c8d4f70e2115bef6 ;;
    *) die "Hãy cài Helm 3.14 trở lên cho $os/$arch." "Install Helm 3.14 or newer for $os/$arch." ;;
  esac
  file="helm-$HELM_VERSION-$os-$arch.tar.gz"
  say "Đang tải Helm $HELM_VERSION…" "Downloading Helm $HELM_VERSION…"
  curl -fsSL --retry 3 -o "$TMP/$file" "https://get.helm.sh/$file" || die "Không tải được Helm." "Could not download Helm."
  [ "$(sha256 "$TMP/$file")" = "$want" ] || die "Helm tải về sai mã kiểm tra nên không dùng." "The Helm download failed its checksum and was not used."
  mkdir -p "$CACHE"; tar -xzf "$TMP/$file" -C "$TMP"; install -m 0755 "$TMP/$os-$arch/helm" "$HELM"
}

SOURCE=""
find_source() { # the repository this script belongs to, or a downloaded copy
  local here=""; here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
  if [ -f "$here/deploy/helm/aiops/Chart.yaml" ]; then SOURCE="$here"; return; fi
  say "Đang tải mã nguồn ${REPO}@${REF}…" "Downloading source ${REPO}@${REF}…"
  mkdir -p "$TMP/src"
  curl -fsSL --retry 3 "https://codeload.github.com/$REPO/tar.gz/$REF" | tar -xz -C "$TMP/src" --strip-components 1 || die "Không tải được mã nguồn." "Could not download the source."
  SOURCE="$TMP/src"
  [ -f "$SOURCE/deploy/helm/aiops/Chart.yaml" ] || die "Bản $REF không có chart cài đặt." "Version $REF has no installation chart."
}

# ------------------------------------------------------------------ detection (read only)
DISTRO="" ; DISTRO_NAME="" ; LOCAL=0 ; K8S="" ; NODES=0 ; ARCHS="" ; INGRESSES="" ; METRICS=0 ; DEFAULT_SC="" ; ALL_SC="" ; OPENSHIFT=false ; INSTALLED="" ; NODE1=""

choose_context() {
  [ -n "$CONTEXT" ] && { $KUBECTL config get-contexts "$CONTEXT" >/dev/null 2>&1 || die "Không có context $CONTEXT." "There is no context $CONTEXT."; return; }
  local current all count choice i=0 c
  current=$($KUBECTL config current-context 2>/dev/null || true)
  all=$($KUBECTL config get-contexts -o name 2>/dev/null || true); count=$(printf '%s\n' "$all" | grep -c . || true)
  if [ "$count" -gt 1 ] && tty && [ "${1:-}" = ask ]; then
    title "Chọn cụm" "Choose a cluster"
    for c in $all; do i=$((i+1)); printf '  %s) %s%s\n' "$i" "$c" "$([ "$c" = "$current" ] && m '  (đang dùng)' '  (current)')"; done
    ask choice "Số" "Number" "$(printf '%s\n' "$all" | grep -nxF -- "$current" | cut -d: -f1 | head -1)"
    current=$(printf '%s\n' "$all" | sed -n "${choice:-1}p")
    [ -n "$current" ] || die "Lựa chọn không hợp lệ." "That choice is not valid."
  fi
  CONTEXT="$current"
}

detect() {
  local version provider labels name
  version=$(k get --raw /version 2>"$TMP/err" | tr -d ' \n' || true)
  [ -n "$version" ] || die "Không kết nối được tới cụm${CONTEXT:+ $CONTEXT}: $(tail -1 "$TMP/err")" "Cannot reach the cluster${CONTEXT:+ $CONTEXT}: $(tail -1 "$TMP/err")"
  K8S=$(printf '%s' "$version" | sed -n 's/.*"gitVersion":"\([^"]*\)".*/\1/p')
  k get nodes -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.providerID}{"\t"}{.status.nodeInfo.architecture}{"\t"}{.metadata.labels}{"\n"}{end}' > "$TMP/nodes" 2>/dev/null || true
  NODES=$(grep -c . "$TMP/nodes" || true); NODE1=$(head -1 "$TMP/nodes" | cut -f1); ARCHS=$(cut -f3 "$TMP/nodes" | sort -u | tr '\n' ' ' | sed 's/ $//')
  provider=$(head -1 "$TMP/nodes" | cut -f2); labels=$(cut -f4 "$TMP/nodes" | head -1); name=$NODE1
  k api-versions 2>/dev/null > "$TMP/apis" || true
  if grep -q '^config.openshift.io/' "$TMP/apis"; then DISTRO=openshift; DISTRO_NAME=OpenShift; OPENSHIFT=true
  elif printf '%s' "$labels" | grep 'minikube.k8s.io/' >/dev/null; then DISTRO=minikube; DISTRO_NAME=minikube; LOCAL=1
  else case "$K8S|$provider|$name" in
    *'|kind://'*) DISTRO=kind; DISTRO_NAME=kind; LOCAL=1 ;;
    *'|k3d-'*) DISTRO=k3d; DISTRO_NAME=k3d; LOCAL=1 ;;
    *-eks-*|*'|aws://'*) DISTRO=eks; DISTRO_NAME="Amazon EKS"; case "$K8S" in *-eks-*) ;; *) DISTRO=aws; DISTRO_NAME="Kubernetes on AWS" ;; esac ;;
    *-gke.*) DISTRO=gke; DISTRO_NAME="Google GKE" ;;
    *'|azure://'*) DISTRO=aks; DISTRO_NAME="Azure AKS" ;;
    *'|digitalocean://'*) DISTRO=doks; DISTRO_NAME="DigitalOcean Kubernetes" ;;
    *+rke2*) DISTRO=rke2; DISTRO_NAME=RKE2 ;;
    *'|lima-rancher-desktop') DISTRO=rancher-desktop; DISTRO_NAME="Rancher Desktop"; LOCAL=1 ;;
    *+k3s*) DISTRO=k3s; DISTRO_NAME=k3s ;;
    *'|docker-desktop'|*'|desktop-'*) DISTRO=docker-desktop; DISTRO_NAME="Docker Desktop"; LOCAL=1 ;;
    *) DISTRO=kubernetes; DISTRO_NAME=Kubernetes; if printf '%s' "$labels" | grep 'microk8s.io/cluster' >/dev/null; then DISTRO=microk8s; DISTRO_NAME=MicroK8s; elif printf '%s' "$labels" | grep 'node-role.kubernetes.io/control-plane' >/dev/null; then DISTRO=kubeadm; DISTRO_NAME="Kubernetes (kubeadm)"; fi ;;
  esac; fi
  # A cluster whose only node is this machine can receive images directly.
  if [ "$LOCAL" = 0 ] && [ "$NODES" = 1 ] && [ "$(hostname | tr '[:upper:]' '[:lower:]')" = "$name" ]; then case "$DISTRO" in k3s|microk8s|kubeadm) LOCAL=1 ;; esac; fi

  k get storageclass -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.metadata.annotations.storageclass\.kubernetes\.io/is-default-class}{"\n"}{end}' > "$TMP/sc" 2>/dev/null || true
  DEFAULT_SC=$(awk -F'\t' '$2=="true"{print $1; exit}' "$TMP/sc"); ALL_SC=$(cut -f1 "$TMP/sc" | tr '\n' ' ' | sed 's/ $//')
  INGRESSES=$(k get ingressclass -o jsonpath='{range .items[*]}{.metadata.name}{" "}{end}' 2>/dev/null | sed 's/ $//' || true)
  if k get apiservice v1beta1.metrics.k8s.io -o jsonpath='{.status.conditions[?(@.type=="Available")].status}' 2>/dev/null | grep True >/dev/null; then METRICS=1; fi
  if [ -z "$PROM_URL" ]; then
    PROM_URL=$(k get svc -A -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.metadata.name}{"\t"}{.metadata.labels.app\.kubernetes\.io/name}{"\t"}{range .spec.ports[*]}{.port},{end}{"\n"}{end}' 2>/dev/null | awk -F'\t' '
      $2 !~ /(alertmanager|node-exporter|pushgateway|operator|kube-state|grafana|adapter|headless|operated|thanos)/ && ($3=="prometheus" || $2 ~ /prometheus/) {
        n=split($4,p,","); port=""; for(i=1;i<=n;i++){ if(p[i]=="9090"){port=9090; break} if(p[i]=="80") port=80 } if(port!=""){ print "http://" $2 "." $1 ".svc:" port; exit } }' || true)
  fi
  INSTALLED=$(kn get deploy aiops-api -o jsonpath='{.metadata.labels.app\.kubernetes\.io/managed-by}/{.spec.template.spec.containers[0].image}' 2>/dev/null || true)
}

show_cluster() {
  title "Cụm Kubernetes" "Kubernetes cluster"
  row "Context" "Context" "${CONTEXT:-$(m '(trong cụm)' '(in cluster)')}"
  row "Loại" "Type" "$DISTRO_NAME $K8S"
  row "Node" "Nodes" "$NODES ($ARCHS)"
  row "Lưu trữ" "Storage" "${DEFAULT_SC:-$(m 'không có StorageClass mặc định' 'no default StorageClass')}"
  row "Ingress" "Ingress" "${INGRESSES:-$(m 'không có' 'none')}"
  row "Prometheus" "Prometheus" "${PROM_URL:-$(m 'không thấy' 'not found')}"
  row "metrics-server" "metrics-server" "$([ "$METRICS" = 1 ] && m 'có' 'yes' || m 'không có' 'no')"
  case "$INSTALLED" in "") row "AIOps" "AIOps" "$(m 'chưa cài' 'not installed')" ;; *) row "AIOps" "AIOps" "$(m 'đã cài' 'installed'): ${INSTALLED#*/}" ;; esac
}

preflight() {
  local minor; minor=$(printf '%s' "$K8S" | sed -n 's/^v1\.\([0-9]*\).*/\1/p')
  [ -n "$minor" ] && [ "$minor" -lt 26 ] && die "Cần Kubernetes 1.26 trở lên, cụm này là $K8S." "Kubernetes 1.26 or newer is needed; this cluster is $K8S."
  case " $ARCHS " in *" amd64 "*|*" arm64 "*) ;; *) die "Chỉ hỗ trợ node amd64 và arm64." "Only amd64 and arm64 nodes are supported." ;; esac
  case "$INSTALLED" in ""|Helm/*) ;; *) die "Namespace $NS đã có AIOps được cài bằng cách khác. Để không ghi đè, hãy chọn --namespace khác." "Namespace $NS already has AIOps installed another way. To avoid overwriting it, choose another --namespace." ;; esac
  local check; for check in "create namespaces" "create deployments.apps" "create statefulsets.apps" "create secrets" "create networkpolicies.networking.k8s.io" "create $([ -z "$NAMESPACES" ] && echo clusterroles || echo roles).rbac.authorization.k8s.io"; do
    # shellcheck disable=SC2086
    k auth can-i $check -n "$NS" >/dev/null 2>&1 || die "Tài khoản kubectl này không có quyền: $check. Hãy dùng tài khoản quản trị cụm." "This kubectl account may not: $check. Use a cluster administrator account."
  done
}

# ------------------------------------------------------------------ images
IMG_API="" ; IMG_WEB=""
source_tag() { # changes whenever the source does, so an upgrade always rolls out
  (cd "$SOURCE" && find apps/api apps/web packages workers/sandbox-runner templates -type f -not -path '*/node_modules/*' -not -path '*/.next/*' -not -path '*/__pycache__/*' -not -path '*/tests/*' -exec cksum {} + | LC_ALL=C sort) | cksum | cut -d' ' -f1
}
build_context() { case "$1" in web) echo "$SOURCE/apps/web" ;; *) echo "$SOURCE" ;; esac; }
builder() { if have docker && docker info >/dev/null 2>&1; then echo docker; elif have podman; then echo podman; fi; }

load_image() { # put a local image into the cluster's nodes
  local image=$1 b=$2 profile node
  case "$DISTRO" in
    minikube) profile=$(sed -n 's/.*minikube.k8s.io\/name[": ]*\([^",}]*\).*/\1/p' "$TMP/nodes" | head -1)
      have minikube || die "Cần lệnh minikube để nạp image." "The minikube command is needed to load images."
      "$b" save "$image" -o "$TMP/image.tar"; minikube -p "${profile:-minikube}" image load "$TMP/image.tar" ;;
    kind|k3d) for node in $(cut -f1 "$TMP/nodes"); do "$b" save "$image" | "$b" exec -i "$node" ctr -n k8s.io images import - >/dev/null; done ;;
    k3s) "$b" save "$image" | as_root k3s ctr -n k8s.io images import - >/dev/null ;;
    microk8s) "$b" save "$image" | as_root microk8s ctr -n k8s.io images import - >/dev/null ;;
    kubeadm) "$b" save "$image" | as_root ctr -n k8s.io images import - >/dev/null ;;
    docker-desktop|rancher-desktop) : ;; # shares images with the local engine
  esac
}
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }

published() { # published REPOSITORY TAG: can anyone pull this image from ghcr.io
  local token; token=$(curl -fsS "https://ghcr.io/token?scope=repository:$1:pull" 2>/dev/null | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')
  curl -fsS -o /dev/null -H "Authorization: Bearer $token" -H 'Accept: application/vnd.oci.image.index.v1+json' "https://ghcr.io/v2/$1/manifests/$2" 2>/dev/null
}

loadable() { # can a locally built image be put into this cluster?
  [ "$BUILD" != no ] && [ "$LOCAL" = 1 ] && [ -n "$1" ] || return 1
  case "$DISTRO|$NODE1" in minikube*) have minikube ;; "docker-desktop|desktop-"*) return 1 ;; *) return 0 ;; esac
}
use_published() { # the released images, if both can really be pulled
  local part tag="${TAG:-$VERSION}"
  for part in api web; do published "$REPO/aiops-$part" "$tag" || { MISSING="ghcr.io/$REPO/aiops-$part:$tag"; return 1; }; done
  IMG_API="ghcr.io/$REPO/aiops-api:$tag"; IMG_WEB="ghcr.io/$REPO/aiops-web:$tag"
}
build_local() { # build_local BUILDER TAG
  local b=$1 image part
  for part in api web; do
    image="docker.io/library/aiops-$part:$2"
    if ! "$b" image inspect "$image" >/dev/null 2>&1; then
      say "Đang build aiops-$part từ mã nguồn (vài phút ở lần đầu)…" "Building aiops-$part from source (a few minutes the first time)…"
      "$b" build -t "$image" -f "$SOURCE/apps/$part/Dockerfile" "$(build_context "$part")" >"$TMP/build.log" 2>&1 || { tail -20 "$TMP/build.log" >&2; warn "Build image aiops-$part thất bại." "Building the aiops-$part image failed."; return 1; }
    fi
    say "Đang đưa aiops-$part vào cụm…" "Loading aiops-$part into the cluster…"
    load_image "$image" "$b" >"$TMP/load.log" 2>&1 || { tail -5 "$TMP/load.log" >&2; warn "Không nạp được image aiops-$part vào cụm." "The aiops-$part image could not be loaded into the cluster."; return 1; }
  done
  IMG_API="docker.io/library/aiops-api:$2"; IMG_WEB="docker.io/library/aiops-web:$2"
}

prepare_images() {
  local b arch tag part platforms MISSING=""
  if [ -n "$REGISTRY" ] && [ "$PUSH" = 0 ]; then
    IMG_API="$REGISTRY/aiops-api:${TAG:-$VERSION}"; IMG_WEB="$REGISTRY/aiops-web:${TAG:-$VERSION}"; return
  fi
  b=$(builder); tag="${TAG:-$VERSION-$(source_tag)}"
  if [ "$PUSH" = 1 ]; then
    [ -n "$REGISTRY" ] || die "--push cần --registry." "--push needs --registry."
    [ "$b" = docker ] || die "--push cần Docker." "--push needs Docker."
    platforms=$(for arch in $ARCHS; do printf 'linux/%s,' "$arch"; done); platforms=${platforms%,}
    for part in api web; do
      say "Đang build và đẩy $REGISTRY/aiops-$part:$tag…" "Building and pushing $REGISTRY/aiops-$part:$tag…"
      docker buildx build --platform "$platforms" --push -t "$REGISTRY/aiops-$part:$tag" -f "$SOURCE/apps/$part/Dockerfile" "$(build_context "$part")" >"$TMP/build.log" 2>&1 || { tail -20 "$TMP/build.log" >&2; die "Không build hoặc đẩy được image." "The image could not be built or pushed."; }
    done
    IMG_API="$REGISTRY/aiops-api:$tag"; IMG_WEB="$REGISTRY/aiops-web:$tag"; return
  fi
  if loadable "$b"; then
    build_local "$b" "$tag" && return
    [ "$BUILD" = yes ] && die "Không dùng được image tự build." "The locally built images cannot be used."
    use_published || die "Không build được, và $MISSING chưa được phát hành." "The build failed, and $MISSING is not published."
    warn "Chuyển sang dùng image đã phát hành $VERSION." "Using the released images $VERSION instead."; return
  fi
  [ "$BUILD" = yes ] && die "Không nạp image trực tiếp vào cụm này được (cụm ở xa, hoặc máy không có Docker). Dùng --registry KHO --push." "Images cannot be loaded into this cluster directly (it is remote, or this machine has no Docker). Use --registry REPO --push."
  use_published || die "Image $MISSING chưa có hoặc chưa công khai. Bản mới cần chờ GitHub build xong; hoặc tự build: ./install.sh install --registry KHO --push" "The image $MISSING does not exist or is not public. A new release needs its build on GitHub to finish; or build your own: ./install.sh install --registry REPO --push"
}

# ------------------------------------------------------------------ secrets
random() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c "$1" || true; }

ensure_secret() { # created once; an existing one is never touched, or the database would lock itself out
  k get namespace "$NS" >/dev/null 2>&1 || k create namespace "$NS" >/dev/null
  kn get secret aiops-secrets >/dev/null 2>&1 && return
  if kn get pvc 2>/dev/null | grep aiops-postgres >/dev/null; then die "Namespace $NS còn database cũ nhưng mất Secret aiops-secrets. Hãy khôi phục Secret, hoặc chạy uninstall --delete-data để bắt đầu lại." "Namespace $NS still has an old database but the aiops-secrets Secret is gone. Restore the Secret, or run uninstall --delete-data to start over."; fi
  local db; db=$(random 40)
  kn create -f - >/dev/null <<S
{"apiVersion":"v1","kind":"Secret","metadata":{"name":"aiops-secrets","labels":{"app.kubernetes.io/part-of":"aiops"}},"type":"Opaque","stringData":{
"POSTGRES_PASSWORD":"$db","DATABASE_URL":"postgresql://aiops:$db@aiops-postgres:5432/aiops","LOCAL_AUTH_SECRET":"$(random 64)","LOCAL_ADMIN_PASSWORD":"$(random 20)"}}
S
}

set_integration() { # set_integration NAME VALUE ; the value travels on stdin only, not in the process list
  kn get secret aiops-integrations >/dev/null 2>&1 || kn create secret generic aiops-integrations >/dev/null
  printf '{"stringData":{%s:%s}}' "$(json "$1")" "$(json "$2")" > "$TMP/patch"
  kn patch secret aiops-integrations --type merge --patch-file "$TMP/patch" >/dev/null
  rm -f "$TMP/patch"
}

# ------------------------------------------------------------------ helm
CHART=""
choose_chart() { # choose_chart values.json : released images run with the chart of the same release, not with a newer one
  local image tag; CHART="$SOURCE/deploy/helm/aiops"
  image=$(sed -n 's/.*"images":{"api":"\([^"]*\)".*/\1/p' "$1"); image=${image:-${INSTALLED#*/}}
  case "$image" in "ghcr.io/$REPO/aiops-api:"*) tag=${image##*:} ;; *) return 0 ;; esac
  # A release checkout already has the right chart.
  if [ "$(git -C "$SOURCE" describe --tags --exact-match 2>/dev/null)" = "v$tag" ]; then return 0; fi
  mkdir -p "$TMP/chart"
  curl -fsSL --retry 3 "https://codeload.github.com/$REPO/tar.gz/refs/tags/v$tag" 2>/dev/null | tar -xz -C "$TMP/chart" --strip-components 1 2>/dev/null || true
  if [ -f "$TMP/chart/deploy/helm/aiops/Chart.yaml" ]; then CHART="$TMP/chart/deploy/helm/aiops"; fi
}
apply_chart() { # apply_chart values.json
  local args="--reset-then-reuse-values"
  find_source; find_helm; choose_chart "$1"
  if [ "$DRY" = 1 ]; then h upgrade --install "$RELEASE" "$CHART" $args -f "$1" --dry-run=server >"$TMP/dry" 2>&1 || { tail -20 "$TMP/dry" >&2; exit 1; }
    ok "Chạy thử thành công, chưa thay đổi gì." "The dry run succeeded; nothing was changed."; return; fi
  say "Đang triển khai (thường 1–3 phút)…" "Deploying (usually 1–3 minutes)…"
  clear_stale_operation
  # Not helm --wait: with most cloud storage the backup volume is created only when the first backup runs.
  if ! h upgrade --install "$RELEASE" "$CHART" $args -f "$1" >"$TMP/helm" 2>&1; then
    tail -5 "$TMP/helm" >&2; die "Kubernetes từ chối cấu hình trên. Không có dữ liệu nào bị mất." "Kubernetes rejected the configuration above. No data is lost."
  fi
  wait_ready || { explain_pods; die "Triển khai chưa xong. Sửa lỗi trên rồi chạy lại lệnh này; dữ liệu không bị mất." "The deployment did not finish. Fix the problem above and run this command again; no data is lost."; }
}
wait_ready() { # every component, within ten minutes together
  local end=$((SECONDS + 600)) item left
  for item in $(kn get statefulset,deploy -l app.kubernetes.io/part-of=aiops -o name); do
    left=$((end - SECONDS)); [ "$left" -gt 1 ] || return 1
    kn rollout status "$item" --timeout "${left}s" >/dev/null 2>&1 || return 1
  done
}
clear_stale_operation() { # an interrupted helm leaves a lock that blocks every later run
  local held stamp
  held=$(kn get secret -l "owner=helm,name=$RELEASE" -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.metadata.labels.status}{" "}{.metadata.labels.modifiedAt}{"\n"}{end}' 2>/dev/null | grep ' pending-' | tail -1) || true
  [ -n "$held" ] || return 0
  stamp=${held##* }
  if [ $(($(date +%s) - ${stamp:-0})) -lt 120 ]; then die "Một lần cài khác đang chạy. Chờ hai phút rồi thử lại." "Another installation is running. Wait two minutes and try again."; fi
  kn delete secret "${held%% *}" >/dev/null
}
installed() { [ -n "$INSTALLED" ] || die "Chưa cài AIOps trong namespace $NS. Chạy: ./install.sh install" "AIOps is not installed in namespace $NS. Run: ./install.sh install"; case "$INSTALLED" in Helm/*) ;; *) die "Bản trong namespace $NS không do script này cài." "The installation in namespace $NS was not made by this script." ;; esac; }
restart() { kn rollout restart deploy -l app.kubernetes.io/part-of=aiops >/dev/null; kn rollout status deploy/aiops-api --timeout 180s >/dev/null || { explain_pods; return 1; }; }

explain_pods() {
  local pod reason
  kn get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.phase}{"\t"}{range .status.containerStatuses[*]}{.ready}{" "}{.state.waiting.reason}{" "}{.lastState.terminated.reason}{" "}{end}{range .status.conditions[?(@.type=="PodScheduled")]}{.message}{end}{"\n"}{end}' 2>/dev/null | while IFS=$'\t' read -r pod phase reason; do
    case "$phase $reason" in Succeeded*|"Running true"*) continue ;; esac
    printf '  %s%s%s: %s %s\n' "$B" "$pod" "$N" "$phase" "$reason"
    case "$reason" in
      *ImagePull*|*ErrImage*) say "    Cụm không tải được image. Kiểm tra --registry, --pull-secret hoặc mạng ra internet." "    The cluster cannot pull the image. Check --registry, --pull-secret or internet access." ;;
      *"unbound"*|*"persistentvolumeclaim"*) say "    Chưa có ổ đĩa. Chọn --storage-class; các loại hiện có: ${ALL_SC:-không có}" "    No disk is available. Choose --storage-class; available: ${ALL_SC:-none}" ;;
      *"Insufficient"*) say "    Node thiếu CPU hoặc RAM. Cần khoảng 0,5 CPU và 1,2 GB RAM trống." "    The nodes lack CPU or memory. About 0.5 CPU and 1.2 GB of memory must be free." ;;
      *CrashLoop*|*Error*|*"Running false"*) kn logs "$pod" --all-containers --tail 5 2>/dev/null | sed 's/^/    /' ;;
      *OOMKilled*) say "    Hết RAM. Tăng resources của thành phần này trong Helm values." "    Out of memory. Raise the resources of this component in the Helm values." ;;
    esac
  done
}

# ------------------------------------------------------------------ storage
ADDON_SC="local-path"
choose_storage() { # a fresh install needs somewhere to keep the database
  if [ "$EPHEMERAL" = 1 ] || [ -n "$STORAGE_CLASS$DEFAULT_SC" ]; then ADD_STORAGE=0; return; fi
  if [ -n "$ALL_SC" ]; then
    ADD_STORAGE=0
    tty || die "Không có StorageClass mặc định. Chọn một loại bằng --storage-class: $ALL_SC" "There is no default StorageClass. Choose one with --storage-class: $ALL_SC"
    ask STORAGE_CLASS "StorageClass để lưu dữ liệu ($ALL_SC)" "StorageClass to keep the data ($ALL_SC)" "${ALL_SC%% *}"
    case " $ALL_SC " in *" $STORAGE_CLASS "*) return ;; *) die "Cụm không có StorageClass $STORAGE_CLASS." "The cluster has no StorageClass $STORAGE_CLASS." ;; esac
  fi
  if [ "$ADD_STORAGE" = 0 ]; then
    tty || die "Cụm chưa có nơi lưu dữ liệu. Thêm --install-storage để cài local-path (lưu trên ổ đĩa của một node), hoặc --ephemeral để chạy thử." "The cluster has nowhere to keep data. Add --install-storage to install local-path (data on one node's disk), or --ephemeral to try it out."
    title "Cụm chưa có nơi lưu dữ liệu" "The cluster has nowhere to keep data"
    say "  1) Cài local-path: dữ liệu nằm trên ổ đĩa của một node, node đó hỏng thì mất" "  1) Install local-path: data stays on one node's disk and is lost if that node fails"
    say "  2) Chạy thử, không lưu gì" "  2) Try it out and keep nothing"
    say "  q) Dừng để tự cài CSI driver" "  q) Stop and install a CSI driver yourself"
    local c; ask c "Chọn" "Choose" 1
    case "$c" in 1) ADD_STORAGE=1 ;; 2) EPHEMERAL=1; return ;; q) exit 0 ;; *) die "Lựa chọn không hợp lệ." "That choice is not valid." ;; esac
  fi
  STORAGE_CLASS="$ADDON_SC"
}

add_storage() {
  say "Đang cài local-path để lưu dữ liệu…" "Installing local-path to keep the data…"
  k apply -f "$SOURCE/deploy/addons/local-path-storage.yaml" >/dev/null || die "Không cài được local-path. Tài khoản đang dùng cần quyền quản trị cụm." "local-path could not be installed. Your account needs cluster administrator rights."
  k -n local-path-storage rollout status deploy/local-path-provisioner --timeout=180s >/dev/null 2>&1 || {
    k -n local-path-storage get pods >&2 || true
    die "local-path chưa chạy được. Xem: kubectl -n local-path-storage describe pods" "local-path did not start. See: kubectl -n local-path-storage describe pods"; }
}

# ------------------------------------------------------------------ commands
cmd_install() {
  choose_context ask; detect; show_cluster; preflight
  local fresh=1 watch; [ -n "$INSTALLED" ] && fresh=0
  if [ "$fresh" = 1 ]; then
    if [ -z "$ENVIRONMENT" ]; then ENVIRONMENT=production; [ "$LOCAL" = 1 ] && ENVIRONMENT=dev; title "Lựa chọn" "Choices"
      ask ENVIRONMENT "Môi trường: dev, staging hoặc production (production cần 2 người duyệt)" "Environment: dev, staging or production (production needs 2 approvers)" "$ENVIRONMENT"; fi
    [ -n "$CLUSTER_NAME" ] || ask CLUSTER_NAME "Tên hiển thị của cụm" "Display name of the cluster" "$(printf '%s' "${CONTEXT:-$DISTRO_NAME}" | sed 's/.*[/:@]//')"
    if [ -z "$NAMESPACES" ]; then ask watch "Theo dõi namespace nào (* là tất cả)" "Namespaces to watch (* means all)" "*"; [ "$watch" = "*" ] || NAMESPACES="$watch"; fi
  fi
  case "$ENVIRONMENT" in ""|dev|staging|production) ;; *) die "Môi trường phải là dev, staging hoặc production." "Environment must be dev, staging or production." ;; esac
  if [ "$fresh" = 1 ]; then choose_storage; else ADD_STORAGE=0; fi
  if [ "$fresh" = 1 ]; then
    title "Sẽ cài" "About to install"
    row "Namespace" "Namespace" "$NS"; row "Theo dõi" "Watching" "${NAMESPACES:-$(m 'tất cả namespace' 'every namespace')}"
    row "Môi trường" "Environment" "$ENVIRONMENT"; row "Quyền trên cụm" "Cluster access" "$(m 'chỉ đọc, không đọc Secret' 'read only, no access to Secrets')"
    if [ "$EPHEMERAL" = 1 ]; then row "Lưu trữ" "Storage" "$(m 'không lưu, mất hết khi pod khởi động lại' 'none, everything is lost when a pod restarts')"
    elif [ "$ADD_STORAGE" = 1 ]; then row "Lưu trữ" "Storage" "$(m 'cài thêm local-path vào namespace local-path-storage' 'adds local-path in namespace local-path-storage')"
    else row "Lưu trữ" "Storage" "${STORAGE_CLASS:-$DEFAULT_SC}"; fi
  fi
  [ "$DRY" = 1 ] || confirm "Tiếp tục?" "Continue?" || exit 0
  [ -z "$LOG_SOURCES" ] || [ -r "$LOG_SOURCES" ] || die "Không đọc được tệp $LOG_SOURCES." "Cannot read the file $LOG_SOURCES."
  find_source
  if [ "$DRY" = 1 ]; then IMG_API=aiops-api:dry; IMG_WEB=aiops-web:dry; k get namespace "$NS" >/dev/null 2>&1 || { ok "Đủ điều kiện để cài. Chưa thay đổi gì." "Ready to install. Nothing was changed."; return; }
  else prepare_images; [ "$ADD_STORAGE" = 0 ] || add_storage; ensure_secret; fi

  CLUSTER_ID=$(printf '%s' "${CLUSTER_ID:-$CLUSTER_NAME}" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '-' | sed 's/^-*//;s/-*$//' | cut -c1-40)
  { printf '{"images":{"api":%s,"web":%s,"pullSecret":%s}' "$(json "$IMG_API")" "$(json "$IMG_WEB")" "$(json "$PULL_SECRET")"
    if [ "$fresh" = 1 ]; then
      printf ',"cluster":{"id":%s,"displayName":%s,"environment":%s,"namespaces":%s}' "$(json "${CLUSTER_ID:-cluster}")" "$(json "$CLUSTER_NAME")" "$(json "$ENVIRONMENT")" "$(json_list "${NAMESPACES:-*}")"
      printf ',"language":%s,"openshift":%s' "$(json "$L")" "$OPENSHIFT"
      printf ',"persistence":{"enabled":%s,"storageClass":%s},"backup":{"enabled":%s}' "$([ "$EPHEMERAL" = 1 ] && echo false || echo true)" "$(json "$STORAGE_CLASS")" "$([ "$EPHEMERAL" = 1 ] && echo false || echo true)"
    else
      # An upgrade changes only what was asked for.
      local part=""
      [ -n "$ENVIRONMENT" ] && part="$part,\"environment\":$(json "$ENVIRONMENT")"; [ -n "$CLUSTER_NAME" ] && part="$part,\"displayName\":$(json "$CLUSTER_NAME")"; [ -n "$NAMESPACES" ] && part="$part,\"namespaces\":$(json_list "$NAMESPACES")"
      [ -n "$part" ] && printf ',"cluster":{%s}' "${part#,}"
    fi
    [ -n "$PROM_URL" ] && printf ',"prometheus":{"url":%s}' "$(json "$PROM_URL")"
    [ -n "$NODE_PORT" ] && printf ',"service":{"type":"NodePort","nodePort":%s}' "$NODE_PORT"
    [ -n "$HOST" ] && ingress_values
    [ -n "$LOG_SOURCES" ] && { printf ',"logSources":'; cat "$LOG_SOURCES"; }
    [ "$WATCH_CONFIGMAPS" = 1 ] && printf ',"collector":{"watchConfigMaps":true}'
    printf '}'; } > "$TMP/values.json"
  apply_chart "$TMP/values.json"
  [ "$DRY" = 1 ] && return
  ok "AIOps đã chạy trên $DISTRO_NAME." "AIOps is running on $DISTRO_NAME."
  if [ "$fresh" = 1 ]; then cmd_password; title "Bước tiếp theo" "Next steps"
    row "./install.sh open" "./install.sh open" "$(m 'mở giao diện' 'open the interface')"
    row "./install.sh ai" "./install.sh ai" "$(m 'bật phân tích bằng AI' 'turn on AI analysis')"
    row "./install.sh notify" "./install.sh notify" "$(m 'nhận cảnh báo' 'receive alerts')"; fi
}

ingress_values() {
  [ -n "$INGRESS_CLASS" ] || INGRESS_CLASS=${INGRESSES%% *}
  printf ',"ingress":{"enabled":true,"host":%s,"className":%s,"tlsSecret":%s},"publicUrl":%s' "$(json "$HOST")" "$(json "$INGRESS_CLASS")" "$(json "$TLS_SECRET")" "$(json "$([ -n "$TLS_SECRET" ] && echo https || echo http)://$HOST")"
}

cmd_expose() {
  installed
  if [ -n "$NODE_PORT" ]; then
    printf '{"service":{"type":"NodePort","nodePort":%s}}' "$NODE_PORT" > "$TMP/values.json"; apply_chart "$TMP/values.json"
    ok "Đã mở cổng $NODE_PORT trên các node. Kết nối này không mã hóa, chỉ dùng trong mạng riêng." "Port $NODE_PORT is open on the nodes. This connection is not encrypted; use it only on a private network."; return
  fi
  [ -n "$HOST" ] || ask HOST "Tên miền" "Host name" ""
  [ -n "$HOST" ] || die "Cần --host." "--host is required."
  [ -n "$INGRESSES$INGRESS_CLASS" ] || die "Cụm chưa có Ingress controller. Hãy cài một loại trước, hoặc dùng: ./install.sh expose --node-port 30080" "The cluster has no Ingress controller. Install one first, or use: ./install.sh expose --node-port 30080"
  [ -n "$TLS_SECRET" ] || warn "Chưa có --tls-secret nên mật khẩu sẽ đi qua HTTP không mã hóa." "Without --tls-secret, passwords travel over unencrypted HTTP."
  [ -n "$TLS_SECRET" ] || confirm "Vẫn tiếp tục?" "Continue anyway?" || exit 0
  { printf '{'; ingress_values | sed 's/^,//'; printf '}'; } > "$TMP/values.json"
  apply_chart "$TMP/values.json"; ok "Đã mở tại $([ -n "$TLS_SECRET" ] && echo https || echo http)://$HOST" "Published at $([ -n "$TLS_SECRET" ] && echo https || echo http)://$HOST"
}

cmd_password() {
  local user pass; pass=$(kn get secret aiops-secrets -o jsonpath='{.data.LOCAL_ADMIN_PASSWORD}' 2>/dev/null | { base64 -d 2>/dev/null || base64 -D; }) || true
  [ -n "$pass" ] || die "Không đọc được Secret aiops-secrets trong namespace $NS." "Cannot read the aiops-secrets Secret in namespace $NS."
  user=$(kn get configmap aiops-config -o jsonpath='{.data.LOCAL_ADMIN_USERNAME}' 2>/dev/null || true)
  title "Tài khoản quản trị" "Administrator account"; row "Tên đăng nhập" "Username" "${user:-admin}"; row "Mật khẩu ban đầu" "First password" "$pass"
  say "  ${D}Nếu bạn đã đổi mật khẩu trong giao diện thì mật khẩu này không còn dùng được.${N}" "  ${D}If you changed it in the interface, this one no longer works.${N}"
}

cmd_open() {
  installed; local url="http://localhost:$PORT"
  title "Mở $url" "Open $url"
  [ -n "${SSH_CONNECTION:-}" ] && say "  Bạn đang ở máy từ xa. Trên máy của bạn, chạy: ssh -L $PORT:localhost:$PORT <máy chủ này>" "  You are on a remote machine. On your own computer run: ssh -L $PORT:localhost:$PORT <this server>"
  say "  Nhấn Ctrl+C để đóng." "  Press Ctrl+C to close."
  if [ -z "${SSH_CONNECTION:-}" ]; then (sleep 2; if have xdg-open; then xdg-open "$url"; elif have open; then open "$url"; fi) >/dev/null 2>&1 & fi
  kn port-forward --address "$ADDRESS" svc/aiops-web "$PORT:80"
}

api() { kn exec deploy/aiops-api -- python -c "import sys,urllib.request as u
try: print(u.urlopen('http://127.0.0.1:8000$1',timeout=8).read().decode())
except Exception as e: print(getattr(e,'read',lambda:str(e).encode())().decode())" 2>/dev/null; }

cmd_status() {
  installed; title "AIOps trong namespace $NS" "AIOps in namespace $NS"
  kn get deploy,statefulset -l app.kubernetes.io/part-of=aiops -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.readyReplicas}{"/"}{.spec.replicas}{"\n"}{end}' | while IFS=$'\t' read -r name ready; do
    case "$ready" in 0/0) ;; /*|0/*) printf '  %s✗%s %-24s %s\n' "$R" "$N" "$name" "${ready/#\//0/}" ;; *) printf '  %s✓%s %-24s %s\n' "$G" "$N" "$name" "$ready" ;; esac
  done
  local ready; ready=$(api /ready || true); case "$ready" in *'"ready"'*|*'"ok"'*) ok "API, database và chính sách đều sẵn sàng" "API, database and policy engine are ready" ;; *) warn "API chưa sẵn sàng: ${ready:-không phản hồi}" "API is not ready: ${ready:-no answer}" ;; esac
  find_helm; h get values "$RELEASE" -a -o json > "$TMP/v" 2>/dev/null || true
  row "Image" "Image" "${INSTALLED#*/}"
  row "Phân tích AI" "AI analysis" "$(grep -q '"providers":\[{' "$TMP/v" && m 'đã kết nối' 'connected' || m 'chưa kết nối; vẫn chẩn đoán bằng bộ luật' 'not connected; built-in rules still diagnose')"
  row "Thực thi thay đổi" "Running changes" "$(kn get deploy aiops-executor >/dev/null 2>&1 && m 'bật, chỉ sau khi duyệt' 'on, only after approval' || m 'tắt' 'off')"
  row "Sao lưu gần nhất" "Last backup" "$(kn get cronjob aiops-backup -o jsonpath='{.status.lastSuccessfulTime}' 2>/dev/null | grep . || m 'chưa có' 'none yet')"
  explain_pods
}

cmd_ai() {
  installed
  if [ -z "$AI_PROVIDER" ]; then
    title "Nhà cung cấp AI" "AI provider"
    say "  1) Anthropic Claude" "  1) Anthropic Claude"; say "  2) OpenAI" "  2) OpenAI"; say "  3) Máy chủ riêng tương thích OpenAI (Ollama, vLLM…): dữ liệu không rời hệ thống" "  3) Your own OpenAI-compatible server (Ollama, vLLM…): data stays with you"; say "  4) Groq" "  4) Groq"
    local c; ask c "Số" "Number" 1; case "$c" in 1) AI_PROVIDER=anthropic ;; 2) AI_PROVIDER=openai ;; 3) AI_PROVIDER=openai_compatible ;; 4) AI_PROVIDER=groq ;; *) die "Lựa chọn không hợp lệ." "That choice is not valid." ;; esac
  fi
  local key_name="" key="" extra=""
  case "$AI_PROVIDER" in
    anthropic) key_name=ANTHROPIC_API_KEY; [ -n "$AI_MODEL" ] || ask AI_MODEL "Model" "Model" claude-sonnet-5-6
      if [ -z "$AI_PRICE_IN" ]; then case "$AI_MODEL" in claude-sonnet-5-6) AI_PRICE_IN=2 AI_PRICE_OUT=10 ;; claude-opus-5-6) AI_PRICE_IN=4 AI_PRICE_OUT=20 ;; claude-fable-5-2) AI_PRICE_IN=8 AI_PRICE_OUT=40 ;; claude-haiku-5-5) AI_PRICE_IN=0.1 AI_PRICE_OUT=0.5 ;; esac; fi ;;
    openai|groq) key_name=$([ "$AI_PROVIDER" = groq ] && echo GROQ_API_KEY || echo OPENAI_API_KEY); [ -n "$AI_MODEL" ] || ask AI_MODEL "Tên model" "Model name" "" ;;
    openai_compatible) [ -n "$AI_URL" ] || ask AI_URL "Địa chỉ, ví dụ http://ollama.ai.svc:11434/v1" "Address, such as http://ollama.ai.svc:11434/v1" ""; [ -n "$AI_MODEL" ] || ask AI_MODEL "Tên model" "Model name" ""
      [ -n "$AI_URL" ] || die "Cần địa chỉ máy chủ (--url)." "The server address is needed (--url)."; extra=",\"base_url\":$(json "$AI_URL")"; [ -n "$AI_KEY_ENV" ] && key_name=OPENAI_COMPATIBLE_API_KEY; AI_PRICE_IN=${AI_PRICE_IN:-0}; AI_PRICE_OUT=${AI_PRICE_OUT:-0} ;;
    *) die "Provider phải là anthropic, openai, groq hoặc openai_compatible." "Provider must be anthropic, openai, groq or openai_compatible." ;;
  esac
  [ -n "$AI_MODEL" ] || die "Cần tên model (--model)." "A model name is needed (--model)."
  if [ -z "$AI_PRICE_IN" ]; then
    ask AI_PRICE_IN "Giá đầu vào, USD cho 1 triệu token" "Input price, USD per million tokens" ""; ask AI_PRICE_OUT "Giá đầu ra, USD cho 1 triệu token" "Output price, USD per million tokens" ""
    [ -n "$AI_PRICE_IN" ] && [ -n "$AI_PRICE_OUT" ] || die "Cần giá của model để giới hạn chi phí mỗi ngày (--price-in, --price-out)." "The model's price is needed to enforce the daily budget (--price-in, --price-out)."
  fi
  case "$AI_PRICE_IN$AI_PRICE_OUT" in *[!0-9.]*) die "Giá phải là số." "The price must be a number." ;; esac
  if [ -n "$key_name" ]; then
    if [ -n "$AI_KEY_ENV" ]; then key=${!AI_KEY_ENV:-}; [ -n "$key" ] || die "Biến $AI_KEY_ENV đang trống." "The variable $AI_KEY_ENV is empty."
    else secret key "API key (không hiện khi gõ)" "API key (hidden while typing)"; [ -n "$key" ] || die "Chưa nhập API key." "No API key was entered."; fi
    set_integration "$key_name" "$key"; key=""
  fi
  printf '{"llm":{"providers":[{"provider":%s,"model":%s,"api_key_env":%s,"input_usd_per_mtok":%s,"output_usd_per_mtok":%s%s}]}}' "$(json "$AI_PROVIDER")" "$(json "$AI_MODEL")" "$(json "$key_name")" "$AI_PRICE_IN" "$AI_PRICE_OUT" "$extra" > "$TMP/values.json"
  apply_chart "$TMP/values.json"; restart
  ok "Đã kết nối $AI_MODEL. Sự cố mới sẽ được AI tự phân tích; log được che bí mật trước khi gửi." "Connected to $AI_MODEL. New incidents are analysed automatically; secrets are removed from logs before sending."
}

channel_needs() { # the settings a channel cannot work without; the names match the API
  case "$1" in
    telegram) echo "TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID" ;;
    email) echo "SMTP_HOST SMTP_FROM ALERT_EMAIL_TO SMTP_USERNAME SMTP_PASSWORD" ;;
    slack) echo SLACK_WEBHOOK_URL ;; teams) echo TEAMS_WEBHOOK_URL ;; lark) echo LARK_WEBHOOK_URL ;; discord) echo DISCORD_WEBHOOK_URL ;; webhook) echo ALERT_WEBHOOK_URL ;;
    viber) echo "VIBER_AUTH_TOKEN VIBER_RECEIVER_ID" ;;
    pagerduty) echo PAGERDUTY_ROUTING_KEY ;; incidentio) echo "INCIDENTIO_ALERT_URL INCIDENTIO_ALERT_TOKEN" ;;
    servicenow) echo "SERVICENOW_URL SERVICENOW_USERNAME SERVICENOW_PASSWORD" ;;
    twilio) echo "TWILIO_ACCOUNT_SID TWILIO_AUTH_TOKEN TWILIO_FROM_NUMBER" ;;
    *) return 1 ;;
  esac
}

cmd_notify() {
  installed; local all="telegram email slack teams lark discord viber webhook pagerduty incidentio servicenow twilio" name value c=1 types current
  if [ -z "$CHANNEL" ]; then title "Kênh cảnh báo" "Alert channel"
    for name in $all; do printf '  %2d) %s\n' "$c" "$name"; c=$((c + 1)); done
    ask c "Số" "Number" 1; case "$c" in *[!0-9]*|"") c=0 ;; esac; CHANNEL=$(printf '%s' "$all" | cut -d' ' -f"$c" 2>/dev/null || true); fi
  channel_needs "$CHANNEL" >/dev/null || die "Kênh phải là một trong: $all" "The channel must be one of: $all"
  for name in $(channel_needs "$CHANNEL"); do
    value=${!name:-}
    [ -n "$value" ] || case "$name" in
      *_CHAT_ID|SMTP_HOST|SMTP_FROM|SMTP_USERNAME|ALERT_EMAIL_TO|VIBER_RECEIVER_ID|SERVICENOW_URL|SERVICENOW_USERNAME|TWILIO_FROM_NUMBER) ask value "$name" "$name" "" ;;
      *) secret value "$name (không hiện khi gõ)" "$name (hidden while typing)" ;;
    esac
    [ -n "$value" ] || die "Cần $name." "$name is needed."
    set_integration "$name" "$value"; value=""
  done
  # Keep the channels that are already on.
  find_helm; h get values "$RELEASE" -a -o json > "$TMP/v" 2>/dev/null || true
  current=$(grep -o '"notifications":{"channels":\[[^]]*\]' "$TMP/v" | grep -o '"type":"[a-z]*"' | cut -d'"' -f4 || true); types=""
  for name in $current $CHANNEL; do case ",$types," in *",$name,"*) ;; *) types="$types${types:+,}$name" ;; esac; done
  printf '{"notifications":{"channels":[%s]}}' "$(printf '%s' "$types" | tr ',' '\n' | sed 's/.*/{"type":"&"}/' | paste -sd, -)" > "$TMP/values.json"
  apply_chart "$TMP/values.json"; restart; ok "Cảnh báo sẽ gửi tới: $types. Gửi thử trong trang Cảnh báo & kênh." "Alerts will go to: $types. Send a test from the Alerts & channels page."
}

cmd_webhook() { # let other systems push alerts in
  installed; local token; token=$(kn get secret aiops-integrations -o jsonpath='{.data.ALERT_INTAKE_TOKEN}' 2>/dev/null | base64 -d 2>/dev/null || true)
  if [ -z "$token" ]; then token=$(random 40); set_integration ALERT_INTAKE_TOKEN "$token"
    kn get secret aiops-integrations -o jsonpath='{.data.ALERTMANAGER_WEBHOOK_SECRET}' | grep . >/dev/null || set_integration ALERTMANAGER_WEBHOOK_SECRET "$token"
    restart; fi
  local base; base=$(public_url)
  title "Nhận cảnh báo từ hệ thống khác" "Receive alerts from other systems"
  for name in grafana sentry cloudwatch fluentbit webhook; do row "$name" "$name" "$base/api/integrations/webhook/$name"; done
  row "Alertmanager" "Alertmanager" "$base/api/integrations/alertmanager/webhook"
  row "Token" "Token" "$token"
  say "Gửi token trong header Authorization: Bearer. Giữ kín như mật khẩu." "Send the token in the Authorization: Bearer header. Keep it like a password."
}
public_url() { find_helm; h get values "$RELEASE" -a -o json 2>/dev/null | sed -n 's/.*"publicUrl":"\(https*:[^"]*\)".*/\1/p' | grep . || echo "http://aiops-web.$NS.svc:3000"; }

cmd_fixes() {
  installed
  case "$FIXES" in
    on) warn "Bộ thực thi được quyền sửa Deployment và StatefulSet trong các namespace được theo dõi. Mỗi thay đổi vẫn phải có người khác duyệt." "The executor may change Deployments and StatefulSets in the watched namespaces. Every change still needs approval from someone else."
        confirm "Bật?" "Turn on?" || exit 0; printf '{"executor":{"enabled":true}}' > "$TMP/values.json" ;;
    off) printf '{"executor":{"enabled":false}}' > "$TMP/values.json" ;;
    *) die "Dùng: ./install.sh fixes on hoặc off" "Use: ./install.sh fixes on or off" ;;
  esac
  apply_chart "$TMP/values.json"; ok "Thực thi thay đổi: $FIXES" "Running changes: $FIXES"
}

cmd_backup() {
  installed; local job; job="aiops-backup-$(date +%Y%m%d%H%M%S)"
  kn create job --from=cronjob/aiops-backup "$job" >/dev/null || die "Chưa bật sao lưu." "Backups are not enabled."
  kn wait --for=condition=complete "job/$job" --timeout=300s >/dev/null || { kn logs "job/$job" --tail 10; die "Sao lưu thất bại." "The backup failed."; }
  ok "Đã sao lưu và kiểm tra đọc lại được. Bản sao nằm trong ổ aiops-backup của cụm; hãy chép thêm một bản ra ngoài." "Backed up and verified as readable. It is on the aiops-backup volume in this cluster; keep another copy elsewhere."
}

cmd_doctor() {
  show_cluster; title "Kiểm tra" "Checks"
  [ "$METRICS" = 1 ] && ok "metrics-server hoạt động" "metrics-server works" || warn "Không có metrics-server: thiếu số liệu CPU và RAM. Cài: https://github.com/kubernetes-sigs/metrics-server" "No metrics-server, so CPU and memory figures are missing. Install: https://github.com/kubernetes-sigs/metrics-server"
  [ -n "$PROM_URL" ] && ok "Có Prometheus: $PROM_URL" "Prometheus found: $PROM_URL" || warn "Không thấy Prometheus: chưa có SLO theo request, dự báo ổ đĩa đầy và phát hiện API cũ. Có thể chỉ định bằng install --prometheus URL" "No Prometheus found, so there are no request-based SLOs, volume forecasts or old-API warnings. You can point to one with install --prometheus URL"
  [ -n "$DEFAULT_SC" ] && ok "StorageClass mặc định: $DEFAULT_SC" "Default StorageClass: $DEFAULT_SC" || warn "Không có StorageClass mặc định (hiện có: ${ALL_SC:-không})" "No default StorageClass (available: ${ALL_SC:-none})"
  if k get ds -A -o jsonpath='{range .items[*]}{.metadata.name}{" "}{end}' 2>/dev/null | grep -E 'calico|cilium|weave|antrea|kube-router|canal|azure-npm|aws-node|anetd|kindnet' >/dev/null; then ok "Mạng của cụm áp dụng NetworkPolicy" "The cluster network enforces NetworkPolicy"; else warn "Không chắc mạng của cụm có áp dụng NetworkPolicy. Database vẫn có mật khẩu." "The cluster network may not enforce NetworkPolicy. The database still needs a password."; fi
  if [ -n "$INSTALLED" ]; then cmd_status; title "Lỗi gần đây trong log của AIOps" "Recent errors in AIOps logs"
    local d; for d in aiops-api aiops-collector aiops-executor aiops-web; do kn logs "deploy/$d" --tail 300 2>/dev/null | grep -E 'ERROR|CRITICAL|Traceback' | tail -3 | sed "s/^/  $d: /" || true; done
    kn get events --field-selector type=Warning --sort-by=.lastTimestamp -o custom-columns=T:.lastTimestamp,R:.reason,M:.message --no-headers 2>/dev/null | tr -s ' \n' | { grep -vE 'Startup probe|connection refused|UnexpectedJob' || true; } | tail -5 | sed 's/^/  /'; fi
}

cmd_uninstall() {
  installed; find_helm
  if [ "$DELETE_DATA" = 1 ]; then warn "Sẽ xóa hẳn AIOps cùng toàn bộ sự cố, log, nhật ký kiểm toán, bản sao lưu và mật khẩu trong namespace $NS." "This permanently deletes AIOps with every incident, log, audit record, backup and password in namespace $NS."
    if [ "$YES" = 0 ]; then local typed; ask typed "Gõ tên namespace để xác nhận" "Type the namespace name to confirm" ""; [ "$typed" = "$NS" ] || die "Đã hủy." "Cancelled."; fi
  else confirm "Gỡ AIOps khỏi namespace $NS (giữ dữ liệu và mật khẩu)?" "Remove AIOps from namespace $NS (data and passwords stay)?" || exit 0; fi
  h uninstall "$RELEASE" --wait >/dev/null
  if [ "$DELETE_DATA" = 1 ]; then kn delete pvc -l app.kubernetes.io/part-of=aiops --ignore-not-found >/dev/null; kn delete secret aiops-secrets aiops-integrations --ignore-not-found >/dev/null; ok "Đã xóa. Namespace $NS vẫn còn, bạn có thể tự xóa." "Deleted. Namespace $NS itself is still there; remove it yourself if you like."
  else ok "Đã gỡ. Chạy install để dùng lại với dữ liệu cũ." "Removed. Run install to use it again with the same data."; fi
}

menu() {
  local c again=1
  choose_context ask
  while [ "$again" = 1 ]; do
    detect; show_cluster; title "Bạn muốn làm gì?" "What would you like to do?"
    if [ -z "$INSTALLED" ]; then say "  1) Cài AIOps vào cụm này" "  1) Install AIOps into this cluster"; else say "  1) Nâng cấp" "  1) Upgrade"; fi
    say "  2) Mở giao diện          3) Xem tình trạng" "  2) Open the interface    3) Status"
    say "  4) Kết nối AI            5) Nhận cảnh báo" "  4) Connect AI            5) Alerts"
    say "  6) Xem mật khẩu admin    7) Bật/tắt thực thi thay đổi" "  6) Admin password        7) Turn running changes on/off"
    say "  8) Tìm lỗi               9) Sao lưu ngay" "  8) Find problems         9) Back up now"
    say "  u) Gỡ cài đặt            q) Thoát" "  u) Uninstall             q) Quit"
    ask c "Chọn" "Choose" q
    case "$c" in 1) c=install ;; 2) c=open ;; 3) c=status ;; 4) c=ai ;; 5) c=notify ;; 6) c=password ;; 7) if kn get deploy aiops-executor >/dev/null 2>&1; then c="fixes off"; else c="fixes on"; fi ;; 8) c=doctor ;; 9) c=backup ;; u) c=uninstall ;; q|"") return ;; *) continue ;; esac
    # Each choice runs on its own, so an error returns here instead of ending the menu.
    # shellcheck disable=SC2086
    AIOPS_LANG=$L "$BASH" "${BASH_SOURCE[0]}" $c --context "$CONTEXT" --namespace "$NS" || true
    ask c "Enter để về menu, q để thoát" "Enter for the menu, q to quit" ""; [ "$c" = q ] && again=0
  done
}

# ------------------------------------------------------------------ arguments
COMMAND=""
need() { [ $# -ge 2 ] && [ -n "$2" ] || die "$1 cần một giá trị." "$1 needs a value."; }
while [ $# -gt 0 ]; do
  case "$1" in
    --context|--namespace|--watch|--env|--name|--id|--storage-class|--host|--tls-secret|--ingress-class|--node-port|--prometheus|--registry|--tag|--pull-secret|--port|--address|--provider|--model|--key-env|--url|--price-in|--price-out|--channel|--log-sources|--lang) need "$@" ;;
  esac
  case "$1" in
    --context) CONTEXT=$2; shift ;; -n|--namespace) NS=$2; shift ;; --watch) NAMESPACES=$2; shift ;; --env) ENVIRONMENT=$2; shift ;; --name) CLUSTER_NAME=$2; shift ;; --id) CLUSTER_ID=$2; shift ;;
    --storage-class) STORAGE_CLASS=$2; shift ;; --ephemeral) EPHEMERAL=1 ;; --install-storage) ADD_STORAGE=1 ;; --install-cluster) ADD_CLUSTER=1 ;; --host) HOST=$2; shift ;; --tls-secret) TLS_SECRET=$2; shift ;; --ingress-class) INGRESS_CLASS=$2; shift ;; --node-port) NODE_PORT=$2; shift ;;
    --prometheus) PROM_URL=$2; shift ;; --registry) REGISTRY=${2%/}; shift ;; --push) PUSH=1 ;; --tag) TAG=$2; shift ;; --pull-secret) PULL_SECRET=$2; shift ;; --build) BUILD=yes ;; --no-build) BUILD=no ;;
    --port) PORT=$2; shift ;; --address) ADDRESS=$2; shift ;; --provider) AI_PROVIDER=$2; shift ;; --model) AI_MODEL=$2; shift ;; --key-env) AI_KEY_ENV=$2; shift ;; --url) AI_URL=$2; shift ;;
    --price-in) AI_PRICE_IN=$2; shift ;; --price-out) AI_PRICE_OUT=$2; shift ;; --channel) CHANNEL=$2; shift ;; --log-sources) LOG_SOURCES=$2; shift ;; --watch-configmaps) WATCH_CONFIGMAPS=1 ;; --lang) L=$2; shift ;;
    -y|--yes) YES=1 ;; --dry-run) DRY=1 ;; --delete-data) DELETE_DATA=1 ;; -h|--help|help) COMMAND=help ;; --version) echo "$VERSION"; exit 0 ;;
    on|off) FIXES=$1 ;;
    -*) die "Không có tùy chọn $1. Xem: ./install.sh help" "Unknown option $1. See: ./install.sh help" ;;
    *) [ -z "$COMMAND" ] || die "Chỉ dùng một lệnh mỗi lần." "Use one command at a time."; COMMAND=$1 ;;
  esac
  shift
done
case "$L" in vi|en) ;; *) die "Ngôn ngữ phải là vi hoặc en." "Language must be vi or en." ;; esac
case "$NS" in *[!a-z0-9-]*|-*|*-|"") die "Tên namespace không hợp lệ." "The namespace name is not valid." ;; esac
case "$NODE_PORT$PORT" in *[!0-9]*) die "Cổng phải là số." "The port must be a number." ;; esac

if [ "$COMMAND" = help ]; then usage; exit 0; fi
have curl || die "Cần lệnh curl. Trên Debian, Ubuntu: apt install curl" "The curl command is needed. On Debian, Ubuntu: apt install curl"
find_kubectl
case "${COMMAND:-menu}" in
  menu) if tty; then need_cluster ask; menu; else usage; fi ;;
  install|upgrade) need_cluster "$([ "$DRY" = 1 ] || echo ask)"; cmd_install ;;
  detect) need_cluster; choose_context; detect; show_cluster ;;
  status|open|password|ai|notify|webhook|fixes|expose|doctor|backup|uninstall) need_cluster; choose_context; detect; "cmd_$COMMAND" ;;
  *) die "Không có lệnh $COMMAND. Xem: ./install.sh help" "Unknown command $COMMAND. See: ./install.sh help" ;;
esac
