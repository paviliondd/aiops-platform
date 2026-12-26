#!/usr/bin/env bash
# Checks the folders written by render_iac_samples.py with real Terraform and Checkov, in containers.
#   scripts/check_generated_iac.sh OUTPUT_DIR aws|azure|gcp
set -euo pipefail
DIR=$(cd "$1" && pwd); CLOUD=$2
CACHE="${IAC_PROVIDER_CACHE:-$DIR/.cache}"; mkdir -p "$CACHE"

docker run --rm --entrypoint sh -v "$DIR:/work" -v "$CACHE:/cache" -e CLOUD="$CLOUD" hashicorp/terraform:1.11.4 -euc '
  # Every design of one cloud uses the same providers, so they are downloaded once.
  init=/cache/$CLOUD; mkdir -p "$init"
  first=$(ls -d /work/"$CLOUD"-*/ | grep -v -- "-boot-" | head -1)
  sed -n "/^terraform/,/^}/p" "$first/main.tf" > "$init/versions.tf"
  (cd "$init" && terraform init -backend=false -input=false -no-color > init.log || { cat init.log; exit 1; })
  export TF_DATA_DIR="$init/.terraform"
  failed=0
  for design in /work/"$CLOUD"-*/; do
    cp "$init/.terraform.lock.hcl" "$design"
    cd "$design"
    if terraform fmt -check -diff -no-color . > /tmp/out 2>&1 && terraform test -no-color > /tmp/out 2>&1; then echo "ok   $(basename "$design")"
    else echo "FAIL $(basename "$design")"; head -40 /tmp/out; failed=1; fi
    rm -f "$design/.terraform.lock.hcl"
  done
  exit $failed'

# The configuration is the one that ships with the design. Anything it does not explain fails here.
CONFIG=$(find "$DIR" -maxdepth 2 -path "*/$CLOUD-*" -name .checkov.yaml | head -1)
docker run --rm --entrypoint sh -v "$DIR:/work:ro" -v "$CONFIG:/checkov.yaml:ro" -e CLOUD="$CLOUD" bridgecrew/checkov:3.4.0 -euc '
  mkdir /scan; cp -r /work/"$CLOUD"-* /scan
  checkov --directory /scan --config-file /checkov.yaml --quiet
  echo "ok   Checkov"'
