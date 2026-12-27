---
name: preview-ui
description: See the AIOps web console with sample data and take screenshots, in Vietnamese and English, desktop and phone. Use after changing anything in apps/web.
---

# Preview the web console

```bash
scripts/dev/preview.sh up                              # about 2 minutes: run it in the background
scripts/dev/preview.sh shot vi phone /usage /memory    # up to about 8 pages per call
scripts/dev/preview.sh shot en desk "/incidents?id=INCIDENT" "/usage!button~24"
scripts/dev/preview.sh down                            # always, when finished
```

- It prints `no problems` or the page errors, failed requests and pages wider than the screen. Fix those before looking at pictures.
- Pictures are in `.local/preview`. A picture costs as much as a long file, so open only the changed pages: one phone and one desktop picture each.
- `INCIDENT` becomes the id of the sample incident. `!selector~text` clicks the first matching element.
- The sample data is in `scripts/dev/preview/server.py`. Add rows there when a new page would be empty.
- Every new text needs both `apps/web/lib/vi.ts` and `apps/web/lib/en.ts`.
