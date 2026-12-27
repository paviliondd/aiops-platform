# Test tools for scripts/dev/check.sh. The VPS has neither pytest nor Node, so everything runs in containers.
FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git >/dev/null && rm -rf /var/lib/apt/lists/*
COPY apps/api/requirements*.txt /r/
RUN for f in /r/*.txt; do pip install -q --no-cache-dir -r "$f"; done; pip install -q --no-cache-dir pytest pyflakes pyyaml
