# Changelog

This file follows [Semantic Versioning](https://semver.org/). New entries are written by release-please from commit messages.

## 0.5.0 (2026-12-27)

### Features

* **services:** health map, connection map and a timeline of every deployment, scaling and configuration change
* **incidents:** changes made shortly before an incident are listed on it and given to the AI
* **detection:** learns the usual rate of each error and reports new errors and sudden jumps, with learn, trial and report modes
* **chat:** questions about incidents, logs and changes, answered from read-only data with its sources
* **slo:** service level objectives with suggested targets, error budgets and burn-rate alerts
* **on-call:** schedules, cover shifts, escalation steps and personal contact details
* **warnings:** expiring certificates, filling volumes, Kubernetes end of life, removed APIs, limits almost reached
* **capacity:** right-sizing from measured usage, with savings and a change request
* **channels:** Lark, Discord, Viber, signed webhook, PagerDuty, incident.io, ServiceNow and phone calls; message templates; scheduled reports
* **noise:** maintenance windows and limits on repeated warnings
* **sources:** alerts from Grafana, Sentry, CloudWatch, Fluent Bit and any JSON webhook; error logs from Loki, Elasticsearch, Graylog, Splunk and CloudWatch

### Upgrade notes

* `./install.sh install` adds five list-only read permissions: services, ingresses, autoscalers, pod metrics and cert-manager certificates. Without them the related pages say what could not be read.
* The database gains new tables. Existing data is kept.

## 0.4.0 (2026-12-26)

### Features

* one-command installer that detects the cluster and its settings
* error log store, grounded AI diagnosis and workload incidents
* Terraform generated from a plain request
* Vietnamese and English console, local accounts, runbooks and guides
