# Tài Liệu Bàn Giao, Giới Thiệu Tính Năng & Hướng Dẫn Triển Khai Toàn Diện
## AIOps + FinOps + Multi-Cloud ChatOps IaC Platform (`v1.0.0 — phase16-handover-r1`)

---

## Mục Lục
1. [Tổng Quan Hệ Thống & Giá Trị Cốt Lõi](#1-tổng-quan-hệ-thống--giá-trị-cốt-lõi)
2. [Kiến Trúc Bảo Mật Zero-Trust & 10 Nguyên Tắc Bất Biến (P1–P10)](#2-kiến-trúc-bảo-mật-zero-trust--10-nguyên-tắc-bất-biến-p1p10)
3. [Chi Tiết Tính Năng Theo Từng Phân Hệ (Giai Đoạn 1 → 7 & R1 → R4)](#3-chi-tiết-tính-năng-theo-từng-phân-hệ-giai-đoạn-1--7--r1--r4)
4. [Danh Mục Cấu Hình & Biến Môi Trường Đầy Đủ](#4-danh-mục-cấu-hình--biến-môi-trường-đầy-đủ)
5. [Hướng Dẫn Triển Khai Theo 3 Mô Hình (Docker Compose / VPS Minikube / Helm HA)](#5-hướng-dẫn-triển-khai-theo-3-mô-hình-docker-compose--vps-minikube--helm-ha)
6. [Hướng Dẫn Cấu Hình Tích Hợp (K8s Cluster, LLM, GitOps, ChatOps, Cloud & FinOps)](#6-hướng-dẫn-cấu-hình-tích-hợp-k8s-cluster-llm-gitops-chatops-cloud--finops)
7. [Quy Trình Vận Hành Day-2, Sao Lưu / Khôi Phục & Kiểm Định](#7-quy-trình-vận-hành-day-2-sao-lưu--khôi-phục--kiểm-định)

---

## 1. Tổng Quan Hệ Thống & Giá Trị Cốt Lõi

**AIOps + FinOps + Multi-Cloud ChatOps IaC Platform** là nền tảng điều khiển hợp nhất dành cho đội ngũ SRE, DevOps, Platform Engineering và Cloud FinOps. Nền tảng giải quyết đồng thời 3 bài toán vận hành hạ tầng hiện đại trong một giao diện duy nhất nhưng tách biệt hoàn toàn giữa **quyền đề xuất của AI** và **quyền phê duyệt/thực thi của con người**:

| Phân hệ | Bài toán giải quyết | Khả năng nổi bật |
| :--- | :--- | :--- |
| **1. Kubernetes AIOps & Autonomous SRE** | Phát hiện sự cố trễ, xử lý thủ công tốn thời gian (MTTR cao), rủi ro khi cho AI chạy lệnh trực tiếp lên cluster. | • Tự động thu thập 6 nhóm tín hiệu lỗi (`OOMKilled`, `CrashLoopBackOff`, `ImagePullBackOff`, `Evicted`, `CreateContainerConfigError`, `FailedScheduling`) và nhận cảnh báo từ **Alertmanager Webhook**.<br/>• Lọc sạch bí mật/PII (`packages/scrubber`) trước khi lưu DB và trước khi gọi LLM.<br/>• **RCAGraphAgent** (đồ thị trạng thái 5 bước) chẩn đoán nguyên nhân gốc và chỉ đề xuất hành động theo schema nghiêm ngặt.<br/>• **Chat điều tra sự cố chỉ đọc** (`POST /api/incidents/{id}/ask`) buộc trích dẫn bằng chứng thực tế (`cited_evidence`).<br/>• Xem trước tác động (`kubectl diff` & `--dry-run=server`), duyệt một lần (hoặc 2 người cho Production), thực thi trong **Sandbox tạm thời** hoặc mở **GitOps PR/MR** (GitHub & GitLab, hỗ trợ cả K8s JSON/YAML và Helm `values.yaml`).<br/>• **Watchdog 180 giây** theo dõi trạng thái rollout và Prometheus SLO, tự động hoàn tác từ approval đối ứng nếu dịch vụ xấu đi.<br/>• **Runbook Memory (`pgvector`)** lưu trữ phương án đã chứng minh hiệu quả để gợi ý cho sự cố tương tự lần sau. |
| **2. Multi-Cloud ChatOps IaC (AWS / Azure / GCP)** | Dựng hạ tầng đám mây phức tạp, dễ lộ quyền IAM quá rộng (`*`), thiếu kiểm tra bảo mật hoặc vượt ngân sách. | • Catalog mẫu Terraform chuẩn hóa cho **AWS, Azure, GCP** gồm cả mạng riêng (`private-network`) và ngăn xếp 3 tầng (`vpc-app-db`: VPC + Compute + Database riêng tư).<br/>• Trợ lý AI chọn template và điền tham số từ yêu cầu ngôn ngữ tự nhiên; tích hợp trình sửa mã **Monaco Editor**.<br/>• Tự động sinh **Scoped IAM Role quyền tối thiểu** theo từng template & scope (`iac_role.rego`), cấm tuyệt đối ký tự `*`.<br/>• Luồng xin mở rộng quyền riêng (`permission-requests`) và **vòng lặp tự sửa 3–5 vòng** (`validate-loop`) kết hợp Checkov + OPA, cấm mọi comment bỏ qua kiểm tra (`# checkov:skip=`).<br/>• Dự phóng chi phí **Infracost USD/tháng** (`estimate`) kèm cổng ngân sách OPA.<br/>• Cấp **Credentials liên kết tạm thời** (STS/OIDC TTL 60–900s), quy trình **`plan` → Approve → `apply` khóa SHA-256** (từ chối ngay nếu plan bị sửa sau duyệt), xuất bản template có chữ ký số và kiểm tra **Drift / TTL môi trường**. |
| **3. Cloud FinOps & Cost Intelligence** | Bất đồng số liệu chi phí đám mây, sai số dấu phẩy động, AI phân tích tài chính hay bịa đặt con số. | • Hỗ trợ đồng thời **CSV chuẩn hóa cục bộ** và **AWS Billing View** (qua STS AssumeRole chỉ đọc, kiểm soát quota ngày và cache 24h).<br/>• Động cơ tính toán **Integer Millionths** ($10^{-6}$ USD) loại bỏ hoàn toàn sai số dấu phẩy động.<br/>• Đối soát thác nước (**Waterfall Reconciliation**) theo dịch vụ, tài khoản, vùng, team.<br/>• **Trợ lý AI FinOps chỉ đọc** (`POST /api/finops/explain`) tự động kiểm tra phương trình `total - previous == delta` và đối chiếu tên dịch vụ với tập dữ liệu đầu vào trước khi trả kết quả. |

---

## 2. Kiến Trúc Bảo Mật Zero-Trust & 10 Nguyên Tắc Bất Biến (P1–P10)

### 2.1. Luồng Phê Duyệt & Thực Thi Gắn Hash (Content-Bound Execution Flow)

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    actor Ap as Approver / Admin
    participant API as FastAPI Control Plane
    participant OPA as OPA Policy Engine
    participant DB as PostgreSQL (Approvals & Audit)
    participant SB as Ephemeral Sandbox Runner

    Op->>API: Tạo đề xuất (Hot-fix / GitOps PR / Cloud Plan)
    API->>OPA: Kiểm tra chính sách (Fail-Closed)
    OPA-->>API: Allow = true
    API->>DB: Lưu Approval (status=pending, action_hash/plan_sha256, TTL=10m)
    API->>DB: Ghi Audit Log (prev_hash -> hash)
    Ap->>API: Duyệt yêu cầu (kèm expected_hash, kiểm tra Ap != Op)
    Note over API,DB: Production yêu cầu 2 Approver khác nhau
    API->>DB: Cập nhật status=approved
    Ap->>API: Thực thi (kèm expected_hash & plan_sha256)
    API->>OPA: Tái kiểm tra chính sách OPA tại thời điểm thực thi
    API->>DB: Kiểm tra khớp SHA-256, còn hạn TTL & chuyển trạng thái một lần (consumed)
    API->>SB: Chạy mảng argv đã kiểm tra trong container cô lập (--read-only, --cap-drop ALL)
    SB-->>API: Kết quả thực thi (đã qua Scrubber)
    API->>DB: Ghi Audit Log hoàn tất
```

### 2.2. Bảng Đối Chiếu 10 Nguyên Tắc Bất Biến (P1 – P10)
1. **P1 (Mọi thao tác ghi cần phê duyệt):** Không có bất kỳ đường dẫn API nào cho phép AI hoặc `operator` thực thi trực tiếp thao tác ghi lên K8s, Git hay Cloud mà không đi qua `ApprovalService`.
2. **P2 (Phê duyệt gắn nội dung):** Mọi thay đổi dù nhỏ nhất lên tham số, manifest hay file Terraform plan sau khi duyệt đều làm lệch `action_hash` / `plan_sha256` và bị chặn với mã `409 Conflict` (`hash_mismatch` hoặc `iac_plan_tampered`).
3. **P3 (Không xuất lệnh shell tự do):** Mọi đầu ra từ LLM đều được parse bằng Pydantic `ConfigDict(strict=True, extra="forbid")`. Mọi lệnh thực thi hệ thống được dựng qua `build_argv()` và chạy với `shell=False`.
4. **P4 (Dữ liệu không tin cậy):** Log, Event, Manifest, câu hỏi điều tra và bảng chi phí luôn được bọc trong JSON có nhãn `{"classification": "UNTRUSTED_*"}` để chống Prompt Injection.
5. **P5 (Sandbox tạm thời):** `workers/sandbox-runner` cô lập filesystem, capabilities và chỉ cho phép kết nối ra ngoài qua `egress-proxy` theo danh sách tên miền cho phép.
6. **P6 (Quyền tối thiểu ở mọi tầng):** OPA kiểm tra mọi hành động K8s (`aiops.rego`) và mọi tài nguyên/role IaC (`iac_plan.rego`, `iac_role.rego`, `iac_deploy.rego`, `iac_state.rego`). Không một policy hay manifest nào được chứa `*`.
7. **P7 (Không lưu Secret thô):** `packages/scrubber` kết hợp hơn 30 mẫu Regex chuyên biệt (JWT, AWS Key, PEM Private Key, Bearer Token, URL credentials, K8s Secret...) và bộ lọc Shannon Entropy.
8. **P8 (Audit Log bất biến):** Chuỗi băm liên kết `SHA256(prev_hash | canonical_json)` kèm trigger PostgreSQL chặn sửa/xóa; kiểm tra tức thời qua `GET /api/audit/verify`.
9. **P9 (Model cấu hình động):** Thay đổi nhà cung cấp và tên model hoàn toàn qua biến môi trường `LLM_PROVIDERS` mà không cần sửa code.
10. **P10 (Kiểm thử toàn diện):** Đầy đủ kiểm thử dương và âm cho mọi rào chắn bảo mật (`909` Python tests + `66` OPA Rego tests + `22` Web tests).

---

## 3. Chi Tiết Tính Năng Theo Từng Phân Hệ (Giai Đoạn 1 → 7 & R1 → R4)

### 3.1. Giai Đoạn 1 — Nền Tảng Cốt Lõi & Rào Chắn Bảo Mật
- **Đăng nhập SSO (OIDC PKCE S256) & Phân quyền RBAC (`apps/api/app/auth.py`):** Tích hợp Keycloak OIDC, xác thực chữ ký JWT qua JWKS và ánh xạ 4 cấp vai trò: `viewer < operator < approver < admin`.
- **Audit Log chuỗi Hash (`apps/api/app/audit.py`):** Ghi nhận mọi thao tác đọc/ghi quan trọng, hỗ trợ lọc trước khi phân trang, xuất báo cáo JSON và xác minh toàn vẹn chuỗi hash (`verify_chain`).
- **Bộ lọc bí mật (`packages/scrubber`):** Tự động thay thế mọi chuỗi nhạy cảm bằng `***REDACTED***` trước khi lưu DB hoặc gửi tới LLM.
- **Schema hành động K8s (`packages/actions-schema`):** Định nghĩa chặt chẽ 4 loại hành động (`patch_resource`, `rollout_restart`, `scale`, `rollout_undo`) và hàm dựng lệnh `build_argv()`.
- **Động cơ phê duyệt (`apps/api/app/approvals.py`):** Hỗ trợ cả phê duyệt hành động K8s (`create` / `consume`) và phê duyệt gắn payload tùy chỉnh (`create_bound` / `consume_bound` dùng cho GitOps PR, Cloud Plan Apply, mở rộng quyền IAM).
- **LLM Gateway đa nhà cung cấp (`apps/api/app/llm.py`):** Hỗ trợ `anthropic`, `openai` và `groq` (tương thích OpenAI API), tự động fallback khi lỗi mạng/5xx, giới hạn ngân sách ngày (`LLM_DAILY_BUDGET_USD`) và ghi nhận chi phí từng lệnh gọi.

### 3.2. Giai Đoạn 2 — Phân Hệ Kubernetes AIOps
- **Quản lý đa Cluster & Khám phá Workload (`apps/api/app/clusters.py`, `explorer.py`, `ownership.py`, `revisions.py`):**
  - Kết nối nhiều cluster qua HTTPS với CA riêng và Projected ServiceAccount Token ngắn hạn tự xoay vòng.
  - Khám phá `Deployment`, `StatefulSet`, `DaemonSet`, ánh xạ cây quan hệ Controller → ReplicaSet → Pod theo `UID` và lịch sử revision.
- **Thu thập sự cố & Gom ngữ cảnh (`apps/api/app/incidents.py`, `watchdog.py`):**
  - Phát hiện 6 tín hiệu lỗi (`CrashLoopBackOff`, `OOMKilled`, `ImagePullBackOff`, `Evicted`, `CreateContainerConfigError`, `FailedScheduling`), thu thập Pod manifest, Events, Container Logs (hiện tại & `previous`), Prometheus Metrics và dấu vết GitOps (`ArgoCD` / `Flux`).
  - Tự động gộp sự cố trùng theo `fingerprint` bất biến, quản lý vòng đời quan sát (`observed`, `recovered`, `stale`, `unknown`) và giới hạn kích thước bằng chứng (`≤ 45 KB` đã scrub).
- **AI RCA Graph Agent (`RCAGraphAgent` trong `apps/api/app/incidents.py`):**
  - Thực thi tuần tự 5 nút trạng thái: `prepare_context` → `invoke_gateway` → `validate_schema` → `verify_workload_scope` → `apply_safeguards`.
  - Chặn đề xuất hành động sang workload khác hoặc namespace khác; tự động lược bỏ action đối với sự cố `OOMKilled` nếu thiếu chuỗi số liệu bộ nhớ để tránh vá mù.
- **Hỏi đáp điều tra sự cố chỉ đọc (`POST /api/incidents/{incident_id}/ask`):**
  - Cho phép `viewer` và `operator` đặt câu hỏi tự nhiên về sự cố; bắt buộc AI chỉ trích dẫn các khóa bằng chứng thực sự có mặt (`pod`, `events`, `logs`, `metrics`, `owner`, `gitops`).
- **Xem trước tác động, Thực thi Hot-fix & Watchdog 180s (`apps/api/app/execution.py`):**
  - Chạy `kubectl diff` và `--dry-run=server`, khóa cứng `UID`, `resourceVersion` và `spec` hash vào bản ghi Approval.
  - Chặn hot-fix trực tiếp nếu phát hiện workload được quản lý bởi ArgoCD/Flux (`gitops_requires_pr`).
  - Sau khi thực thi forward thành công, Watchdog theo dõi sức khỏe rollout và tỷ lệ lỗi/độ trễ từ Prometheus trong 180 giây; nếu suy giảm sẽ tự động kích hoạt approval hoàn tác (`inverse`).

### 3.3. Giai Đoạn 3 — GitOps PR/MR, Runbook Memory, Post-Mortem & ChatOps
- **GitOps PR/MR (`apps/api/app/gitops.py`, `routes_gitops.py`):**
  - Hỗ trợ cả **GitHub Pull Request** (`GitHub` adapter) và **GitLab Merge Request** (`GitLab` REST API v4 adapter).
  - Hỗ trợ vá manifest Deployment định dạng **JSON**, **YAML** (giữ nguyên comment thông qua `ruamel.yaml`, khóa SHA-256 của tệp gốc và tệp đích) và **Helm `values.yaml` / `values.yml`** (`replicaCount` & `resources`).
  - Luôn tạo nhánh mới (`codex/aiops-<approval_id>`), đính kèm tóm tắt RCA đã lọc bí mật và liên kết sự cố; không bao giờ ghi thẳng vào `base_branch`.
- **Runbook Memory trên PostgreSQL + pgvector (`apps/api/app/runbooks.py`, `routes_runbooks.py`):**
  - Chỉ lưu phương án khi có sự đồng ý của Admin qua Approval riêng, sau khi hot-fix thành công và Watchdog xác nhận `healthy`.
  - Khóa chặt theo `workload UID` và `image digest` bất biến; lần sau chỉ hiển thị dưới dạng **gợi ý** kèm thống kê số lần thành công/thất bại và yêu cầu tạo preview + approval mới.
- **Post-Mortem Generator (`apps/api/app/routes_postmortem.py`):**
  - Xuất báo cáo Markdown đầy đủ gồm Timeline, nguyên nhân gốc, bằng chứng, lịch sử phê duyệt/thực thi, MTTR và danh sách kiểm tra phòng ngừa.
- **Durable Notification Outbox, Alertmanager Webhook & Duyệt tương tác ChatOps (`apps/api/app/outbox.py`, `notifications.py`, `routes_integrations.py`):**
  - Hàng đợi thông báo bền vững trên PostgreSQL (`FOR UPDATE SKIP LOCKED`) hỗ trợ **Slack**, **Microsoft Teams Workflows (Adaptive Card)**, **Telegram** và **SMTP Email**.
  - Nhận cảnh báo trực tiếp từ **Alertmanager** (`POST /api/integrations/alertmanager/webhook` với `X-Alertmanager-Secret`) và nhận quyết định duyệt/từ chối tương tác từ **Slack/Teams** (`POST /api/integrations/chatops/decision` ký HMAC-SHA256 `X-ChatOps-Signature`).

### 3.4. Giai Đoạn 4 & 5 — Multi-Cloud ChatOps IaC & Triển Khai Đám Mây
- **Catalog 6 bộ Template đa đám mây (`templates/{aws,azure,gcp}/{private-network,vpc-app-db}`):**
  - Mỗi template gồm `main.tf`, `variables.tf`, `outputs.tf` và `manifest.yaml` (khai báo phiên bản, tham số mặc định, danh sách `resource_types` và danh sách quyền IAM tối thiểu không chứa `*`).
  - Kiểm tra tham số nghiêm ngặt (`iac_catalog.py`): chặn CIDR công cộng (chỉ cho phép RFC1918 `/16`–`/28` đúng địa chỉ mạng), chặn biểu thức nội suy `${...}`, chặn dấu `..` và ký tự đặc biệt.
- **Sinh Scoped IAM Role (`apps/api/app/iac_roles.py`, `packages/policies/iac_role.rego`):**
  - Sinh chính sách IAM/RBAC riêng biệt cho từng tổ hợp `(tenant, environment, project, provider, template)` trên AWS, Azure và GCP.
- **Vòng lặp tự sửa 3–5 vòng (`POST /api/iac/templates/{provider}/{slug}/validate-loop`) & Dự phóng Infracost (`POST /api/iac/templates/{provider}/{slug}/estimate`):**
  - Kiểm tra cấu hình, quét Checkov + OPA và gọi LLM Gateway để tự sửa tham số tối đa 3–5 vòng; cấm tuyệt đối các chỉ thị bỏ qua kiểm tra (`# checkov:skip=`, `# tfsec:ignore`, `# nosec`).
  - Tính toán chi phí USD/tháng theo từng loại tài nguyên và đối chiếu hạn mức ngân sách dự án (`iac_budget.rego`, `iac_deploy.rego`).
- **Triển khai Cloud (`apps/api/app/routes_iac_cloud.py`):**
  - Xin mở rộng quyền IAM riêng (`POST /api/iac/templates/{provider}/{slug}/permission-requests`).
  - **Trình Sinh Mã Tự Động Terraform & AWS CloudFormation (`POST /api/iac/generate` & `POST /api/iac/generate/export`):** Khi người dùng nhập yêu cầu hạ tầng bằng ngôn ngữ tự nhiên (ví dụ: *"Tạo stack payment-prod CIDR 10.60.0.0/16 tại ap-southeast-1 gồm VPC riêng, EC2 t3.medium, RDS PostgreSQL Multi-AZ và S3 bucket mã hóa"*), hệ thống tự động tổng hợp trực tiếp toàn bộ bộ file `main.tf`, `variables.tf`, `outputs.tf`, `terraform.tfvars.json`, `manifest.yaml`, `scoped-iam-role.json` (cho **Terraform HCL** trên AWS/Azure/GCP) hoặc `template.yaml`, `parameters.json`, `manifest.yaml`, `scoped-iam-role.json` (cho **AWS CloudFormation YAML**), quét bảo mật phía máy chủ (Checkov / `cfn-nag` + OPA, cấm comment bỏ qua check), tính toán chi phí Infracost và nạp thẳng lên **Monaco Editor** để chỉnh sửa & tải gói `.zip`.
  - Cấp Credentials liên kết tạm thời (`POST /api/iac/cloud/credentials`, TTL 60–900 giây).
  - Tạo Plan & khóa đồng thời `plan_sha256` + `plan_binary_sha256` vào Approval bắt buộc quyền Admin (`POST /api/iac/cloud/plans`, từ chối lưu dữ liệu nhạy cảm `422 sensitive_binding_rejected`) → Admin Duyệt → Admin Thực thi Apply (`POST /api/iac/cloud/plans/{approval_id}/apply`), chặn mọi hành vi sửa đổi plan sau khi duyệt (`409 iac_plan_tampered`).
  - Xuất bản template có chữ ký SHA-256 kèm quét bảo mật phía server (`POST /api/iac/templates/publish`) và kiểm tra Drift / TTL môi trường (`POST /api/iac/cloud/drift-check`).

### 3.5. Giai Đoạn 6 & 7 — Vận Hành Đa Cluster/Tenant, Quan Sát, Helm HA & Kiểm Thử Chaos
- **Vận hành & Quan sát (`apps/api/app/routes_ops.py`):**
  - `POST /api/ops/clusters/manifest`: Sinh manifest `ServiceAccount`, `Role`, `RoleBinding` quyền tối thiểu theo từng cluster/namespace.
  - `POST /api/ops/ai-eval` & `GET /api/ops/reject-feedback`: Chạy bộ chấm điểm chất lượng AI tự động trên toàn bộ catalog và thu thập phản hồi từ các quyết định `Reject` đã lọc bí mật.
  - `GET /api/ops/telemetry` & `GET /metrics`: Xuất chỉ số OpenTelemetry / Prometheus và trạng thái cảnh báo của Watchdog, Sandbox, OPA.
  - `GET /api/ops/tenants/{tenant_id}/scope`: Kiểm tra ranh giới cô lập đa tenant (DB partition key, S3 state prefix, IAM role prefix, webhook route).
  - `POST /api/ops/chaos/simulate`: Giả lập đồng thời cả 6 tín hiệu lỗi K8s trong phạm vi cô lập và đo thời gian phục hồi trung bình (MTTR).

---

## 4. Danh Mục Cấu Hình & Biến Môi Trường Đầy Đủ

Dưới đây là toàn bộ các biến môi trường của `apps/api` (`apps/api/app/config.py`) và `apps/web`:

### 4.1. Cơ Sở Dữ Liệu, Cache, Chính Sách & Định Danh SSO
| Biến môi trường | Mặc định (Dev) | Mô tả chi tiết |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql://aiops:aiops_dev_only@localhost:5432/aiops` | Chuỗi kết nối PostgreSQL 16 (có cài đặt extension `vector` cho Runbook Memory). |
| `REDIS_URL` | `redis://localhost:6379/0` | Chuỗi kết nối Redis phục vụ kiểm tra readiness và điều phối. |
| `OPA_URL` | `http://localhost:8181` | Địa chỉ máy chủ Open Policy Agent. |
| `OIDC_ISSUER` | `http://localhost:8080/realms/aiops` | URL Issuer của Keycloak realm (giá trị trường `iss` trong JWT). |
| `OIDC_JWKS_URL` | `{OIDC_ISSUER}/protocol/openid-connect/certs` | Đường dẫn nội bộ để API tải khóa công khai JWKS xác thực JWT. |
| `OIDC_AUDIENCE` | `aiops-web` | Giá trị `aud` / `azp` hợp lệ trong JWT. |
| `PUBLIC_URL` | `https://aiops.linuxunity.com` | Địa chỉ HTTPS công khai của nền tảng (bắt buộc dùng `https://` để kích hoạt GitOps PR). |
| `CORS_ORIGINS` | `http://localhost:3000` | Danh sách origin được phép gọi API (phân tách bằng dấu phẩy). |

### 4.2. Cấu Hình AI / LLM Gateway
| Biến môi trường | Mặc định | Mô tả chi tiết |
| :--- | :--- | :--- |
| `LLM_PROVIDERS` | `[]` | Chuỗi JSON cấu hình danh sách nhà cung cấp theo thứ tự ưu tiên fallback. Ví dụ:<br/>`[{"provider":"groq","model":"openai/gpt-oss-120b","api_key_env":"GROQ_API_KEY","input_usd_per_mtok":0.15,"output_usd_per_mtok":0.60}]` |
| `LLM_DAILY_BUDGET_USD` | `5.0` | Hạn mức chi phí LLM tối đa mỗi ngày UTC (USD). Vượt ngưỡng sẽ tự động chặn gọi mới. |
| `GROQ_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | *(Trống)* | Khóa API tương ứng với trường `api_key_env` khai báo trong `LLM_PROVIDERS`. |

### 4.3. Cấu Hình Kubernetes Clusters, Runbook Memory & Collector
| Biến môi trường | Mặc định | Mô tả chi tiết |
| :--- | :--- | :--- |
| `K8S_CLUSTERS` | `[]` | Chuỗi JSON khai báo danh sách cluster mục tiêu (`id`, `display_name`, `environment`, `server`, `ca_file`, `token_file`, `namespaces`, `subjects`, `prometheus_url`, ...). |
| `RUNBOOK_MEMORY_ENABLED` | `false` (`true` trên VPS) | Bật phân hệ Runbook Memory sử dụng PostgreSQL + `pgvector`. |
| `NOTIFICATION_OUTBOX_ENABLED` | `false` (`true` trên VPS) | Bật hàng đợi thông báo bền vững (Durable Outbox) trong PostgreSQL. |

### 4.4. Cấu Hình GitOps, ChatOps, Alertmanager & Thông Báo
| Biến môi trường | Mặc định | Mô tả chi tiết |
| :--- | :--- | :--- |
| `GITOPS_REPOSITORY` | `""` | Tên kho nguồn GitOps theo định dạng `owner/repo` (GitHub) hoặc `group/project` (GitLab). |
| `GITOPS_TOKEN_ENV` | `"GITHUB_APP_TOKEN"` | Tên biến môi trường chứa token xác thực GitHub/GitLab. |
| `GITOPS_TARGETS` | `"[]"` | Chuỗi JSON danh sách các workload và đường dẫn file manifest/values.yaml được phép mở PR. |
| `ALERTMANAGER_WEBHOOK_SECRET` | *(Trống, cần ≥ 16 ký tự)* | Khóa bí mật kiểm tra header `X-Alertmanager-Secret` tại `/api/integrations/alertmanager/webhook`. |
| `CHATOPS_SIGNING_SECRET` | *(Trống, cần ≥ 16 ký tự)* | Khóa bí mật ký HMAC-SHA256 cho header `X-ChatOps-Signature` tại `/api/integrations/chatops/decision`. |
| `SLACK_WEBHOOK_URL` / `TEAMS_WEBHOOK_URL` | `""` | Webhook Incoming của Slack hoặc Microsoft Teams Workflows. |
| `TELEGRAM_ENABLED` / `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | `false` / `""` | Cấu hình gửi cảnh báo qua Telegram Bot. |

### 4.5. Cấu Hình AWS FinOps (Billing View & STS Workload Identity)
| Biến môi trường | Mặc định | Mô tả chi tiết |
| :--- | :--- | :--- |
| `AWS_FINOPS_ENABLED` | `false` | Bật phân hệ đọc chi phí từ AWS Cost Explorer qua Billing View. |
| `AWS_FINOPS_VIEWS` | `"[]"` | Chuỗi JSON khai báo danh sách Billing View (`id`, `name`, `billing_view_arn`, `role_arn`, `subjects`, ...). |
| `AWS_WEB_IDENTITY_TOKEN_FILE` | `"/var/run/secrets/aws-finops/token"` | Đường dẫn projected service account token dùng cho `AssumeRoleWithWebIdentity`. |
| `AWS_FINOPS_DAILY_CALL_LIMIT` | `10` | Hạn mức số lần gọi AWS Cost Explorer tối đa mỗi ngày UTC trên toàn hệ thống. |

### 4.6. Biến Môi Trường Frontend (`apps/web` — Build Args)
- `NEXT_PUBLIC_API_URL`: Địa chỉ API công khai (ví dụ `https://aiops.linuxunity.com`).
- `NEXT_PUBLIC_KEYCLOAK_URL`: Địa chỉ Keycloak công khai (ví dụ `https://aiops.linuxunity.com/auth`).
- `NEXT_PUBLIC_KEYCLOAK_REALM`: Tên realm (`aiops`).
- `NEXT_PUBLIC_KEYCLOAK_CLIENT_ID`: Client ID công khai dùng PKCE (`aiops-web`).

---

## 5. Hướng Dẫn Triển Khai Theo 3 Mô Hình (Docker Compose / VPS Minikube / Helm HA)

### 5.1. Mô Hình A — Triển Khai Nhanh Bằng Docker Compose (Local / Dev / Lab)
1. Sao chép file cấu hình mẫu:
   ```bash
   cp .env.example .env
   ```
2. Khởi chạy toàn bộ stack (hoặc dùng `make personal-up` nếu chỉ cần các dịch vụ lõi):
   ```bash
   docker compose up --build -d
   ```
3. Kiểm tra trạng thái sẵn sàng:
   ```bash
   curl -s http://localhost:8000/ready
   ```

### 5.2. Mô Hình B — Triển Khai Thực Tế Trên VPS Với Minikube + Caddy HTTPS (`https://aiops.linuxunity.com`)
Đây là mô hình đang vận hành trực tiếp trên VPS `103.110.85.93` (Ubuntu 24.04 LTS, K8s `v1.37.0` trên Minikube profile `minikube`, namespace `aiops`):

1. **Cấu trúc định tuyến Reverse Proxy (Caddy `/etc/caddy/Caddyfile`):**
   - `/api/*` và `/health`, `/ready`, `/metrics` → chuyển tiếp tới NodePort của `aiops-api` (`192.168.49.2:31800`).
   - `/auth/*` → chuyển tiếp tới NodePort của `aiops-keycloak` (`192.168.49.2:31808`).
   - `/*` → chuyển tiếp tới NodePort của `aiops-web` (`192.168.49.2:31300`).
2. **Quy trình Build & Rollout bản cập nhật mới trên VPS:**
   ```bash
   cd /home/aiops-platform

   # 1. Sao lưu cơ sở dữ liệu trước khi rollout
   runuser -u k8s -- kubectl --context minikube -n aiops exec deploy/aiops-postgres -- \
     sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > /opt/aiops/backups/aiops-pre-rollout.dump

   # 2. Build image API và Web (Web tự động chạy 22 bài test đơn vị trong lúc build)
   TAG="phase16-handover-r1"
   docker build -t aiops-api:${TAG} -f apps/api/Dockerfile .
   docker build \
     --build-arg NEXT_PUBLIC_API_URL=https://aiops.linuxunity.com \
     --build-arg NEXT_PUBLIC_KEYCLOAK_URL=https://aiops.linuxunity.com/auth \
     --build-arg NEXT_PUBLIC_KEYCLOAK_REALM=aiops \
     --build-arg NEXT_PUBLIC_KEYCLOAK_CLIENT_ID=aiops-web \
     -t aiops-web:${TAG} -f apps/web/Dockerfile apps/web

   # 3. Nạp image vào Minikube và cập nhật Deployment
   docker save aiops-api:${TAG} | runuser -u k8s -- minikube -p minikube image load -
   docker save aiops-web:${TAG} | runuser -u k8s -- minikube -p minikube image load -

   runuser -u k8s -- kubectl --context minikube -n aiops set image deploy/aiops-api "*=aiops-api:${TAG}"
   runuser -u k8s -- kubectl --context minikube -n aiops set image deploy/aiops-collector "*=aiops-api:${TAG}"
   runuser -u k8s -- kubectl --context minikube -n aiops set image deploy/aiops-web "*=aiops-web:${TAG}"

   # 4. Theo dõi trạng thái rollout
   runuser -u k8s -- kubectl --context minikube -n aiops rollout status \
     deploy/aiops-api deploy/aiops-collector deploy/aiops-web --timeout=180s
   ```

### 5.3. Mô Hình C — Triển Khai High-Availability Bằng Helm Chart (`deploy/helm/aiops-platform`)
Dành cho cụm Kubernetes multi-node trong môi trường doanh nghiệp:
```bash
helm upgrade --install aiops-platform ./deploy/helm/aiops-platform \
  --namespace aiops --create-namespace \
  --set api.replicas=2 \
  --set web.replicas=2 \
  --set postgres.replicas=2 \
  --set vault.replicas=3 \
  --set backup.schedule="0 2 * * *"
```
Chart tự động khởi tạo:
- `Deployment` đa bản sao cho `aiops-api` kèm readiness/liveness probe và `PodDisruptionBudget` (`minAvailable: 1`).
- `StatefulSet` cho PostgreSQL 16 + `pgvector` (`aiops-postgres-ha`) và HashiCorp Vault (`aiops-vault-ha`).
- `CronJob` (`aiops-ha-backup`) tự động kết xuất bản sao lưu `pg_dump -Fc` hàng ngày.

---

## 6. Hướng Dẫn Cấu Hình Tích Hợp (K8s Cluster, LLM, GitOps, ChatOps, Cloud & FinOps)

### 6.1. Kết Nối Cụm Kubernetes Mới Với Quyền Tối Thiểu (Mục 6.1)
1. Gọi API sinh manifest RBAC quyền tối thiểu cho cluster và namespace cần giám sát:
   ```bash
   curl -X POST https://aiops.linuxunity.com/api/ops/clusters/manifest \
     -H "Authorization: Bearer <OPERATOR_OR_ADMIN_JWT>" \
     -H "Content-Type: application/json" \
     -d '{"cluster": "prod-eks", "namespace": "payments", "service_account": "aiops-collector"}'
   ```
2. Áp dụng (`kubectl apply -f`) danh sách `ServiceAccount`, `Role`, `RoleBinding` trả về lên cụm mục tiêu (manifest này chỉ cấp quyền đọc `pods`, `pods/log`, `events`, `services`, `endpoints`, `nodes` và quyền `deployments`/`statefulsets`/`daemonsets`, hoàn toàn không có quyền trên `secrets`, `namespaces`, `persistentvolumes`).
3. Thêm cấu hình cluster vào biến môi trường `K8S_CLUSTERS` (chi tiết trong [`docs/CONNECT-NEW-K8S-CLUSTER.md`](CONNECT-NEW-K8S-CLUSTER.md)).

### 6.2. Cấu Hình Alertmanager Webhook & Duyệt Tương Tác Slack/Teams (Mục 3.4)
- **Trên Alertmanager (`alertmanager.yml`):**
  ```yaml
  receivers:
    - name: 'aiops-webhook'
      webhook_configs:
        - url: 'https://aiops.linuxunity.com/api/integrations/alertmanager/webhook'
          send_resolved: true
          http_config:
            headers:
              X-Alertmanager-Secret: '<ALERTMANAGER_WEBHOOK_SECRET>'
  ```
- **Trên Gateway ChatOps (Slack / Microsoft Teams):**
  Khi người duyệt bấm nút Approve/Reject trên tin nhắn tương tác, bot gửi request tới `POST /api/integrations/chatops/decision` kèm header `X-ChatOps-Signature: sha256=<HMAC_HEX>` được tính bằng khóa `CHATOPS_SIGNING_SECRET` trên toàn bộ raw body.

### 6.3. Sinh Scoped IAM Role & Kiểm Định Plan Terraform Đa Đám Mây (Mục 4.2, 4.6, 5.3)
- **Sinh chính sách IAM/RBAC theo từng Template qua CLI hoặc API:**
  ```bash
  python3 scripts/render_iac_role.py \
    --provider aws --slug vpc-app-db \
    --tenant team-a --environment dev --project core-app --name aiops-aws-stack \
    --account 111122223333 --region ap-southeast-1
  ```
- **Kiểm định file Plan nhị phân bằng OPA + Checkov + Infracost trước khi Apply:**
  ```bash
  python3 scripts/verify_iac_plan.py \
    --plan-bin /path/to/tfplan.binary \
    --expected-sha256 <SHA256_FROM_APPROVAL> \
    --budget-cents 50000
  ```

---

## 7. Quy Trình Vận Hành Day-2, Sao Lưu / Khôi Phục & Kiểm Định

### 7.1. Kiểm Tra Toàn Vẹn Chuỗi Hash Audit Log
Thực hiện định kỳ hoặc sau mỗi đợt thay đổi hạ tầng:
```bash
runuser -u k8s -- kubectl --context minikube -n aiops exec deploy/aiops-api -- \
  python -c 'from app.deps import get_audit_service; print(get_audit_service().verify())'
```
Kết quả chuẩn: `VerifyResult(ok=True, checked=..., bad_seq=None, reason=None)`.

### 7.2. Diễn Tập Khôi Phục PostgreSQL & Vault Raft (Mục 7.4)
- **Khôi phục PostgreSQL vào container cô lập để kiểm tra:**
  ```bash
  docker run -d --name pg-restore-drill -e POSTGRES_USER=aiops -e POSTGRES_PASSWORD=aiops -e POSTGRES_DB=aiops_restore pgvector/pgvector:pg16
  docker exec -i pg-restore-drill pg_restore -U aiops -d aiops_restore < /opt/aiops/backups/aiops-pre-rollout.dump
  docker rm -f pg-restore-drill
  ```
- **Diễn tập khôi phục Vault Raft Snapshot:**
  ```bash
  bash scripts/vault_restore_drill.sh
  ```

### 7.3. Chạy Bộ Đánh Giá Chất Lượng AI (`ai-eval`) & Diễn Tập Chaos (`chaos/simulate`)
- **Chấm điểm tự động chất lượng AI & toàn bộ Catalog IaC (Mục 6.3):**
  ```bash
  curl -X POST https://aiops.linuxunity.com/api/ops/ai-eval \
    -H "Authorization: Bearer <OPERATOR_JWT>"
  ```
- **Chạy diễn tập Chaos 6 tín hiệu lỗi K8s và đo MTTR (Mục 7.1):**
  ```bash
  curl -X POST https://aiops.linuxunity.com/api/ops/chaos/simulate \
    -H "Authorization: Bearer <OPERATOR_JWT>" \
    -H "Content-Type: application/json" \
    -d '{"cluster": "staging-chaos", "namespace": "chaos-lab"}'
  ```
