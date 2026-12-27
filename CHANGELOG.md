# Changelog

This file follows [Semantic Versioning](https://semver.org/). New entries are written by release-please from commit messages.

## [0.6.0](https://github.com/paviliondd/aiops-platform/compare/v0.5.0...v0.6.0) (2026-12-27)


### Features

* **ai:** add an agent harness and send fewer tokens per analysis ([fd425d4](https://github.com/paviliondd/aiops-platform/commit/fd425d4699487d4d08b2ef6e86c3fe1f617005f6))
* install.sh can add storage to clusters that have none ([93f24e4](https://github.com/paviliondd/aiops-platform/commit/93f24e41f934f761ca8e4e76c01749adde80a8fc))
* learn from confirmed incidents and chart CPU and memory per pod ([eb02cbb](https://github.com/paviliondd/aiops-platform/commit/eb02cbbfc18579f50915b3df75f5f2ab8772e265))


### Fixes

* **install:** install on any amd64 or arm64 machine, with or without Kubernetes ([adea3dd](https://github.com/paviliondd/aiops-platform/commit/adea3dde889830e281166905dc3d6b6346961329))
* **install:** say that Kubernetes is missing before asking for root ([2aa1ffc](https://github.com/paviliondd/aiops-platform/commit/2aa1ffcc1801f014cabe36e6e23fe3032295c99e))
* **install:** tell the kubectl of k3s where the configuration is ([7c2dd7e](https://github.com/paviliondd/aiops-platform/commit/7c2dd7e888091591c21dee6fefe65977ee884f1d))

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
