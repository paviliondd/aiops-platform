# Báo cáo tiến độ — Incident history và observation lifecycle

Ngày 07/11/2026 (Asia/Ho_Chi_Minh). Trạng thái lát cắt: **đã triển khai và kiểm chứng**. Đây không phải nghiệm thu toàn bộ GĐ2 hoặc toàn dự án.

## Phạm vi

Tìm kiếm/lọc/phân trang incident phía server; ACL cluster/namespace trước count/page; timeline bounded cho detection, observation và RCA; giữ evidence gốc; giao diện lịch sử riêng. Trạng thái quan sát không phải acknowledgment/resolution hay xác nhận service phục hồi. Không mở đường ghi vào cluster hoặc bypass approval.

Checkpoint có timestamp: [PROGRESS-LOG.md](PROGRESS-LOG.md). Mốc GĐ1–2 và Explorer cũ giữ nguyên, không thay số test lịch sử.

## Quyết định

- Thiếu Pod hoặc lỗi quyền/kết nối không đồng nghĩa resolved.
- Pod Running với mọi container ứng dụng ready **và Pod Ready=True**, hoặc Pod Succeeded, được ghi “hiện không còn quan sát lỗi”, không tự kết luận SLO khỏe.
- Evidence/plan cũ không bị thay bằng dữ liệu một đợt scrape mới.
- Timeline tối đa 100 sự kiện trong document, giữ sự kiện đầu và có số sự kiện lược bỏ; audit runtime append-only tiếp tục tách biệt.
- Query literal, có giới hạn; không tìm kiếm raw Secret hoặc đọc toàn DB về client để lọc quyền.
- Không gọi LLM thật theo lựa chọn hiện hành của chủ dự án.

## Kết quả kiểm chứng

| Kiểm tra | Kết quả |
|---|---|
| Full pytest với Postgres thật | **524 passed, 14 skipped** |
| Full pytest memory | **442 passed, 96 skipped** |
| Web production build + TypeScript | Đạt, thêm `/incidents` |
| Browser local | SSO, history thật, tìm kiếm ra 0/1 kết quả, timeline và evidence tab đạt |
| Collector trên kind | Incident có observation/timeline; audit chain hợp lệ |
| Uvicorn access log | Query values bị bỏ khỏi log, xác nhận bằng HTTP thật |
| Workload mutation / LLM call | **0 / 0** trong lát cắt này |

Các skip giữ điều kiện backend/integration của suite; warning Starlette/httpx không phải failure. Tập focused tests là checkpoint trước khi thêm test legacy/readiness gate; số cuối là full suite phía trên.

Bằng chứng: [summary](validation/incident-history/summary.json), [Postgres](validation/incident-history/pytest-postgres.log), [memory](validation/incident-history/pytest-memory.log), [web build](validation/incident-history/web-build.log), [kind](validation/incident-history/live-cluster.json).

![Incident history thật](images/incident-history-live.png)

## API và thay đổi

- `GET /api/incidents`: query `cluster_id`, `namespace`, `q`, `severity`, `observation`, `analysis_status`, `limit` (1–100), `offset` (0–10000). Search literal trên ID/Pod/signals. Count và page chỉ tính scope/namespace hiện được cấp quyền, trước pagination; count/page dùng một snapshot Postgres repeatable-read.
- `GET /api/incidents/{id}`: kiểm lại namespace ACL hiện tại trước khi trả evidence/plan/timeline. Namespace bị gỡ khỏi registry làm record cũ không còn truy cập được.
- `GET /api/incidents/{id}/timeline`: cùng ACL, trả history bounded và evidence hash; ghi audit metadata.
- Observation: `observed` / `not_observed` / `unknown`, có `checked_at` và `changed_at`. Scan cũ không được ghi đè scan mới. Pod biến mất là unknown; scan lỗi không được clear incident.
- Legacy incident không có lifecycle được đọc là unknown, có mốc detection từ first_seen. Evidence/hash/plan không bị thay khi dedup hoặc đổi observation. Claim/finish RCA và observation cùng cập nhật dưới khóa để tránh mất event.
- `incidents` giữ JSONB cũ, thêm expression index scope/namespace/last_seen trong `db.SCHEMA_SQL`, không sửa/xóa audit_log.
- `access_log.py` bỏ toàn bộ query values khỏi Uvicorn access log; search query được scrub trước khi dùng tại storage. Reverse proxy/sidecar bên ngoài vẫn cần cấu hình log tương ứng, không coi filter này bảo vệ mọi hệ thống ngoài API.
- `/incidents` có bộ lọc, phân trang 20 mục, timeline/evidence/RCA readonly và nhắc observation quá 5 phút. `/clusters` dùng query server-side theo cluster/namespace.

## Giới hạn và phần tiếp tục

- Đây là observation lifecycle, **chưa có acknowledge/resolve/reopen do người dùng**, SLA/assignment hoặc liên kết approval cho metadata workflow. Không thêm endpoint ghi ngầm để bỏ qua P1.
- Không suy ra service phục hồi từ Pod Ready hoặc Pod biến mất. Cần metrics/watchdog và xác minh sau thay đổi để kết luận.
- Live lab xác nhận trạng thái observed; các transition recovery/missing/unknown, race và legacy được kiểm chứng trên hai backend bằng test, không giả lập một recovery live để làm report đẹp.
- Timeline document có tối đa 100 sự kiện, giữ detection đầu và 99 event gần nhất; số omitted rõ ràng. Đây là view điều tra, không thay audit append-only.
- Chưa có retention/purge policy cho incident/evidence và chưa benchmark lịch sử lớn. Offset hiện giới hạn 10000.
- Chưa có workload-owner correlation qua Pod UID thay đổi/redeploy. Các DoD restart/undo, Prometheus/chaos, rollback manifest và GitOps PR còn tiếp tục theo checklist.
- Chưa gọi LLM thật theo lựa chọn hiện hành. Không claim toàn dự án hoàn thiện.

## Nhật ký và checkpoint

`scripts/progress_log.py` ghi append checkpoint vào `docs/PROGRESS-LOG.md` bằng múi giờ Asia/Ho_Chi_Minh. Report này ghi kết quả lát cắt; report GĐ1–2 và Explorer trước giữ nguyên để so sánh. Không có Git metadata trong workspace, chưa tạo commit/PR.
