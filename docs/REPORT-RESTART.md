# Deployment restart — 08/11/2026

## Phạm vi

Bổ sung phần restart của 2.6/2.8, trước tiên cho Deployment đang có replica và không paused. Không nghiệm thu toàn bộ GĐ2, undo, StatefulSet/DaemonSet restart hoặc executor production.

`SandboxKube.preview` tạo timestamp UTC một lần, dựng proposed spec với đúng annotation `kubectl.kubernetes.io/restartedAt`, chạy merge patch `--dry-run=server` và `kubectl diff` qua sandbox. Timestamp, proposed spec hash, target UID/spec và registry hash được giữ trong binding của approval; hash approval bao gồm binding.

Execution dùng lại timestamp được duyệt, không sinh timestamp mới khi chạy. Merge patch chỉ chứa annotation và UID/resourceVersion precondition. Spec/UID/config thay đổi thì từ chối; Kubernetes từ chối resourceVersion đã cũ. User không thể đưa command hoặc timestamp tùy ý vào action schema.

Giữ gate approval, người tạo khác người duyệt, hai người ở production, OPA, claim bền vững, one-use và trạng thái unknown khi timeout. Restart không cấp quyền rollback ngầm. Snapshot lưu trong approval vẫn chỉ đủ cho inverse scale, không phải full manifest backup.

UI `/clusters` có lựa chọn Scale/Restart Deployment ở vùng proposal; chọn Restart không gửi replicas. Approvals hiện có hiển thị binding/diff và dispatch theo hash. Chưa QA lại tương tác đã đăng nhập trên browser trong lát cắt này.

## Kiểm chứng

- Test guardrail được viết trước implementation; test từ chối và test thành công đều có.
- 51 test tập trung execution/restart đạt trên memory và Postgres.
- Toàn bộ suite với `TEST_DATABASE_URL` trỏ riêng `aiops_test`: 565 passed / 14 skipped.
- Không DB: 475 passed / 104 skipped. Các skip do fixture/backend hoặc hạ tầng tùy chọn, không tính là test đạt.
- OPA: 31/31; Web production build/TypeScript đạt.
- Kind lab riêng `aiops-phase2`, namespace `aiops-lab`, Deployment `web`: dry-run/diff thật trong Docker sandbox, preview không mutation, chưa approve bị chặn; approved restart đúng marker; giữ Pod spec; rollout ready, replay bị chặn, audit chain hợp lệ.
- Script tái kiểm tra: `scripts/verify_restart_lab.py`, dùng credential ngắn hạn refresh bởi `scripts/refresh_lab_tokens.py`. Script thực hiện restart mới trên lab mỗi lần chạy, tạo approval mới; không dùng cho VPS.
- Lần chạy lab đầu đã restart/rollout thành công nhưng assertion đọc audit result sai kiểu; đã sửa `.ok` và chạy lại toàn script thành công. Không retry cùng approval.

Artifacts: `validation/restart/lab.json`, `validation/restart/summary.json`.

## Còn lại

Undo phải bind revision/template cụ thể; không chạy `rollout undo` tới revision mặc định. Resource rollback, Prometheus/chaos thật, eval LLM, GitOps PR và executor VPS vẫn chưa nghiệm thu. Temporal dispatch code không đổi; phiên này kiểm restart bằng ExecutionService qua sandbox thật, không lặp lại Temporal end-to-end.


## Triển khai ứng dụng VPS

Đã build/load/rollout riêng API và Web image `restart-7d1543af0205`; source archive SHA256 `7d1543af0205181b0dc9c75d9867a648a5403df78c0ef6e86a9f62693aa8a9c4`, không phải Git commit. Collector tiếp tục image cũ vì không thay watcher; DB/SSO/OPA/ACL không đổi.

Release riêng `/opt/aiops/app-releases/20261108-restart/source`, rollback YAML tại `deployments-before.yaml` bên ngoài source. `/opt/aiops/current` vẫn trỏ source nền cũ; không dùng symlink này để suy ra image API/Web thực tế. Backup hai DB ở `/var/backups/aiops/20261108-restart` quyền 0600; chưa restore/offsite backup này.

Sau rollout: 8/8 Deployment ready, 2 PVC Bound; HTTPS 200, anonymous `/api/me` 401; readiness postgres/redis/opa true; đọc được 1 Pod demo, audit chain 30 entries hợp lệ. Code restart có trong API mới. Runtime không có write credential hoặc LLM provider; sandbox từ chối `execution_not_configured`. Chưa thực thi restart trên VPS hoặc kiểm browser authenticated. Người dùng đã được đề nghị đăng nhập trực tiếp để kiểm tiếp, không yêu cầu gửi mật khẩu SSO.

Rollback có thể đặt API image về `aiops-api:7019841a9ac8`, Web về `aiops-web:ui-a5aae881eb79`, rồi kiểm rollout/readiness. Không re-render secrets hoặc thay PVC.


## Browser sau khi chủ dự án đăng nhập — 08/11/2026

Đã xác nhận phiên `aiops-admin` role admin. Explorer đọc Deployment demo 1/1, Overview/resources, ownership Deployment → ReplicaSet → Pod và revision 1. Proposal chọn Restart ẩn replicas; thử preview trả HTTP 503 `execution_not_configured`, không tạo approval hoặc ghi workload. Incidents hiển thị incident kiểm thử cũ với observation unknown, timeline/evidence gốc và RCA chưa cấu hình; không gọi LLM. Approvals hiển thị danh sách rỗng; audit verify hợp lệ với 35 entries. Incidents ở viewport 390px không tràn ngang. Chưa test toàn bộ form/roles hoặc mobile mọi trang.

Ảnh `images/incident-vps-authenticated.png`, `images/incident-vps-mobile.png`. `/root/aiops-access.txt` trên VPS đã thêm ghi chú mật khẩu AIOps do chủ dự án quản lý, giá trị ban đầu là lịch sử; file 0600. Agent không đọc/ghi mật khẩu mới, không đổi root SSH hoặc Keycloak admin. Các ghi chú “chưa authenticated QA” ở checkpoint trước là trạng thái lịch sử, được bổ sung bởi mục này.
