# Vận hành và khắc phục lỗi

## Kiểm tra dịch vụ

Bản local có thể kiểm tra bằng `make community-demo-status`, `make community-demo-logs` và `curl -fsS http://localhost:8000/ready`. Readiness kiểm PostgreSQL, Redis và OPA. Kiểm Keycloak riêng qua URL discovery ở [Quickstart](QUICKSTART.md).

| Triệu chứng | Kiểm tra |
| --- | --- |
| Trang web trả 502 | Kiểm upstream của reverse proxy, Service endpoints và readiness của Web/API. Lấy log theo đúng namespace trước khi thay cấu hình. |
| SSO thất bại | Đối chiếu issuer công khai, redirect URI, JWKS và thời gian hệ thống. |
| Danh sách workload rỗng | Kiểm cluster, namespace, OIDC subject và lần collector đồng bộ thành công. |
| Kubernetes API trả 403 | Kiểm Role/RoleBinding và token hiện tại tại namespace được cấp. |
| AWS xuất hiện dữ liệu thiếu | Kiểm kỳ dữ liệu, Billing View, linked account, currency và quyền của workload identity. |
| Approval hoặc policy bị từ chối | Kiểm TTL, người duyệt, scope, hash và OPA. Xem audit để xác định lý do trước khi gửi lại proposal. |

## Nâng cấp và phục hồi

Ghi lại tag image, cấu hình, phạm vi và readiness trước khi nâng cấp. Giữ image cũ để rollback. Sao lưu database AIOps và giữ cấu hình triển khai, cấu hình OIDC và Secret theo quy trình riêng của tổ chức.

### Sao lưu PostgreSQL

Chuẩn bị cấu hình client PostgreSQL có service `aiops-source` trỏ tới database AIOps mà bạn được phép sao lưu. Dùng client cùng major version với database. Lưu backup vào nơi có hạn chế quyền truy cập và chính sách mã hóa, thời hạn lưu.

```bash
umask 077
pg_dump --dbname='service=aiops-source' --format=custom --file=aiops.dump
pg_restore --list aiops.dump >/dev/null
```

`pg_restore --list` xác nhận catalog của file đọc được. Nghiệm thu backup bằng lần restore thực tế bên dưới. [Tài liệu pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html)

### Khôi phục thử trên database riêng

Chuẩn bị PostgreSQL đích trống, có khả năng cài extension cần thiết cho bản AIOps đang chạy, gồm pgvector khi sử dụng Runbook Memory. Cấu hình `aiops-restore-lab` trỏ tới đích này. Kiểm tra lại tên máy chủ và database trước khi chạy.

```bash
psql --dbname='service=aiops-restore-lab' \
  --command='select current_database(), inet_server_addr()'
pg_restore --dbname='service=aiops-restore-lab' \
  --exit-on-error --single-transaction --no-owner --no-privileges aiops.dump
```

Nếu bản restore dùng role khác, cấp lại quyền theo cấu hình môi trường. Để nghiệm thu, trỏ một API thử nghiệm vào database đã khôi phục, so sánh incident đã chọn, bằng chứng và timeline, rồi xác minh chuỗi trong **Audit**. Sau rollout thật, kiểm tra lại đăng nhập và đọc dữ liệu theo scope. Không xóa PVC hoặc sửa lịch sử audit để khôi phục. [Tài liệu pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)

Smoke test Community tự dựng PostgreSQL nguồn và đích riêng, dump/restore và so sánh toàn bộ bản ghi incident mẫu cùng hash đầu chuỗi audit. Xem [cách chạy lại](COMMUNITY-COMPATIBILITY.md#chay-lai-smoke-test-kubernetes).

Khi báo lỗi, cung cấp phiên bản, bước tái hiện, thời điểm và trạng thái nguồn. Lọc token, credentials và dữ liệu khách hàng khỏi log hoặc ảnh chụp.
