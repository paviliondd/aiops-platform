#!/usr/bin/env bash
# AIOps control panel: installs into whichever Kubernetes cluster kubectl points at, then manages it.
#   ./install.sh                 menu
#   ./install.sh install         detect the cluster, ask what is unclear, install or upgrade
#                                a Linux machine without Kubernetes can get k3s first (asks, or --install-cluster)
#   ./install.sh help            every command and option
# Works with bash 3.2 or newer on Linux and macOS.
set -euo pipefail
umask 077

VERSION="0.11.1" # x-release-please-version
REPO="${AIOPS_REPO:-paviliondd/aiops-platform}"
REF="${AIOPS_REF:-main}"
HELM_VERSION="v3.19.0"
K3S_VERSION="v1.37.4+k3s1" ; K3S_SHA256="ed01f89fd977bf20ac1516bbebf8370bf3ddbaa55dac8aba610956a4c78cc00b" # of its install script
RELEASE="aiops"
NS="aiops"
CONTEXT="" ; CLUSTER_ID="" ; CLUSTER_NAME="" ; ENVIRONMENT="" ; NAMESPACES="" ; STORAGE_CLASS="" ; EPHEMERAL=0 ; ADD_STORAGE=0 ; ADD_CLUSTER=0
REGISTRY="" ; TAG="" ; PUSH=0 ; BUILD="" ; HOST="" ; TLS_SECRET="" ; INGRESS_CLASS="" ; NODE_PORT="" ; LOAD_BALANCER=0 ; LOCAL_ONLY=0 ; PANEL_ADDRESS="" ; PULL_SECRET="" ; PROM_URL=""
YES=0 ; DRY=0 ; DELETE_DATA=0 ; RESET=0 ; NEW_ENTRY=0 ; PORT=8080 ; ADDRESS="127.0.0.1" ; SWITCH="" ; DUMP=""
AI_PROVIDER="" ; AI_MODEL="" ; AI_KEY_ENV="" ; AI_URL="" ; AI_PRICE_IN="" ; AI_PRICE_OUT="" ; CHANNEL="" ; LOG_SOURCES="" ; TRACE_SOURCES="" ; AWS_ACCOUNTS="" ; AWS_WEB=0 ; WATCH_CONFIGMAPS=0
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
  info           xem địa chỉ truy cập, tài khoản và mật khẩu quản trị
  password       như info; thêm --reset để tạo mật khẩu mới
  open           mở giao diện tạm thời qua cổng trên máy này
  ai             kết nối nhà cung cấp AI
  notify         gửi cảnh báo tới Telegram, Slack, Teams, email, PagerDuty…
  webhook        lấy địa chỉ và token để Grafana, Sentry, CloudWatch… gửi cảnh báo vào
  fixes on|off   cho phép hoặc tắt việc thực thi thay đổi đã duyệt (mặc định: tắt)
  terraform on|off   cho phép hoặc tắt việc tự tạo tài nguyên AWS theo kế hoạch đã duyệt (mặc định: tắt)
  expose         đổi cách truy cập: cổng, tên miền, Load Balancer; --new-entry để đổi địa chỉ bí mật
  doctor         tìm lỗi thường gặp và cách sửa
  backup         sao lưu database ngay; --to TỆP để chép thêm một bản về máy này
  restore        khôi phục từ một bản sao lưu; --from TỆP để dùng bản trên máy này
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
  --node-port SỐ         cổng HTTPS của giao diện, 30000–32767 (mặc định: chọn ngẫu nhiên)
  --panel-address IP     IP hoặc tên miền mọi người sẽ dùng để truy cập (tự tìm nếu bỏ trống)
  --load-balancer        mở qua Load Balancer của nhà cung cấp cloud (thường có phí)
  --local-only           không mở cổng nào ra ngoài; dùng lệnh open khi cần
  --prometheus URL       địa chỉ Prometheus (tự tìm nếu bỏ trống)
  --registry KHO [--push] [--tag THẺ] [--pull-secret TÊN]   dùng image từ kho này; --push để build và đẩy lên
  --build | --no-build   luôn build từ mã nguồn, hoặc không bao giờ
  --port SỐ, --address IP   cho lệnh open (mặc định 127.0.0.1:8080)
  --provider, --model, --key-env, --url, --price-in, --price-out   cho lệnh ai
  --channel TÊN          cho lệnh notify: telegram, email, slack, teams, lark, discord, viber, webhook, pagerduty, incidentio, servicenow, twilio
  --log-sources TỆP      JSON khai báo Loki, Elasticsearch, Graylog, Splunk, CloudWatch (xem docs/LOG-SOURCES.md)
  --trace-sources TỆP    JSON khai báo Tempo hoặc Jaeger (xem docs/TRACES.md)
  --aws TỆP              JSON khai báo tài khoản AWS cần theo dõi, chỉ đọc (xem docs/AWS.md)
  --aws-web-identity     Vào AWS bằng danh tính của cụm thay cho access key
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
  info           show the address, administrator account and password
  password       same as info; add --reset to create a new password
  open           open the interface for now through a port on this machine
  ai             connect an AI provider
  notify         send alerts to Telegram, Slack, Teams, email, PagerDuty…
  webhook        show the address and token for Grafana, Sentry, CloudWatch… to push alerts in
  fixes on|off   allow or stop running approved changes (default: off)
  terraform on|off   allow or stop creating AWS resources from approved plans (default: off)
  expose         change the way in: port, domain name, load balancer; --new-entry for a new secret address
  doctor         find common problems and how to fix them
  backup         back up the database now; --to FILE also copies one to this machine
  restore        restore a backup; --from FILE uses one from this machine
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
  --node-port NUMBER     HTTPS port of the interface, 30000–32767 (default: chosen at random)
  --panel-address IP     IP address or name people will use (found automatically when omitted)
  --load-balancer        publish through the cloud provider's load balancer (usually costs money)
  --local-only           open no port to the outside; use the open command when needed
  --prometheus URL       Prometheus address (found automatically when omitted)
  --registry REPO [--push] [--tag TAG] [--pull-secret NAME]   use images from this registry; --push builds and pushes
  --build | --no-build   always build from source, or never
  --port NUMBER, --address IP   for open (default 127.0.0.1:8080)
  --provider, --model, --key-env, --url, --price-in, --price-out   for ai
  --channel NAME         for notify: telegram, email, slack, teams, lark, discord, viber, webhook, pagerduty, incidentio, servicenow, twilio
  --log-sources FILE     JSON list of Loki, Elasticsearch, Graylog, Splunk or CloudWatch sources (see docs/LOG-SOURCES.md)
  --trace-sources FILE   JSON list of Tempo or Jaeger sources (see docs/TRACES.md)
  --aws FILE             JSON list of AWS accounts to watch, read only (see docs/AWS.md)
  --aws-web-identity     Sign in to AWS with the cluster's identity instead of an access key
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
  local token code try
  # ghcr.io now and then answers 404 for an image that exists, so one "no" is not believed. No answer at all is.
  for try in 1 2 3 4; do
    token=$(curl -fsS -m 20 "https://ghcr.io/token?scope=repository:$1:pull" 2>/dev/null | sed -n 's/.*"token":"\([^"]*\)".*/\1/p') || token=""
    code=$(curl -s -m 20 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $token" -H 'Accept: application/vnd.oci.image.index.v1+json' "https://ghcr.io/v2/$1/manifests/$2" 2>/dev/null) || code=000
    case "$code" in 200) return 0 ;; ""|000) return 1 ;; esac
    [ "$try" = 4 ] || sleep 2
  done
  return 1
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

strong_password() { # 20 characters with every kind of character, without look-alikes such as 0 and O
  local p
  while :; do
    p=$(LC_ALL=C tr -dc 'A-HJ-NP-Za-km-z2-9@#%+=_-' </dev/urandom 2>/dev/null | head -c 20 || true)
    case "$p" in *[@#%+=_-]*) case "$p" in *[2-9]*) case "$p" in *[A-Z]*) case "$p" in -*) ;; *[a-z]*) printf '%s' "$p"; return ;; esac ;; esac ;; esac ;; esac
  done
}

ensure_entry() { # the secret part of the address; kept across upgrades, replaced only on request
  if [ "$NEW_ENTRY" = 0 ] && kn get secret aiops-panel >/dev/null 2>&1; then return; fi
  kn delete secret aiops-panel --ignore-not-found >/dev/null
  printf '{"apiVersion":"v1","kind":"Secret","metadata":{"name":"aiops-panel","labels":{"app.kubernetes.io/part-of":"aiops"}},"type":"Opaque","stringData":{"PANEL_ENTRY":"%s"}}' "$(random 16)" | kn create -f - >/dev/null
}

ensure_secret() { # created once; an existing one is never touched, or the database would lock itself out
  k get namespace "$NS" >/dev/null 2>&1 || k create namespace "$NS" >/dev/null
  kn get secret aiops-secrets >/dev/null 2>&1 && return
  if kn get pvc 2>/dev/null | grep aiops-postgres >/dev/null; then die "Namespace $NS còn database cũ nhưng mất Secret aiops-secrets. Hãy khôi phục Secret, hoặc chạy uninstall --delete-data để bắt đầu lại." "Namespace $NS still has an old database but the aiops-secrets Secret is gone. Restore the Secret, or run uninstall --delete-data to start over."; fi
  local db; db=$(random 40)
  kn create -f - >/dev/null <<S
{"apiVersion":"v1","kind":"Secret","metadata":{"name":"aiops-secrets","labels":{"app.kubernetes.io/part-of":"aiops"}},"type":"Opaque","stringData":{
"POSTGRES_PASSWORD":"$db","DATABASE_URL":"postgresql://aiops:$db@aiops-postgres:5432/aiops","LOCAL_AUTH_SECRET":"$(random 64)","LOCAL_ADMIN_PASSWORD":"$(strong_password)"}}
S
}

set_integration() { # set_integration NAME VALUE ; the value travels on stdin only, not in the process list
  kn get secret aiops-integrations >/dev/null 2>&1 || kn create secret generic aiops-integrations >/dev/null
  printf '{"stringData":{%s:%s}}' "$(json "$1")" "$(json "$2")" > "$TMP/patch"
  kn patch secret aiops-integrations --type merge --patch-file "$TMP/patch" >/dev/null
  rm -f "$TMP/patch"
}

# ------------------------------------------------------------------ the way in
PANEL="" ; PANEL_IPS="" ; URLS=""
private_ip() { case "$1" in 10.*|192.168.*|127.*|169.254.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*|100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*) return 0 ;; esac; return 1; }
is_ip() { case "$1" in ""|*[!0-9.]*) return 1 ;; *.*.*.*) return 0 ;; esac; return 1; }
machine_ip() { # the address other machines in the same network use for this one
  local ip=""
  if have ip; then ip=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1); fi
  if [ -z "$ip" ] && [ "$(uname -s)" = Darwin ]; then ip=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true); fi
  [ -n "$ip" ] || ip=$(hostname -I 2>/dev/null | cut -d' ' -f1 || true)
  if is_ip "$ip"; then echo "$ip"; fi
}
internet_ip() { # a cloud server only knows its private address, so someone outside has to tell
  local ip="" url
  for url in https://checkip.amazonaws.com https://api.ipify.org; do ip=$(curl -4 -fsS -m 4 "$url" 2>/dev/null | tr -d ' \n' || true); if is_ip "$ip"; then echo "$ip"; return; fi; done
}
node_ips() { k get nodes -o jsonpath="{range .items[*]}{range .status.addresses[?(@.type==\"$1\")]}{.address}{\"\\n\"}{end}{end}" 2>/dev/null || true; }
reach() { curl -kfsS -m 4 -o /dev/null "https://$1/healthz" 2>/dev/null; }
last_node_port() { # the port of an installation that was removed, if nothing took it since; the address people saved keeps working
  local used p; p=$(kn get secret aiops-panel -o jsonpath='{.metadata.annotations.aiops\.io/node-port}' 2>/dev/null || true)
  case "$p" in 3[0-2][0-9][0-9][0-9]) ;; *) return 0 ;; esac
  used=" $(k get svc -A -o jsonpath='{.items[*].spec.ports[*].nodePort}' 2>/dev/null) "
  case "$used" in *" $p "*) ;; *) echo "$p" ;; esac
}
free_node_port() { local used p; used=" $(k get svc -A -o jsonpath='{.items[*].spec.ports[*].nodePort}' 2>/dev/null) "; while :; do p=$((30000 + RANDOM % 2768)); case "$used" in *" $p "*) ;; *) echo "$p"; return ;; esac; done; }

choose_access() { # how people will reach the interface: decided once, kept by upgrades
  local old; old=$(kn get svc aiops-panel -o jsonpath='{.spec.type} {.spec.ports[0].nodePort}' 2>/dev/null || true)
  if [ "$LOCAL_ONLY" = 1 ]; then PANEL=none
  elif [ "$LOAD_BALANCER" = 1 ]; then PANEL=LoadBalancer
  elif [ -n "$NODE_PORT" ]; then PANEL=NodePort
  elif [ -n "$HOST" ]; then PANEL=none
  elif [ -n "$old" ]; then PANEL=${old%% *}; [ "$PANEL" != NodePort ] || NODE_PORT=${old##* }
  elif [ -n "$INSTALLED" ] && { kn get ingress aiops-web >/dev/null 2>&1 || { find_helm; h get values "$RELEASE" -o json 2>/dev/null | grep '"expose":"none"' >/dev/null; }; }; then PANEL="" ; return
  else case "$DISTRO" in
    eks|aws|gke|aks|doks|openshift) PANEL=none # worker nodes there are normally not reachable from outside
      if tty; then say "Cụm này nằm trên cloud. Load Balancer cho một địa chỉ HTTPS dùng ngay, nhà cung cấp thường tính phí theo giờ." "This cluster runs in a cloud. A load balancer gives an HTTPS address right away; the provider usually charges per hour."
        confirm "Tạo Load Balancer?" "Create a load balancer?" && PANEL=LoadBalancer; fi ;;
    *) PANEL=NodePort ;; esac
  fi
  [ "$PANEL" = none ] && return
  [ "$PANEL" != NodePort ] || [ -n "$NODE_PORT" ] || NODE_PORT=$(last_node_port)
  [ "$PANEL" != NodePort ] || [ -n "$NODE_PORT" ] || NODE_PORT=$(free_node_port)
  local ip; LAN=$(machine_ip); WAN=""
  if [ -n "$LAN" ] && ! private_ip "$LAN"; then WAN=$LAN; elif [ "$PANEL" = NodePort ]; then WAN=$(internet_ip); fi
  PANEL_IPS=$(for ip in $PANEL_ADDRESS $WAN $LAN $(node_ips ExternalIP) $(node_ips InternalIP) 127.0.0.1 localhost; do echo "$ip"; done | grep -E '^[A-Za-z0-9.-]+$' | awk '!seen[$0]++' | head -20 | paste -sd, -)
}
panel_values() { # nothing when the way in stays as it is
  [ -n "$PANEL" ] || return 0
  printf ',"panel":{"expose":%s,"nodePort":%s,"addresses":%s%s}' "$(json "$PANEL")" "$([ "$PANEL" = NodePort ] && echo "$NODE_PORT" || echo null)" "$(json_list "$PANEL_IPS")" "$([ -n "$TLS_SECRET" ] && [ -z "$HOST" ] && printf ',"tlsSecret":%s' "$(json "$TLS_SECRET")")"
  # Older versions opened the plain web port itself; the same number may be wanted again.
  if [ "$PANEL" = NodePort ] && [ "$(kn get svc aiops-web -o jsonpath='{.spec.type}' 2>/dev/null)" = NodePort ]; then
    [ "$DRY" = 1 ] || kn patch svc aiops-web --type merge -p '{"spec":{"type":"ClusterIP","ports":[{"name":"http","port":80,"nodePort":null}]}}' >/dev/null 2>&1 || true
    printf ',"service":{"type":"ClusterIP","nodePort":null}'
  fi
}

has_panel() { kn get deploy aiops-web -o jsonpath='{.spec.template.spec.containers[*].name}' 2>/dev/null | grep -w panel >/dev/null; }
no_panel() { # no_panel VERSION : this script is newer than what runs in the cluster
  warn "Bản đang chạy ($1) chưa có địa chỉ truy cập từ ngoài; tính năng này có từ bản 0.7.0." "The running version ($1) cannot be reached from outside yet; that starts with version 0.7.0."
  if published "$REPO/aiops-web" "$VERSION" && [ "$1" != "$VERSION" ]; then say "  Nâng cấp ngay, dữ liệu và mật khẩu được giữ: ./install.sh install" "  Upgrade now, data and password are kept: ./install.sh install"
  elif loadable "$(builder)"; then say "  Máy này có thể tự build bản mới, dữ liệu và mật khẩu được giữ: ./install.sh install --build" "  This machine can build the new version itself, data and password are kept: ./install.sh install --build"
  else say "  Khi có bản 0.7.0: git pull && ./install.sh install" "  Once 0.7.0 is released: git pull && ./install.sh install"; fi
  say "  Trong lúc chờ, xem tạm trên máy này: ./install.sh open" "  Until then, open it on this machine only: ./install.sh open"
}
door() { # the secret part of the address, empty when the installed release has no panel
  if has_panel; then
    kn get secret aiops-panel -o jsonpath='{.data.PANEL_ENTRY}' 2>/dev/null | { base64 -d 2>/dev/null || base64 -D; } || true; fi
}

BRIDGE=/etc/systemd/system/aiops-panel.service
bridge() { # minikube, kind and k3d hide their nodes inside this machine: keep one port open for them, also after a reboot
  local port=$1 config=${KUBECONFIG:-$HOME/.kube/config} command
  [ -d /run/systemd/system ] && [ -f "$config" ] || return 1
  [ "$(id -u)" = 0 ] || sudo -n true 2>/dev/null || tty || return 1
  case "$CONTEXT$config" in *[\"\\\ %\$]*) return 1 ;; esac
  command="$(command -v "${KUBECTL%% *}")"; [ "$KUBECTL" = "${KUBECTL%% *}" ] || command="$command ${KUBECTL#* }"
  cat > "$TMP/unit" <<U
[Unit]
Description=AIOps panel of namespace $NS on port $port
After=network-online.target docker.service
StartLimitIntervalSec=0

[Service]
User=$(id -un)
Environment=KUBECONFIG=$config HOME=$HOME
ExecStart=$command ${CONTEXT:+--context $CONTEXT }-n $NS port-forward --address 0.0.0.0 svc/aiops-panel $port:443
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
U
  if ! cmp -s "$TMP/unit" "$BRIDGE"; then as_root install -m 644 "$TMP/unit" "$BRIDGE" && as_root systemctl daemon-reload || return 1; fi
  as_root systemctl enable aiops-panel >/dev/null 2>&1; as_root systemctl restart aiops-panel || return 1
  local n; for n in 1 2 3 4 5 6 7 8 9 10; do reach "127.0.0.1:$port" && return; sleep 1; done; return 1
}

find_urls() { # fills URLS with "kind address" lines, the best one first. find_urls bridge : may also open a port on this machine
  local type port ip entry lan wan lines=""; URLS=""; entry=$(door)
  type=$(kn get svc aiops-panel -o jsonpath='{.spec.type} {.spec.ports[0].nodePort}' 2>/dev/null || true); port=${type##* }; type=${type%% *}
  add_url() { case "$lines" in *" $2"$'\n'*) ;; *) lines="$lines$1 $2"$'\n' ;; esac; }
  local host scheme; host=$(kn get ingress aiops-web -o jsonpath='{.spec.rules[0].host}' 2>/dev/null || true)
  if [ -n "$host" ]; then scheme=http; if kn get ingress aiops-web -o jsonpath='{.spec.tls[0].secretName}' 2>/dev/null | grep . >/dev/null; then scheme=https; fi; add_url domain "$scheme://$host/$entry"; fi
  case "$type" in
    LoadBalancer) local n
      # shellcheck disable=SC2034
      for n in $(seq 36); do ip=$(kn get svc aiops-panel -o jsonpath='{.status.loadBalancer.ingress[0].ip}{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true); if [ -n "$ip" ] || [ "${1:-}" != bridge ]; then break; fi; sleep 5; done
      if [ -n "$ip" ]; then add_url internet "https://${PANEL_ADDRESS:-$ip}/$entry"; fi ;;
    NodePort)
      local hidden=network; case "$DISTRO" in minikube|kind|k3d) hidden=here ;; esac
      lan=${LAN:-$(machine_ip)}; wan=${WAN:-}
      if [ -n "$lan" ] && ! reach "$lan:$port" && [ "${1:-}" = bridge ]; then case "$DISTRO" in minikube|kind|k3d) bridge "$port" || true ;; esac; fi
      if [ -n "$lan" ] && reach "$lan:$port"; then
        if [ -n "$PANEL_ADDRESS" ]; then add_url internet "https://$PANEL_ADDRESS:$port/$entry"; fi
        if ! private_ip "$lan"; then wan=$lan; elif [ -z "$wan" ]; then wan=$(internet_ip); fi
        if [ -n "$wan" ] && { [ "$wan" = "$lan" ] || reach "$wan:$port"; }; then add_url internet "https://$wan:$port/$entry"; wan=""; fi
        if private_ip "$lan"; then add_url network "https://$lan:$port/$entry"; fi
        # Not seen working from here: a cloud firewall may still be closed.
        if [ -n "$wan" ]; then add_url unsure "https://$wan:$port/$entry"; fi
      else for ip in $PANEL_ADDRESS $(node_ips ExternalIP) $(node_ips InternalIP); do if reach "$ip:$port"; then add_url "$hidden" "https://$ip:$port/$entry"; break; fi; done
        if [ -z "$lines" ] && reach "127.0.0.1:$port"; then add_url here "https://localhost:$port/$entry"; fi
      fi ;;
  esac
  URLS=$lines
}

show_access() { # what a hosting panel prints at the end: address, account, password
  local user pass kind url line="────────────────────────────────────────────────────────────────"
  pass=$(kn get secret aiops-secrets -o jsonpath='{.data.LOCAL_ADMIN_PASSWORD}' 2>/dev/null | { base64 -d 2>/dev/null || base64 -D; }) || true
  [ -n "$pass" ] || die "Không đọc được Secret aiops-secrets trong namespace $NS." "Cannot read the aiops-secrets Secret in namespace $NS."
  user=$(kn get configmap aiops-config -o jsonpath='{.data.LOCAL_ADMIN_USERNAME}' 2>/dev/null || true)
  title "Truy cập AIOps" "AIOps access"; printf '%s\n' "$line"
  if [ -n "$URLS" ]; then
    printf '%s' "$URLS" | while read -r kind url; do case "$kind" in
      domain) row "Địa chỉ" "Address" "$B$url$N" ;; internet) row "Địa chỉ từ internet" "Address from the internet" "$B$url$N" ;; network) row "Địa chỉ trong mạng nội bộ" "Address in your network" "$B$url$N" ;;
      here) row "Địa chỉ trên máy này" "Address on this machine" "$B$url$N" ;; unsure) row "Địa chỉ từ internet (cần mở cổng ở tường lửa)" "Address from the internet (the firewall must allow the port)" "$B$url$N" ;; esac; done
  else row "Địa chỉ" "Address" "$(m 'chưa mở ra ngoài; chạy ./install.sh open' 'not published; run ./install.sh open')"; fi
  row "Tên đăng nhập" "Username" "$B${user:-admin}$N"; row "Mật khẩu" "Password" "$B$pass$N"; printf '%s\n' "$line"
  if [ -z "$URLS" ] && ! has_panel; then no_panel "$(v=${IMG_API:-$INSTALLED}; echo "${v##*:}")"; return; fi
  say "  Giữ kín cả địa chỉ lẫn mật khẩu. Nếu đã đổi mật khẩu trong giao diện thì mật khẩu trên không còn dùng được." "  Keep both the address and the password private. If you changed the password in the interface, the one above no longer works."
  case "$URLS" in *https://*) if [ "$(kn get secret aiops-panel-tls -o name 2>/dev/null)" ] && ! printf '%s' "$URLS" | grep '^domain' >/dev/null; then
    say "  Trình duyệt sẽ cảnh báo vì chứng chỉ do máy này tự tạo: chọn Nâng cao, rồi Tiếp tục. Dấu vân tay SHA-256 để đối chiếu:" "  The browser warns because this machine made the certificate itself: choose Advanced, then Continue. SHA-256 fingerprint to compare:"
    printf '  %s%s%s\n' "$D" "$(kn exec deploy/aiops-web -c panel -- node panel.cjs fingerprint 2>/dev/null || echo '?')" "$N"; fi ;; esac
  case "$URLS" in here*) say "  Địa chỉ này chỉ mở được trên chính máy này. Để máy khác vào được, chạy bằng root: ./install.sh expose" "  This address opens only on this machine. To let others in, run as root: ./install.sh expose"; return ;; esac
  url=$(kn get svc aiops-panel -o jsonpath='{.spec.ports[0].nodePort}' 2>/dev/null || true)
  if [ -n "$url" ]; then say "  Không mở được trang? Cho phép TCP cổng $url trong tường lửa của nhà cung cấp cloud (security group)$(have ufw && echo ", hoặc: ufw allow $url/tcp")." "  The page does not open? Allow TCP port $url in your cloud provider's firewall (security group)$(have ufw && echo ", or: ufw allow $url/tcp")."; fi
  say "  Xem lại: ./install.sh info     Đổi mật khẩu: ./install.sh password --reset" "  See this again: ./install.sh info     New password: ./install.sh password --reset"
}

settle_access() { # after deploying: open what is needed, then tell AIOps its own address for the links in alerts
  local best current; find_urls bridge
  best=$(printf '%s' "$URLS" | head -1 | cut -d' ' -f2- | sed 's#^\(https*://[^/]*\).*#\1#')
  current=$(kn get configmap aiops-config -o jsonpath='{.data.PUBLIC_URL}' 2>/dev/null || true)
  if [ -z "$best" ] || [ "$best" = "$current" ]; then return; fi
  printf '{"publicUrl":%s}' "$(json "$best")" > "$TMP/address.json"; apply_chart "$TMP/address.json"
}
guess_url() { # right in most cases, and then the second deployment is not needed
  local ip=${PANEL_ADDRESS:-}; [ "$PANEL" = NodePort ] || return 0
  if [ -z "$ip" ] && [ "$WAN" = "$LAN" ]; then ip=$WAN; fi
  printf ',"publicUrl":%s' "$(json "https://${ip:-${LAN:-localhost}}:$NODE_PORT")"
}

# ------------------------------------------------------------------ helm
CHART=""
choose_chart() { # choose_chart values.json : released images run with the chart of the same release, not with a newer one
  local image tag; CHART="$SOURCE/deploy/helm/aiops"
  image=$(sed -n 's/.*"images":{"api":"\([^"]*\)".*/\1/p' "$1"); image=${image:-${IMG_API:-${INSTALLED#*/}}} # this run may just have upgraded it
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
  local fresh=1 watch collector; [ -n "$INSTALLED" ] && fresh=0
  if [ "$fresh" = 1 ]; then
    if [ -z "$ENVIRONMENT" ]; then ENVIRONMENT=production; [ "$LOCAL" = 1 ] && ENVIRONMENT=dev; title "Lựa chọn" "Choices"
      ask ENVIRONMENT "Môi trường: dev, staging hoặc production (production cần 2 người duyệt)" "Environment: dev, staging or production (production needs 2 approvers)" "$ENVIRONMENT"; fi
    [ -n "$CLUSTER_NAME" ] || ask CLUSTER_NAME "Tên hiển thị của cụm" "Display name of the cluster" "$(printf '%s' "${CONTEXT:-$DISTRO_NAME}" | sed 's/.*[/:@]//')"
    if [ -z "$NAMESPACES" ]; then ask watch "Theo dõi namespace nào (* là tất cả)" "Namespaces to watch (* means all)" "*"; [ "$watch" = "*" ] || NAMESPACES="$watch"; fi
  fi
  case "$ENVIRONMENT" in ""|dev|staging|production) ;; *) die "Môi trường phải là dev, staging hoặc production." "Environment must be dev, staging or production." ;; esac
  if [ "$fresh" = 1 ]; then choose_storage; else ADD_STORAGE=0; fi
  choose_access
  if [ "$fresh" = 1 ]; then
    title "Sẽ cài" "About to install"
    row "Namespace" "Namespace" "$NS"; row "Theo dõi" "Watching" "${NAMESPACES:-$(m 'tất cả namespace' 'every namespace')}"
    row "Môi trường" "Environment" "$ENVIRONMENT"; row "Quyền trên cụm" "Cluster access" "$(m 'chỉ đọc, không đọc Secret' 'read only, no access to Secrets')"
    if [ "$EPHEMERAL" = 1 ]; then row "Lưu trữ" "Storage" "$(m 'không lưu, mất hết khi pod khởi động lại' 'none, everything is lost when a pod restarts')"
    elif [ "$ADD_STORAGE" = 1 ]; then row "Lưu trữ" "Storage" "$(m 'cài thêm local-path vào namespace local-path-storage' 'adds local-path in namespace local-path-storage')"
    else row "Lưu trữ" "Storage" "${STORAGE_CLASS:-$DEFAULT_SC}"; fi
    case "$PANEL" in
      NodePort) row "Truy cập" "Access" "$(m "HTTPS, cổng $NODE_PORT mở ra mạng, địa chỉ bí mật và mật khẩu ngẫu nhiên (--local-only để không mở)" "HTTPS, port $NODE_PORT open to the network, with a secret address and a random password (--local-only to keep it closed)")" ;;
      LoadBalancer) row "Truy cập" "Access" "$(m 'HTTPS qua Load Balancer, địa chỉ bí mật và mật khẩu ngẫu nhiên' 'HTTPS through a load balancer, with a secret address and a random password')" ;;
      *) row "Truy cập" "Access" "${HOST:-$(m 'chỉ trên máy này, bằng ./install.sh open' 'only on this machine, with ./install.sh open')}" ;;
    esac
  fi
  [ "$DRY" = 1 ] || confirm "Tiếp tục?" "Continue?" || exit 0
  local given; for given in "$LOG_SOURCES" "$TRACE_SOURCES" "$AWS_ACCOUNTS"; do [ -z "$given" ] || [ -r "$given" ] || die "Không đọc được tệp $given." "Cannot read the file $given."; done
  find_source
  if [ "$DRY" = 1 ]; then IMG_API=aiops-api:dry; IMG_WEB=aiops-web:dry; k get namespace "$NS" >/dev/null 2>&1 || { ok "Đủ điều kiện để cài. Chưa thay đổi gì." "Ready to install. Nothing was changed."; return; }
  else prepare_images; [ "$ADD_STORAGE" = 0 ] || add_storage; ensure_secret; if [ "$fresh" = 1 ] || [ "$PANEL" = NodePort ] || [ "$PANEL" = LoadBalancer ]; then ensure_entry; fi; fi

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
    panel_values
    if [ -n "$HOST" ]; then ingress_values; else guess_url; fi
    [ -n "$LOG_SOURCES" ] && { printf ',"logSources":'; cat "$LOG_SOURCES"; }
    [ -n "$TRACE_SOURCES" ] && { printf ',"traceSources":'; cat "$TRACE_SOURCES"; }
    if [ -n "$AWS_ACCOUNTS" ]; then printf ',"aws":{"accounts":'; cat "$AWS_ACCOUNTS"; [ "$AWS_WEB" = 0 ] || printf ',"webIdentity":true'; printf '}'
    elif [ "$AWS_WEB" = 1 ]; then printf ',"aws":{"webIdentity":true}'; fi
    collector=""; [ "$WATCH_CONFIGMAPS" = 1 ] && collector=',"watchConfigMaps":true'
    # Someone who administers only a few namespaces cannot grant access to nodes; everything else still works.
    if ! k auth can-i create clusterroles.rbac.authorization.k8s.io >/dev/null 2>&1; then collector="$collector,\"readNodes\":false"; fi
    [ -n "$collector" ] && printf ',"collector":{%s}' "${collector#,}"
    printf '}'; } > "$TMP/values.json"
  apply_chart "$TMP/values.json"
  [ "$DRY" = 1 ] && return
  ok "AIOps đã chạy trên $DISTRO_NAME." "AIOps is running on $DISTRO_NAME."
  settle_access; show_access
  if [ "$fresh" = 1 ]; then title "Bước tiếp theo" "Next steps"
    row "./install.sh ai" "./install.sh ai" "$(m 'bật phân tích bằng AI' 'turn on AI analysis')"
    row "./install.sh notify" "./install.sh notify" "$(m 'nhận cảnh báo' 'receive alerts')"; fi
}

ingress_values() {
  [ -n "$INGRESS_CLASS" ] || INGRESS_CLASS=${INGRESSES%% *}
  printf ',"ingress":{"enabled":true,"host":%s,"className":%s,"tlsSecret":%s},"publicUrl":%s' "$(json "$HOST")" "$(json "$INGRESS_CLASS")" "$(json "$TLS_SECRET")" "$(json "$([ -n "$TLS_SECRET" ] && echo https || echo http)://$HOST")"
}

cmd_expose() {
  installed; ENTRY_BEFORE=$(door)
  if [ -z "$NODE_PORT$HOST" ] && [ "$LOAD_BALANCER$LOCAL_ONLY$NEW_ENTRY" = 000 ]; then
    title "Cách truy cập" "The way in"; local c
    say "  1) Cổng HTTPS trên máy chủ, địa chỉ bí mật" "  1) An HTTPS port on the server, with a secret address"; say "  2) Tên miền qua Ingress" "  2) A domain name through an Ingress"; say "  3) Load Balancer của cloud" "  3) A cloud load balancer"; say "  4) Đóng, chỉ mở khi cần" "  4) Closed, opened only when needed"
    ask c "Chọn" "Choose" 1; case "$c" in 1) NODE_PORT=$(kn get svc aiops-panel -o jsonpath='{.spec.ports[0].nodePort}' 2>/dev/null || true); [ -n "$NODE_PORT" ] || NODE_PORT=$(free_node_port) ;; 2) ask HOST "Tên miền" "Host name" ""; [ -n "$HOST" ] || die "Cần --host." "--host is required." ;; 3) LOAD_BALANCER=1 ;; 4) LOCAL_ONLY=1 ;; *) die "Lựa chọn không hợp lệ." "That choice is not valid." ;; esac
  fi
  if [ -n "$HOST" ]; then
    [ -n "$INGRESSES$INGRESS_CLASS" ] || die "Cụm chưa có Ingress controller. Hãy cài một loại trước, hoặc dùng: ./install.sh expose --node-port 30443" "The cluster has no Ingress controller. Install one first, or use: ./install.sh expose --node-port 30443"
    [ -n "$TLS_SECRET" ] || warn "Chưa có --tls-secret nên mật khẩu sẽ đi qua HTTP không mã hóa." "Without --tls-secret, passwords travel over unencrypted HTTP."
    [ -n "$TLS_SECRET" ] || confirm "Vẫn tiếp tục?" "Continue anyway?" || exit 0
  fi
  choose_access
  [ "$DRY" = 1 ] || ensure_entry
  { printf '{'; { panel_values; if [ -n "$HOST" ]; then ingress_values; else guess_url; fi; } | sed '1s/^,//'; printf '}'; } > "$TMP/values.json"
  apply_chart "$TMP/values.json"; [ "$DRY" = 1 ] && return
  if [ "$ENTRY_BEFORE" != "$(door)" ]; then restart; fi
  if [ "$PANEL" = none ] && [ -f "$BRIDGE" ]; then remove_bridge; fi
  settle_access; show_access
}
remove_bridge() { if grep "namespace $NS on" "$BRIDGE" >/dev/null 2>&1; then as_root systemctl disable --now aiops-panel >/dev/null 2>&1 || true; as_root rm -f "$BRIDGE"; as_root systemctl daemon-reload || true; fi; }

cmd_info() { installed; find_urls; show_access; }
cmd_password() {
  if [ "$RESET" = 0 ]; then cmd_info; return; fi
  installed; local user pass; user=$(kn get configmap aiops-config -o jsonpath='{.data.LOCAL_ADMIN_USERNAME}'); pass=$(strong_password)
  confirm "Tạo mật khẩu mới cho $user? Các phiên đang đăng nhập của tài khoản này sẽ bị đăng xuất." "Create a new password for $user? Its open sessions are signed out." || exit 0
  # On stdin, so that it shows up in no process list.
  printf '%s' "$pass" | kn exec -i deploy/aiops-api -- python -m app.local_auth reset "$user" --stdin >/dev/null 2>"$TMP/err" || { tail -2 "$TMP/err" >&2; die "Không đặt lại được mật khẩu. Hãy nâng cấp trước: ./install.sh install" "The password could not be reset. Upgrade first: ./install.sh install"; }
  printf '{"stringData":{"LOCAL_ADMIN_PASSWORD":%s}}' "$(json "$pass")" > "$TMP/patch"; kn patch secret aiops-secrets --type merge --patch-file "$TMP/patch" >/dev/null; rm -f "$TMP/patch"
  ok "Đã tạo mật khẩu mới." "The new password is ready."; find_urls; show_access
}

cmd_open() {
  installed; local url; url="http://localhost:$PORT/$(door)"
  title "Mở $url" "Open $url"
  [ -n "${SSH_CONNECTION:-}" ] && say "  Bạn đang ở máy từ xa. Trên máy của bạn, chạy: ssh -L $PORT:localhost:$PORT <máy chủ này>" "  You are on a remote machine. On your own computer run: ssh -L $PORT:localhost:$PORT <this server>"
  say "  Muốn mở lâu dài cho người khác: ./install.sh expose" "  To publish it for others: ./install.sh expose"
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
  case "$base" in https://*) if kn get secret aiops-panel-tls >/dev/null 2>&1; then say "Chứng chỉ do AIOps tự tạo, nên bên gửi phải bật bỏ qua kiểm tra chứng chỉ (Grafana: Skip TLS Verify). Hệ thống trong cùng cụm dùng http://aiops-web.$NS.svc thay cho phần đầu địa chỉ." "AIOps made its certificate itself, so the sender must skip certificate checks (Grafana: Skip TLS Verify). Systems in the same cluster can use http://aiops-web.$NS.svc as the first part of the address."; fi ;; esac
  say "Gửi token trong header Authorization: Bearer. Giữ kín như mật khẩu." "Send the token in the Authorization: Bearer header. Keep it like a password."
}
public_url() { find_helm; h get values "$RELEASE" -a -o json 2>/dev/null | sed -n 's/.*"publicUrl":"\(https*:[^"]*\)".*/\1/p' | grep . || echo "http://aiops-web.$NS.svc"; }

cmd_fixes() {
  installed
  case "$SWITCH" in
    on) warn "Bộ thực thi được quyền sửa Deployment và StatefulSet trong các namespace được theo dõi. Mỗi thay đổi vẫn phải có người khác duyệt." "The executor may change Deployments and StatefulSets in the watched namespaces. Every change still needs approval from someone else."
        confirm "Bật?" "Turn on?" || exit 0; printf '{"executor":{"enabled":true}}' > "$TMP/values.json" ;;
    off) printf '{"executor":{"enabled":false}}' > "$TMP/values.json" ;;
    *) die "Dùng: ./install.sh fixes on hoặc off" "Use: ./install.sh fixes on or off" ;;
  esac
  apply_chart "$TMP/values.json"; [ "$DRY" = 1 ] || ok "Thực thi thay đổi: $SWITCH" "Running changes: $SWITCH"
}

cmd_terraform() {
  installed
  case "$SWITCH" in
    on) warn "Phần chạy Terraform sẽ tạo và xóa tài nguyên trong tài khoản AWS bạn khai báo ở trang Kết nối. Mỗi kế hoạch phải có quản trị viên khác duyệt. AWS tính tiền các tài nguyên này." "The Terraform service creates and removes resources in the AWS account you add on the Connections page. Every plan needs approval from another administrator. AWS charges for these resources."
        confirm "Bật?" "Turn on?" || exit 0; printf '{"provisioner":{"enabled":true}}' > "$TMP/values.json" ;;
    off) local busy; busy=$(kn exec aiops-postgres-0 -- psql -U aiops -d aiops -tAc "select count(*) from documents where kind='stack' and document->>'status'='applying'" 2>/dev/null || echo 0)
        [ "${busy:-0}" = 0 ] || die "Terraform đang tạo tài nguyên. Hãy đợi xong rồi tắt." "Terraform is creating resources. Turn it off when that is done."
        printf '{"provisioner":{"enabled":false}}' > "$TMP/values.json" ;;
    *) die "Dùng: ./install.sh terraform on hoặc off" "Use: ./install.sh terraform on or off" ;;
  esac
  apply_chart "$TMP/values.json"; [ "$DRY" = 1 ] || ok "Tạo tài nguyên bằng Terraform: $SWITCH" "Creating resources with Terraform: $SWITCH"
}

cmd_backup() {
  installed; local job state=""; job="aiops-backup-$(date +%Y%m%d%H%M%S)"
  kn create job --from=cronjob/aiops-backup "$job" >/dev/null || die "Chưa bật sao lưu." "Backups are not enabled."
  for _ in $(seq 150); do state=$(kn get job "$job" -o jsonpath='{.status.conditions[?(@.status=="True")].type}'); case "$state" in *Complete*|*Failed*) break ;; esac; sleep 2; done
  case "$state" in *Complete*) ;; *) kn logs -l "job-name=$job" --tail 10 || true; die "Sao lưu thất bại." "The backup failed." ;; esac
  if [ -z "$DUMP" ]; then ok "Đã sao lưu và kiểm tra đọc lại được. Bản sao nằm trong ổ aiops-backup của cụm; chép một bản về máy này bằng: ./install.sh backup --to TỆP" "Backed up and verified as readable. It is on the aiops-backup volume in this cluster; copy one to this machine with: ./install.sh backup --to FILE"; return; fi
  [ ! -e "$DUMP" ] || die "Đã có tệp $DUMP. Hãy chọn tên khác." "$DUMP exists already. Choose another name."
  kn exec aiops-postgres-0 -- pg_dump -U aiops -d aiops -Fc > "$DUMP.part" || { rm -f "$DUMP.part"; die "Không chép được về máy này." "Could not copy it to this machine."; }
  # Read to the end: a copy that was cut short still has a complete table of contents.
  kn exec -i aiops-postgres-0 -- pg_restore -f /dev/null < "$DUMP.part" || { rm -f "$DUMP.part"; die "Bản chép về bị hỏng." "The copy is damaged."; }
  mv "$DUMP.part" "$DUMP"; ok "Đã sao lưu trong cụm và chép về $DUMP. Tệp này chứa mọi dữ liệu của AIOps, hãy giữ kín." "Backed up in the cluster and copied to $DUMP. The file holds all data of AIOps, so keep it private."
}

RESTORE_JOB="" ; STOPPED=""
restore_tidy() { # also after an error or Ctrl+C: AIOps runs again and the helper is gone
  local item; for item in $STOPPED; do kn scale "deploy/${item%=*}" --replicas="${item#*=}" >/dev/null 2>&1 || warn "Hãy tự chạy lại: kubectl -n $NS scale deploy/${item%=*} --replicas=${item#*=}" "Start it yourself: kubectl -n $NS scale deploy/${item%=*} --replicas=${item#*=}"; done
  if [ -n "$RESTORE_JOB" ]; then kn delete job "$RESTORE_JOB" --wait=false >/dev/null 2>&1 || true; fi
  STOPPED=""; RESTORE_JOB=""; rm -rf "$TMP"
}
cmd_restore() {
  installed; local file names name n c=1 i keep; keep="before-restore-$(date -u +%Y%m%dT%H%M%SZ).dump"
  [ -z "$DUMP" ] || [ -s "$DUMP" ] || die "Không đọc được tệp $DUMP." "Cannot read $DUMP."
  # The helper is the backup job with another command, so it has the same volume, password and restrictions.
  RESTORE_JOB="aiops-restore-$(date +%Y%m%d%H%M%S)"; trap restore_tidy EXIT; trap 'exit 130' INT TERM
  kn create job --from=cronjob/aiops-backup "$RESTORE_JOB" --dry-run=client -o json > "$TMP/job" 2>/dev/null || die "Chưa bật sao lưu." "Backups are not enabled."
  k patch --local -f "$TMP/job" --type=json -p '[{"op":"replace","path":"/spec/template/spec/containers/0/args","value":["for _ in $(seq 60); do pg_isready -q -h aiops-postgres && break; sleep 1; done; touch /tmp/ready; sleep 1700"]}]' -o json | kn create -f - >/dev/null
  for i in 1 2 3 4 5 6; do kn wait --for=condition=Ready pod -l "job-name=$RESTORE_JOB" --timeout=120s >/dev/null 2>&1 && break; [ "$i" -lt 6 ] || die "Không mở được ổ sao lưu." "Could not open the backup volume."; sleep 3; done
  inside() { kn exec -i "job/$RESTORE_JOB" -- bash -ceu "$1"; }
  inside 'for _ in $(seq 70); do [ -e /tmp/ready ] && exit 0; sleep 1; done; exit 1' </dev/null || die "Không nối được tới database." "Could not reach the database."
  if [ -n "$DUMP" ]; then file=/tmp/from-here.dump; name=$DUMP; inside "cat > $file" < "$DUMP"
  else
    names=$(inside 'cd /backup; ls -1t aiops-*.dump before-restore-*.dump 2>/dev/null || true' </dev/null); [ -n "$names" ] || die "Chưa có bản sao lưu nào." "There is no backup yet."
    title "Bản sao lưu, mới nhất ở trên (giờ UTC)" "Backups, newest first (UTC)"
    for n in $names; do printf '  %2d) %s\n' "$c" "$n"; c=$((c + 1)); done
    ask n "Số" "Number" 1; case "$n" in *[!0-9]*|"") n=0 ;; esac
    name=$(printf '%s\n' "$names" | sed -n "$((n > 0 ? n : 1000000))p"); [ -n "$name" ] || die "Không có số đó." "There is no such number."
    file="/backup/$name"
  fi
  inside "pg_restore -f /dev/null $file && test \"\$(pg_restore --list $file | grep -c 'TABLE DATA')\" -ge 5" </dev/null >/dev/null || die "Bản này hỏng hoặc không phải của AIOps. Chưa thay đổi gì." "This one is damaged or not from AIOps. Nothing was changed."
  warn "Toàn bộ dữ liệu hiện tại sẽ được thay bằng bản $name: sự cố, log, nhật ký, cả tài khoản và mật khẩu. AIOps ngừng trong lúc này." "All current data is replaced by $name: incidents, logs, the audit log, accounts and passwords too. AIOps stops meanwhile."
  confirm "Khôi phục?" "Restore?" || exit 0
  for n in aiops-api aiops-collector aiops-executor; do i=$(kn get deploy "$n" -o jsonpath='{.spec.replicas}' 2>/dev/null || true); [ "${i:-0}" = 0 ] || { STOPPED="$STOPPED $n=$i"; kn scale "deploy/$n" --replicas=0 >/dev/null; }; done
  for n in $STOPPED; do kn wait --for=delete pod -l "app.kubernetes.io/name=${n%=*}" --timeout=120s >/dev/null 2>&1 || true; done
  inside "pg_dump -h aiops-postgres -U aiops -d aiops -Fc -f /backup/$keep.part && mv /backup/$keep.part /backup/$keep" </dev/null || confirm "Không giữ lại được dữ liệu hiện tại. Vẫn khôi phục?" "The current data could not be kept. Restore anyway?" || exit 1
  # One transaction: either everything is replaced or nothing.
  inside "pg_restore -h aiops-postgres -U aiops -d aiops --clean --if-exists --single-transaction --exit-on-error $file" </dev/null || die "Khôi phục thất bại. Dữ liệu cũ còn nguyên." "The restore failed. The old data is untouched."
  # The restored data may be older than the last backup; without this line AIOps would report that none is made.
  inside "psql -h aiops-postgres -U aiops -d aiops -qc \"INSERT INTO collector_status (id, at, document) VALUES ('backup', now(), '{\\\"every_seconds\\\": 36000}') ON CONFLICT (id) DO UPDATE SET at=EXCLUDED.at\"" </dev/null >/dev/null 2>&1 || true
  inside 'ls -1t /backup/before-restore-*.dump 2>/dev/null | tail -n +3 | xargs -r rm --' </dev/null || true
  restore_tidy; TMP=$(mktemp -d); wait_ready || { explain_pods; die "Dữ liệu đã khôi phục nhưng AIOps chưa chạy lại." "The data is restored, but AIOps is not running yet."; }
  ok "Đã khôi phục $name. Dữ liệu trước đó được giữ thành $keep trong ổ sao lưu." "Restored $name. The data from before is kept as $keep on the backup volume."
  say "Mật khẩu giờ là mật khẩu vào lúc sao lưu. Nếu không vào được: ./install.sh password --reset" "Passwords are those from the time of the backup. If you cannot sign in: ./install.sh password --reset"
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
  installed; find_helm; local port
  if [ "$DRY" = 1 ]; then
    say "Sẽ gỡ các thành phần sau khỏi namespace $NS:" "These parts would be removed from namespace $NS:"; kn get deploy,statefulset,cronjob,svc -l app.kubernetes.io/part-of=aiops -o name
    if [ "$DELETE_DATA" = 1 ]; then say "Và xóa hẳn dữ liệu, bản sao lưu, mật khẩu:" "And these would be deleted for good, with all data, backups and passwords:"; kn get pvc -l app.kubernetes.io/part-of=aiops -o name; kn get secret aiops-secrets aiops-integrations aiops-panel --ignore-not-found -o name
    else say "Dữ liệu và mật khẩu được giữ lại." "Data and passwords would stay."; fi
    ok "Đây là chạy thử, chưa thay đổi gì." "This was a dry run; nothing was changed."; return
  fi
  if [ "$DELETE_DATA" = 1 ]; then warn "Sẽ xóa hẳn AIOps cùng toàn bộ sự cố, log, nhật ký kiểm toán, bản sao lưu và mật khẩu trong namespace $NS." "This permanently deletes AIOps with every incident, log, audit record, backup and password in namespace $NS."
    if [ "$YES" = 0 ]; then local typed; ask typed "Gõ tên namespace để xác nhận" "Type the namespace name to confirm" ""; [ "$typed" = "$NS" ] || die "Đã hủy." "Cancelled."; fi
  else confirm "Gỡ AIOps khỏi namespace $NS (giữ dữ liệu và mật khẩu)?" "Remove AIOps from namespace $NS (data and passwords stay)?" || exit 0; fi
  port=$(kn get svc aiops-panel -o jsonpath='{.spec.ports[0].nodePort}' 2>/dev/null || true)
  if [ -n "$port" ]; then kn annotate secret aiops-panel "aiops.io/node-port=$port" --overwrite >/dev/null 2>&1 || true; fi
  local was=""; if kn get deploy aiops-executor >/dev/null 2>&1; then was="fixes on"; fi; if kn get deploy aiops-provisioner >/dev/null 2>&1; then was="${was:+$was, }terraform on"; fi
  h uninstall "$RELEASE" --wait >/dev/null; if [ -f "$BRIDGE" ]; then remove_bridge; fi
  if [ "$DELETE_DATA" = 1 ]; then kn delete pvc -l app.kubernetes.io/part-of=aiops --ignore-not-found >/dev/null; kn delete secret aiops-secrets aiops-integrations aiops-panel --ignore-not-found >/dev/null; ok "Đã xóa. Namespace $NS vẫn còn, bạn có thể tự xóa." "Deleted. Namespace $NS itself is still there; remove it yourself if you like."
  else ok "Đã gỡ. Chạy install để dùng lại với dữ liệu, mật khẩu và địa chỉ cũ." "Removed. Run install to use it again with the same data, password and address."
    [ -z "$was" ] || say "  Quyền thay đổi không tự bật lại. Sau khi cài, nếu cần hãy chạy lại: $was" "  Rights to change things do not come back by themselves. After installing, run again if you need them: $was"; fi
}

menu() {
  local c again=1
  choose_context ask
  while [ "$again" = 1 ]; do
    detect; show_cluster; title "Bạn muốn làm gì?" "What would you like to do?"
    if [ -z "$INSTALLED" ]; then say "  1) Cài AIOps vào cụm này" "  1) Install AIOps into this cluster"; else say "  1) Nâng cấp" "  1) Upgrade"; fi
    say "  2) Địa chỉ và mật khẩu   3) Xem tình trạng" "  2) Address and password  3) Status"
    say "  4) Kết nối AI            5) Nhận cảnh báo" "  4) Connect AI            5) Alerts"
    say "  6) Đặt lại mật khẩu      7) Bật/tắt thực thi thay đổi" "  6) Reset the password    7) Turn running changes on/off"
    say "  8) Tìm lỗi               9) Sao lưu ngay" "  8) Find problems         9) Back up now"
    say "  0) Đổi cách truy cập     r) Khôi phục bản sao lưu" "  0) Change the way in     r) Restore a backup"
    say "  u) Gỡ cài đặt            q) Thoát" "  u) Uninstall             q) Quit"
    ask c "Chọn" "Choose" q
    case "$c" in 1) c=install ;; 2) c=info ;; 3) c=status ;; 4) c=ai ;; 5) c=notify ;; 6) c="password --reset" ;; 0) c=expose ;; 7) if kn get deploy aiops-executor >/dev/null 2>&1; then c="fixes off"; else c="fixes on"; fi ;; 8) c=doctor ;; 9) c=backup ;; r) c=restore ;; u) c=uninstall ;; q|"") return ;; *) continue ;; esac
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
    --context|--namespace|--watch|--env|--name|--id|--storage-class|--host|--tls-secret|--ingress-class|--node-port|--panel-address|--prometheus|--registry|--tag|--pull-secret|--port|--address|--provider|--model|--key-env|--url|--price-in|--price-out|--channel|--log-sources|--trace-sources|--aws|--lang|--from|--to) need "$@" ;;
  esac
  case "$1" in
    --context) CONTEXT=$2; shift ;; -n|--namespace) NS=$2; shift ;; --watch) NAMESPACES=$2; shift ;; --env) ENVIRONMENT=$2; shift ;; --name) CLUSTER_NAME=$2; shift ;; --id) CLUSTER_ID=$2; shift ;;
    --storage-class) STORAGE_CLASS=$2; shift ;; --ephemeral) EPHEMERAL=1 ;; --install-storage) ADD_STORAGE=1 ;; --install-cluster) ADD_CLUSTER=1 ;; --host) HOST=$2; shift ;; --tls-secret) TLS_SECRET=$2; shift ;; --ingress-class) INGRESS_CLASS=$2; shift ;; --node-port) NODE_PORT=$2; shift ;;
    --panel-address) PANEL_ADDRESS=$2; shift ;; --load-balancer) LOAD_BALANCER=1 ;; --local-only) LOCAL_ONLY=1 ;; --new-entry) NEW_ENTRY=1 ;; --reset) RESET=1 ;;
    --prometheus) PROM_URL=$2; shift ;; --registry) REGISTRY=${2%/}; shift ;; --push) PUSH=1 ;; --tag) TAG=$2; shift ;; --pull-secret) PULL_SECRET=$2; shift ;; --build) BUILD=yes ;; --no-build) BUILD=no ;;
    --port) PORT=$2; shift ;; --address) ADDRESS=$2; shift ;; --provider) AI_PROVIDER=$2; shift ;; --model) AI_MODEL=$2; shift ;; --key-env) AI_KEY_ENV=$2; shift ;; --url) AI_URL=$2; shift ;;
    --price-in) AI_PRICE_IN=$2; shift ;; --price-out) AI_PRICE_OUT=$2; shift ;; --channel) CHANNEL=$2; shift ;; --log-sources) LOG_SOURCES=$2; shift ;; --trace-sources) TRACE_SOURCES=$2; shift ;; --aws) AWS_ACCOUNTS=$2; shift ;; --aws-web-identity) AWS_WEB=1 ;; --watch-configmaps) WATCH_CONFIGMAPS=1 ;; --lang) L=$2; shift ;; --from|--to) DUMP=$2; shift ;;
    -y|--yes) YES=1 ;; --dry-run) DRY=1 ;; --delete-data) DELETE_DATA=1 ;; -h|--help|help) COMMAND=help ;; --version) echo "$VERSION"; exit 0 ;;
    on|off) SWITCH=$1 ;;
    -*) die "Không có tùy chọn $1. Xem: ./install.sh help" "Unknown option $1. See: ./install.sh help" ;;
    *) [ -z "$COMMAND" ] || die "Chỉ dùng một lệnh mỗi lần." "Use one command at a time."; COMMAND=$1 ;;
  esac
  shift
done
case "$L" in vi|en) ;; *) die "Ngôn ngữ phải là vi hoặc en." "Language must be vi or en." ;; esac
case "$NS" in *[!a-z0-9-]*|-*|*-|"") die "Tên namespace không hợp lệ." "The namespace name is not valid." ;; esac
case "$NODE_PORT$PORT" in *[!0-9]*) die "Cổng phải là số." "The port must be a number." ;; esac
if [ -n "$NODE_PORT" ] && { [ "$NODE_PORT" -lt 30000 ] || [ "$NODE_PORT" -gt 32767 ]; }; then die "--node-port phải từ 30000 đến 32767." "--node-port must be between 30000 and 32767."; fi
case "$PANEL_ADDRESS" in *[!A-Za-z0-9.-]*) die "--panel-address chỉ gồm IP hoặc tên miền, không có http:// hay cổng." "--panel-address takes only an IP address or a name, without http:// or a port." ;; esac

if [ "$COMMAND" = help ]; then usage; exit 0; fi
# A trial run that changes something is worse than none, so only commands that can really do one accept it.
if [ "$DRY" = 1 ]; then case "${COMMAND:-menu} $RESET" in
  install*|upgrade*|expose*|fixes*|terraform*|uninstall*|detect*|status*|info*|doctor*|"password 0") ;;
  *) die "Lệnh này không chạy thử được với --dry-run. Chưa thay đổi gì." "This command has no --dry-run. Nothing was changed." ;;
esac; fi
have curl || die "Cần lệnh curl. Trên Debian, Ubuntu: apt install curl" "The curl command is needed. On Debian, Ubuntu: apt install curl"
find_kubectl
case "${COMMAND:-menu}" in
  menu) if tty; then need_cluster ask; menu; else usage; fi ;;
  install|upgrade) need_cluster "$([ "$DRY" = 1 ] || echo ask)"; cmd_install ;;
  detect) need_cluster; choose_context; detect; show_cluster ;;
  status|info|open|password|ai|notify|webhook|fixes|terraform|expose|doctor|backup|restore|uninstall) need_cluster; choose_context; detect; "cmd_$COMMAND" ;;
  *) die "Không có lệnh $COMMAND. Xem: ./install.sh help" "Unknown command $COMMAND. See: ./install.sh help" ;;
esac
