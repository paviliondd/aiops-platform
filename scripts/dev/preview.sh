#!/usr/bin/env bash
# Runs the web console with sample data and takes pictures. Nothing here touches the live system.
#   scripts/dev/preview.sh up                          build the web app and start it
#   scripts/dev/preview.sh shot vi phone /usage        LANG (vi|en) SIZE (desk|phone) PATH...   INCIDENT in a path becomes the sample incident's id
#   scripts/dev/preview.sh live                        after "up": serve the source files directly, so an edit shows at once
#   scripts/dev/preview.sh test                        after "up": open every page and do the main tasks in a real browser. Uses up the sample data, so run "up" again after it
#   scripts/dev/preview.sh down
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD; OUT=$ROOT/.local/preview; N=aiops-preview; mkdir -p "$OUT"
down() { docker rm -f $N-web $N-api $N-db >/dev/null 2>&1 || true; docker network rm $N >/dev/null 2>&1 || true; }
case ${1:-} in
  up)
    down; [ "${2:-}" = --built ] || scripts/dev/check.sh build || exit 1  # --built: the pages have not changed since the last build
    tag=aiops-check:$(cat apps/api/requirements*.txt scripts/dev/Dockerfile | sha256sum | cut -c1-12)
    docker image inspect "$tag" >/dev/null 2>&1 || docker build -q -t "$tag" -f scripts/dev/Dockerfile . >/dev/null
    (umask 077; head -c 15 /dev/urandom | base64 | tr -d '+/=' >"$OUT/.password")
    docker network create $N >/dev/null
    docker run -d --rm --name $N-db --network $N --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD=t pgvector/pgvector:pg16 >/dev/null
    for _ in $(seq 60); do docker exec $N-db psql -U postgres -h 127.0.0.1 -c 'select 1' >/dev/null 2>&1 && break; sleep .5; done
    docker run -d --name $N-api --network $N -e "PW=$(cat "$OUT/.password")Aa1" -e DATABASE_URL=postgresql://postgres:t@$N-db:5432/postgres -e PYTHONDONTWRITEBYTECODE=1 \
      -v "$ROOT:/w:ro" -w /tmp "$tag" python /w/scripts/dev/preview/server.py >/dev/null
    docker run -d --rm --name $N-web --network container:$N-api -v "$ROOT/.local/web:/w" -w /w node:22-alpine npx next start -p 3000 >/dev/null
    for _ in $(seq 40); do [[ $(docker logs $N-api 2>&1) == *incident* ]] && { echo ready; exit 0; }; sleep 1; done
    docker logs --tail 15 $N-api; exit 1;;
  live)
    dev=$ROOT/.local/web-live; mkdir -p "$dev"/{app,lib,node_modules}; cp apps/web/{package.json,tsconfig.json,next.config.mjs,next-env.d.ts} "$dev"
    docker rm -f $N-web >/dev/null 2>&1 || true
    docker run -d --rm --name $N-web --network container:$N-api -v "$dev:/w" -v "$ROOT/apps/web/app:/w/app:ro" -v "$ROOT/apps/web/lib:/w/lib:ro" -v "$ROOT/.local/web/node_modules:/w/node_modules:ro" \
      -e NEXT_TELEMETRY_DISABLED=1 -w /w node:22-alpine npx next dev -p 3000 >/dev/null
    for _ in $(seq 40); do [[ $(docker logs $N-web 2>&1) == *Ready* ]] && { docker exec $N-web sh -c "for p in now runtime-config.js service-health; do wget -qO /dev/null http://localhost:3000/\$p; done"; echo ready; exit 0; }; sleep 1; done
    docker logs --tail 15 $N-web; exit 1;;
  shot)
    shift; docker image inspect $N-shot >/dev/null 2>&1 || docker build -q -t $N-shot scripts/dev/preview >/dev/null
    id=$(docker logs $N-api 2>&1 | awk '/^incident/{id=$2} END{print id}')
    docker run --rm --network container:$N-api -e "THEME=${THEME:-light}" -e "TALL=${TALL:-}" -e "PW=$(cat "$OUT/.password")Aa1" -v "$ROOT/scripts/dev/preview/shot.js:/s/shot.js:ro" -v "$OUT:/out" $N-shot timeout 100 node shot.js "${@//INCIDENT/$id}"
    echo "pictures are in .local/preview";;
  test)
    docker image inspect $N-shot >/dev/null 2>&1 || docker build -q -t $N-shot scripts/dev/preview >/dev/null
    browse() { docker run --rm --network container:$N-api -e "PW=$(cat "$OUT/.password")Aa1" -v "$ROOT/scripts/dev/preview:/p:ro" -e NODE_PATH=/s/node_modules $N-shot timeout 240 node "/p/$1" "${@:2}"; }
    bad=0; pids=()  # the pages only read, so they go at once; the tasks change things and come after
    for look in "vi desk" "en desk" "vi phone" "en phone"; do read -r l s <<<"$look"; browse pages.js "$l" "$s" & pids+=($!); done
    for p in "${pids[@]}"; do wait "$p" || bad=1; done
    browse tasks.js || bad=1
    exit $bad;;
  down) down;;
  *) sed -n '2,8p' "$0"; exit 2;;
esac
