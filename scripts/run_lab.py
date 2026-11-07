"""Local lab launcher. Refresh tokens using refresh_lab_tokens.py before starting."""
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
mode=sys.argv[1] if len(sys.argv)>1 else 'api'
modules={'api':['uvicorn','app.main:app','--host','127.0.0.1','--port','8000'],
         'worker':['app.temporal_worker'],'watcher':['app.watcher']}
if mode not in modules: raise SystemExit('Choose api, worker or watcher')
registry=json.loads((ROOT/'.local/clusters.json').read_text())
env={**os.environ,'K8S_CLUSTERS':json.dumps(registry),
     'PYTHONPATH':os.pathsep.join(str(ROOT/p) for p in ('apps/api','packages/actions-schema','packages/scrubber','workers/sandbox-runner'))}
raise SystemExit(subprocess.call([sys.executable,'-m',*modules[mode]],cwd=ROOT,env=env))
