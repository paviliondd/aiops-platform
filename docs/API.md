# API

Mọi việc trên giao diện đều đi qua API, nên bạn có thể tự động hóa bằng mã. Trang này liệt kê những đường dẫn hay dùng.

## Địa chỉ và đăng nhập

Dùng nguyên địa chỉ mà `./install.sh info` in ra, **gồm cả phần đuôi bí mật**, rồi thêm `/api/…` phía sau. Ví dụ `https://203.0.113.7:31281/k7Rm2VxQp9TbWz4N/api/incidents`. Chứng chỉ tự tạo thì `curl` cần `--cacert` với chứng chỉ đó.

Trong các lệnh dưới, `AIOPS` là địa chỉ đó; tên đăng nhập và mật khẩu lấy từ biến môi trường để không nằm lại trong lịch sử lệnh.

```bash
TOKEN=$(curl -fsS -X POST "$AIOPS/api/auth/login" -H 'Content-Type: application/json' -d "{\"username\":\"$USER_NAME\",\"password\":\"$PASSWORD\"}" | jq -r .access_token)
```

```bash
curl -fsS "$AIOPS/api/incidents" -H "Authorization: Bearer $TOKEN"
```

Token sống 8 giờ. Mỗi token mang đúng vai trò và phạm vi của tài khoản, nên hãy tạo tài khoản riêng cho việc tự động, với vai trò thấp nhất đủ dùng.

## Đường dẫn chính

Cột vai trò là mức tối thiểu.

| Phương thức và đường dẫn | Vai trò | Việc |
|---|---|---|
| `GET /health`, `GET /ready` | Không cần | Còn sống; database và OPA có trả lời |
| `GET /metrics` | Không cần | Số đếm tổng cho Prometheus, chỉ mở trong cụm |
| `GET /api/version` | Người xem | Phiên bản đang chạy |
| `GET /api/overview` | Người xem | Dữ liệu trang Tổng quan |
| `GET /api/incidents`, `GET /api/incidents/{id}` | Người xem | Tìm và đọc sự cố |
| `GET /api/incidents/{id}/timeline`, `/suspects`, `/traces`, `/similar` | Người xem | Diễn biến, thay đổi đáng nghi, request lỗi, bài học giống |
| `POST /api/incidents/{id}/lifecycle` | Vận hành | Nhận xử lý, đóng, ghi chú |
| `POST /api/incidents/{id}/analyze` | Vận hành | Phân tích bằng AI |
| `POST /api/incidents/{id}/lesson` | Vận hành | Xác nhận nguyên nhân |
| `GET /api/approvals` | Người xem | Yêu cầu chờ duyệt và đã quyết định |
| `POST /api/approvals/{id}/approve` | Người duyệt | Duyệt |
| `POST /api/approvals/{id}/reject` | Vận hành | Từ chối hoặc rút lại |
| `GET /api/connections`, `POST /api/connections` | Quản trị | Xem và lưu [kết nối](CONNECTIONS.md); không bao giờ trả lại khóa |
| `POST /api/connections/{key}/test`, `/switch`, `/delete` | Quản trị | Thử, tắt bật, xóa kết nối |
| `GET /api/auth/users`, `GET /api/auth/teams`, `GET /api/auth/invites` | Quản trị | [Tài khoản, nhóm, lời mời](ACCOUNTS.md) |
| `POST /api/auth/users/{username}/accept`, `/reject` | Quản trị | Trả lời yêu cầu tài khoản |
| `GET /api/infra`, `POST /api/infra` | Vận hành | Xem [hạ tầng trên AWS](PROVISIONING.md), lập kế hoạch |
| `POST /api/infra/{name}/approval`, `/remove` | Vận hành | Gửi duyệt kế hoạch; lập kế hoạch xóa |
| `POST /api/infra/{name}/apply` | Quản trị | Chạy kế hoạch đã duyệt |
| `GET /api/services`, `/api/changes`, `/api/error-logs`, `/api/warnings` | Người xem | Dịch vụ, thay đổi, log lỗi, cảnh báo sớm |
| `GET /api/resources`, `/api/usage/pods`, `/api/capacity`, `/api/slos` | Người xem | Tài nguyên, biểu đồ pod, đề xuất tài nguyên, SLO |
| `GET /api/coverage` | Người xem | Nguồn nào chưa đọc được |
| `POST /api/silences` | Vận hành | Tắt cảnh báo lúc bảo trì |
| `POST /api/chat` | Vận hành | Hỏi AIOps |
| `POST /api/iac/generate` | Vận hành | Sinh Terraform từ mô tả |
| `GET /api/audit`, `GET /api/audit/verify` | Người duyệt | Đọc nhật ký, kiểm tra chuỗi băm |
| `POST /api/integrations/webhook/{nguồn}` | Mã truy cập riêng | [Nhận cảnh báo từ hệ thống khác](ALERT-SOURCES.md) |

Danh sách đầy đủ theo chuẩn OpenAPI, kèm định dạng dữ liệu, nằm ở `/docs` của API. Mở từ máy có quyền vào cụm:

```bash
kubectl -n aiops port-forward deploy/aiops-api 8000:8000
```

rồi vào `http://127.0.0.1:8000/docs`.

## Mã lỗi

| Mã | Nghĩa |
|---|---|
| 401 | Chưa đăng nhập, token hết hạn hoặc tài khoản đã đổi mật khẩu |
| 403 | Vai trò không đủ, hoặc chính sách từ chối. `reasons` cho biết lý do |
| 404 | Không có, hoặc nằm ngoài phạm vi của tài khoản |
| 409 | Nội dung đã đổi hoặc yêu cầu đã được dùng |
| 422 | Dữ liệu gửi lên sai định dạng |
| 429 | Đăng nhập sai quá nhiều, hoặc hết ngân sách AI |
| 503 | Phần liên quan chưa cấu hình hoặc chưa sẵn sàng |

Trước phiên bản 1.0.0, API có thể đổi giữa các bản `0.x`. Thay đổi phá vỡ được ghi trong [CHANGELOG](https://github.com/paviliondd/aiops-platform/blob/main/CHANGELOG.md).
