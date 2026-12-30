# AIOps — AI operations control plane

Design baseline: 2026-11-07. This document proposes the target architecture; it does not claim integrations are implemented. Existing P1–P10 remain authoritative. Source was restored from aiops-platform.zip without overwriting existing root files.

## Product boundary

A workspace for DevOps and SRE: investigate incidents, correlate changes, review delivery, provision from templates, measure reliability and learn from verified outcomes. AI recommends typed actions; deterministic services enforce authorization. Retain Next.js 15, FastAPI, PostgreSQL/pgvector, OPA, Temporal and ephemeral runners. Do not build a replacement for GitHub, Argo CD, Prometheus or Terraform.

Default initial integrations: GitHub Actions for CI, Argo CD for Kubernetes delivery, Prometheus for metrics, one Kubernetes development cluster. These are reversible implementation defaults, not connected accounts. Introduce provider adapters later for GitLab, Flux and additional clouds. Do not introduce LangGraph until a bounded RCA state machine actually needs it; Temporal owns durable execution and waiting.

## User journeys and information architecture

- Workspace: incident queue, scoped search, evidence, AI analysis, change plan and recovery timeline.
- Delivery: commit → checks → artifact digest → promotion request → approval → reconcile → health verification. AI explains CI failures, proposes patches and correlates incidents with releases.
- Infrastructure: approved template catalog, typed parameters, policy/security findings, plan and monthly cost delta. Apply only the exact saved plan.
- Reliability: service ownership, SLO definitions, burn rates, change failure rate, MTTR, verified runbooks and postmortems.
- Governance: approvals, immutable audit, integration health, role/tenant scope, AI usage and budgets.

Keep existing Connection, Approvals, Audit, Scrubber and LLM routes functional. New /workspace is explicitly a design preview using sample records. No mock approvals, simulated successful deployments or fabricated live telemetry. Preview selection, filtering and tabs work locally; deployment actions link to existing routes. No write endpoints are introduced by the preview.

Visual direction: restrained graphite surfaces, muted mint accent, warm amber/red for severity, strong whitespace, thin separators, system fonts, no decorative charts. Responsive stacked investigation panels; keyboard focus, named controls and text statuses independent of color. Detail view progressively reveals evidence, interpretation and action. A future read-only AI assistant opens contextually, cites evidence and presents typed proposals; it never has a free-form execute terminal.

## Trust boundaries

Browser → authenticated API → authorization + OPA → durable workflow → isolated execution worker. Collector credentials and execution credentials are separate. Registry binds cluster ID to tenant, environment and permitted namespaces; never trust environment supplied by the client. External logs, manifests, CI output, repository text and runbooks are untrusted evidence: scrub, bound, label provenance and isolate from server-owned instructions. Playground system prompts must not control production RCA instructions.

## GitOps and CI/CD contract

1. CI checks proposed source: Python tests with memory/Postgres, OPA tests, web build, schema compatibility and guardrail regressions. Later add secret/dependency/image scanning, SBOM, image signing and attestations. PR jobs get no production credentials. Pin trusted actions to reviewed commit SHAs; isolate untrusted forks from privileged runners.
2. Build immutable images once and promote their digest. Preserve provenance, source commit and scan/policy versions. An AI-created PR itself requires the existing approval discipline before external creation; local drafts remain reviewable artifacts.
3. GitOps proposal previews target revision/digest, rendered diff, impact and rollback. Require an explicit platform approval; production needs two distinct non-requesting reviewers. Branch protection supplements platform approval, not replaces it.
4. Deployment approval binds repository, commit, artifact digest, cluster/environment, rendered manifests, policy version and plan hash. Revalidate immediately before dispatch. New content or stale target state requires new approval.
5. Initial production Argo configuration uses controlled manual sync through the executor. Remove alternate direct sync permissions and audit administrative exceptions. Do not assume auto-sync, self-heal, pruning or sync windows enforce P1. Automated writes require a separate design proving scoped authorization; keep them disabled initially.
6. Verify release using rollout state and service metrics. Hot-fix is an explicit exceptional path for approved targets. A GitOps-managed hot-fix requires a reviewed reconciliation strategy and follow-up Git change; never silently pause controllers or race self-heal.
7. Rollback is a write: approve its exact target revision/snapshot, predicates, expiration and one-use right in advance. It is either part of the approved, hashed request of the forward change (the reviewer sees both) or a separate approval. If unavailable or expired, watchdog alerts and requests approval. No unbounded rollback authority.

External references: https://argo-cd.readthedocs.io/en/latest/user-guide/sync_windows/ and https://docs.github.com/en/actions/reference/security/oidc . Verify product/version behavior when implementing adapters.

## Execution correctness before live writes

Separate approval consumption from execution outcome: approved → dispatching → running → succeeded / failed / unknown. Persist outbox entry and one-use approval consumption atomically. Dispatch with stable execution ID; no database transaction held over external I/O. Durable retries must reconcile observable side effects first, especially rollout restart. Unknown outcomes are not blindly retried. Lock per target; check resource UID and appropriate resourceVersion/revision preconditions. Persist artifact hashes, scrubbed evidence, timestamps and audit events for every transition. Snapshot before mutation; scope and protect snapshots as sensitive artifacts.

Runner production target: separate worker creating ephemeral Kubernetes Jobs, no Docker socket mounted into API, namespaced least privilege, short-lived credentials, restricted pod settings, resources/deadlines, network allowlists and cleanup. CNI policy support and real egress denial must be tested, not inferred from YAML. Initial local Docker runner remains useful for integration tests.

## Model and cost policy

Model names stay in configuration. Initial candidates: gpt-6-luna for bounded extraction/triage; gpt-6.1-sol for complex RCA and IaC reasoning. These are evaluation candidates, not enabled runtime routing. Current gateway implements ordered API-error fallback only. No new provider config is activated here. Conversation model selection remains controlled by the host/user.

Before model calls: dedup incident fingerprints, normalize evidence, execute deterministic checks, retrieve only relevant approved runbooks. Context budget starts at 8k input tokens and bounded output, tuned by evals; reserve room for reasoning and output. Collect additional evidence through allowlisted read-only actions with strict call/time budgets. Use task-specific JSON schemas, server validation and explicit insufficient-evidence outcomes. Preserve typed actions and OPA even with structured generation.

Routing is separate from availability fallback. Permit at most one quality escalation and bounded provider retries within a total incident cost/time budget. Escalation triggers include missing required evidence, conflicting signals and schema/evaluation failure; model self-confidence alone is insufficient. Stop with human review when budget or evidence is exhausted.

Add atomic shared budget reservation and settlement, per-incident/tenant limits, rate limiting and a kill switch. Reconcile billed usage including reasoning/cached tokens and ambiguous failed calls; cache writes can also cost money. Cache by scrubbed evidence hash, tenant, cluster, prompt/schema/model version and freshness; never share sensitive context across tenants. Do not enable cache or model changes without positive/negative isolation and budget tests. Measure cost per correctly resolved incident, not price per token alone.

## Incremental delivery and acceptance

A. Foundation verification: Docker images, real Keycloak PKCE/logout, runner selftest, existing memory/Postgres/OPA tests and web build. Honest evidence of failures/skips; no retrospective success claims.
B. Read-only vertical slice: cluster registry + namespace RBAC → watcher → durable incidents → dedup → bounded evidence. Inject known faults in kind; prove no Secret read and no writes.
C. RCA shadow mode: schema-enforced proposals with evidence references, adversarial prompt-injection tests, representative eval set and routing/budget tests. Move roadmap 6.3/6.4 earlier. No live execution.
D. Controlled action: outbox/execution state machine, target preconditions, approval-bound rollback, worker recovery and audit. Test crash-before/after dispatch and concurrent execution against both storage backends. First live test only on development targets.
E. GitOps slice: one service, CI checks, digest artifact, approved PR creation and controlled Argo sync, correlated health verification. Full denial tests for unapproved sync, changed revision, stale approval, wrong cluster and duplicate dispatch.
F. Learning/SRE: outcome-reviewed expiring runbooks, postmortems, service catalog/ownership, SLOs and error-budget burn. Runbook writes/publishing still require approval.
G. IaC: one provider and one template end-to-end before multi-cloud expansion. Temporary federation, plan scans/cost, exact approved plan, state isolation/locking and recovery tests.
H. Production readiness: migration strategy, HttpOnly BFF session, hardened Keycloak/Vault, external audit anchors, signed images, backup/restore drills and documented RPO/RTO. Add HA based on measured requirements.

Required operational metrics: event-to-incident and event-to-RCA latency; queue age; workflow/runner failure; unresolved execution outcomes; policy denial; approval wait; cost/incident; reject/rollback rates; recovery time. No invented SLO target until measured baseline and service requirements exist.

## Planned data contracts

service (owner, repo, objectives); cluster (tenant, environment, namespaces); incident (fingerprint, timeline, evidence refs); proposal (schema/model/prompt versions, action hash); approval (target-bound payload); execution (idempotency ID, state, receipts); artifact (digest, provenance, retention); delivery (revision, environment, approval/execution links); runbook (scope, expiry, approved outcome). Add migration tooling before expanding production schema. Tenant authorization must be enforced server-side, never only by UI filters.
