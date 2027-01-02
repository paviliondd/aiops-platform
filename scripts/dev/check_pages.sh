#!/usr/bin/env bash
# Opens every page of an installed AIOps in a real browser, with the address and account the installer printed.
#   scripts/dev/check_pages.sh install.log
# Prints no secrets. Needs Docker, on a machine that can reach the address.
set -euo pipefail
cd "$(dirname "$0")/../.."; umask 077
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
sed 's/\x1b\[[0-9;]*m//g' "$1" > "$TMP/text"
for one in $(grep -oE 'https://[^ ]+/[A-Za-z0-9]{16}$' "$TMP/text"); do
  [ "$(curl -ks -m 20 -o /dev/null -w '%{http_code}' "${one%/*}/healthz")" = 200 ] && { echo "DOOR=$one" > "$TMP/env"; break; }
done
[ -s "$TMP/env" ] || { echo "FAIL  no printed address answers"; exit 1; }
echo "PW=$(grep -m1 -E '^ *(Password|Mật khẩu): ' "$TMP/text" | sed 's/^[^:]*: //')" >> "$TMP/env"
docker image inspect aiops-preview-shot >/dev/null 2>&1 || docker build -q -t aiops-preview-shot scripts/dev/preview >/dev/null
bad=0; pids=()
for look in "vi desk" "en phone"; do
  read -r l s <<< "$look"
  docker run --rm --network host --env-file "$TMP/env" -v "$PWD/scripts/dev/preview:/p:ro" -e NODE_PATH=/s/node_modules aiops-preview-shot timeout 300 node /p/pages.js "$l" "$s" & pids+=($!)
done
for p in "${pids[@]}"; do wait "$p" || bad=1; done
exit $bad
