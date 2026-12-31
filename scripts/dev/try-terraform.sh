#!/usr/bin/env bash
# Plan, apply and remove a small design with the real Terraform against a stand-in for AWS (moto). Touches no AWS account.
# Needs Docker and the internet, because Terraform downloads its AWS provider.
set -euo pipefail
cd "$(dirname "$0")/../.."
name="aiops-try-terraform-$$"
image="$(docker images --filter reference='aiops-check:*' --format '{{.Repository}}:{{.Tag}}' | sed -n 1p)"
[ -n "$image" ] || { echo "Run scripts/dev/check.sh api once first: it builds the image for the tests." >&2; exit 1; }
trap 'docker rm -f "$name-aws" >/dev/null 2>&1; docker rm "$name-bin" >/dev/null 2>&1; docker network rm "$name" >/dev/null 2>&1; rm -rf "$folder"' EXIT
folder="$(mktemp -d)"
plugins="$PWD/.local/terraform-plugins"; mkdir -p "$plugins"  # the provider is large, so it is kept between runs
docker network create "$name" >/dev/null
docker run -d --name "$name-aws" --network "$name" --network-alias aws motoserver/moto:latest >/dev/null
docker create --name "$name-bin" "$(sed -n 's/^  terraform: //p' deploy/helm/aiops/values.yaml)" >/dev/null
docker cp -q "$name-bin:/bin/terraform" "$folder/terraform"
docker run --rm --network "$name" -v "$PWD:/repo:ro" -v "$folder/terraform:/usr/local/bin/terraform:ro" -w /repo -v "$plugins:/plugins" -e AWS_TEST_PLUGINS=/plugins -e AWS_TEST_ENDPOINT=http://aws:5000 \
  -e PYTHONDONTWRITEBYTECODE=1 "$image" python -m pytest -q -p no:cacheprovider apps/api/tests/test_infra.py -k real_terraform "$@"
