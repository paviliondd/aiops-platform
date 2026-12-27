#!/usr/bin/env bash
# Uses what the installer printed, like a person would: the address with its secret part, the account and the password.
#   scripts/check_panel.sh install.log
# Prints no secrets. Run it on a machine that can reach the address, such as the one AIOps was installed on.
set -euo pipefail
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
sed 's/\x1b\[[0-9;]*m//g' "$1" > "$TMP/text"
pick() { grep -m1 -E "^ *($1): " "$TMP/text" | sed 's/^[^:]*: //'; }
fail() { echo "FAIL  $*"; exit 1; }
status() { curl -ks -m 20 -o /dev/null -w '%{http_code}' "$@"; }
address=""; for one in $(grep -oE 'https://[^ ]+/[A-Za-z0-9]{16}$' "$TMP/text"); do if [ "$(status "${one%/*}/healthz")" = 200 ]; then address=$one; break; fi; done
[ -n "$address" ] || fail "no printed address answers"
site=${address%/*}; user=$(pick 'Username|Tên đăng nhập'); password=$(pick 'Password|Mật khẩu')
[ "$(status "$site/")/$(status "$site/now")/$(status "$site/api/overview")" = 404/404/404 ] || fail "a stranger sees more than a 404"
echo "ok    strangers get nothing at ${site##*:}"
[ "$(curl -ksL -m 20 -c "$TMP/jar" -o "$TMP/page" -w '%{http_code}' "$address")" = 200 ] || fail "the printed address does not open"
grep -qi '<html' "$TMP/page" || fail "the printed address shows no page"
echo "ok    the printed address opens the interface"
printf '{"username":"%s","password":"%s"}' "$user" "$password" | curl -ksf -m 20 -b "$TMP/jar" -H 'Content-Type: application/json' -d @- "$site/api/auth/login" > "$TMP/login" || fail "the printed account cannot sign in"
printf 'Authorization: Bearer %s' "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["access_token"])' "$TMP/login")" > "$TMP/header"
echo "ok    the printed account signs in"
get() { curl -ksf -m 20 -b "$TMP/jar" -H @"$TMP/header" "$site$1"; }
cluster=$(get /api/clusters | python3 -c 'import json,sys; d=json.load(sys.stdin); print((d if isinstance(d, list) else d.get("items") or d.get("clusters"))[0]["id"])')
for _ in $(seq 30); do
  get "/api/resources?cluster_id=$cluster" > "$TMP/resources" 2>/dev/null && python3 - "$TMP/resources" <<'P' && exit 0
import json, sys
found = json.load(open(sys.argv[1])); node = found["nodes"][0]; parts = {name: node[name]["percent"] for name in ("cpu", "memory", "disk", "pids")}
if None in parts.values() or found["summary"]["rx"] is None: sys.exit(1)
print("ok    nodes, disk and network are measured:", parts, found["coverage"])
P
  sleep 6
done
head -c 600 "$TMP/resources" || true; fail "the nodes were not measured within three minutes"
