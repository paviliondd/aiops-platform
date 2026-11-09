# Checklist triển khai (bản gốc, đã cập nhật tiến độ)

Nền tảng điều khiển hợp nhất (Unified Control Panel) gồm 2 phân hệ:

1. **K8s AIOps:** phát hiện sự cố Pod, AI phân tích nguyên nhân gốc (RCA), đề xuất khắc phục, Admin duyệt rồi mới thực thi.
2. **ChatOps IaC:** chat bằng ngôn ngữ tự nhiên, chọn template theo cloud provider (AWS / Azure / GCP), quét bảo mật, ước tính chi phí, Admin duyệt rồi mới `apply`.

> README này là **checklist triển khai để vibe code**: làm tuần tự từ trên xuống, mỗi mục có tiêu chí hoàn thành (DoD) và gợi ý prompt.

---

## 0. Nguyên tắc bất biến (đọc trước khi code)

Dán nguyên mục này vào đầu mỗi phiên vibe code (hoặc vào file `CLAUDE.md` / `.cursorrules`).

- [ ] **P1. Mọi hành động ghi đều cần Admin Approve.** Hot-fix, tạo PR, `terraform apply`, lưu phương án vào bộ nhớ, xuất bản template. AI chỉ có quyền *đề xuất*.
- [ ] **P2. Phê duyệt gắn với nội dung.** Approval lưu `sha256` của action/plan; hết hạn sau 10 phút; người duyệt khác người yêu cầu; Production cần 2 người.
- [ ] **P3. AI không xuất lệnh shell tự do.** AI chỉ trả JSON theo schema hành động (ví dụ `patch_resource`, `rollout_restart`, `scale`). Backend kiểm allowlist + OPA rồi mới dựng lệnh.
- [ ] **P4. Log / event / manifest là dữ liệu không đáng tin** (có thể chứa prompt injection). Luôn bọc trong khối dữ liệu, không bao giờ coi là chỉ thị.
- [ ] **P5. Mọi lệnh chạy trong Sandbox tạm thời** (container/Job tự hủy, không có credentials dùng chung, egress theo allowlist).
- [ ] **P6. Least privilege ở mọi tầng:** ServiceAccount K8s, role cloud theo từng template, không `*` trong IAM.
- [ ] **P7. Không lưu secret thô.** Dùng Vault / STS / OIDC / federation. Log và prompt gửi LLM phải qua bộ lọc bí mật.
- [ ] **P8. Mọi sự kiện quan trọng ghi Audit Log** (ai, làm gì, lúc nào, hash nội dung).
- [ ] **P9. Tên model LLM nằm trong cấu hình**, không hard-code.
- [ ] **P10. Mỗi tính năng có test.** Ưu tiên test cho guardrail (từ chối hành động nguy hiểm).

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
- [ ] **2.3 Gom ngữ cảnh.** Logs + Events + manifest YAML + metrics Prometheus, tất cả qua scrubber.
  - DoD: gói ngữ cảnh không chứa bí mật; có giới hạn kích thước.
- [x] **2.4 Dedup & chấm điểm sự cố.** Gộp cảnh báo trùng, xếp mức độ; không gọi LLM lặp lại cho cùng một sự cố.
- [ ] **2.5 AI RCA Agent (LangGraph).** Đầu vào ngữ cảnh đã làm sạch, đầu ra JSON: nguyên nhân, giải thích, độ tin cậy, danh sách hành động theo schema ở 1.5.
  - DoD: test chống prompt injection (log chứa câu lệnh "bỏ qua chỉ dẫn trước đó" không làm đổi hành động).
- [ ] **2.6 Xem trước tác động.** Chạy `kubectl diff` và `--dry-run=server` trong Sandbox, hiển thị kết quả cạnh nút Approve.
- [ ] **2.7 Incident Dashboard.** Danh sách sự cố, chi tiết RCA, diff, nút `Approve & Hot-fix` / `Approve & GitOps PR` / `Reject`.
- [ ] **2.8 Thực thi hot-fix sau Approve.** Temporal workflow: kiểm tra approval hợp lệ, OPA, chụp snapshot manifest, chạy trong Sandbox.
  - DoD: không có approval hợp lệ thì không chạy; snapshot lưu trước khi vá.
- [ ] **2.9 Watchdog 3–5 phút.** Theo dõi trạng thái Pod **và** tỷ lệ lỗi/độ trễ từ Prometheus; xấu đi thì tự hoàn tác từ snapshot (`rollout undo` hoặc khôi phục manifest) và ghi Audit Log.
  - DoD: test mô phỏng bản vá gây lỗi thì tự hoàn tác.
- [ ] **2.10 Phát hiện GitOps.** Nếu workload do ArgoCD/Flux quản lý thì hot-fix bị cảnh báo và đề xuất đường PR.

Tiến độ chi tiết phiên 07/11:

- [x] Registry server-side nhiều cluster; HTTPS/CA; short-lived reader token; ACL theo OIDC sub/namespace.
- [x] Reader RBAC thật: pods/log được phép; secrets/patch/delete namespace bị chặn.
- [x] Worker polling 15 giây; sáu signal có unit tests; CrashLoop trên kind thật. Chưa nghiệm thu DoD 2.2 vì chưa chaos thật đủ sáu loại và chưa đo latency.
- [x] Context Pod/events/log hiện tại và previous; scrub trước Postgres; giới hạn response/context.
- [ ] Xác minh Prometheus thật và context metrics đầy đủ (2.3).
- [x] Dedup unique fingerprint, severity cơ bản, RCA claim một lần; concurrency trên cả hai backend.
- [x] RCA JSON validation, untrusted evidence wrapper, cross-namespace/shell rejection bằng test mô phỏng.
- [ ] RCA provider thật và eval semantic prompt injection (2.5; chủ dự án chọn chưa gọi LLM thật).
- [x] Dry-run/diff + cluster/UID/spec/config binding cho scale/resources patch.
- [x] Preview/execution restart cho Deployment đang chạy; timestamp/hash/UID/resourceVersion binding, sandbox và test hai backend + kind thật (08/11, xem REPORT-RESTART.md).
- [x] Undo Deployment bind revision/ReplicaSet UID/template hash; sandbox thật trên kind đạt (08/11, REPORT-PHASE2-3.md).
- [x] Restart RollingUpdate StatefulSet/DaemonSet ở API, test dương/âm; chưa nghiệm thu runtime hai controller này.
- [ ] Undo StatefulSet/DaemonSet và encrypted snapshot/restore manifest đầy đủ (2.6/2.8).
- [x] `/clusters` live: login, Pod/log/incidents/evidence, analyze, scale proposal; Approvals có binding/result.
- [ ] GitOps PR UX/integration, timeline/recovery UI và mobile QA (2.7).
- [x] Scale thật qua Docker sandbox, OPA/Postgres/approval; chống replay và unknown outcome; Temporal thật.
- [x] Temporal timer 180s + rollout; không có metrics trả unknown. Approved inverse scale và từ chối rollback sai scope có tests.
- [x] Watchdog 180 giây với Prometheus TLS thật và inverse resource patch có approval riêng trong lab (2.9). Xem [bằng chứng Temporal/Prometheus](validation/phase2-3/temporal-prometheus-lab.json).
- [ ] Nghiệm thu watchdog trên VPS và khôi phục từ snapshot manifest đầy đủ (2.8–2.9).
- [x] Nhận marker ArgoCD/Flux và chặn hot-fix đã nhận diện.
- [ ] Kiểm chứng Argo/Flux thật và owner-chain đầy đủ (2.10).

### Giai đoạn 3 — GitOps PR, Runbook Memory, Post-Mortem

- [ ] **3.1 GitOps PR.** Khi chọn `Approve & GitOps PR`: tạo nhánh, sửa `values.yaml`/manifest, mở PR trên GitHub/GitLab.
  - DoD: PR chứa mô tả RCA và link incident; không push thẳng vào nhánh chính.
- [ ] **3.2 Runbook Memory.** PostgreSQL + pgvector.
  - Chỉ lưu khi: Admin đã Approve, Watchdog xác nhận ổn, Admin đồng ý lưu.
  - Dấu vân tay sự cố: loại lỗi, workload, namespace, mẫu log chuẩn hóa, phiên bản image.
  - Lần sau: hiển thị phương án cũ như **gợi ý**, kèm số lần dùng thành công/thất bại và khác biệt so với ca cũ; vẫn phải Approve.
  - Không lưu phương án bị Reject/rollback; có hạn dùng; Admin sửa/tắt/xóa được.
  - DoD: test ca lặp lại dùng bộ nhớ; test ca giống bề ngoài nhưng sai ngữ cảnh thì AI phân tích lại từ đầu.
- [x] **3.3 Post-Mortem Generator.** Markdown draft: timeline, RCA, action/execution được liên kết, MTTR ghi chưa xác định khi thiếu resolved workflow; checklist phòng ngừa. Viewer/namespace ACL và audit có test. Giới hạn 200 approval; chưa phải post-mortem tự xác nhận RCA/MTTR.
- [ ] **3.4 Thông báo & duyệt qua Slack/Teams** (webhook Alertmanager làm nguồn cảnh báo thứ hai).

### Giai đoạn 4 — Phân hệ ChatOps IaC (MVP 2)

- [ ] **4.1 Catalog template theo provider** (`templates/aws|azure|gcp`). Mỗi template gồm `main.tf`, `variables.tf`, `outputs.tf`, `manifest.yaml` (phiên bản, mô tả, tham số, **danh sách quyền IAM tối thiểu**).
  - DoD: UI cho chọn provider rồi chọn template; template không có manifest bị từ chối.
- [ ] **4.2 Sinh role triển khai theo template.** Từ manifest sinh role/policy riêng; OPA chặn `*` ở action và resource.
  - DoD: test rego chặn wildcard; mỗi template có role riêng.
- [ ] **4.3 Chat UI + Monaco Editor.** Khung chat bên cạnh trình xem/sửa code, highlight Terraform/YAML.
- [ ] **4.4 IaC Agent.** AI chọn template và điền tham số; cần thêm quyền thì tạo yêu cầu riêng để Admin duyệt (AI không tự mở rộng quyền).
- [ ] **4.5 Validate + Security scan + vòng lặp tự sửa.** `terraform validate`/`cfn-lint`, Checkov/Trivy; lỗi thì đẩy lại cho AI sửa.
  - DoD: giới hạn 3–5 vòng; cấm comment bỏ qua check; hết vòng mà vẫn lỗi thì báo người dùng.
- [ ] **4.6 Quét plan JSON.** `terraform show -json` rồi chạy Checkov/OPA (Conftest) trên plan.
- [ ] **4.7 Infracost.** Hiển thị dự toán USD/tháng cạnh code; chặn nếu vượt ngân sách dự án (OPA).
- [x] **4.8 Export `.zip`** gồm mã nguồn template đã chọn và file tham số đã kiểm tra.

### Giai đoạn 5 — Triển khai trực tiếp lên Cloud

- [ ] **5.1 Credentials tạm thời.** AWS STS AssumeRole/OIDC, Azure Workload Identity Federation, GCP Workload Identity Federation; hoặc Vault. Không lưu khóa thô.
  - DoD: role chỉ tồn tại trong lúc chạy và giới hạn theo template.
- [ ] **5.2 Terraform State.** S3 backend mã hóa KMS, bật versioning, tách state theo dự án/tenant. Khóa state: dùng khóa native của S3 (`use_lockfile`) hoặc DynamoDB tùy phiên bản Terraform bạn chọn (kiểm tra tài liệu phiên bản đó).
- [ ] **5.3 `plan` → Approve → `apply`.** Lưu `plan` file và hash; `apply` đúng file plan đã duyệt; hash lệch thì từ chối.
  - DoD: sửa plan sau khi duyệt thì `apply` bị chặn.
- [ ] **5.4 OPA chặn nguy hiểm:** `terraform destroy` ở Production, instance vượt ngân sách, tài nguyên public.
- [ ] **5.5 Quy trình xuất bản template.** Template mới phải qua: Checkov + OPA trên plan + `plan` trong tài khoản sandbox, rồi Admin duyệt, ký và gắn phiên bản.

### Giai đoạn 6 — Vận hành thật & mở rộng

- [ ] **6.1 Đa cluster** (mỗi cluster một ServiceAccount quyền tối thiểu).
- [ ] **6.2 Drift detection** (`terraform plan` định kỳ) và môi trường có TTL tự hủy.
- [ ] **6.3 Bộ đánh giá chất lượng AI.** Tập sự cố mẫu + yêu cầu IaC mẫu, chấm tự động khi đổi prompt/model; lưu phản hồi từ `Reject`.
- [ ] **6.4 Quan sát nền tảng.** OpenTelemetry, metric/trace theo incident và job; cảnh báo khi Watchdog hoặc Sandbox lỗi.
- [ ] **6.5 Đa tenant, API/webhook công khai.**
- [ ] **6.6 Helm chart + HA + sao lưu/khôi phục** PostgreSQL và Vault.
- [x] **6.7 Trang Audit Logs** lọc theo người, hành động, thời gian và xuất JSON theo trang.

### Giai đoạn 7 — Kiểm thử toàn trình

- [ ] **7.1 Chaos test K8s:** giả lập `OOMKilled`, `CrashLoopBackOff`, `ImagePullBackOff`; đo MTTR.
- [ ] **7.2 Kịch bản IaC:** VPC + EC2 + RDS trên AWS từ template; Azure và GCP tương đương.
- [ ] **7.3 Kiểm thử bảo mật:** prompt injection qua log, bypass phê duyệt, sửa plan sau khi duyệt, template đòi quyền `*`, rò rỉ bí mật vào prompt.
- [x] **7.4 Kiểm thử khôi phục:** PostgreSQL AIOps từ backup trước rollout và Vault Raft từ snapshot, đều khôi phục thành công vào instance tạm trên VPS. Chưa nghiệm thu HA, backup ngoài VPS hoặc khôi phục SSO.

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

- [ ] Mọi hành động ghi có Approve hợp lệ và có bản ghi Audit Log.
- [ ] Không có đường nào cho AI chạy lệnh shell tự do hoặc tự bỏ qua phê duyệt.
- [ ] Mọi template có manifest quyền tối thiểu, không có `*`.
- [ ] Runbook Memory chỉ gợi ý, không tự chạy; Admin quản lý được.
- [ ] Đã pass bộ test ở Giai đoạn 7, đặc biệt các test bảo mật (7.3).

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
- [ ] Read-only investigation chat có evidence refs, call/token budgets, chống lặp tool.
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
- [ ] Cloud account registry/ACL + AWS read-only inventory/cost source; cần identity/account hợp lệ, không lấy root VPS làm cloud credential.
- [ ] FinOps totals/delta/details/export, waterfall reconcile, forecast/budget và savings evidence.
- [ ] Read-only investigation chat, Decisions/Analyses và learning shadow/detect sau eval.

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
- [x] Audit lọc trước khi phân trang và ghi nhận lượt xuất JSON. Kiểm thử memory và PostgreSQL đạt.
- [x] Khôi phục backup PostgreSQL AIOps vào instance tạm trên VPS và xác minh chuỗi audit. Thử khôi phục Vault Raft sang node cô lập khác và đọc lại đúng dữ liệu thử.
- [ ] Cloud apply thật vẫn cần workspace sandbox, workload identity, backend state và luồng phê duyệt gắn với plan. Xem [hướng dẫn Terraform và Audit](IAC-OPERATIONS.md).

- [x] AWS sandbox được chọn trước. Đã kiểm tra issuer Minikube và chuẩn bị hướng dẫn IAM OIDC, preflight chỉ đọc và workflow mẫu. Chờ tạo account scope, role và hai bucket để chạy preflight thật. Xem [thiết lập AWS sandbox](CONNECT-AWS-SANDBOX.md).
