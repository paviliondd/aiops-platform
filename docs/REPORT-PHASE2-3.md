# GĐ2 tiếp nối / GĐ3 khởi đầu — 08/11/2026

## Trạng thái thực tế

**Chưa nghiệm thu trọn GĐ2 hoặc GĐ3.** Đây là các phần đã code/test và chuẩn bị triển khai; bảng dưới giữ riêng những phần cần cấu hình hoặc hạ tầng thật. Không biến unit test/mock thành bằng chứng tích hợp thật.

| Phần | Đã bổ sung | Còn thiếu để nghiệm thu rộng |
|---|---|---|
| Undo | Deployment revision tường minh; controller UID/namespace; ReplicaSet UID/template hash bind; JSON Patch test UID/RV + replace template qua file tạm sandbox | StatefulSet/DaemonSet undo; encrypted full snapshot/restore manifest tùy ý |
| Restart | RollingUpdate StatefulSet/DaemonSet ở API; chặn OnDelete, partition>0, DS không có node | Chưa chạy thật hai controller này trong phiên |
| Preview | Chạy dry-run/diff thật; chỉ persist projection image/resources/replicas/hashes và typed action | `kubectl diff` apply semantics không diễn tả đủ JSON Patch deletion; template review đầy đủ qua kênh quản trị |
| Recovery | Inverse resource CPU/memory về giá trị cũ đã tồn tại, approval riêng; forward phải succeeded | Chưa hỗ trợ xóa field, arbitrary restore, kiểm Prometheus/patch rollback thật |
| Read-only UX | Public execution_configured; báo read-only, khóa preview khi thiếu tham chiếu; flag không phải readiness | Remote preview adapter/worker production, Temporal/executor VPS |
| Watcher | Poll mặc định 5s, config 1–60s | Sáu ca chaos thật + latency dưới tải chưa đo |
| GitOps detection | Marker ở Pod template, Flux annotations | Argo/Flux thật và owner chain đầy đủ |
| GĐ3.3 | Post-mortem Markdown draft, authenticated namespace ACL, audit; timeline/RCA/hash/action correlation | MTTR/resolved workflow chưa có nên xuất unknown; giới hạn 200 approval gần nhất |
| GĐ3.4 | Telegram/email opt-in, first detection dedup, TLS, minimal payload, no raw errors | Credentials/đích nhận, live delivery, durable outbox/retry, inbound/approval, phone/on-call |
| LLM | Groq compatible provider + Free Plan preset; model/key/rates cấu hình | Key chưa có; chưa RCA thật/eval semantic; free quota theo tài khoản |
| GitHub | Repo người dùng chọn paviliondd/aiops-platform, SSH remote đọc được | Runtime PR adapter/content-bound approval/path allowlist/GitHub App chưa triển khai |
| Runbook Memory | Chưa triển khai | pgvector + lifecycle/approval/recovery/admin consent/eval |

## An toàn và thay đổi API

- Undo không lưu Pod template nguyên văn trong approval/DB. Chỉ UID/name/revision/hash của ReplicaSet; khi execute đọc lại và so sánh. Patch có thể chứa literal env nên truyền bằng file read-only tạm trong sandbox, không qua argv.
- Raw kubectl diff có thể in env/annotation ở các dòng ngữ cảnh. Mọi preview nay giữ exit code/timed_out và projection an toàn, không persist raw stdout/stderr. Nếu dry-run/diff timeout, không tạo approval.
- Spec/UID/config/namespace/GitOps guard, approval TTL/production votes, OPA, sandbox và one-use vẫn bắt buộc. Không retry mutation unknown.
- JSON Patch undo khác apply semantics: kubectl diff có thể exit 0 dù template replacement loại một annotation. Review hash trước/sau và schema action; server dry-run dùng chính JSON Patch có precondition.
- `POST /api/clusters/{id}/proposals`: optional `incident_id`, phải đọc được incident và cùng cluster/namespace. Đây là correlation do operator chọn, không xác nhận nguyên nhân.
- `GET /api/incidents/{id}/postmortem`: viewer + registry/namespace ACL; export không có raw evidence/diagnostics; untrusted RCA nằm trong code block Markdown; không suy diễn MTTR/healthy từ Pod biến mất.
- `GET /api/integrations/status`: admin-only, không có key/recipient; báo rõ GitOps PR/voice/escalation chưa bật.
- Notification delivery best-effort sau first insert. Lỗi gửi không làm hỏng evidence; audit channel/status, không exception text. Không có command hoặc quyền phê duyệt nhận từ Telegram/email. Không có thông báo thật được gửi trong phiên khi chưa cấu hình đích nhận.

## Kiểm chứng

- Full Postgres suite: **639 passed / 14 skipped**, database fixture riêng `aiops_test`, không chạy reset fixture vào DB vận hành.
- Web build/TypeScript đạt. OPA **31/31**. Memory **529 passed / 124 skipped**; auth **3/3**.
- Kind `aiops-phase2`, namespace `aiops-lab`: script tạo restart fixture bằng approval riêng, rồi undo revision được giữ lại; server dry-run/diff/sandbox thật, chưa approve bị chặn, template khôi phục đúng, replicas giữ nguyên, rollout ready, replay bị chặn, audit hợp lệ. `validation/phase2-3/undo-lab.json`.
- Generator onboarding **10 test** dương/âm; reader RBAC server dry-run trên kind đạt, không apply quyền mới. `scripts/render_cluster_onboarding.py` không kết nối cluster hoặc tạo credentials.
- Groq/Telegram/SMTP tests dùng transport giả. Không tính đây là gọi model hoặc gửi alert thật.
- Các lần đầu script lab đã phát hiện test harness quá chặt về diff exit1 và việc revision annotation có thể được controller đánh số lại sau undo; đã sửa capture template trước execution. Có lần dry-run bị resourceVersion churn: chỉ tạo lại read-only preview giới hạn, không retry execution. Lần cuối full script đạt.

## Hướng dẫn cấu hình

- [Kết nối cluster mới](CONNECT-NEW-K8S-CLUSTER.md): RBAC reader/executor opt-in, namespace identity, projected token và rotation, remote credential broker, registry/ACL, checks dương/âm, metrics/AI, sandbox/Temporal, rollback và gỡ connector.
- [LLM/GitHub/Telegram/email/on-call](CONFIGURE-INTEGRATIONS.md): preset free, API key và tài khoản coding khác nhau, Secret env, repo target, adapter limits và cấu hình đích nhận.
- VPS đã có file `/opt/aiops/shared/vps/integrations.env` quyền 0600, giữ nguyên nếu đã có; chưa đọc/in giá trị. Chủ tài khoản cần điền credentials trực tiếp rồi mới bật/tự kiểm thử.

Các checkpoint cũ là lịch sử. Xem phần rollout bổ sung ở cuối báo cáo để biết bản nào thực sự chạy trên VPS.
