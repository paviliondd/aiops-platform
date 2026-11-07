"""Refresh only short-lived credentials in the dedicated local lab; no workload changes."""
from pathlib import Path
import subprocess

local=Path(__file__).resolve().parents[1]/'.local'
for account,filename in [('aiops-reader','reader-token'),('aiops-executor','writer-token')]:
    result=subprocess.run(['kubectl','--kubeconfig',str(local/'kind-config'),'--context','kind-aiops-phase2',
                           '-n','aiops-lab','create','token',account,'--duration=10m'],
                          capture_output=True,text=True,check=True)
    target=local/filename
    target.write_text(result.stdout.strip());target.chmod(0o600)
print('Refreshed lab tokens for 10 minutes; workloads unchanged.')
