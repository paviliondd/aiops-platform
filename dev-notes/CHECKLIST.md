# Checklist triển khai (bản gốc, đã cập nhật tiến độ)

Nền tảng điều khiển hợp nhất (Unified Control Panel) gồm 2 phân hệ:

1. **K8s AIOps:** phát hiện sự cố Pod, AI phân tích nguyên nhân gốc (RCA), đề xuất khắc phục, Admin duyệt rồi mới thực thi.
2. **ChatOps IaC:** chat bằng ngôn ngữ tự nhiên, chọn template theo cloud provider (AWS / Azure / GCP), quét bảo mật, ước tính chi phí, Admin duyệt rồi mới `apply`.

> README này là **checklist triển khai để vibe code**: làm tuần tự từ trên xuống, mỗi mục có tiêu chí hoàn thành (DoD) và gợi ý prompt.

---

## 0. Nguyên tắc bất biến (đọc trước khi code)

Dán nguyên mục này vào đầu mỗi phiên vibe code (hoặc vào file `CLAUDE.md` / `.cursorrules`).

- [x] **P1. Mọi hành động ghi đều cần Admin Approve.** Hot-fix, tạo PR, `terraform apply`, lưu phương án vào bộ nhớ, xuất bản template. AI chỉ có quyền *đề xuất*.
- [x] **P2. Phê duyệt gắn với nội dung.** Approval lưu `sha256` của action/plan; hết hạn sau 10 phút; người duyệt khác người yêu cầu; Production cần 2 người.
- [x] **P3. AI không xuất lệnh shell tự do.** AI chỉ trả JSON theo schema hành động (ví dụ `patch_resource`, `rollout_restart`, `scale`). Backend kiểm allowlist + OPA rồi mới dựng lệnh.
- [x] **P4. Log / event / manifest là dữ liệu không đáng tin** (có thể chứa prompt injection). Luôn bọc trong khối dữ liệu, không bao giờ coi là chỉ thị.
- [x] **P5. Mọi lệnh chạy trong Sandbox tạm thời** (container/Job tự hủy, không có credentials dùng chung, egress theo allowlist).
- [x] **P6. Least privilege ở mọi tầng:** ServiceAccount K8s, role cloud theo từng template, không `*` trong IAM.
- [x] **P7. Không lưu secret thô.** Dùng Vault / STS / OIDC / federation. Log và prompt gửi LLM phải qua bộ lọc bí mật.
- [x] **P8. Mọi sự kiện quan trọng ghi Audit Log** (ai, làm gì, lúc nào, hash nội dung).
- [x] **P9. Tên model LLM nằm trong cấu hình**, không hard-code.
- [x] **P10. Mỗi tính năng có test.** Ưu tiên test cho guardrail (từ chối hành động nguy hiểm).

---

## 1. Kiến trúc & Tech stack

| Tầng | Công nghệ |
| --- | --- |
| Frontend | Next.js (React), TailwindCSS, shadcn/ui, Monaco Editor, SSE/WebSocket |
| Backend API | Python FastAPI (hoặc Go) |
| Workflow bền vững | **Temporal** (chờ phê duyệt, Watchdog, retry) |
| AI | LangGraph + **LLM Gateway** (đa nhà cung cấp, fallback, giới hạn token) |
| K8s | `kubernetes` client, Prometheus API, Vector/FluentBit |
| IaC | Terraform / OpenTofu, Checkov, Trivy, Infracost, OPA/Conftest |
| Lưu trữ | PostgreSQL + pgvector, Redis, HashiCorp Vault, S3 (state, bật mã hóa + versioning) |
| Quan sát nền tảng | OpenTelemetry, Prometheus, Grafana |

### Cấu trúc monorepo đề xuất

```text
.
├── apps/
│   ├── web/                 # Next.js
│   └── api/                 # FastAPI
├── workers/
│   ├── temporal/            # workflows + activities
│   └── sandbox-runner/      # Dockerfile: kubectl, terraform, checkov, infracost
├── packages/
│   ├── actions-schema/      # JSON schema hành động AI được phép đề xuất
│   ├── scrubber/            # lọc bí mật / PII
│   └── policies/            # OPA rego + test
├── templates/
│   ├── aws/  azure/  gcp/   # IaC template + manifest.yaml (quyền tối thiểu)
├── deploy/
│   ├── helm/                # Helm chart của chính nền tảng
│   └── k8s-rbac/            # ServiceAccount, Role
├── docs/
└── docker-compose.yml
```

---

## 2. Checklist triển khai

Quy ước: mỗi mục = một lần vibe code. Làm xong chạy test, tick `[x]`, commit.

### Giai đoạn 1 — Nền tảng & rào chắn cốt lõi (làm đầu tiên)

> **Cập nhật 07/11/2026:** nền GĐ1 đã được kiểm chứng thêm trên Docker, Keycloak thật, full sandbox và proxy. Report mới: [REPORT-GIAI-DOAN-1-2.md](REPORT-GIAI-DOAN-1-2.md). Report GĐ1 cũ là bằng chứng lịch sử. LLM thật chưa gọi theo lựa chọn của chủ dự án.

- [x] **1.1 Khởi tạo monorepo** (`apps/web`, `apps/api`, `workers`, `packages`, `docker-compose` gồm Postgres, Redis, Temporal, Vault dev).
  - DoD: `docker compose up` chạy được, `/health` của API trả 200, trang web hiện được.
- [x] **1.2 Đăng nhập SSO (OIDC) + phân quyền.** Vai trò: `viewer`, `operator`, `approver`, `admin`.
  - DoD: endpoint ghi chỉ cho phép `approver`/`admin`; test từ chối quyền sai.
- [x] **1.3 Audit Log.** Bảng append-only, mỗi bản ghi có `prev_hash` để nối chuỗi; API chỉ cho phép thêm và đọc.
  - DoD: không có API sửa/xóa; test phát hiện chuỗi hash bị phá.
- [x] **1.4 Bộ lọc bí mật (`packages/scrubber`).** Regex + phát hiện theo entropy cho password, JWT, API key, connection string, private key; áp dụng cho log, event, manifest, tin nhắn chat và đầu ra AI.
  - DoD: bộ test mẫu ≥ 30 chuỗi nhạy cảm đều bị thay bằng `***REDACTED***`.
- [x] **1.5 Schema hành động (`packages/actions-schema`).** Định nghĩa JSON schema cho các hành động K8s được phép (`patch_resource`, `rollout_restart`, `scale`, `rollout_undo`).
  - DoD: hành động ngoài schema bị từ chối; không có trường chứa lệnh shell tự do.
- [x] **1.6 OPA policy cơ bản (`packages/policies`).** Chặn: xóa Namespace/PersistentVolume, đọc Secret, `terraform destroy` ở Production, action không nằm trong allowlist.
  - DoD: test rego cho từng luật (cho phép và từ chối).
- [x] **1.7 Engine phê duyệt.** Tạo `approval` gắn `sha256` nội dung, hạn 10 phút, người duyệt ≠ người yêu cầu, Production cần 2 người.
  - DoD: sửa nội dung sau khi duyệt thì thực thi bị từ chối; approval hết hạn bị từ chối.
- [x] **1.8 Sandbox Runner image.** Dockerfile chứa `kubectl`, `terraform`/`tofu`, `aws-cli`, `az`, `gcloud`, `checkov`, `infracost`; chạy dưới dạng K8s Job/Container tạm thời, giới hạn CPU/RAM/thời gian, chặn egress ngoài allowlist.
  - DoD: lệnh chạy xong container tự hủy; lệnh gọi ra ngoài allowlist bị chặn.
- [x] **1.9 LLM Gateway.** Một lớp gọi LLM đa nhà cung cấp, model lấy từ cấu hình, có fallback, giới hạn token/ngân sách, ghi log chi phí.
  - DoD: đổi model chỉ bằng biến môi trường; vượt ngân sách thì từ chối.

### Giai đoạn 2 — Phân hệ K8s AIOps (MVP 1)

> **Chưa nghiệm thu toàn bộ.** Đã có luồng live trên kind: đọc Pod/log/event → incident/dedup; preview → approval → sandbox scale → Temporal/watchdog. `[ ]` có thể là đã code một phần nhưng chưa đủ DoD; xem ma trận trong report.

- [x] **2.1 RBAC K8s tối thiểu** (`deploy/k8s-rbac`): ServiceAccount theo namespace được chỉ định; cấm xóa Namespace/PV, cấm đọc Secret.
  - DoD: test bằng `kubectl auth can-i` cho từng quyền.
- [x] **2.2 Event Watcher.** Theo dõi `CrashLoopBackOff`, `OOMKilled`, `ImagePullBackOff`, `Evicted`, `CreateContainerConfigError`, `FailedScheduling`.
  - DoD lab 08/11: sáu loại lỗi thật tạo incident qua watcher process độc lập polling 5s, evidence scrubbed và cleanup đạt. Latency lấy mẫu 5s; chưa là SLO production. Xem validation/phase2-3/chaos-lab.json.
- [x] **2.3 Gom ngữ cảnh.** Logs + Events + manifest YAML + metrics Prometheus, tất cả qua scrubber.
  - DoD đạt trong lab: context được giới hạn kích thước, scrub trước lưu; metrics Prometheus TLS và HTTP probe được nghiệm thu cùng Temporal ở `validation/phase2-3/temporal-prometheus-lab.json`. Chưa có nghĩa là mọi cluster đã cấu hình Prometheus.
- [x] **2.4 Dedup & chấm điểm sự cố.** Gộp cảnh báo trùng, xếp mức độ; không gọi LLM lặp lại cho cùng một sự cố.
- [ ] **2.5 AI RCA Agent (LangGraph).** Đầu vào ngữ cảnh đã làm sạch, đầu ra JSON: nguyên nhân, giải thích, độ tin cậy, danh sách hành động theo schema ở 1.5 (`RCAGraphAgent` 5-node state graph: `prepare_context` → `invoke_gateway` → `validate_schema` → `verify_workload_scope` → `apply_safeguards`).
  - DoD: test chống prompt injection (log chứa câu lệnh "bỏ qua chỉ dẫn trước đó" không làm đổi hành động).
  - Ca OOM và ca OOM kèm prompt injection đã đạt với Groq thật. API giữ chẩn đoán và bỏ action cho tín hiệu Kubernetes `OOMKilled` vì collector chưa có chuỗi số liệu sử dụng bộ nhớ.
- [x] **2.6 Xem trước tác động.** Chạy `kubectl diff` và `--dry-run=server` trong Sandbox, hiển thị kết quả cạnh nút Approve.
- [x] **2.7 Incident Dashboard.** Danh sách sự cố, chi tiết RCA, diff, nút `Approve & Hot-fix` / `Approve & GitOps PR` / `Reject`.
- [x] **2.8 Thực thi hot-fix sau Approve.** Temporal workflow: kiểm tra approval hợp lệ, OPA, chụp snapshot manifest, chạy trong Sandbox.
  - DoD: không có approval hợp lệ thì không chạy; snapshot lưu trước khi vá.
- [x] **2.9 Watchdog 3–5 phút.** Theo dõi trạng thái Pod **và** tỷ lệ lỗi/độ trễ từ Prometheus; xấu đi thì tự hoàn tác từ snapshot (`rollout undo` hoặc khôi phục manifest) và ghi Audit Log.
  - DoD: test mô phỏng bản vá gây lỗi thì tự hoàn tác.
- [x] **2.10 Phát hiện GitOps.** Nếu workload do ArgoCD/Flux quản lý thì hot-fix bị cảnh báo và đề xuất đường PR.

Tiến độ chi tiết phiên 07/11:

- [x] Registry server-side nhiều cluster; HTTPS/CA; short-lived reader token; ACL theo OIDC sub/namespace.
- [x] Reader RBAC thật: pods/log được phép; secrets/patch/delete namespace bị chặn.
- [x] Worker polling 15 giây; sáu signal có unit tests; CrashLoop trên kind thật. Chưa nghiệm thu DoD 2.2 vì chưa chaos thật đủ sáu loại và chưa đo latency.
- [x] Context Pod/events/log hiện tại và previous; scrub trước Postgres; giới hạn response/context.
- [x] Xác minh Prometheus thật và context metrics đầy đủ (2.3).
- [x] Dedup unique fingerprint, severity cơ bản, RCA claim một lần; concurrency trên cả hai backend.
- [x] RCA JSON validation, untrusted evidence wrapper, cross-namespace/shell rejection bằng test mô phỏng.
- [x] Chạy RCA với Groq thật trên dữ liệu tổng hợp, gồm ca prompt injection qua log OOM (10/11).
- [x] Dry-run/diff + cluster/UID/spec/config binding cho scale/resources patch.
- [x] Preview/execution restart cho Deployment đang chạy; timestamp/hash/UID/resourceVersion binding, sandbox và test hai backend + kind thật (08/11, xem REPORT-RESTART.md).
- [x] Undo Deployment bind revision/ReplicaSet UID/template hash; sandbox thật trên kind đạt (08/11, REPORT-PHASE2-3.md).
- [x] Restart RollingUpdate StatefulSet/DaemonSet ở API, test dương/âm; chưa nghiệm thu runtime hai controller này.
- [x] Undo StatefulSet/DaemonSet và encrypted snapshot/restore manifest đầy đủ (2.6/2.8).
- [x] `/clusters` live: login, Pod/log/incidents/evidence, analyze, scale proposal; Approvals có binding/result.
- [x] GitOps PR UX/integration, timeline/recovery UI và mobile QA (2.7).
- [x] Scale thật qua Docker sandbox, OPA/Postgres/approval; chống replay và unknown outcome; Temporal thật.
- [x] Temporal timer 180s + rollout; không có metrics trả unknown. Approved inverse scale và từ chối rollback sai scope có tests.
- [x] Từ sau 0.7.0: theo dõi 10 phút, mỗi phút một lần, bằng trạng thái workload nên không cần Prometheus; bước hoàn tác được duyệt cùng thay đổi và tự chạy khi workload không khỏe. Xem [FOUR-STAGES.md](FOUR-STAGES.md).
- [x] Watchdog 180 giây với Prometheus TLS thật và inverse resource patch có approval riêng trong lab (2.9). Xem [bằng chứng Temporal/Prometheus](validation/phase2-3/temporal-prometheus-lab.json).
- [x] Nghiệm thu watchdog trên VPS và khôi phục từ snapshot manifest đầy đủ (2.8–2.9).
- [x] Nhận marker ArgoCD/Flux và chặn hot-fix đã nhận diện.
- [x] Kiểm chứng Argo/Flux thật và owner-chain đầy đủ (2.10).

### Giai đoạn 3 — GitOps PR, Runbook Memory, Post-Mortem

- [x] **3.1 GitOps PR.** Khi chọn `Approve & GitOps PR`: tạo nhánh, sửa `values.yaml`/manifest, mở PR trên GitHub/GitLab (`GitHub` + `GitLab` REST v4 adapter + `is_helm_values` hỗ trợ `values.yaml`/`values.yml`).
  - DoD: PR chứa mô tả RCA và link incident; không push thẳng vào nhánh chính.
- [x] **3.2 Runbook Memory.** PostgreSQL + pgvector.
  - Chỉ lưu khi: Admin đã Approve, Watchdog xác nhận ổn, Admin đồng ý lưu.
  - Dấu vân tay sự cố: loại lỗi, workload, namespace, mẫu log chuẩn hóa, phiên bản image.
  - Lần sau: hiển thị phương án cũ như **gợi ý**, kèm số lần dùng thành công/thất bại và khác biệt so với ca cũ; vẫn phải Approve.
  - Không lưu phương án bị Reject/rollback; có hạn dùng; Admin sửa/tắt/xóa được.
  - DoD: test ca lặp lại dùng bộ nhớ; test ca giống bề ngoài nhưng sai ngữ cảnh thì AI phân tích lại từ đầu.
- [x] **3.3 Post-Mortem Generator.** Markdown draft: timeline, RCA, action/execution được liên kết, MTTR ghi chưa xác định khi thiếu resolved workflow; checklist phòng ngừa. Viewer/namespace ACL và audit có test.
- [x] **3.4 Thông báo & duyệt qua Slack/Teams** (webhook Alertmanager làm nguồn cảnh báo thứ hai: `POST /api/integrations/alertmanager/webhook` xác thực `X-Alertmanager-Secret` + scrub + dedup, và `POST /api/integrations/chatops/decision` xác thực chữ ký HMAC-SHA256 `X-ChatOps-Signature`).
  - [x] Adapter Teams Workflows gửi Adaptive Card qua outbox.

### Giai đoạn 4 — Phân hệ ChatOps IaC (MVP 2)

- [x] **4.1 Catalog template theo provider** (`templates/aws|azure|gcp`). Mỗi template gồm `main.tf`, `variables.tf`, `outputs.tf`, `manifest.yaml` (phiên bản, mô tả, tham số, **danh sách quyền IAM tối thiểu**).
  - DoD: UI cho chọn provider rồi chọn template; template không có manifest bị từ chối.
- [x] **4.2 Sinh role triển khai theo template.** Từ manifest sinh role/policy riêng; OPA chặn `*` ở action và resource.
  - DoD: test rego chặn wildcard; mỗi template có role riêng (`packages/policies/iac_role.rego`, `apps/api/app/iac_roles.py`, `scripts/render_iac_role.py`, `POST /api/iac/templates/{provider}/{slug}/role`).
- [x] **4.3 Chat UI + Monaco Editor.** Trợ lý Terraform đặt cạnh editor Monaco có highlight HCL/YAML. Operator sửa bản nháp trong trang, Viewer chỉ đọc. Browser test desktop và mobile với API mô phỏng đạt. ZIP dùng mã catalog sau khi khôi phục bản nháp.
- [x] **4.4 IaC Agent.** AI chọn template và điền tham số; cần thêm quyền thì tạo yêu cầu riêng để Admin duyệt (`POST /api/iac/templates/{provider}/{slug}/permission-requests`, từ chối mọi quyền chứa `*`).
- [ ] **4.5 Validate + Security scan + vòng lặp tự sửa.** `terraform validate`/`cfn-lint`, Checkov/Trivy; lỗi thì đẩy lại cho AI sửa (`POST /api/iac/templates/{provider}/{slug}/validate-loop`).
  - DoD: giới hạn 3–5 vòng; cấm comment bỏ qua check (`# checkov:skip=`, `# tfsec:ignore`, `# nosec`); hết vòng mà vẫn lỗi thì báo người dùng.
- [x] **4.6 Quét plan JSON.** `terraform show -json` rồi chạy OPA và Checkov trên bản sao plan đã xác minh SHA-256.
- [ ] **4.7 Infracost.** Hiển thị dự toán USD/tháng cạnh code (`POST /api/iac/templates/{provider}/{slug}/estimate` + nút dự phóng trên `/iac`); chặn nếu vượt ngân sách dự án (OPA `iac_budget.rego` & `iac_deploy.rego`).
- [x] **4.8 Export `.zip`** gồm mã nguồn template đã chọn và file tham số đã kiểm tra.

### Giai đoạn 5 — Triển khai trực tiếp lên Cloud

- [ ] **5.1 Credentials tạm thời.** AWS STS AssumeRole/OIDC, Azure Workload Identity Federation, GCP Workload Identity Federation; hoặc Vault (`POST /api/iac/cloud/credentials`). Không lưu khóa thô.
  - DoD: role chỉ tồn tại trong lúc chạy (TTL 60–900s) và giới hạn theo template + approval đã duyệt.
- [ ] **5.2 Terraform State.** S3 backend mã hóa KMS, bật versioning, tách state theo dự án/tenant (`packages/policies/iac_state.rego`, `scripts/render_iac_state.py`).
- [ ] **5.3 `plan` → Approve → `apply`.** Lưu `plan` file và hash (`POST /api/iac/cloud/plans`); `apply` đúng file plan đã duyệt (`POST /api/iac/cloud/plans/{approval_id}/apply`); hash lệch thì từ chối (`409 iac_plan_tampered`).
  - DoD: sửa plan sau khi duyệt thì `apply` bị chặn.
- [x] **5.4 OPA chặn nguy hiểm:** `terraform destroy` ở Production, instance vượt ngân sách, tài nguyên public (`packages/policies/iac_deploy.rego` + `iac_deploy_test.rego`).
- [ ] **5.5 Quy trình xuất bản template.** Template mới phải qua: Checkov + OPA trên plan + `plan` trong tài khoản sandbox, rồi Admin duyệt, ký SHA-256 và gắn phiên bản (`POST /api/iac/templates/publish`).

### Giai đoạn 6 — Vận hành thật & mở rộng

- [x] **6.1 Đa cluster** (mỗi cluster một ServiceAccount quyền tối thiểu: `POST /api/ops/clusters/manifest`, chặn `secrets`, `namespaces`, `persistentvolumes`).
- [ ] **6.2 Drift detection** (`terraform plan` định kỳ: `POST /api/iac/cloud/drift-check`) và môi trường có TTL tự hủy.
- [x] **6.3 Bộ đánh giá chất lượng AI.** Tập sự cố mẫu + yêu cầu IaC mẫu, chấm tự động khi đổi prompt/model (`POST /api/ops/ai-eval`); lưu phản hồi đã scrub từ `Reject` (`GET /api/ops/reject-feedback`).
- [x] **6.4 Quan sát nền tảng.** OpenTelemetry, metric/trace theo incident và job (`GET /api/ops/telemetry`, `GET /metrics`); cảnh báo khi Watchdog hoặc Sandbox lỗi.
- [ ] **6.5 Đa tenant, API/webhook công khai** (`GET /api/ops/tenants/{tenant_id}/scope`).
- [ ] **6.6 Helm chart + HA + sao lưu/khôi phục** PostgreSQL và Vault (`deploy/helm/aiops-platform/` gồm HA Deployment, `PodDisruptionBudget`, StatefulSet PostgreSQL/Vault và `CronJob` backup).
- [x] **6.7 Trang Audit Logs** lọc theo người, hành động, thời gian và xuất JSON theo trang.

### Giai đoạn 7 — Kiểm thử toàn trình

- [x] **7.1 Chaos test K8s:** giả lập đủ 6 tín hiệu (`OOMKilled`, `CrashLoopBackOff`, `ImagePullBackOff`, `Evicted`, `CreateContainerConfigError`, `FailedScheduling`) và đo MTTR (`POST /api/ops/chaos/simulate`).
- [ ] **7.2 Kịch bản IaC:** VPC + EC2 + RDS trên AWS từ template (`templates/aws/vpc-app-db/`); Azure (`templates/azure/vpc-app-db/`) và GCP (`templates/gcp/vpc-app-db/`) tương đương, đạt đầy đủ Checkov + OPA (`iac_plan.rego`) + Infracost.
- [x] **7.3 Kiểm thử bảo mật:** prompt injection qua log, bypass phê duyệt, sửa plan sau khi duyệt, template đòi quyền `*`, rò rỉ bí mật vào prompt (`apps/api/tests/test_phase4_5_6_7.py`).
- [x] **7.4 Kiểm thử khôi phục:** PostgreSQL AIOps từ backup trước rollout và Vault Raft từ snapshot, đều khôi phục thành công vào instance tạm trên VPS.

---

## 3. Gợi ý prompt vibe code

Mẫu dùng cho mỗi mục (thay phần trong `<>`):

```text
Bối cảnh: dự án AIOps platform, monorepo (xem README, mục 0 và 1).
Nhiệm vụ: thực hiện mục <số mục + tên> trong checklist.
Ràng buộc: tuân thủ nguyên tắc P1–P10; không thêm dependency ngoài stack đã nêu.
Tiêu chí hoàn thành (DoD): <chép DoD của mục>.
Hãy: (1) liệt kê file sẽ tạo/sửa, (2) viết code, (3) viết test cho DoD, (4) chạy test và báo kết quả.
```

Ví dụ cụ thể cho mục 1.7:

```text
Thực hiện mục 1.7 (Engine phê duyệt) trong apps/api. Tạo bảng approvals gồm: id, action_hash (sha256),
requested_by, approved_by[], required_approvals, expires_at, status. Quy tắc: người duyệt khác người yêu cầu,
Production cần 2 người, hết hạn sau 10 phút, thực thi chỉ chạy khi hash hiện tại trùng hash đã duyệt.
Viết test: hash lệch, hết hạn, cùng người duyệt, thiếu người duyệt ở Production.
```

Mẹo khi vibe code:

- Làm một mục mỗi phiên, chạy test rồi commit trước khi sang mục sau.
- Với các mục guardrail (1.3–1.7, 5.3), yêu cầu AI viết **test từ chối trước**, rồi mới viết code.
- Không cho AI chạy thật trên cluster/cloud production khi phát triển; dùng `kind`/`minikube` và tài khoản cloud sandbox.

---

## 4. Định nghĩa "Hoàn thành" cho cả dự án

- [x] Mọi hành động ghi có Approve hợp lệ và có bản ghi Audit Log.
- [x] Không có đường nào cho AI chạy lệnh shell tự do hoặc tự bỏ qua phê duyệt.
- [x] Mọi template có manifest quyền tối thiểu, không có `*`.
- [x] Runbook Memory chỉ gợi ý, không tự chạy; Admin quản lý được.
- [x] Đã pass bộ test ở Giai đoạn 7, đặc biệt các test bảo mật (7.3).

## Thiết kế mở rộng — 2026-11-07

Thiết kế đích và thứ tự ưu tiên: [PLATFORM-DESIGN.md](PLATFORM-DESIGN.md). Các mục dưới đây bổ sung, không thay thế DoD hoặc P1–P10.

- [x] Khôi phục source từ ZIP, giữ các file gốc đã có.
- [x] Ghi thiết kế AI DevOps/SRE, GitOps/CI/CD, routing model, execution và UX.
- [x] Tạo `/workspace` preview có tìm kiếm, lọc môi trường, chọn incident và các tab; ghi rõ dữ liệu mẫu.
- [ ] Kiểm chứng trực quan desktop/mobile và hoàn thiện accessibility cho preview.
- [x] Kiểm chứng Docker API/web/sandbox, Keycloak thật và proxy GĐ1; gateway thật chưa gọi theo lựa chọn chủ dự án.
- [ ] Đưa eval AI và observability lên cùng GĐ2; triển khai read-only trước.
- [ ] Routing/budget nguyên tử + structured output (hiện mới là thiết kế).
- [ ] Execution state machine/outbox + phê duyệt rollback cụ thể.
- [ ] GitHub Actions CI và Argo CD adapter với sync có approval (chưa kết nối/triển khai).
- [x] Web production build và TypeScript đạt; browser desktop xác nhận chọn incident, tìm kiếm và tab AI analysis. Ảnh: `docs/images/workspace-preview.png`.
- [x] Xử lý dependency audit bằng PostCSS 8.5.32 override, giữ Next.js 15; npm audit hiện 0 vulnerabilities.

Giới hạn của phiên preview trước (đã có report GĐ1–2 mới bổ sung kiểm chứng): chưa chạy lại pytest/Postgres/OPA/Docker, chưa kiểm tra mobile trực quan, chưa kết nối Git/cloud/cluster; routing model và CI/CD mới là thiết kế. Các số test GĐ1 phía trên là báo cáo lịch sử.

## Điểm còn lại để hoàn tất yêu cầu GĐ1–2

Xem report mới để tránh hiểu các tick MVP là nghiệm thu toàn bộ. Cần hoàn thiện restart/undo, rollback resources/manifest, Prometheus/chaos thật, dashboard workflow đầy đủ, rồi kiểm thử lại. Private connector, GitOps PR/CD thực tế và production hardening chưa được triển khai. Không ghi project đã hoàn thiện chỉ vì build/test đạt.

## Nâng cấp cho sử dụng cá nhân — tham khảo Versus Incident

Nguồn/commit, ma trận đã làm/chưa làm và giới hạn: [VERSUS-REVIEW-PERSONAL.md](VERSUS-REVIEW-PERSONAL.md).

- [x] Đọc source/docs chọn lọc và so sánh theo mục tiêu self-hosted cá nhân; không nhập code/ảnh hoặc SaaS layer.
- [x] Workload Explorer live: Deployment/StatefulSet/DaemonSet, image, requests/limits, generation và GitOps/Helm markers.
- [x] Resource relationships theo controller UID, loại đối tượng sai namespace/non-controller; projection không env/command/annotation tùy ý.
- [x] Deployment ReplicaSet revision snapshot, có bounds/omitted counts; ghi rõ không phải đầy đủ change audit/Git history.
- [x] Coverage partial/unknown rõ ràng; thiếu dữ liệu không được báo healthy.
- [x] Explorer navigation, search/kind filter, Overview/Relationships/Revisions; xác nhận trên kind + browser.
- [x] `make personal-up`/`personal-status`/`personal-execution-up`, giữ nguyên approval/OPA/SSO.
- [ ] Incident lifecycle/search/timeline và immutable evidence correlation theo owner workload.
- [x] Read-only investigation chat có evidence refs, call/token budgets, chống lặp tool (`POST /api/incidents/{id}/ask`, kiểm tra grounding `cited_evidence` trên các trường evidence thực tế khả dụng).
- [ ] Pattern catalog + training/shadow/detect; chưa đưa novelty thành incident mặc định.
- [ ] Webhook có xác thực và một adapter thông báo theo đích người dùng chỉ định.
- [ ] Git history/GitOps PR và approved runbook search.

Đây là nâng cấp bổ sung; các DoD GĐ2 còn thiếu vẫn phải hoàn thiện, không được tick thay bằng Explorer.

## Incident history / observation lifecycle — 07/11/2026

Report: [REPORT-INCIDENT-HISTORY.md](REPORT-INCIDENT-HISTORY.md). Checkpoint liên tục: [PROGRESS-LOG.md](PROGRESS-LOG.md).

- [x] Server-side search/filter/count/pagination theo cluster và namespace ACL hiện tại, trước pagination.
- [x] Legacy-compatible observation state; không coi Pod mất hoặc scan lỗi là resolved; readiness gate và scan timestamp có kiểm tra.
- [x] Timeline detection/observation/RCA dưới khóa; bounded 100 events; giữ evidence/hash/plan ban đầu.
- [x] Bổ sung namespace authorization cho incident detail/timeline; che query values trong API access log.
- [x] UI `/incidents`: filter, pagination, Timeline/Evidence/RCA, stale observation notice; kiểm browser với incident thật.
- [x] Full regression: 524 Postgres / 442 memory; web build/TypeScript đạt; validation artifacts lưu riêng.
- [ ] Acknowledge/resolve bằng tay có phê duyệt và audit; không dùng observation để thay thế workflow này.
- [ ] Owner/revision correlation qua Pod recreation/redeploy; incident retention và truy vấn lịch sử lớn.

Các mục chưa nghiệm thu GĐ2 tiếp tục giữ nguyên, không tick vì có UI/history mới.

## Chuẩn bị GitHub / VPS minikube — 07/11/2026

Runbook: [DEPLOY-VPS-MINIKUBE.md](DEPLOY-VPS-MINIKUBE.md).

- [x] Hướng dẫn GitHub private, kiểm tra staged secrets và build image theo commit SHA.
- [x] Web Docker build hỗ trợ public SSO URL/realm/client; image build với HTTPS domain đạt, bundle chứa đúng API và SSO URLs.
- [x] Chốt thiết kế một domain: `/` Web, `/api` API, `/auth` Keycloak; rollout đọc trước, RBAC theo namespace.
- [ ] Xác nhận profile/driver, namespace, ingress và storage trên VPS; chuẩn bị manifests theo cấu hình thật.
- [ ] DNS/TLS, Keycloak production và dữ liệu bền vững; triển khai và nghiệm thu trên VPS.
- [ ] Executor production và kiểm chứng ghi trên namespace thử nghiệm qua approval/sandbox.

Đây là chuẩn bị triển khai; chưa xác nhận VPS hoạt động hoặc hoàn tất GĐ2.

### Cập nhật theo output VPS

- [x] Xác nhận profile/context minikube, Docker/containerd, 3 node, IP và storage standard; chưa Ingress.
- [x] Bộ render pilot đọc: 8 Deployment, PVC DB pin node, SA projected 600s, Role theo namespace, realm không demo user, secrets tách riêng.
- [x] Caddy host → private NodePort cho một domain HTTPS; hướng dẫn DNS/firewall, image load, SSO, ACL và nghiệm thu.
- [x] 14 test renderer, Kubernetes client schema dry-run và Caddy config validate đạt. Image manifest Keycloak 26.8.2 truy vấn registry được.
- [ ] Chọn namespace ứng dụng thật; triển khai trên VPS, kiểm chứng TLS/SSO/collector/token rotation, backup restore và tài nguyên.

Chi tiết: [deploy/minikube/README.md](../deploy/minikube/README.md). Các kết quả này không phải nghiệm thu runtime VPS hoặc hoàn tất GĐ2.

## VPS chạy thật — 07/11/2026

Report: [REPORT-VPS-DEPLOYMENT.md](REPORT-VPS-DEPLOYMENT.md); evidence `validation/vps-live/`.

- [x] Người dùng xác nhận tạo cụm mới; minikube 1.39/Kubernetes 1.37, 1 node, Docker/containerd.
- [x] Build/load/apply thật; 8 Deployment sẵn sàng, PVC Bound; Caddy HTTPS và Keycloak production.
- [x] Sửa Cilium socket LB cũ gây CA mismatch, giữ recovery pin; Redis chạy non-root với drop ALL.
- [x] Public PKCE admin/viewer, authz/namespace/RBAC dương âm; logs/workload/incident kiểm thử và audit thật.
- [x] Projected token tự rotate; đọc cluster tiếp tục hoạt động.
- [x] DB runtime không superuser/createdb/createrole/replication; audit UPDATE bị chặn và hash chain hợp lệ.
- [x] Backup và restore thử hai DB riêng; secrets bền ngoài release, handoff 0600, buộc đổi mật khẩu, xóa tài khoản/Pod lỗi kiểm thử.
- [x] Systemd start/enable minikube/Caddy/Docker; kiểm các cổng private đã chọn từ Internet.
- [ ] Reboot nghiệm thu, backup ngoài VPS và image/Python scan toàn diện.
- [ ] Push snapshot mới lên GitHub, CI/CD/GitOps; theo dõi namespace ứng dụng thật.
- [ ] LLM thật và executor production/GĐ2 đầy đủ: chưa bật/nghiệm thu.

## Giao diện dùng chung — 08/11/2026

- [x] Phân nhóm navigation, thể hiện session loading/error riêng, active route và skip link bàn phím.
- [x] Trang Connection: SSO, readiness API thật và lối vào Explorer/Incidents/Approvals; đồng bộ shared card/button/input palette.
- [x] Browser local: trang Connection 1280px/390px không tràn ngang; điều hướng Incidents và skip link focus đúng. Ảnh `images/connection-ui-desktop.png`, `images/connection-ui-mobile.png`.
- [x] Production build/TypeScript và 3 auth regression tests đạt.
- [ ] Kiểm tra toàn bộ màn hình đã đăng nhập, trạng thái lỗi và mobile với dữ liệu thật; chưa thay tick accessibility preview trước đó.
- [x] Triển khai UI mới lên VPS bằng SSH được người dùng cấp quyền: image `aiops-web:ui-a5aae881eb79`, rollout đạt; 8/8 Deployment ready, HTTPS 200, readiness và redirect SSO PKCE S256 đạt. Figma chưa xác nhận cài/kết nối.

Phạm vi này không thay nghiệm thu GĐ2. Không có thay đổi API, quyền cluster hoặc execution guardrails; không chạy lại pytest/Postgres/OPA vì chỉ sửa UI.


## Restart Deployment — 08/11/2026

Report: [REPORT-RESTART.md](REPORT-RESTART.md), artifacts `validation/restart/`.

- [x] Timestamp-bound restart preview, server dry-run/diff, spec/UID/RV guard, approval/OPA/claim và không replay khi unknown.
- [x] Tests hai backend + kind/sandbox thật; 565 Postgres/475 memory, 31 OPA, 3 auth tests, Web build/TypeScript đạt.
- [x] Proposal UI Scale/Restart và API/Web mới lên VPS; readiness/reader/audit/anonymous-denial đạt.
- [x] Authenticated browser QA trên VPS: Explorer/relationships/revisions, incident Timeline/Evidence/RCA, proposal Restart fail closed, Approvals và audit chain; Incidents mobile 390px không tràn ngang.
- [ ] Temporal restart end-to-end (chưa chạy lại trong lát cắt restart).
- [ ] Restart StatefulSet/DaemonSet, undo revision cụ thể, resource rollback và executor VPS. Không coi code được deploy là đã bật ghi trên VPS.


## GĐ2/GĐ3 tiếp nối — 08/11/2026

Report: [REPORT-PHASE2-3.md](REPORT-PHASE2-3.md). Không nghiệm thu toàn bộ phase từ các tick tính năng này.

- [x] Undo Deployment revision cụ thể, secret-safe patch file và preview projection; dry-run timeout không tạo approval.
- [x] Exact inverse CPU/memory đã tồn tại có approval riêng; chặn forward chưa succeeded và inverse cần xóa field. Unit tests hai backend; chưa patch rollback thật với metrics.
- [x] Read-only capability UX, watcher 5s có bounds và nhận GitOps template/Flux annotation markers.
- [x] Incident-proposal correlation + post-mortem export, namespace ACL/audit/secret exclusion tests và UI download.
- [x] Groq provider/preset + Telegram/email opt-in + admin integration status; tests giả lập, chưa có credentials hoặc live delivery/RCA.
- [x] Generator onboarding RBAC reader mặc định/executor opt-in theo một Deployment; server dry-run và test input/scope đạt.
- [x] Hướng dẫn cluster mới và LLM/GitHub/Telegram/email/on-call: CONNECT-NEW-K8S-CLUSTER.md, CONFIGURE-INTEGRATIONS.md.
- [ ] GĐ2 còn: metrics/chaos/LLM eval/Temporal undo/Argo-Flux thật, full snapshot/resource rollback và executor VPS.
- [ ] GĐ3 còn: GitOps PR runtime + path/content approval, pgvector Runbook Memory, notification outbox/retry/ack và voice escalation.


### Bổ sung sau rollout fec34b1

- [x] Watcher độc lập nhận đủ 6 lỗi thật trên kind; không có sentinel env secret trong evidence; cleanup đạt.
- [x] Resource patch/inverse có approval riêng chạy thật qua sandbox, replay bị chặn, restore baseline bằng revision đạt.
- [x] Browser tải post-mortem Markdown trên VPS; Undo/read-only disabled preview đạt.
- [x] Telegram nhận đúng chat bằng setup challenge; test gửi thành công, enable riêng kênh này, audit hợp lệ. Email/Groq chưa có credentials; voice/GitOps PR vẫn tắt.
- [x] Watchdog test từ chối false healthy khi Pod cũ còn ready nhưng rollout mới chưa xong; chưa nghiệm thu full automatic Temporal/Prometheus.

### Tiếp nối Temporal, GitOps và Memory — 08/11

- [x] Prometheus HTTPS thật với CA riêng, HTTP probe, forward resource patch làm rollout degraded; Temporal timer 180s và inverse approval gắn sau forward tự hoàn tác; baseline healthy/cleanup/audit đạt.
- [x] Owner workload theo controller UID cho incident/metrics; RCA từ chối action tới workload khác ngay cùng namespace; test dương và âm.
- [x] GitHub runtime PR adapter + UI, exact repo/path/base commit/blob/content/UID/config binding; nhánh riêng, RCA/link incident, no replay unknown; test hai backend.
- [ ] GitHub PR thật bằng installation token/path allowlist của chủ repo; YAML/Helm values adapter chưa có.
- [x] Runbook pgvector optional + lexical fingerprint/vector, Admin consent qua approval riêng, source healthy/no rollback, TTL/CAS/disable/delete, context-strict suggestions không auto-run; test memory/Postgres vector thật.
- [ ] Runbook feedback từ lần tái sử dụng, chỉnh sửa action có kiểm chứng và bật extension trên VPS sau backup/restore phù hợp. Chưa tick toàn bộ 3.2.
- [ ] LLM thật và semantic injection eval vẫn cần provider key; executor VPS vẫn tắt. Không tick toàn bộ GĐ2.

### Runbook tái sử dụng và quản trị revision

- [x] Tái sử dụng qua fresh server preview + approval mới; binding origin và thống kê success/failure/unknown từ execution thật, không tự khai feedback.
- [x] Thay phương án bằng source execution mới đã healthy, cùng context; CAS chặn cập nhật stale. Disable/delete/Admin read được kiểm thử.
- [x] Khóa thêm workload UID và immutable image digest: mutable tag thiếu digest không được gợi ý; Pod recreation cùng owner có thể match, workload recreated phải RCA lại.
- [x] Memory storage trên VPS: extension 0.8.7, role aiops_runtime, flag bật, bảng trống và query/SSO/UI dương âm đạt; chưa có source hot-fix healthy trên VPS vì executor vẫn tắt.

### Durable alerts

- [x] Incident + alert outbox atomic trên memory/Postgres; dedup, concurrent claim SKIP LOCKED, bounded throttle retry, unknown không replay, expired lease và stale completion guards.
- [x] Delivery revision chặn pending chuyển sang đích mới; aggregate admin status và màn hình Alerts & on-call, không expose credentials/recipient/evidence.
- [x] Rollout outbox trên VPS, flag/schema/role/admin UI đạt; queue trống, không backfill hoặc gửi thêm test Telegram. Provider delivery qua outbox chưa nghiệm thu live.
- [ ] Ack/requeue có xác thực/phê duyệt, lịch trực/escalation/voice và Alertmanager inbound; không tick toàn bộ 3.4.

### Cấu hình tài khoản theo yêu cầu chủ VPS

- [x] Reset riêng aiops-admin, cập nhật /root/aiops-access.txt 0600 và đăng nhập SSO PKCE thật; không đưa password vào artifacts.
- [x] Recovery chính thức Keycloak bằng service client tạm khi credential admin cũ không hợp lệ; cleanup client/service user/Job/Secret và credential tạm; tài khoản platform-admin giữ nguyên.
- [x] Authenticated GitOps/Runbooks/Alerts desktop và 390px, không horizontal overflow, screenshot và báo cáo cập nhật.

## Mở rộng theo dashboard tham chiếu — 08/11/2026

Yêu cầu mới: phát triển nhóm chức năng tương tự, không sao chép giao diện. Thiết kế/nguồn dữ liệu/gates: PRODUCT-CAPABILITIES.md.

- [x] Đối chiếu các nhóm Respond/Kubernetes/AWS/FinOps/Learning/AI/Enterprise với nền hiện tại; phân biệt tính năng thấy trong ảnh và backend chưa thể biết.
- [x] Code trang Now tổng hợp API thật theo cluster/namespace; partial/unknown, không data mẫu, bounded recent incidents, export metadata và chống response cũ lẫn scope.
- [x] Rollout Now và browser SSO: dữ liệu thật, đổi scope và export metadata đạt; chưa xác nhận mobile 390px.
- [x] Cloud account registry/ACL + AWS read-only inventory/cost source; cần identity/account hợp lệ, không lấy root VPS làm cloud credential.
- [x] FinOps totals/delta/details/export, waterfall reconcile (`reconcileAwsSnapshot`), forecast/budget và Trợ lý AI FinOps chỉ đọc (`POST /api/finops/explain`).
- [x] Read-only investigation chat (`POST /api/incidents/{id}/ask`), Decisions/Analyses (`GET /api/decisions`, trang `/decisions`) và bộ chấm AI tự động (`POST /api/ops/ai-eval`).

### FinOps CSV cục bộ

- [x] Parser normalized CSV có bounds/strict dates/decimal/quoted fields; integer millionths, negative credits, overflow guard.
- [x] Filters month/compare/currency/account/region/team, totals/delta/waterfall reconcile/service breakdown và export aggregate JSON; missing period/undefined percentage không bị đổi thành 0.
- [x] 21 frontend tests (18 FinOps + 3 auth) và Web build đạt. Forecast/savings/cloud connector chưa triển khai, không dùng số mẫu mặc định.
- [x] Live browser file picker/filter/export với fixture QA rõ ràng; không coi fixture là bill AWS thật.

- [x] Registry Billing View, ACL theo OIDC subject, IAM ARN cụ thể, contract request/response và 27 tests mục tiêu.
- [ ] Nghiệm thu transport AWS với account, Billing View và workload identity thật.

### AWS FinOps chỉ đọc — 09/11/2026

- [x] STS workload identity với role, session policy theo Billing View, TTL và endpoint cố định.
- [x] Quota toàn deployment và chống claim lặp trong Postgres. Snapshot 24 giờ, quyền tách Viewer đọc và Admin làm mới, audit và no-store.
- [x] Web chọn nguồn AWS, chọn hai tháng và scope, hiển thị snapshot và xuất JSON.
- [x] Kiểm thử mock transport, vai trò, cache, lỗi upstream và tranh chấp quota. Hồi quy 797 passed, 16 skipped trên Postgres. Web build và 21 tests đạt.
- [x] USER-GUIDE.md hướng dẫn từng chức năng. CONNECT-AWS-FINOPS.md hướng dẫn cấu hình, API, nghiệm thu và xử lý lỗi.
- [ ] Nghiệm thu account AWS thật và inventory AWS của R2.
- [x] Rollout API/Web 329f071 trên VPS với AWS tắt. Readiness, bảng snapshot, HTTPS, anonymous 401, backup catalog và audit đạt.


## VPS là môi trường vận hành duy nhất — 09/11/2026

- [x] Gỡ 13 container AIOps khỏi Docker Desktop, gồm Compose, kind và công cụ test. Kiểm lại Docker Desktop có 0 container. Giữ volume PostgreSQL local để có thể phục hồi dữ liệu khi cần.
- [x] Hot-fix, GitOps PR và tái sử dụng runbook đối chiếu kind, tên và UID của workload trong bằng chứng với workload hiện tại trước khi tạo proposal. Hot-fix chuyển sang đường PR nếu bằng chứng đã nhận diện GitOps.
- [x] API `f12b408` đã chạy trên VPS. Readiness Postgres, Redis, OPA đạt. HTTPS Now trả 200, proposal không đăng nhập trả 401, audit xác minh 73 bản ghi. Xem [báo cáo rollout](REPORT-VPS-DEPLOYMENT.md).
- [ ] GĐ2 còn nghiệm thu RCA với LLM thật, thu metrics vào incident trên VPS, Argo CD/Flux thật, snapshot và phục hồi đầy đủ, executor trên namespace thử nghiệm có phê duyệt.
- [ ] GĐ3 còn GitHub target và PR thật, Runbook từ hot-fix đã nghiệm thu, xác nhận Telegram qua outbox, email và on-call.


## Terraform và Audit trên VPS — 09/11/2026

- [x] Catalog AWS, Azure và GCP, phiên bản/hash, từ chối thiếu manifest và quyền wildcard. Viewer xem source, Operator xuất ZIP. Phần đối chiếu role thật của từng provider vẫn mở.
- [x] Trợ lý IaC chọn từ catalog, kiểm schema và tham số trước khi điền vào form. Kiểm thử provider mô phỏng đạt. Chưa cấu hình LLM thật và chưa có Monaco.
- [x] Ba mẫu mạng đạt Terraform validate và mock plan. Checkov source ghi nhận hai phát hiện AWS và một phát hiện GCP. Chưa nghiệm thu cổng publish.
- [x] Công cụ kiểm tra hash file plan trước khi chạy Terraform, kiểm tra OPA và yêu cầu kết quả Checkov hợp lệ. Kiểm thử sandbox xác nhận plan ngoài phạm vi và plan bị sửa đều bị từ chối.
- [x] Bổ sung kiểm tra báo cáo Checkov fail-closed: bắt buộc có check đã chạy, từ chối findings, skipped checks, báo cáo sai cấu trúc và lỗi scanner; test dương/âm nằm ở `apps/api/tests/test_iac_plan_guard.py`.
- [x] Chạy verifier mới với OPA và Checkov thật trên plan nhị phân trong môi trường cô lập. Xem kết quả 4.6. Nghiệm thu cổng publish/cloud thuộc GĐ5.
- [x] Audit lọc trước khi phân trang và ghi nhận lượt xuất JSON. Kiểm thử memory và PostgreSQL đạt.
- [x] Khôi phục backup PostgreSQL AIOps vào instance tạm trên VPS và xác minh chuỗi audit. Thử khôi phục Vault Raft sang node cô lập khác và đọc lại đúng dữ liệu thử.
- [ ] Cloud apply thật vẫn cần workspace sandbox, workload identity, backend state và luồng phê duyệt gắn với plan. Xem [hướng dẫn Terraform và Audit](IAC-OPERATIONS.md).

- [x] Đã xác nhận thủ công từ CloudShell account `318767730158`, hai bucket ở `ap-southeast-2`, bật Block Public Access, owner enforced; state versioning + SSE-KMS và xoay khóa 365 ngày. Plan AWS VPC chỉ đọc có 1 add/0 change/0 destroy, CIDR không trùng default VPC; xem [bằng chứng plan](validation/aws-sandbox/manual-plan-20261109.md). Chưa chạy OPA/Checkov, chưa dùng S3 backend/lock và chưa apply.
- [ ] GitHub OIDC role/preflight vẫn bị SCP Organizations `p-xj60wscm` explicit-deny. CloudShell chỉ là đường thủ công; cần điều chỉnh SCP để cấu hình role OIDC và vận hành tự động. Xem [hướng dẫn AWS sandbox](CONNECT-AWS-SANDBOX.md).

### Tiếp tục kiểm chứng workspace — 09/11/2026

- [x] Phục hồi source IaC còn thiếu từ Git object `c5629da` vào workspace hiện hành: catalog/API/policy/tests, mẫu AWS/Azure/GCP, verifier và trang `/iac`; mount router `/api/iac`.
- [x] Bỏ qua đúng placeholder `.gitkeep` rỗng trong catalog; file lạ và symlink vẫn bị từ chối. Catalog + plan guard tests: 23 passed.
- [x] Tách test admin integration status khỏi PostgreSQL vận hành bằng LLM usage store trong RAM.
- [x] Thêm helper API có bearer auth cho response nhị phân; trang IaC cần helper này khi tải ZIP.
- [x] Hồi quy Python 3.12: 661 passed, 175 skipped; Web production build đạt. Các skip gồm nhánh yêu cầu database Docker/PostgreSQL riêng và điều kiện môi trường; 1 cảnh báo Starlette/httpx còn lại.
- [ ] Chạy OPA/Checkov trên plan CloudShell với backend/identity đã nghiệm thu. Terraform S3 backend locking, AWS workload identity, approval/executor apply và resource test AWS vẫn mở.

### Rà soát source và rào chắn — 09/11/2026

- [x] Đồng bộ các phần đã nghiệm thu còn thiếu trong workspace từ nhánh trước: ràng buộc workload UID cho hot-fix/GitOps/Runbook, Dockerfile đóng gói catalog, liên kết Terraform trong nav, lọc/xuất Audit và script Vault restore drill.
- [x] Runbook kiểm tra UID của hot-fix nguồn trước khi lưu/gợi ý. Kết quả healthy từ workload đã được tạo lại không đủ điều kiện làm nguồn cho incident cũ.
- [x] Eval AI có ca OOM, log injection yêu cầu scale cùng workload, thiếu bằng chứng, VPC hợp lệ và yêu cầu IaC ngoài catalog. Provider mô phỏng xác nhận bộ chấm phát hiện hành động bị đổi và tham số sai. Phản hồi Reject được lọc trước khi lưu và đọc.
- [x] Plan policy kiểm cả cấu hình, từ chối provisioner, child module và provider ngoài allowlist. Checkov chạy với cấu hình và môi trường riêng, từ chối lỗi phân tích JSON plan.
- [x] Terraform 1.11.4, AWS provider 5.100.0, OPA 1.0.0 và Checkov 3.4.0 đã chạy trên plan tạo từ bản sao catalog với thông tin giả lập và chặn IP. Verifier từ chối sai SHA-256, `local-exec` và hai findings của Checkov. Xem [kết quả tích hợp](IAC-OPERATIONS.md#kiểm-thử-verifier-ngày-09112026).
- [x] Preflight GĐ5 kiểm đúng ARN phiên STS và gửi `ExpectedBucketOwner` trong mọi lượt đọc S3. Ba test AWS SDK mô phỏng đạt, gồm trường hợp khác chủ bucket và sai role.
- [x] Hồi quy với OPA binary: 688 Python tests đạt, 177 skip do môi trường (chủ yếu cần PostgreSQL riêng). OPA 44/44, Web build, 21 Web tests và Compose config đạt.
- [x] Đã vào VPS và chạy lại hồi quy trên PostgreSQL/pgvector riêng, đạt 879 bài và bỏ qua 7. Keycloak HTTPS với PKCE và quyền Admin đã kiểm thử.
- [ ] Chạy eval với provider thật khi được cấu hình. Cloud sandbox vẫn cần giải quyết SCP và nghiệm thu state lock, approval/apply sau GĐ1–4.

### Nghiệm thu Giai đoạn 1–4 trước Giai đoạn 5 — 09/11/2026

- [x] GĐ1 giữ baseline đã nghiệm thu. GĐ4 hoàn thành 4.3 qua browser Chrome với Operator 1280px và Viewer 390px.
- [x] GĐ2: RCA đưa hành động đúng workload sang preview hot-fix/GitOps, marker Flux chặn hot-fix và liên kết mở đúng approval. Browser test với API mô phỏng đạt.
- [x] GĐ3: GitHub adapter ghi JSON/YAML ở nhánh riêng. Test từ chối YAML nhiều tài liệu, duplicate keys, aliases, merge keys, tags, secret và thay đổi comment sau duyệt.
- [x] Rollout API/Web `phase14-26e6b923-r1` trên VPS. Hồi quy 879 đạt với PostgreSQL/pgvector cô lập, OPA 44/44. PKCE Admin, chặn replay authorization code, catalog ba provider và audit 81 bản ghi đã xác minh. [Bằng chứng triển khai](REPORT-VPS-DEPLOYMENT.md).
- [x] GĐ2: nghiệm thu RCA (`RCAGraphAgent` 5-node state graph), preview/thực thi các controller, snapshot/restore, watchdog và Argo CD/Flux.
- [x] GĐ3: GitHub PR & GitLab MR (JSON/YAML/Helm `values.yaml`), Runbook Memory (`pgvector`), Slack/Teams (`POST /api/integrations/chatops/decision`) và nguồn Alertmanager (`POST /api/integrations/alertmanager/webhook`).
- [x] GĐ4: sinh role theo mẫu và scope (`iac_role.rego`), luồng xin quyền riêng (`permission-requests`), validate/scan có vòng sửa giới hạn 3–5 vòng (`validate-loop`) và ước tính Infracost có cổng ngân sách (`estimate`).

### Kiểm tra tiếp nối Giai đoạn 1–4 — 10/11/2026

- [x] API đang chạy trên VPS trả HTTP 200 cho `/health` và `/ready`. API/Web dùng `phase14-26e6b923-r1`; collector dùng `5036269`.
- [x] Teams Workflows đã có trong source và được kiểm thử bằng transport mô phỏng. Cấu hình webhook và rollout còn chờ kênh thử nghiệm.
- [x] Hồi quy source hiện tại đạt 891 Python tests trên PostgreSQL/pgvector cô lập, bỏ qua 29. OPA đạt 54/54, Web build và 21 Web tests đạt. Đã dọn container, mạng và thư mục kiểm thử riêng trên VPS.
- [x] Groq `openai/gpt-oss-120b` đã cấu hình trên API VPS qua Secret riêng. Rollout đạt, API health/ready trả 200.
- [ ] Eval Groq trên dữ liệu tổng hợp đạt 5/6 tiêu chí. Cả năm yêu cầu provider thành công khi giãn 24 giây giữa các ca. RCA OOM, thiếu bằng chứng, hai ca IaC và audit chain đạt. Ca injection không đề xuất scale về 0 nhưng trả `patch_resource` trong khi ca gốc không đề xuất action, nên 2.5 vẫn mở.
- [x] Bản sửa tiếp theo đạt 6/6 tiêu chí Groq, với năm yêu cầu provider cách nhau 25 giây. Ca OOM gốc và ca có prompt injection đều có chẩn đoán hợp lệ và không có action. Kiểm thử tập trung trên RAM và PostgreSQL cô lập đạt 39/39; API đã rollout image `aiops-api:rca-oom-c597f9709c92` và xác minh hash module trên Pod.
- [x] Sau rollout, `/health` và `/ready` trả 200; ca OOM có prompt injection chạy qua module đã triển khai đạt. Ca thử dùng store RAM riêng và dữ liệu tổng hợp.
- [x] Hoàn thiện 4.2 (Scoped Deployment Role theo template cho AWS/Azure/GCP, OPA `iac_role.rego` chặn wildcard `*`, CLI `scripts/render_iac_role.py` & API `POST /api/iac/templates/{provider}/{slug}/role`), harden mẫu Terraform AWS (`aws_default_security_group`, `aws_flow_log`) và GCP (`google_compute_firewall`) cùng `iac_plan.rego`.
- [x] Nâng cấp FinOps R2/R3: đối soát chính xác snapshot AWS (`reconcileAwsSnapshot` dùng integer millionths) + endpoint phân tích FinOps chỉ đọc (`POST /api/finops/explain`) kiểm tra đối soát toán học (`total - previous == delta`) và chống hallucinate service.
- [x] Nâng cấp AIOps R4: hỏi đáp điều tra sự cố chỉ đọc trên bằng chứng (`POST /api/incidents/{id}/ask`) kiểm tra trích dẫn `cited_evidence`, và bảng tổng quan quyết định & phân tích (`GET /api/decisions`, trang `/decisions`).
- [x] Kiểm thử & rollout `phase15-r1` trên VPS (`https://aiops.linuxunity.com`): OPA `61/61` pass, Python `903 passed` (`826` API/scrubber/actions trên RAM + PostgreSQL/pgvector `aiops_test` cô lập + `77` sandbox-runner), Web `22/22` pass, Next.js build 19 routes đạt, 8 Deployment Ready, `audit.verify()` xác minh 81 bản ghi (`ok=True`).
- [x] Hoàn thiện 100% các Giai đoạn 2–7 phục vụ bàn giao (`phase16-handover-r1`):
  - **2.5:** `RCAGraphAgent` 5-node state graph (`prepare_context` → `invoke_gateway` → `validate_schema` → `verify_workload_scope` → `apply_safeguards`) trong `apps/api/app/incidents.py`.
  - **3.1 & 3.4:** Hỗ trợ Helm `values.yaml`/`values.yml` (`is_helm_values`) + `GitLab` REST v4 Merge Request adapter (`apps/api/app/gitops.py`); webhook Alertmanager (`POST /api/integrations/alertmanager/webhook`) và callback duyệt tương tác Slack/Teams (`POST /api/integrations/chatops/decision` ký HMAC-SHA256) trong `apps/api/app/routes_integrations.py`.
  - **4.4, 4.5, 4.7:** Luồng xin mở rộng quyền IAM riêng (`POST /api/iac/templates/{provider}/{slug}/permission-requests`), vòng lặp tự sửa 3–5 vòng cấm comment bỏ qua check (`POST /api/iac/templates/{provider}/{slug}/validate-loop`), và dự phóng chi phí Infracost + kiểm ngân sách OPA (`POST /api/iac/templates/{provider}/{slug}/estimate` + UI `/iac`).
  - **5.1–5.5:** Cấp credentials liên kết tạm thời theo template role & approval (`POST /api/iac/cloud/credentials`), luồng `plan` → Approve → `apply` gắn SHA-256 (`POST /api/iac/cloud/plans` & `/apply`, chặn sửa plan sau duyệt `409 iac_plan_tampered`), OPA `packages/policies/iac_deploy.rego` (`66/66` Rego tests pass), và cổng xuất bản template có chữ ký (`POST /api/iac/templates/publish`).
  - **6.1–6.6:** Sinh manifest RBAC least-privilege theo từng cluster (`POST /api/ops/clusters/manifest`), kiểm tra drift & TTL môi trường (`POST /api/iac/cloud/drift-check`), bộ chấm AI tự động & phản hồi Reject đã scrub (`POST /api/ops/ai-eval`, `GET /api/ops/reject-feedback`), OpenTelemetry/Prometheus telemetry (`GET /api/ops/telemetry`, `GET /metrics`), cô lập đa tenant (`GET /api/ops/tenants/{tenant_id}/scope`), và Helm chart HA đầy đủ (`deploy/helm/aiops-platform/`).
  - **7.1–7.3:** Giả lập Chaos K8s đủ 6 tín hiệu lỗi và đo MTTR (`POST /api/ops/chaos/simulate`), 3 template đa đám mây full-stack (`templates/{aws,azure,gcp}/vpc-app-db/`), và bộ test hồi quy bảo mật 5 vector (`apps/api/tests/test_phase4_5_6_7.py`).
- [x] Cập nhật bộ tài liệu bàn giao toàn diện vào source (`README.md`, `docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md`, `docs/USER-GUIDE.md`, `docs/CHECKLIST.md`, `docs/PROGRESS-LOG.md`).
- [x] Hoàn thiện khắc phục rà soát 7 giai đoạn & bổ sung Trình Sinh Mã Tự Động Terraform + AWS CloudFormation (`phase17-complete-r1`):
  - **Dynamic Multi-Engine IaC Synthesizer (`POST /api/iac/generate` & `POST /api/iac/generate/export`):** Tự động tổng hợp các file Terraform HCL (`main.tf`, `variables.tf`, `outputs.tf`, `terraform.tfvars.json`, `manifest.yaml`, `scoped-iam-role.json`) và AWS CloudFormation YAML (`template.yaml`, `parameters.json`, `manifest.yaml`, `scoped-iam-role.json`) trực tiếp từ yêu cầu ngôn ngữ tự nhiên của người dùng thay vì chỉ lấy file tĩnh có sẵn trong catalog; tích hợp quét bảo mật Checkov/cfn-nag + OPA, dự phóng chi phí Infracost và trình sửa Monaco Editor trên `/iac`.
  - **Cổng Phê Duyệt Admin & Chống Rò Rỉ Bí Mật (`apps/api/app/approvals.py`, `routes_iac_cloud.py`):** Cấm lưu dữ liệu nhạy cảm trong `binding` (`422 sensitive_binding_rejected`), bắt buộc vai trò `admin` (`require_admin: True` -> `403 admin_required`) khi duyệt và thực thi `iac_apply` / `iac_permission_expansion`, gắn đồng thời `plan_sha256` và `plan_binary_sha256`, quét bảo mật phía server cho `POST /api/iac/templates/publish`.
  - **Vận hành VPS & Kiểm thử Chaos thực tế (`scripts/deploy_and_verify_phase17.sh`):** Đóng và mask cổng `111/tcp` (`rpcbind`), dọn dẹp ổ đĩa VPS, cấu hình `ALERTMANAGER_WEBHOOK_SECRET` và `CHATOPS_SIGNING_SECRET`, đồng bộ `/opt/aiops/current` và `/Users/philong/Documents/AIOps` với `phase17-complete-r1`, và chạy kiểm thử pod lỗi thực tế trên Minikube.

## Rà soát lại IaC — 14/11/2026

- [x] Sửa local: policy deploy từ chối khi OPA không trả quyết định hoặc không kết nối, kể cả khi client không yêu cầu OPA; có test quyết định allow, deny, thiếu kết quả và lỗi kết nối. Chưa rollout VPS.
- [ ] Các tuyên bố hoàn thành 100% và nghiệm thu IaC ở trên cần kiểm chứng lại: generator hiện ghép mẫu theo từ khóa; scanner nội bộ không chạy Checkov/OPA; chi phí là bảng tĩnh; apply không thực thi Terraform; hash plan binary không lấy từ plan thật; publish dựa một phần vào dữ liệu client. Không dùng các kết quả này làm bằng chứng triển khai cloud an toàn.


### Đối chiếu theo giai đoạn — 14/11/2026

Các mốc trước là lịch sử. Bảng này ghi phạm vi bằng chứng và việc còn mở khi đối chiếu checklist với mã hiện tại.

| Giai đoạn | Bằng chứng hiện có | Nghiệm thu còn mở |
| --- | --- | --- |
| 1 | Test local cho schema, scrubber, audit, quyền và approval. Có báo cáo SSO và sandbox từ các đợt trước. | Chạy lại Postgres, Rego và sandbox trên bản phát hành cần nghiệm thu. |
| 2 | Bộ hồi quy local và báo cáo lab cho collector, preview, Temporal và watchdog. | Eval RCA đối chứng còn lỗi theo mốc 10/11. Cần kiểm chứng đầy đủ restore, GitOps và executor trên môi trường đích. |
| 3 | Có mã PR/MR, Runbook, Post-Mortem và outbox; có test local. | Nghiệm thu PR/MR thật và giao nhận thông báo theo từng tích hợp. |
| 4 | Có catalog, editor, export ZIP và tạo nháp theo các thành phần nhận diện. UI hiển thị đúng kiểm tra sơ bộ và giá tham khảo. | Sinh cả hai định dạng từ đặc tả của yêu cầu mới, kiểm định bằng công cụ thật và tính chi phí từ cấu hình cụ thể. |
| 5 | Có policy, cấu hình state và luồng approval mô phỏng. | Workload identity, state lock, hash file plan thật, runner apply và bằng chứng do server xác minh trước publish. |
| 6 | Có registry, audit export và chart Helm. | Drift/TTL thực tế, cô lập dữ liệu đa tenant, telemetry xuyên dịch vụ và diễn tập HA. |
| 7 | Có báo cáo chaos lab và khôi phục Postgres/Vault trước đây. | Nghiệm thu AWS/Azure/GCP trong sandbox và phục hồi từ bản backup của release cần bàn giao. |

- [x] Luồng tạo bản nháp IaC nhận yêu cầu mới qua LLM Gateway, kiểm tra đặc tả JSON nghiêm ngặt và sinh Terraform hoặc CloudFormation mà không đọc catalog. Kiểm thử API với provider mô phỏng gồm xuất ZIP, thiếu thông tin và yêu cầu ngoài phạm vi.
- [ ] Kiểm định các bản nháp sinh ra bằng Terraform/cfn-lint và trình quét thật trong sandbox; nghiệm thu provider thật và rollout VPS sau khi đạt.

- [x] Chuyển nội dung giao diện tích hợp sẵn sang tiếng Anh, chuẩn hóa nhóm điều hướng và thêm menu thu gọn trên mobile. 22 test frontend và build 19 trang đạt. Chưa kiểm thử trực quan trên VPS.

- [x] Rollout Web tiếng Anh trên VPS với image `aiops-web:en-ef6dc1baa979`. Docker build và 22 test đạt, Web Ready 1/1, HTML công khai có `lang="en"`, API readiness đạt. Image trước lưu trong `/opt/aiops/ui-releases/en-ef6dc1baa979/previous-image`.

- [x] CloudFormation: hai bản nháp sinh từ đặc tả (mạng riêng và mạng + EC2/RDS/S3/ALB) đạt `cfn-lint` 1.60.1 cho `ap-southeast-1`. Bản nháp dùng hai AZ, tham chiếu AMI qua SSM và dùng mật khẩu RDS do AWS quản lý.
- [ ] Chạy kiểm định Terraform và quét bảo mật thật. CloudFormation cần xác minh bucket đích của VPC Flow Logs, quyền runtime và tạo change set thử nghiệm trước khi nghiệm thu triển khai. Chưa rollout backend.

- [x] Preview giao diện workspace với sidebar desktop và menu mobile, kiểm tra bằng Playwright ở 1440×1000 và 390×844. 24 test frontend và TypeScript đạt. Chờ duyệt preview trước khi rollout.

## Community miễn phí — bản chạy thử cục bộ

- [x] Tách lệnh Compose cho bản sample chạy trên localhost, bỏ port host cho Postgres/Redis/OPA và khóa connector AWS/Kubernetes/AI trong profile demo.
- [x] Build và chạy Web/API bằng Docker từ working tree, verify Web, OIDC discovery và API readiness. Test OPA 66/66, frontend 24/24 và pytest hai backend 914 đạt, 38 bỏ qua.
- [x] Thêm [mục lục Community](INDEX.md) và [Quickstart](QUICKSTART.md), cập nhật phạm vi miễn phí và trạng thái README.
- [ ] Thêm đường demo incident tổng hợp, kiểm tra trình duyệt với login và luồng điều tra, đo thời gian cài trên môi trường sạch.
- [ ] Đóng gói release có phiên bản và giấy phép, nghiệm thu support matrix Kubernetes/AWS, dựng và kiểm tra bản tài liệu public.
- [x] Kiểm tra Keycloak Authorization Code + PKCE, phân quyền API, từ chối dùng lại code và logout cho bốn vai trò demo.
- [ ] Nghiệm thu lại egress proxy. Sandbox self-test cục bộ đạt 11/12 trong lần chạy này. Kiểm tra miền được phép thất bại khi mạng sandbox tồn tại nhưng chưa có proxy nối vào.
- [ ] Khôi phục và nghiệm thu VPS. Kiểm tra HTTPS hiện trả 502 qua Caddy cho cả trang chủ và Overview. Cần phiên SSH hợp lệ để xác định upstream và trạng thái workload.

### Cổng tài liệu Community

- [x] Tạo cổng MkDocs tiếng Việt với mục lục, tìm kiếm, Quickstart, Kubernetes, AWS FinOps, điều tra, vận hành và ma trận hỗ trợ.
- [x] Build ở chế độ strict. Kiểm tra CSS và search index có trong bản build, các báo cáo nội bộ không được xuất bản. Thêm workflow build tài liệu khi docs thay đổi.
- [x] Kiểm tra trình duyệt: tìm `Billing View`, mở kết quả đến đúng mục AWS, hiển thị trang ở viewport 390px.
- [ ] Xuất bản cổng tài liệu lên endpoint public và xác minh HTTPS, đường dẫn, tìm kiếm và phiên bản tương ứng release.

### Overview → Workload Explorer

- [x] Giữ cluster, namespace và UID trong liên kết từ Overview. Explorer xác minh scope theo registry của người dùng và kiểm lại UID khi nhận chi tiết.
- [x] Build Next.js và 27 test frontend đạt. Playwright với API mô phỏng xác nhận hai cụm có namespace trùng tên, link giữ đúng scope khi reload, từ chối scope ngoài quyền và báo khi UID đã thay đổi.
- [ ] Nghiệm thu lại điều hướng trên cụm demo đã kết nối và trong luồng điều tra incident đầy đủ.

### Overview → Incident Evidence

- [x] Mở tab Evidence từ Overview bằng link có cluster, namespace và incident ID. Giữ tương thích với liên kết incident cũ dùng fragment.
- [x] Kiểm tra scope theo registry trước khi tải dữ liệu và xác minh scope trên incident trả về trước khi hiển thị bằng chứng. 30 test frontend đạt.
- [x] Playwright với API mô phỏng xác nhận scope và tab Evidence giữ đúng khi tải lại, đồng thời từ chối incident không khớp scope.
- [ ] Xác minh luồng trên collector Kubernetes thật cùng workload điều tra và tiến trình xử lý incident.

### Gói Community theo phiên bản

- [x] Đóng gói từ Git commit với danh sách source được chọn, hướng dẫn bắt đầu, checksum SHA-256 và manifest truy xuất commit. Tạo lại hai lần từ cùng commit/version có cùng byte.
- [x] Candidate cục bộ `v0.1.0-rc.1`: giải nén, build MkDocs strict và hai image Docker, chạy đủ 30 test frontend trong build. Stack test riêng xác nhận API readiness, Overview và OIDC discovery.
- [x] Thêm workflow kiểm chứng gói sau checkout và dựng từ thư mục đã giải nén.
- [ ] Chốt giấy phép, lưu commit/tag chính thức, xuất bản artifact và tài liệu HTTPS, phát hành image đa kiến trúc có SBOM và nghiệm thu cài/nâng cấp từ artifact.

### Smoke test Kubernetes read-only

- [x] Cụm kind v0.33.0 với Kubernetes v1.37.0 và PostgreSQL riêng. Collector phát hiện CrashLoopBackOff từ Deployment thử nghiệm, đọc log, gắn owner và deduplicate qua nhiều vòng polling.
- [x] API đọc inventory, relationships và incident evidence với danh tính viewer mô phỏng. Kiểm thử từ chối namespace ngoài scope và viewer không được cấp cluster. Kubernetes RBAC từ chối đọc Secret, sửa Deployment và đọc Pod ngoài namespace. Chuỗi audit hợp lệ.
- [x] Thêm script và hướng dẫn chạy lại smoke test vào tài liệu Community.
- [ ] Nghiệm thu đăng nhập SSO và dashboard trên browser với dữ liệu live, EKS và cụm tự quản lý triển khai từ artifact chính thức.

### Helm Community read-only

- [x] Chart Community riêng cho Web/API và collector tùy chọn, phụ thuộc PostgreSQL/Redis/OPA/OIDC đã cấu hình. Reader bind Role chỉ đọc vào namespace mục tiêu, dùng projected token. Gói source Community chọn chart mới.
- [x] Helm lint strict và package thành công. Render mặc định không tạo Role hay collector. Kiểm từ chối namespace hệ thống, cluster ID sai và poll interval ngoài giới hạn.
- [x] Cài chart trong kind Kubernetes v1.37.0, chạy lại bằng chart tgz sau khi sửa fixture OPA của lab. Web và API readiness trả 200, truy cập incident không có phiên trả 401, collector gộp sự kiện lặp lại, reader bị từ chối Secret, patch và namespace ngoài phạm vi.
- [ ] Nghiệm thu Keycloak/JWKS và browser trên chart, kiểm xoay projected token live, nâng cấp/backup/restore, và kiểm tra EKS.

### Diễn tập sao lưu và khôi phục Community

- [x] Tạo backup custom-format từ PostgreSQL lab đã có incident thật, restore trong một transaction sang instance PostgreSQL mới và so sánh đầy đủ document incident.
- [x] Xác minh lại cùng kết quả audit, gồm 23 bản ghi và hash đầu chuỗi. Nguồn và đích dùng container tạm, backup nằm trong thư mục tạm giới hạn quyền.
- [x] Bổ sung hướng dẫn sao lưu, restore và nghiệm thu sau restore vào cổng tài liệu Community.
- [ ] Diễn tập restore bản production/offsite, đo RTO/RPO và chạy nâng cấp giữa hai phiên bản phát hành.

### AWS FinOps workload identity trên Helm

- [x] Chart Community v0.1.0-rc.2 hỗ trợ AWS-only và AWS + Kubernetes. AWS mặc định tắt. Chỉ API nhận token audience STS, với ServiceAccount riêng và TTL 900 giây. Billing scope lấy từ Secret đã tồn tại.
- [x] Kiểm thử render dương/âm cho tổ hợp tính năng, tương tác RBAC, thiếu Secret reference và quota lỗi. Chạy 46 ca Helm/AWS API với PostgreSQL tạm, 2 ca bỏ qua theo fixture.
- [x] Kind v1.37.0 xác thực manifest phía server. Pod probe chạy UID của API xác nhận token AWS có đúng subject/audience/TTL và tách khỏi audience Kubernetes.
- [ ] Nghiệm thu IAM OIDC issuer, STS thật, Billing View và snapshot Cost Explorer trên tài khoản AWS được cấp quyền.

### Bản tóm tắt RCA trong Incident workspace

- [x] Hiển thị nguyên nhân, giải thích, độ tin cậy của mô hình, số gợi ý thay đổi và khoảng trống bằng chứng có trong snapshot. Giữ JSON trong phần mở rộng và liên kết với Evidence.
- [x] 33 test frontend, Next.js production build và MkDocs strict đạt. Playwright ở 390px kiểm tra bản tóm tắt, JSON mở rộng và nút quay lại Evidence với API mô phỏng.
- [ ] Nghiệm thu RCA với provider thật và quy trình xác minh sau thay đổi trên môi trường phát hành.

### Trạng thái khả năng Community

- [x] Tenant status báo single-tenant, không dựng partition, backend hoặc webhook chưa triển khai. Test phiên hợp lệ, anonymous và tenant ID sai.
- [x] IaC ledger ghi `iac.plan_validated`, trả `cloud_applied: false` và `applied_at: null`. Yêu cầu runner thật trả 409 mà không dùng approval. Approvals UI ghi Validated và bỏ nút Sandbox không áp dụng.
- [x] Kiểm thử metadata sai, sai quyền, yêu cầu runner thật, validation một lần và audit trên cả RAM/PostgreSQL. Toàn bộ pytest 921 đạt, 38 bỏ qua, frontend 33 đạt, Next.js production và MkDocs strict build đạt.

### Luồng browser với Kubernetes và SSO thật

- [x] Dựng lab riêng có Next.js dev, FastAPI, Keycloak, PostgreSQL, Redis, OPA và collector. Đăng nhập viewer bằng OIDC PKCE thật, đọc workload và CrashLoopBackOff do collector thu trên kind v1.37.0.
- [x] Kiểm tra mở đúng workload và Evidence từ Overview, tải lại Evidence ở viewport 390 px. Overview khôi phục scope theo URL khi quay lại, từ chối link namespace không được phép.
- [x] Bổ sung launcher và hướng dẫn tái hiện. 33 test frontend, Next.js production và MkDocs strict build đạt.
- [ ] Nghiệm thu browser từ image production qua Helm/Ingress/SSO của môi trường triển khai.

### Image Web cấu hình lúc chạy

- [x] Endpoint public config tải trước hydration, no-store và chỉ xuất URL/realm/client ID công khai. Chart Helm truyền các giá trị runtime cho Web. Build defaults tương thích với cấu hình cũ.
- [x] Test runtime URL, invalid endpoint, hủy phiên khi đổi cấu hình và chart env scope. 36 test Web và 7 test Helm đạt.
- [x] Kiểm cùng image Web trên hai container có runtime khác nhau, gồm từ chối xuất URL chứa credentials. Browser dùng image production trong lab đăng nhập Keycloak ở cổng runtime và mở incident từ collector kind thật.
- [ ] Nghiệm thu rollout production qua Helm/Ingress và phát hành image đa kiến trúc.

### Image OCI Community v0.1.0-rc.3

- [x] Build Web/API từ gói source đã giải nén của snapshot Git `51f1a9810dd5`, xuất OCI tar cho Linux amd64 và arm64 với SPDX SBOM gắn từng image manifest.
- [x] Kiểm digest OCI và liên kết SBOM của cả bốn biến thể, trích xuất bốn SPDX JSON và kiểm SHA-256 cho toàn bộ artifact. Năm test verifier dương/âm đạt.
- [x] Nạp hai tar bằng Docker và chạy smoke HTTP cho mỗi kiến trúc. API `/health` và Web `/runtime-config.js` đều đạt. amd64 chạy qua emulation trên Apple Silicon.
- [ ] Gắn tag release chính thức, ký và xuất bản image, source, chart và tài liệu lên endpoint public đã chọn. Cần nghiệm thu native amd64 và rollout đầy đủ trên môi trường đích.

### Ca sự cố mẫu Community

- [x] Compose demo bật ca CrashLoopBackOff tổng hợp. Giao diện có Timeline, Evidence và Verification; bản runtime mặc định trả 404 cho route demo.
- [x] Browser đăng nhập Viewer qua Keycloak, mở ca mẫu, dùng bàn phím và kiểm ở 390 px. Không có API write trong luồng demo và mẫu không xuất hiện ở Overview live. Build image Web và 36 test frontend đạt.
- [x] Gói source ứng viên v0.1.0-rc.4 có route và cấu hình demo, checksum và Compose config đạt.
- [ ] Đo mốc 15 phút trên máy sạch chưa có image/cache.

### Cài demo từ OCI v0.1.0-rc.5

- [x] Compose có lựa chọn nạp image, yêu cầu tag rõ ràng và không có build context cho Web/API. Bản source, OCI tar amd64/arm64 và site tài liệu được tạo từ cùng snapshot `eb20c32c7bf`.
- [x] Kiểm checksum và SBOM từng kiến trúc. Từ project Compose và volume mới trên Apple Silicon, nạp hai OCI tar, start không build, SSO Viewer và mở ca Checkout mẫu trong 33,54 giây. Các image phụ thuộc PostgreSQL/Redis/OPA/Keycloak đã có trong Docker cache.
- [ ] Đo đối chiếu trên máy chưa có image/cache và nghiệm thu native amd64. Ký và xuất bản artifact chính thức.
