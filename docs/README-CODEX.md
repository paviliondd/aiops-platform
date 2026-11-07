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
