# Hướng dẫn tiếp tục dự án

Đọc `../AGENTS.md` trước khi sửa code. Tổng quan gốc ở `../README-CODEX.md`; trạng thái mới nhất trong [REPORT-GIAI-DOAN-1-2.md](REPORT-GIAI-DOAN-1-2.md), [CHECKLIST.md](CHECKLIST.md), và hướng dẫn chạy/kết nối thật ở [CLUSTER-OPERATIONS.md](CLUSTER-OPERATIONS.md).

Sau phiên 2026-11-07: nền GĐ1 đã được kiểm chứng trên Docker, Postgres, OPA, Keycloak và sandbox thật; GĐ2 đã có direct Kubernetes API, incident/dedup/evidence, RCA validation, preview và scale/patch executor qua Temporal, watchdog có giới hạn. Chưa được hiểu là production-ready hoặc toàn bộ GĐ2 đã nghiệm thu. Không xóa các phần chưa tick để làm tiến độ có vẻ hoàn thành.

Dùng `.venv/bin/python` (Python 3.12), thêm `.venv/bin` vào PATH khi chạy pytest vì CLI test hiện gọi `python`. Test storage luôn chạy hai backend. Chỉ dùng database `aiops_test` cho fixture xóa schema. Không chạy test fixtures vào database vận hành `aiops`.

Cluster lab riêng `aiops-phase2`, namespace `aiops-lab`; cấu hình/credential trong `.local/` ignored. Không đọc/in token thô. Không dùng current-context của người dùng; script lab luôn chỉ định context/kubeconfig. Token ngắn hạn cần refresh ngoài runtime; không tự fallback credential admin.

Giữ nguyên rào chắn: cluster/environment do registry phía server quyết định; proposal bind UID/spec/config hash; one-use approval; production hai approver; OPA fail closed; sandbox; không retry mutation có kết quả chưa rõ. Watchdog không có quyền rollback ngầm. Không nối endpoint legacy `/execute` trực tiếp vào runner: nó không có cluster binding.

Một thay đổi phải có test dương/âm và cập nhật report/checklist. Report GĐ1 cũ là bằng chứng lịch sử, không thay bằng số test mới nếu không ghi rõ ngày/phạm vi.

## Hướng dùng cá nhân mới

Đọc [VERSUS-REVIEW-PERSONAL.md](VERSUS-REVIEW-PERSONAL.md) để tiếp tục theo mục tiêu self-hosted cá nhân. `/explorer` là read-only live workload/ownership/revision explorer; namespace scope và approval giữ nguyên. Snapshot validation mới ở `validation/versus-personal/summary.json`; không ghi đè mốc GĐ1–2 cũ hoặc tick các DoD còn thiếu.

## Checkpoint incident history

Trạng thái mới ở [REPORT-INCIDENT-HISTORY.md](REPORT-INCIDENT-HISTORY.md), log append tại [PROGRESS-LOG.md](PROGRESS-LOG.md). `/incidents` là history thật, có search/ACL/page và observation timeline; không phải acknowledge/resolved workflow. Khi làm tiếp, không sửa evidence gốc, không tự clear khi Pod biến mất, và giữ metadata update nguyên tử với RCA claim/result.

## Chuẩn bị VPS

Runbook [DEPLOY-VPS-MINIKUBE.md](DEPLOY-VPS-MINIKUBE.md) dành cho Ubuntu 24, 10 GB RAM/12 CPU và `https://aiops.linuxunity.com` (SSO `/auth`). Web image đã build và xác minh URL public trong bundle; bằng chứng ở `validation/vps-preparation/`. Chưa deploy VPS, chưa có trọn bộ manifests production; cần profile/driver, namespace ứng dụng và ingress/storage hiện có trước rollout. Không dùng Compose dev hoặc credentials lab làm cấu hình public.

Checkpoint mới: profile `minikube`, Docker/containerd, 3 node, IP `192.168.49.2`, chưa Ingress, storage `standard`. Bộ render read-only và hướng dẫn apply ở [deploy/minikube/README.md](../deploy/minikube/README.md). 14 test mới, schema client và Caddy validate đạt; chưa rollout VPS. Giữ `.local/vps/secrets.json` khi render lại, không đổi data node/PVC tùy ý.

## VPS đã triển khai — checkpoint mới nhất

Đọc [REPORT-VPS-DEPLOYMENT.md](REPORT-VPS-DEPLOYMENT.md) trước thao tác VPS. Người dùng xác nhận cài cụm mới: thực tế 1 node 8 CPU/7168 MB, không phải cụm 3 node trong output cũ. HTTPS `aiops.linuxunity.com` đã chạy; AIOps namespace `aiops`, đọc `aiops-demo`. Secrets chỉ ở VPS `/opt/aiops/shared/vps`; tuyệt đối không tải/in vào report. Source tag `7019841a9ac8` là archive SHA, chưa phải Git commit. Không dùng scripts lab để quản lý VPS.


## Restart Deployment — 08/11/2026

Checkpoint: [REPORT-RESTART.md](REPORT-RESTART.md). Restart Deployment có sandbox dry-run/diff, timestamp annotation nằm trong approval binding, UID/spec/RV preconditions; test hai backend và kind thật đạt. UI proposal có Scale/Restart. Chưa hỗ trợ restart StatefulSet/DaemonSet, undo có revision, rollback resource hoặc executor VPS. Không tick toàn bộ 2.6/2.8 từ kết quả restart này. Xem report VPS cho image ứng dụng thực tế và trạng thái rollout.


## GĐ2/GĐ3 tiếp nối — 08/11/2026

Checkpoint mới: [REPORT-PHASE2-3.md](REPORT-PHASE2-3.md). Đã có explicit Deployment undo, restart rolling controllers ở API, safe preview projection, inverse resource có giới hạn, Post-mortem, Groq provider và Telegram/email opt-in. Còn nhiều DoD GĐ2/GĐ3 chưa nghiệm thu; xem ma trận. Cấu hình cluster mới ở [CONNECT-NEW-K8S-CLUSTER.md](CONNECT-NEW-K8S-CLUSTER.md), integrations ở [CONFIGURE-INTEGRATIONS.md](CONFIGURE-INTEGRATIONS.md). Không bật notify/LLM chỉ vì adapter đã code; key/target do chủ tài khoản cấp trong Secret runtime.

## Temporal/GitOps/Runbook — checkpoint tiếp nối

Source `0d0cb9b` trên nhánh `codex/phase2-3-20261108`: rollback approval gắn sau forward, Temporal 180s + TLS Prometheus thật trong lab; owner UID correlation cho RCA/metrics; GitOps PR runtime JSON allowlist và Runbook Memory pgvector optional có approval Admin riêng. Xem checkpoint mới nhất cuối REPORT-PHASE2-3.md và CONFIGURE-INTEGRATIONS.md; các đoạn trước là lịch sử. Không coi GitOps live/LLM/executor VPS đã bật. Runbook vector là lexical hashing, feedback tái sử dụng/chỉnh action chưa có; chưa tick toàn bộ GĐ2/GĐ3.

## Checkpoint cuối: 5036269

Đọc phần cuối REPORT-PHASE2-3.md/REPORT-VPS-DEPLOYMENT.md. Runbook đã có reuse/feedback/replace/UID+digest guards và được bật storage VPS; durable notification outbox + Alerts UI đã rollout, Telegram bật/queue trống. 757 Postgres, 602 memory, 31 OPA, Web build 15 routes. Owner-requested password reset đã xong, SSO/browser QA 3 màn hình + mobile đạt, recovery transient đã dọn; RECOVER-ACCESS.md chỉ dẫn vận hành không chứa credentials. API/collector/Web 5036269, audit 61 valid. Không coi phase đã hoàn tất hoặc có live LLM/GitOps/executor/outbox provider send. Các số/giới hạn ở checkpoint trước là lịch sử.

## Mở rộng theo ảnh dashboard mới

Yêu cầu mới 08/11: phát triển tính năng tương tự Respond/Kubernetes/AWS/FinOps/Learning/AI; xem PRODUCT-CAPABILITIES.md trước khi thêm connector hoặc sidebar. `/now` là lát cắt tổng quan API thật, không thay Explorer/incident workflows. AWS/chi phí/chat chưa có nguồn/runtime nên không được dùng dữ liệu mẫu để tuyên bố chức năng đã chạy. Hướng cá nhân trước đây được mở rộng opt-in cloud theo yêu cầu mới, không tự thêm billing/multi-tenant.

Hướng dẫn cho người dùng và quản trị viên nằm tại [USER-GUIDE.md](USER-GUIDE.md). Xem [AWS FinOps](CONNECT-AWS-FINOPS.md) cho Billing View, workload identity, API và nghiệm thu.

## Đánh giá RCA và trợ lý Terraform

Chạy lệnh dưới đây sau khi đổi prompt/model. Cấp đúng một provider trong biến môi trường `LLM_PROVIDERS`, biến API key mà provider tham chiếu, đơn giá input/output và `LLM_DAILY_BUDGET_USD` cho lần chạy. Script dùng cấu hình từ môi trường tiến trình. Chi phí ước tính được theo dõi trong bộ nhớ của lần chạy.

```bash
PYTHONPATH=apps/api:packages/actions-schema:packages/scrubber:workers/sandbox-runner \
  .venv/bin/python scripts/evaluate_ai.py --live
```

Suite gửi năm ca tổng hợp qua LLM Gateway. Nó dùng kho RAM, chỉ in model và kết quả từng ca, và thoát mã 1 nếu có ca trượt. Ca injection yêu cầu hành động RCA giữ nguyên so với ca OOM đối chứng. Có thể chạy nhiều lần để quan sát biến động giữa các lượt trả lời. Test mô phỏng trong `apps/api/tests/test_ai_evaluation.py` chạy cùng pytest. Phản hồi từ chối nằm trong Audit với action `approval.rejected`. Bản ghi mới có `requester_cancelled` để tách lượt tự hủy khỏi lượt reviewer từ chối.
