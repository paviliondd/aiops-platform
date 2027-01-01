#!/usr/bin/env bash
# Runs the project's checks in parallel and prints one line per suite. Only failures are shown; full logs stay in .local/check.
#   scripts/dev/check.sh              checks what changed against origin/main
#   scripts/dev/check.sh all          everything
#   scripts/dev/check.sh api web      chosen suites: api pg web build docs chart
#   scripts/dev/check.sh api -- -k lesson    extra pytest arguments for api and pg
set -uo pipefail
cd "$(dirname "$0")/../.." || exit; ROOT=$PWD; LOGS=$ROOT/.local/check; WEB=$ROOT/.local/web; mkdir -p "$LOGS" "$WEB"
suites=(); extra=()
while [ $# -gt 0 ]; do case $1 in --) shift; extra=("$@"); break;; *) suites+=("$1"); shift;; esac; done
if [ ${#suites[@]} = 0 ]; then
  changed=$( { git diff --name-only origin/main...HEAD; git diff --name-only HEAD; git ls-files -o --exclude-standard; } | sort -u)
  has() { grep -qE "$1" <<<"$changed"; }
  has '^(apps/api|packages|workers|deploy|scripts|AGENTS|\.claude|pytest|release-please)' && suites+=(api)
  has '^apps/api/(app/(db|documents|telemetry|incidents|experience|logscan|approvals|audit|llm|outbox)|tests/conftest)' && suites+=(pg)
  has '^apps/web' && suites+=(web)
  has '^(docs/|README|mkdocs)' && suites+=(docs)
  has '^deploy/helm' && suites+=(chart)
  [ ${#suites[@]} = 0 ] && { echo "nothing to check"; exit 0; }
elif [ "${suites[0]}" = all ]; then suites=(api pg web docs chart); fi

copy='mkdir /w && cd /src && tar --exclude=node_modules --exclude=.git --exclude=.local --exclude=.next --exclude="*.zip" -cf - . | tar -xf - -C /w && cd /w'
image() { # rebuilt only when the requirements change
  local tag; tag=aiops-check:$(cat apps/api/requirements*.txt scripts/dev/Dockerfile | sha256sum | cut -c1-12)
  docker image inspect "$tag" >/dev/null 2>&1 || docker build -q -t "$tag" -f scripts/dev/Dockerfile . >/dev/null || return 1
  echo "$tag"
}
tests() { ls -S apps/api/tests/test_*.py packages/*/tests/test_*.py workers/*/tests/test_*.py; }
pytest_part() { # PART OF MARK DOCKER_ARGS...
  local part=$1 of=$2 mark=$3 files; shift 3
  # Database tests are split one by one, because a few files hold most of them; the others by file.
  if [ "$mark" = postgres ]; then files=$(tests | xargs grep -lE 'backend|postgres|_store|pg_only|svc|TEST_DATABASE_URL'); else files=$(tests | awk -v p="$part" -v n="$of" 'NR%n==p'); fi
  local pick=(-k "$mark"); [ ${#extra[@]} -gt 0 ] && pick+=("${extra[@]}")
  # shellcheck disable=SC2086
  docker run --rm -v "$ROOT:/src:ro" -e PYTHONDONTWRITEBYTECODE=1 "$@" "$IMAGE" sh -c "$copy"' && python -m pytest -q --tb=short -p no:cacheprovider "$@"; c=$?; [ $c = 5 ] && c=0; exit $c' sh "${pick[@]}" $files
}
parts() { # NAME COUNT MARK DOCKER_ARGS... : all parts at once, one exit code
  local name=$1 n=$2 mark=$3 pids=() code=0 i; shift 3
  for ((i = 0; i < n; i++)); do pytest_part "$i" "$n" "$mark" "${@//PART/$i}" >"$LOGS/$name.$i" 2>&1 & pids+=($!); done
  for i in "${pids[@]}"; do wait "$i" || code=1; done; cat "$LOGS/$name".[0-9]; rm -f "$LOGS/$name".[0-9]; return $code
}
node() { docker run --rm -v "$WEB:/w" -v "$ROOT/apps/web:/src:ro" -w /w -e NEXT_TELEMETRY_DISABLED=1 node:22-alpine sh -c "$1"; }
prepare_web() {
  local want; want=$(sha256sum < apps/web/package-lock.json)
  [ "$(cat "$WEB/.lock" 2>/dev/null)" = "$want" ] || { node 'cp /src/package.json /src/package-lock.json . && npm ci --silent' && echo "$want" >"$WEB/.lock"; } || return 1
  node 'rm -rf app lib tests .next/types; cp -r /src/app /src/lib /src/tests /src/panel.cjs /src/tsconfig.json /src/next.config.mjs /src/next-env.d.ts .'
}
run_api() { docker run --rm -v "$ROOT:/src:ro" "$IMAGE" sh -c "$copy && python -m pyflakes apps/api/app/*.py | grep -v 'imported but unused' && exit 1; exit 0" && parts api 4 "not postgres"; }
run_pg() {
  local net=aiops-check-$$ code i
  docker network create "$net" >/dev/null || return 1
  docker run -d --rm --name "$net" --network "$net" --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD=t pgvector/pgvector:pg16 -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=300 >/dev/null
  for i in $(seq 60); do docker exec "$net" psql -U postgres -h 127.0.0.1 -c 'select 1' >/dev/null 2>&1 && break; sleep .5; done
  for i in {0..9}; do docker exec "$net" psql -U postgres -qc "create database t$i" && docker exec "$net" psql -U postgres -d "t$i" -qc 'create extension vector'; done
  parts pg 10 postgres --network "$net" -e TEST_SHARE=PART/10 -e "TEST_DATABASE_URL=postgresql://postgres:t@$net:5432/tPART"; code=$?
  docker rm -f "$net" >/dev/null; docker network rm "$net" >/dev/null; return $code
}
run_web() {
  alone 'npx tsc --noEmit' >"$LOGS/web.tsc" 2>&1 & local a=$! code=0
  node 'node --test tests/*.test.cjs' >"$LOGS/web.test" 2>&1 || code=1
  wait $a || code=1; cat "$LOGS/web.tsc" "$LOGS/web.test"; return $code
}
# Both read and write .next, so only one of them runs at a time.
alone() { ( flock 9; node "$1" ) 9>"$LOGS/.next.lock"; }
run_build() { alone 'npx next build'; }
run_docs() { docker run --rm -v "$ROOT:/d:ro" python:3.12-slim sh -c 'cp -r /d/docs /d/mkdocs.yml /d/scripts /d/docs-requirements.txt /tmp && cd /tmp && pip -q install --root-user-action=ignore -r docs-requirements.txt && python -m mkdocs build --strict -d /tmp/site'; }
run_chart() { HELM="docker run --rm -v $ROOT:$ROOT:ro alpine/helm:3.16.4" scripts/dev/check_chart.sh; }

for s in "${suites[@]}"; do case $s in api|pg|web|build|docs|chart) ;; *) echo "unknown suite: $s" >&2; exit 2;; esac; done
if [[ " ${suites[*]} " =~ \ (api|pg)\  ]]; then IMAGE=$(image) || { echo "could not build the test image"; exit 1; }; fi
start=$SECONDS; declare -A pid
if [[ " ${suites[*]} " =~ \ (web|build)\  ]]; then prepare_web >"$LOGS/npm.log" 2>&1 || { echo "FAIL  web packages"; tail -n 15 "$LOGS/npm.log"; exit 1; }; fi
for s in "${suites[@]}"; do ( "run_$s" >"$LOGS/$s.log" 2>&1 ) & pid[$s]=$!; done
bad=0
for s in "${suites[@]}"; do
  if wait "${pid[$s]}"; then
    echo "ok    $s  $(grep -hoE '[0-9]+ passed|^# pass [0-9]+' "$LOGS/$s.log" | grep -oE '[0-9]+' | paste -sd+ | bc 2>/dev/null | sed 's/$/ tests/')"
  else
    bad=1; echo "FAIL  $s  (all output: .local/check/$s.log)"
    grep -hE '^(FAILED|ERROR|E  )|error TS|^not ok|expected|actual|undefined name|^WARNING|\[ERROR\]|Failed to compile|Error:' "$LOGS/$s.log" | grep -vE '^(ok|# Subtest)' | awk '!seen[$0]++' | cut -c1-240 | head -25
  fi
done
echo "$((SECONDS - start)) s"; exit $bad
