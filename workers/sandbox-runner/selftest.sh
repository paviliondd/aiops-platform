#!/usr/bin/env bash
# Tu kiem tra Sandbox Runner (muc 1.8) tren MAY CO DOCKER. Chay tu thu muc goc repo:  bash workers/sandbox-runner/selftest.sh
# Muc tieu (DoD 1.8): (1) cac cong cu chay duoc, (2) container tu huy sau khi chay, (3) goi ra ngoai bi chan.
set -uo pipefail
IMG="${IMG:-aiops-sandbox-runner:latest}"
PASS=0; FAIL=0
ok()   { echo "  [OK]   $1"; PASS=$((PASS+1)); }
bad()  { echo "  [LOI]  $1"; FAIL=$((FAIL+1)); }

HARDEN=(--rm --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001:10001
        --tmpfs /tmp:rw,noexec,nosuid --tmpfs /work:rw,exec,nosuid,uid=10001,gid=10001 --workdir /work)

echo "== 1. Cong cu chay duoc trong container =="
for cmd in "kubectl version --client" "terraform version" "aws --version" "az version" "gcloud --version" "checkov --version" "infracost --version"; do
  set -- $cmd
  if docker run "${HARDEN[@]}" --network none --entrypoint "$1" "$IMG" "${@:2}" >/dev/null 2>&1; then ok "$cmd"; else bad "$cmd"; fi
done

echo "== 2. Container tu huy (khong con container gan nhan aiops.sandbox sau khi chay) =="
docker run "${HARDEN[@]}" --label aiops.sandbox=1 --network none --entrypoint terraform "$IMG" version >/dev/null 2>&1
if [ -z "$(docker ps -aq --filter label=aiops.sandbox=1)" ]; then ok "khong con container thua"; else bad "con container thua"; fi

echo "== 3. Che do --network none: khong ra ngoai duoc =="
if docker run "${HARDEN[@]}" --network none --entrypoint curl "$IMG" -sS -m 5 -o /dev/null https://example.com 2>/dev/null; then
  bad "container van ra internet duoc"; else ok "bi chan (nhu mong doi)"; fi

echo "== 4. Root filesystem chi doc / khong ghi duoc ngoai tmpfs =="
if docker run "${HARDEN[@]}" --network none --entrypoint terraform "$IMG" version >/dev/null 2>&1 \
   && ! docker run "${HARDEN[@]}" --network none --entrypoint sh "$IMG" -c 'touch /usr/x' >/dev/null 2>&1; then
  ok "khong ghi duoc vao /usr"; else bad "ghi duoc vao root fs"; fi

if docker network inspect aiops_sandbox_net >/dev/null 2>&1; then
  echo "== 5. Egress proxy (profile sandbox dang chay): chi ten mien trong allowlist =="
  P="http://egress-proxy:3128"
  if docker run "${HARDEN[@]}" --network aiops_sandbox_net -e HTTPS_PROXY=$P --entrypoint curl "$IMG" -sS -m 10 -o /dev/null https://example.com 2>/dev/null; then
    bad "ten mien ngoai allowlist van di qua duoc"; else ok "example.com bi chan"; fi
  if docker run "${HARDEN[@]}" --network aiops_sandbox_net -e HTTPS_PROXY=$P --entrypoint curl "$IMG" -sS -m 15 -o /dev/null https://registry.terraform.io 2>/dev/null; then
    ok "registry.terraform.io (trong allowlist) di qua duoc"; else bad "ten mien trong allowlist bi chan"; fi
else
  echo "== 5. Bo qua kiem tra egress proxy (chay: docker compose --profile sandbox up -d egress-proxy) =="
fi

echo; echo "Ket qua: $PASS dat, $FAIL loi"; [ "$FAIL" -eq 0 ]
