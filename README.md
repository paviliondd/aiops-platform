# AIOps + FinOps + Multi-Cloud ChatOps IaC Platform

> **Trạng thái dự án:** Bản Community self-hosted miễn phí đang được phát triển. [Quickstart](docs/QUICKSTART.md) hướng dẫn chạy demo cục bộ. [Checklist](docs/CHECKLIST.md) ghi phạm vi đã kiểm chứng và các mục đang chờ nghiệm thu.
> **Tài liệu bàn giao & triển khai toàn diện:** [`docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md`](docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md) · **Hướng dẫn sử dụng:** [`docs/USER-GUIDE.md`](docs/USER-GUIDE.md) · **Checklist nghiệm thu:** [`docs/CHECKLIST.md`](docs/CHECKLIST.md)

## Cài vào cụm của bạn

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform && ./install.sh
```

Cài xong, script in địa chỉ HTTPS có phần đuôi ngẫu nhiên, tài khoản quản trị và mật khẩu mạnh. Xem lại bằng `./install.sh info`.

Script tự nhận cụm mà `kubectl` đang trỏ tới (minikube, kind, k3s, EKS, GKE, AKS, OpenShift…), chọn cấu hình phù hợp và mở bảng điều khiển trong terminal. Mặc định chỉ đọc. [Hướng dẫn cài](docs/INSTALL.md) · [English](docs/INSTALL-EN.md) · [AI phân tích log](docs/AI-ANALYSIS.md) · [Tạo Terraform từ mô tả](docs/IAC-GENERATOR.md) · [Runbook vận hành](docs/OPERATIONS-RUNBOOK.md)

Máy Linux chưa có Kubernetes thì script hỏi rồi cài k3s giúp bạn, hoặc chạy thẳng `./install.sh install --install-cluster`. Yêu cầu cho từng loại máy (Linux, macOS, Windows, amd64, arm64) ở [hướng dẫn cài](docs/INSTALL.md).

**Mới:** [sự cố đi qua bốn chặng, tự hoàn tác sau 10 phút](docs/FOUR-STAGES.md) · [trang Tài nguyên: node, ổ đĩa, mạng, hạn mức, job](docs/RELIABILITY.md#trang-tai-nguyen) · [học từ sự cố cũ](docs/LEARNING.md) · [biểu đồ CPU và RAM theo pod](docs/RELIABILITY.md)

**Có gì trong bản 0.5:** [bản đồ dịch vụ, dòng thời gian thay đổi, học lỗi thường gặp, hỏi đáp](docs/SERVICES-AND-LEARNING.md) · [SLO, cảnh báo sớm, tối ưu tài nguyên](docs/RELIABILITY.md) · [lịch trực và 12 kênh cảnh báo](docs/ON-CALL.md) · [nhận cảnh báo](docs/ALERT-SOURCES.md) và [log](docs/LOG-SOURCES.md) từ hệ thống khác · [so sánh với Versus](docs/VERSUS-COMPARISON.md) · [cách phát hành](docs/RELEASING.md)

Nền tảng điều khiển hợp nhất (**Unified Enterprise Control Plane**) kết hợp **3 phân hệ cốt lõi** trên cùng một kiến trúc bảo mật **Zero-Trust / Human-in-the-Loop**:

1. **Kubernetes AIOps & Autonomous SRE:** Tự động phát hiện 6 nhóm sự cố Pod/Workload, gom ngữ cảnh đa chiều (Pod, Events, Logs, Prometheus Metrics, Controller Owner, GitOps markers) qua bộ lọc bí mật (`aiops_scrubber`), phân tích nguyên nhân gốc (**AI RCA Graph Agent**), hỏi đáp điều tra chỉ đọc trên bằng chứng, đối chiếu **Runbook Memory (pgvector)**, xem trước tác động (`kubectl diff` / `--dry-run=server`), thực thi hot-fix hoặc mở **GitOps PR/MR** (GitHub & GitLab, hỗ trợ cả Kubernetes YAML/JSON và Helm `values.yaml`), và tự động hoàn tác qua **Watchdog 180s** khi SLO suy giảm.
2. **Tạo hạ tầng từ mô tả (AWS / Azure / GCP):** Gõ yêu cầu bằng lời, hệ thống dựng Terraform hoàn chỉnh theo quyền tối thiểu, kèm pipeline có người duyệt. AIOps không tự tạo tài nguyên cloud. Xem [hướng dẫn](docs/IAC-GENERATOR.md).
3. **Cloud FinOps & Cost Intelligence:** Phân tích chi phí đa chiều từ CSV chuẩn hóa hoặc **AWS Billing View (STS AssumeRole chỉ đọc)** với độ chính xác tuyệt đối (**Integer Millionths**), đối soát thác nước (**Waterfall Reconciliation**), tách biệt động lực tăng/giảm theo dịch vụ, tài khoản, vùng, team và **Trợ lý AI FinOps chỉ đọc** (`POST /api/finops/explain`) có kiểm tra đối soát toán học (`total - previous == delta`) chống bịa đặt số liệu.

---

## 1. Mười Nguyên Tắc Bảo Mật Bất Biến (P1 – P10)

Mọi tính năng trong nền tảng đều tuân thủ nghiêm ngặt 10 nguyên tắc bất biến và được bảo vệ bởi hơn **990 bài kiểm thử tự động**:

| Mã | Nguyên tắc bất biến | Cơ chế thực thi trong mã nguồn |
| :--- | :--- | :--- |
| **P1** | **Mọi hành động ghi đều cần Admin/Approver duyệt** | Hot-fix K8s, tạo GitOps PR/MR, ghi kết quả kiểm tra plan IaC, lưu Runbook Memory, mở rộng quyền IAM, xuất bản template đều bắt buộc qua `ApprovalService` (`apps/api/app/approvals.py`). AI chỉ có quyền *đề xuất*. |
| **P2** | **Phê duyệt gắn chặt với nội dung (Content-Bound SHA-256)** | Bản ghi `Approval` lưu `action_hash` / `plan_sha256` chuẩn hóa, hết hạn sau **10 phút (TTL)**, `requester != approver`, môi trường `production` yêu cầu **2 người duyệt khác nhau**, chỉ thực thi **đúng 1 lần** (chống replay). |
| **P3** | **AI không bao giờ xuất lệnh shell tự do** | Đầu ra của LLM bị khóa cứng bằng Pydantic schema (`strict=True, extra="forbid"` trong `packages/actions-schema` và từng route). Backend kiểm tra allowlist + OPA rồi mới dựng mảng `argv` (`shell=False`). |
| **P4** | **Log, Event, Manifest, Bảng chi phí là dữ liệu không tin cậy** | Mọi dữ liệu thu thập từ cluster/cloud/webhook được lọc qua `packages/scrubber` và đóng gói trong khối dữ liệu `{"classification": "UNTRUSTED_*"}`, tách biệt hoàn toàn khỏi chỉ thị hệ thống (`system` prompt). |
| **P5** | **Mọi lệnh chạy trong Sandbox tạm thời cô lập** | `workers/sandbox-runner` thực thi container với `--rm --read-only --cap-drop ALL --no-new-privileges`, user `10001`, giới hạn CPU/RAM/thời gian, mạng cô lập qua `egress-proxy` allowlist. |
| **P6** | **Least Privilege ở mọi tầng (Fail-Closed OPA)** | ServiceAccount K8s tách biệt theo từng cluster/namespace (cấm `secrets`, `namespaces`, `persistentvolumes`); Role Cloud sinh riêng cho từng template (`packages/policies/iac_role.rego`), cấm tuyệt đối ký tự `*`. |
| **P7** | **Không lưu Secret thô** | Mọi log, event, manifest, phản hồi `Reject`, câu hỏi chat và đầu ra LLM đều đi qua `aiops_scrubber` (regex + phát hiện theo Shannon entropy). Đám mây dùng STS/OIDC federation ngắn hạn. |
| **P8** | **Nhật ký kiểm toán (Audit Log) nối chuỗi Hash SHA-256** | Bảng `audit_log` chỉ cho phép thêm (`append-only`), có trigger PostgreSQL chặn `UPDATE`/`DELETE`/`TRUNCATE`. Mỗi bản ghi chứa `hash = SHA256(prev_hash \| canonical_json)` và kiểm tra toàn vẹn qua `verify_chain()`. |
| **P9** | **Tên model LLM nằm hoàn toàn trong cấu hình** | Cấu hình đa nhà cung cấp (Anthropic, OpenAI, Groq) qua biến môi trường `LLM_PROVIDERS`, hỗ trợ tự động chuyển đổi dự phòng (fallback), theo dõi token và chặn cứng khi vượt ngân sách ngày (`LLM_DAILY_BUDGET_USD`). |
| **P10** | **Mọi tính năng và rào chắn đều có kiểm thử dương & âm** | Hệ thống đạt **66/66** bài test OPA Rego, **909** bài test Python/PostgreSQL/Sandbox và **22/22** bài test Frontend. |

---

## 2. Kiến Trúc Tổng Thể

```mermaid
flowchart TB
    subgraph Client["Trình duyệt / ChatOps"]
        UI["Next.js 15 Web Console (19 Routes + Monaco Editor)"]
        ChatOps["Slack / Microsoft Teams / Alertmanager"]
    end

    subgraph Auth["Xác thực & Phân quyền"]
        KC["Keycloak OIDC (PKCE S256)<br/>Roles: viewer < operator < approver < admin"]
    end

    subgraph ControlPlane["AIOps + FinOps + IaC API (FastAPI)"]
        API["FastAPI Control Plane"]
        Scrubber["Secret & PII Scrubber<br/>(packages/scrubber)"]
        Approvals["Content-Bound Approval Engine<br/>(SHA-256, 10m TTL, 2-man Prod rule)"]
        RCAGraph["RCAGraphAgent (5-node State Graph)<br/>& Read-Only Investigator"]
        IaCCloud["IaC Self-Heal Loop, Infracost Estimator,<br/>Scoped IAM Role & Plan-Approve-Apply"]
        FinOpsEngine["FinOps Reconciler (Millionths)<br/>& Read-Only AI Cost Analyst"]
    end

    subgraph PolicyAndAI["Chính sách & AI Gateway"]
        OPA["Open Policy Agent (Fail-Closed)<br/>aiops / iac_plan / iac_role / iac_budget / iac_deploy / iac_state"]
        LLMGW["Multi-Provider LLM Gateway<br/>(Groq / Anthropic / OpenAI + Budget Cap)"]
    end

    subgraph ExecutionAndStorage["Lưu trữ bền vững & Thực thi cô lập"]
        PG[("PostgreSQL 16 + pgvector<br/>Audit Hash-Chain, Incidents,<br/>Approvals, Runbook Memory, Outbox")]
        Redis[("Redis<br/>Cache & Lock")]
        Sandbox["Ephemeral Sandbox Runner + Egress Proxy<br/>(kubectl, terraform, checkov, infracost)"]
        Collector["K8s Event Watcher & Collector<br/>+ 180s Rollback Watchdog"]
    end

    UI -->|OIDC PKCE| KC
    UI -->|Bearer JWT| API
    ChatOps -->|HMAC-SHA256 / Secret Header| API
    API --> Scrubber
    API --> Approvals
    API --> RCAGraph
    API --> IaCCloud
    API --> FinOpsEngine
    API -->|Fail-Closed Check| OPA
    RCAGraph --> LLMGW
    IaCCloud --> LLMGW
    FinOpsEngine --> LLMGW
    API --> PG
    API --> Redis
    API --> Sandbox
    Collector --> PG
```

---

## 3. Cấu Trúc Thư Mục Monorepo

```text
.
├── apps/
│   ├── api/                        # FastAPI Control Plane (Python 3.12)
│   │   ├── app/
│   │   │   ├── main.py             # Khởi tạo ứng dụng, CORS, Liveness (/health) & Readiness (/ready)
│   │   │   ├── auth.py             # Xác thực JWT/JWKS OIDC & RBAC (viewer, operator, approver, admin)
│   │   │   ├── audit.py            # Audit Log append-only nối chuỗi SHA-256 & verify_chain()
│   │   │   ├── approvals.py        # Engine phê duyệt gắn SHA-256 nội dung, TTL 10 phút, 2-approver Prod
│   │   │   ├── incidents.py        # Lưu trữ sự cố, RCAGraphAgent (5 bước) & hỏi đáp điều tra chỉ đọc
│   │   │   ├── execution.py        # Xem trước (kubectl diff/dry-run), thực thi hot-fix & Watchdog 180s
│   │   │   ├── gitops.py           # Adapter GitHub PR & GitLab MR (K8s JSON/YAML & Helm values.yaml)
│   │   │   ├── runbooks.py         # Runbook Memory trên PostgreSQL + pgvector (chỉ gợi ý, cần Approve)
│   │   │   ├── iac_catalog.py      # Quản lý catalog Terraform đa đám mây & kiểm tra tham số nghiêm ngặt
│   │   │   ├── iac_roles.py        # Sinh Scoped IAM Role quyền tối thiểu theo từng template (cấm '*')
│   │   │   ├── iac_architect.py    # Đọc yêu cầu, kiểm lại, dựng Terraform từ các khối trong iac_blocks/
│   │   │   ├── iac_cloud.py        # Catalog mẫu cũ, ước tính chi phí, plan nhị phân
│   │   │   │                       #   quét Checkov/cfn-nag + OPA, dự phóng Infracost, Ephemeral Creds & Drift
│   │   │   ├── aws_costs.py        # Kết nối AWS Cost Explorer chỉ đọc qua STS AssumeRole & Billing View
│   │   │   ├── routes_*.py         # 18 module định tuyến REST API theo từng phân hệ
│   │   └── tests/                  # Hơn 1.100 bài kiểm thử tích hợp API & PostgreSQL
│   └── web/                        # Giao diện Next.js 15 (React 19, TypeScript, Monaco Editor)
│       ├── app/                    # 19 trang giao diện: /, /now, /explorer, /clusters, /incidents,
│       │                           #   /decisions, /approvals, /gitops, /runbooks, /iac, /finops,
│       │                           #   /alerts, /audit, /llm, /tools, /workspace, /callback
│       ├── lib/                    # PKCE Auth client & bộ tính toán đối soát FinOps (integer millionths)
│       └── tests/                  # Bộ kiểm thử đơn vị Frontend (*.test.cjs)
├── packages/
│   ├── actions-schema/             # Schema hành động K8s nghiêm ngặt (Pydantic strict) & build_argv()
│   ├── scrubber/                   # Bộ lọc bí mật & PII (Regex + Shannon Entropy + K8s Secret)
│   └── policies/                   # 6 bộ chính sách OPA Rego + 66 bài test (aiops, iac_plan, iac_role,
│                                   #   iac_budget, iac_deploy, iac_state)
├── templates/                      # Catalog Terraform chuẩn hóa (main.tf, variables.tf, outputs.tf, manifest.yaml)
│   ├── aws/                        # private-network & vpc-app-db (VPC + Flow Logs + EC2 + Multi-AZ RDS)
│   ├── azure/                      # private-network & vpc-app-db (VNet + Linux VM + PostgreSQL Flexible)
│   └── gcp/                        # private-network & vpc-app-db (VPC + Deny Firewall + Shielded VM + Cloud SQL)
├── workers/
│   └── sandbox-runner/             # Container thực thi cô lập + Squid egress-proxy allowlist + 77 tests
├── deploy/
│   ├── helm/aiops-platform/        # Helm Chart High-Availability (API, Web, Collector, Postgres HA, Vault HA, Backup CronJob)
│   ├── k8s-rbac/                   # Manifest RBAC quyền tối thiểu mẫu cho cụm Kubernetes mục tiêu
│   ├── minikube/                   # Bộ render & hướng dẫn triển khai thực tế trên VPS Minikube + Caddy
│   └── keycloak/                   # Cấu hình Realm OIDC mẫu
├── scripts/                        # Công cụ CLI kiểm định: verify_iac_plan.py, render_iac_role.py, render_iac_state.py
└── docs/                           # Tài liệu thiết kế, vận hành, bàn giao & báo cáo nghiệm thu
```

---

## 4. Danh Mục Giao Diện Web & API Chính

### 4.1. Các màn hình trên Web Console (`apps/web`)
| Đường dẫn | Chức năng chính | Quyền tối thiểu |
| :--- | :--- | :--- |
| `/` | Trang Kết nối SSO (PKCE S256), kiểm tra sức khỏe API / Postgres / Redis / OPA | Công khai / Đăng nhập |
| `/now` | Bảng điều khiển tức thời theo Cluster & Namespace: số lượng workload, sự cố đang mở, xuất snapshot | `viewer` |
| `/explorer` | Khám phá tài nguyên K8s: Deployment / StatefulSet / DaemonSet, quan hệ theo UID, lịch sử Revision | `viewer` |
| `/clusters` | Đọc Pod, Container logs (hiện tại & phiên trước), thu thập sự cố, tạo Preview Scale / Restart / Undo | `viewer` (đọc) / `operator` (tạo preview) |
| `/incidents` | Quản lý vòng đời sự cố, Timeline, Evidence đã lọc bí mật, chạy AI RCA, **Chat hỏi đáp điều tra**, xuất Post-Mortem | `viewer` (đọc/hỏi đáp) / `operator` (chạy RCA) |
| `/decisions` | Tổng hợp toàn bộ quyết định vận hành: đề xuất AI RCA, hàng đợi phê duyệt, lịch sử thực thi & Runbook | `viewer` |
| `/approvals` | Trung tâm phê duyệt gắn hash SHA-256: duyệt, từ chối, thực thi một lần, gắn approval hoàn tác cho Watchdog | `viewer` (xem) / `approver` (duyệt & chạy) |
| `/gitops` | Tạo đề xuất sửa manifest K8s (JSON/YAML) hoặc Helm `values.yaml` và mở Pull Request / Merge Request | `operator` (đề xuất) / `approver` (mở PR) |
| `/runbooks` | Tìm kiếm Runbook Memory (pgvector) theo dấu vân tay sự cố, tạo preview mới, quản trị lưu/gia hạn/xóa | `viewer` (tìm) / `admin` (quản trị) |
| `/iac` | Thư viện Terraform đa đám mây (AWS/Azure/GCP), trợ lý AI, Monaco Editor, sinh Scoped IAM Role, dự phóng Infracost & quét Checkov/OPA, tải gói `.zip` | `viewer` (xem) / `operator` (tải ZIP, quét) |
| `/finops` | Phân tích chi phí CSV cục bộ & AWS Billing View, đối soát Waterfall, và **Trợ lý AI FinOps chỉ đọc** | `viewer` (đọc/phân tích) / `admin` (làm mới AWS) |
| `/alerts` | Theo dõi hàng đợi thông báo bền vững (Durable Outbox), trạng thái gửi Slack/Teams/Telegram/Email | `admin` |
| `/audit` | Tra cứu Nhật ký kiểm toán theo người dùng/hành động/thời gian, xuất JSON và kiểm tra chuỗi Hash SHA-256 | `approver` |
| `/llm` | Theo dõi trạng thái các nhà cung cấp LLM, hạn mức ngân sách ngày, thống kê token/chi phí | `viewer` (trạng thái) / `approver` (chi phí) |
| `/tools` | Công cụ kiểm thử bộ lọc bí mật (`aiops_scrubber`) trực tiếp | `viewer` |

### 4.2. Các nhóm Endpoint API tiêu biểu (`apps/api`)
- **Hệ thống & Quan sát:** `GET /health`, `GET /ready`, `GET /metrics` (Prometheus), `GET /api/ops/telemetry`, `GET /api/ops/tenants/{tenant_id}/scope`.
- **K8s & Sự cố:** `GET /api/clusters`, `POST /api/clusters/{id}/collect`, `GET /api/incidents`, `POST /api/incidents/{id}/analyze` (`RCAGraphAgent`), `POST /api/incidents/{id}/ask`, `GET /api/incidents/{id}/postmortem`, `GET /api/decisions`.
- **Xem trước, Phê duyệt & Thực thi:** `POST /api/clusters/{id}/proposals/{scale|restart|undo|resources}`, `POST /api/approvals/{id}/{approve|reject|execute}`, `POST /api/ops/clusters/manifest`, `POST /api/ops/chaos/simulate`.
- **GitOps & Runbook Memory:** `POST /api/gitops/proposals`, `POST /api/gitops/execute/{approval_id}`, `GET /api/runbooks/suggest`, `POST /api/runbooks/approvals`.
- **ChatOps & Webhook Tích hợp:** `POST /api/integrations/alertmanager/webhook`, `POST /api/integrations/chatops/decision`, `GET /api/integrations/status`.
- **Multi-Cloud IaC:** `GET /api/iac/templates`, `POST /api/iac/templates/suggest`, `POST /api/iac/templates/{provider}/{slug}/{export|role|permission-requests|validate-loop|estimate}`, `POST /api/iac/cloud/{credentials|plans|drift-check}`, `POST /api/iac/cloud/plans/{approval_id}/apply`, `POST /api/iac/templates/publish`.
- **FinOps:** `GET /api/finops/aws/views`, `GET /api/finops/aws/costs`, `POST /api/finops/aws/costs/refresh`, `POST /api/finops/explain`.
- **Đánh giá chất lượng AI & Audit:** `POST /api/ops/ai-eval`, `GET /api/ops/reject-feedback`, `GET /api/audit`, `GET /api/audit/verify`.

---

## 5. Hướng Dẫn Khởi Chạy Nhanh (Quickstart)

Bản tự host hiện được phát triển theo hướng **miễn phí hoàn toàn**. Xem [tài liệu AIOps Community](docs/INDEX.md) và [Quickstart cục bộ](docs/QUICKSTART.md) để chạy demo với các cổng chỉ mở trên loopback.

### Cách 1: Chạy môi trường phát triển cục bộ bằng Docker Compose
Yêu cầu: Docker Engine + Docker Compose v2, trống ~6 GB RAM.

```bash
cp .env.example .env
docker compose up --build        # Hoặc chỉ bật các dịch vụ đọc nhẹ: make personal-up
```

- **Web Console:** `http://localhost:3000`
- **API Swagger Docs:** `http://localhost:8000/docs`
- **Keycloak SSO (Dev):** `http://localhost:8080` (Tài khoản mẫu: `viewer1/viewer123`, `operator1/operator123`, `approver1/approver123`, `admin1/admin123`)

### Cách 2: Cài AIOps Community bằng Helm

Dùng chart `deploy/helm/aiops-community` để triển khai Web, API và collector chỉ đọc theo namespace. Chuẩn bị PostgreSQL, Redis, OPA và OIDC theo [hướng dẫn cài Kubernetes](docs/COMMUNITY-HELM.md).

---

## 6. Chạy Bộ Kiểm Thử Toàn Trình

```bash
# 1. Kiểm thử toàn bộ 6 bộ chính sách OPA Rego (66/66 tests)
make opa-test

# 2. Kiểm thử nhanh API + Scrubber + Actions Schema trên RAM
make test

# 3. Kiểm thử đầy đủ trên PostgreSQL + pgvector thật & Sandbox Runner
make test-db

# 4. Kiểm thử đơn vị Frontend
node --test apps/web/tests/*.test.cjs
```

---

## 7. Bản Đồ Tài Liệu Trong Kho Nguồn (`docs/`)

Cổng tài liệu Community có tìm kiếm, điều hướng và các trang kết nối được chọn trong `mkdocs.yml`.

```bash
python3.12 -m venv .local/venv-docs
.local/venv-docs/bin/python -m pip install -r docs-requirements.txt
.local/venv-docs/bin/python -m mkdocs build --strict
.local/venv-docs/bin/python -m mkdocs serve -a 127.0.0.1:8765
```

Mở `http://127.0.0.1:8765`. Bản build nằm ở `.local/community-docs/`. Các báo cáo triển khai và bằng chứng kiểm thử chỉ nằm trong repo.

### Kiểm tra gói Community theo phiên bản

Sau khi commit source cần phát hành, chạy `python scripts/package_community.py --ref <git-tag-hoặc-commit> --version v0.1.0-rc.1`. Kết quả gồm tar.gz tải về, SHA-256 và manifest Git tại `.local/community-releases/`. Gói chỉ chứa các đường dẫn được chọn cho phiên bản Community. Xem [bắt đầu từ gói tải về](COMMUNITY-START.md).

Từ thư mục source đã giải nén, có thể xuất image OCI `linux/amd64` và `linux/arm64` để kiểm chứng trước khi phát hành.

```bash
docker buildx build --platform linux/amd64,linux/arm64 --sbom=true --provenance=mode=min \
  -t aiops-community-api:v0.1.0-rc.3 --output type=oci,dest=api.oci.tar \
  -f apps/api/Dockerfile .
docker buildx build --platform linux/amd64,linux/arm64 --sbom=true --provenance=mode=min \
  -t aiops-community-web:v0.1.0-rc.3 --output type=oci,dest=web.oci.tar apps/web
```

Dùng `scripts/verify_community_oci.py <archive> --sbom-dir <thư-mục>` từ repo để kiểm digest blob và trích SPDX cho từng nền tảng. Các bản cài Helm dùng image đã có trong registry hoặc được nạp vào node. [Tài liệu SBOM của Docker](https://docs.docker.com/build/metadata/attestations/sbom/)




| Tài liệu | Nội dung |
| :--- | :--- |
| **[`docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md`](docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md)** | **Tài liệu bàn giao toàn diện:** Kiến trúc, đặc tả tính năng GĐ 1–7, bảng biến môi trường, hướng dẫn triển khai Docker / VPS Minikube / Helm HA và quy trình vận hành Day-2 |
| **[`docs/USER-GUIDE.md`](docs/USER-GUIDE.md)** | Hướng dẫn sử dụng từng màn hình cho Viewer, Operator, Approver và Admin |
| **[`docs/CHECKLIST.md`](docs/CHECKLIST.md)** | Checklist triển khai và các tiêu chí còn chờ nghiệm thu |
| **[`docs/PROGRESS-LOG.md`](docs/PROGRESS-LOG.md)** | Nhật ký tiến độ kỹ thuật chi tiết theo từng đợt triển khai và rollout |
| **[`docs/CONNECT-NEW-K8S-CLUSTER.md`](docs/CONNECT-NEW-K8S-CLUSTER.md)** | Hướng dẫn tạo ServiceAccount least-privilege và kết nối cụm Kubernetes mới |
| **[`docs/CONFIGURE-INTEGRATIONS.md`](docs/CONFIGURE-INTEGRATIONS.md)** | Hướng dẫn cấu hình LLM Gateway, Prometheus TLS, GitHub/GitLab GitOps, Slack/Teams/Telegram/Alertmanager |
| **[`docs/CONNECT-AWS-FINOPS.md`](docs/CONNECT-AWS-FINOPS.md)** | Hướng dẫn cấu hình AWS Billing View và STS Workload Identity chỉ đọc cho FinOps |
| **[`docs/IAC-OPERATIONS.md`](docs/IAC-OPERATIONS.md)** | Hướng dẫn vận hành Terraform Catalog, trình kiểm định Plan (`verify_iac_plan.py`) và Audit Log |
| **[`docs/DEPLOY-VPS-MINIKUBE.md`](docs/DEPLOY-VPS-MINIKUBE.md)** | Runbook chi tiết vận hành cụm Minikube + Caddy HTTPS trên máy chủ VPS |
