---
name: deploy-vps
description: Deploy the current commit to the AIOps VPS (minikube), check it, or roll it back. Use for any request to deploy, release to or undo a release on the VPS.
---

# Deploy to the VPS

Deploy only when the user asked for it. The working tree must be clean and the commit checked with `scripts/dev/check.sh all`.

```bash
scripts/dev/deploy_vps.sh plan       # build images, render, show what would change; the cluster is not touched
scripts/dev/deploy_vps.sh apply      # back up, load images, apply, wait, check; needs a plan of the same commit
scripts/dev/deploy_vps.sh rollback   # back to the version that ran before
scripts/dev/deploy_vps.sh docs       # publish the documentation site
```

- `plan` takes 2 to 4 minutes when `apps/web` changed. Run it in the background and read its output once at the end.
- The plan of a normal release lists only image changes. Stop and show the user anything else.
- `apply` stops if the backup fails. If a check fails it says so and leaves the new version running: read `kubectl --context minikube -n aiops logs deploy/<name> --tail=40`, then fix or roll back.
- Migrations only add tables and columns, so the previous version still works after a rollback.
- Never print Secrets or files under `/opt/aiops/shared`.
- Disk is tight. Old images may be removed only after asking.
