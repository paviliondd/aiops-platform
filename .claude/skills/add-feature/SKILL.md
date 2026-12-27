---
name: add-feature
description: Steps and file locations for adding an endpoint, table, page, action type or guardrail to AIOps. Use before starting a feature that touches more than one layer.
---

# Add a feature

Work in this order and skip what does not apply. Copy the newest example instead of exploring.

| Layer | Do | Example |
|---|---|---|
| Table | Append a migration, never edit an old one. Add the table to the DROP lists in `apps/api/tests/conftest.py` and `apps/api/tests/test_platform_health.py` | `apps/api/app/db.py` |
| Logic | Its own module, no HTTP inside. One memory and one Postgres store when it keeps data | `apps/api/app/experience.py` |
| API | `require_role`, scope by cluster and namespace, audit every write | `apps/api/app/routes_memory.py` |
| Prompt | Evidence through `apps/api/app/prompting.py`, answers as a typed schema, checked against the stored evidence | `apps/api/app/incidents.py` |
| Action type | Model, `build_argv` and `packages/actions-schema/actions.schema.json`, then the policy and its tests | `packages/policies/aiops.rego` |
| Page | Shared components first, both languages, empty and error states, phone width | `apps/web/app/usage/page.tsx` |
| Deploy | Setting in the chart values and the VPS renderer | `scripts/render_minikube.py` |
| Docs | The page of that topic, then `scripts/progress_log.py "..."` for the log | `docs/LEARNING.md` |

Then run `scripts/dev/check.sh`, use the `preview-ui` skill for pages, and commit as `feat(area): ...`.
