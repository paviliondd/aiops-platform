# Changelog

This file follows [Semantic Versioning](https://semver.org/). New entries are written by release-please from commit messages.

## [0.12.0](https://github.com/paviliondd/aiops-platform/compare/v0.11.1...v0.12.0) (2027-01-02)


### Features

* read any cost export, name audit entries and explain failed connections ([bec60cb](https://github.com/paviliondd/aiops-platform/commit/bec60cb8d4cf367d0a027570e5ef12d80756fa15))


### Fixes

* keep the incident of a failing CronJob open until a run succeeds ([fc67ede](https://github.com/paviliondd/aiops-platform/commit/fc67eded75964f81f5c6420a7f3b077f91131ad2))
* repair what a first-time user trial of every function found ([127ea8c](https://github.com/paviliondd/aiops-platform/commit/127ea8c594534c1e02c319aaa617ec1894d7ec4e))


### Performance

* read large cost files faster ([eb7143d](https://github.com/paviliondd/aiops-platform/commit/eb7143da227636873a55a215d865db34db079328))

## [0.11.1](https://github.com/paviliondd/aiops-platform/compare/v0.11.0...v0.11.1) (2026-12-31)


### Fixes

* save an AWS connection filled in from the setup steps ([ec04c7b](https://github.com/paviliondd/aiops-platform/commit/ec04c7bb10078455b13f8bea48e0430bf9674308))
* say why AWS refused the sign-in to a role ([b941f51](https://github.com/paviliondd/aiops-platform/commit/b941f51cedc4aea0e1257369bfb68052dfe1ead2))

## [0.11.0](https://github.com/paviliondd/aiops-platform/compare/v0.10.0...v0.11.0) (2026-12-31)


### Features

* a light and a dark interface with connections, teams and AWS stacks ([22de895](https://github.com/paviliondd/aiops-platform/commit/22de895f61057cfcf0e33c17929ac0c599a06945))
* account requests, invitations and teams that limit clusters and namespaces ([4f17db9](https://github.com/paviliondd/aiops-platform/commit/4f17db99bf94aa13ff3a2cacc453f97f0d49eed3))
* connections for channels, metrics, logs, traces, AI and AWS from the interface ([380d61a](https://github.com/paviliondd/aiops-platform/commit/380d61a110e4678ec1566171e99508f87d1d562c))
* create AWS resources from an approved Terraform plan ([f6f5c5f](https://github.com/paviliondd/aiops-platform/commit/f6f5c5f4db7a2573717fc16fe21d386f83946334))
* run AIOps from Argo CD, and Terraform in the chart and the installer ([9df9cc8](https://github.com/paviliondd/aiops-platform/commit/9df9cc807e9c821ecb0c780035bb8bba42db76c9))


### Fixes

* never lose track of AWS resources when a run is cut short ([938fa21](https://github.com/paviliondd/aiops-platform/commit/938fa2112df6e6be24e418987dc931c356757044))

## [0.10.0](https://github.com/paviliondd/aiops-platform/compare/v0.9.0...v0.10.0) (2026-12-30)


### Features

* a content security policy for the interface ([181f4b0](https://github.com/paviliondd/aiops-platform/commit/181f4b0df441a8fbdb7adcee306c5bfdcaedb1b8))
* restore a backup with one command, and copy backups to this machine ([ac87c92](https://github.com/paviliondd/aiops-platform/commit/ac87c9244ef09d61de14f587d41abd9b4fc5e13a))
* tell people when a part of AIOps itself or its backup stops ([328ebf9](https://github.com/paviliondd/aiops-platform/commit/328ebf94fff12ea828ee08d0990a4a454f377ca5))


### Fixes

* images without known high vulnerabilities that have a fix ([50050bc](https://github.com/paviliondd/aiops-platform/commit/50050bc1446ba433983ea4050f4ec3e310dfa002))
* reuse database connections, count exactly and read namespaces side by side ([7f6c3f3](https://github.com/paviliondd/aiops-platform/commit/7f6c3f3ec4a3bcac40fe7e316830b6cd926b95cf))
* the nightly backup failed where network policies are enforced ([b04551c](https://github.com/paviliondd/aiops-platform/commit/b04551c6944c272bd250690eeb5f13bc327e2970))

## [0.9.0](https://github.com/paviliondd/aiops-platform/compare/v0.8.0...v0.9.0) (2026-12-30)


### Features

* rank suspect changes, show what is not read, compare releases, and read AWS and traces ([9103000](https://github.com/paviliondd/aiops-platform/commit/91030004197dd8b97a1fcbd00757c4f984893949))
* show in which service a request broke, from Tempo or Jaeger ([9103000](https://github.com/paviliondd/aiops-platform/commit/91030004197dd8b97a1fcbd00757c4f984893949))
* watch AWS accounts read only, next to the cluster ([9103000](https://github.com/paviliondd/aiops-platform/commit/91030004197dd8b97a1fcbd00757c4f984893949))


### Fixes

* compare a release with the week before, and do not judge it by one burst of errors ([c36609d](https://github.com/paviliondd/aiops-platform/commit/c36609dd9db85c59da751905ebeb5563fa754b28))
* do not blame a person for a scaling when the autoscaler could not be read ([9103000](https://github.com/paviliondd/aiops-platform/commit/91030004197dd8b97a1fcbd00757c4f984893949))
* put every documentation page and the web panel in the Community package ([aff5d2c](https://github.com/paviliondd/aiops-platform/commit/aff5d2c87cf06c79b785fa28defc864d85a719fa))
* stop rewriting every incident on each scan, and delete resolved incidents after 365 days unless a lesson was learned from them ([9103000](https://github.com/paviliondd/aiops-platform/commit/91030004197dd8b97a1fcbd00757c4f984893949))

## [0.8.0](https://github.com/paviliondd/aiops-platform/compare/v0.7.0...v0.8.0) (2026-12-28)


### Features

* follow every incident through four stages and undo failed changes automatically ([e9cd87f](https://github.com/paviliondd/aiops-platform/commit/e9cd87fa4c58499131e92ba23c6e1defdf48a952))
* **web:** rebuild the older pages, explain every error code and open pages with data ([a9e469e](https://github.com/paviliondd/aiops-platform/commit/a9e469e64553ce3e1530552ecc6f2d419fc6e54a))


### Fixes

* say why the AI provider refuses, and do not charge refused calls to the budget ([4dec277](https://github.com/paviliondd/aiops-platform/commit/4dec2770f77327d3ffea419cb96e436cb892ef4f))
* **web:** open pages on a namespace where something runs ([d39fd4f](https://github.com/paviliondd/aiops-platform/commit/d39fd4f01e3e6e39ba2bd55ea3a22bb07413cfde))
* **web:** use the shared heading on Create infrastructure ([f42f93c](https://github.com/paviliondd/aiops-platform/commit/f42f93c8b37fc3f328605b274911d86aa888162e))

## [0.7.0](https://github.com/paviliondd/aiops-platform/compare/v0.6.0...v0.7.0) (2026-12-27)


### Features

* explain node and disk incidents and answer questions about resources ([b996a64](https://github.com/paviliondd/aiops-platform/commit/b996a642b180f37c3667933d39ba92b56add5ae5))
* open AIOps like a hosting panel and watch every cluster resource ([fdf8d4a](https://github.com/paviliondd/aiops-platform/commit/fdf8d4a02ffb61c6f981ff5aeb10b7eb5413eedb))


### Fixes

* explain faults that a real three-node cluster showed were missed ([8e61fc6](https://github.com/paviliondd/aiops-platform/commit/8e61fc6b2ac7a42315da1d87c33fc8655e97ebe8))
* **installer:** keep the new version when an upgrade stores its address ([14c811d](https://github.com/paviliondd/aiops-platform/commit/14c811d5cf41e80bdc77eced28be9be81a9cd613))
* name a blocked kubelet port as the reason when the firewall drops packets silently ([7c9a4e8](https://github.com/paviliondd/aiops-platform/commit/7c9a4e86926c1c505f773ee2fa374f2b2bef0def))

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
