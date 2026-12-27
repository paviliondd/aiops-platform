# Nhận cảnh báo từ hệ thống khác

AIOps nhận cảnh báo từ Alertmanager, Grafana, Sentry, AWS CloudWatch, Fluent Bit và mọi hệ thống gửi được JSON.

```bash
./install.sh webhook
```

Lệnh tạo mã truy cập nếu chưa có, rồi in địa chỉ và mã. Mỗi cảnh báo thành một sự cố và tự đóng khi nguồn báo đã hết.

Cảnh báo có đủ `namespace` và workload đang được theo dõi sẽ gộp vào sự cố của workload đó. Cảnh báo khác nằm trong nhóm **Hệ thống khác**. Chỉ người xem được mọi cụm mới thấy nhóm này.

## Địa chỉ

`https://<tên miền>/api/integrations/webhook/<nguồn>`

| Nguồn | Cách điền |
|---|---|
| `grafana` | Contact point loại Webhook. Authorization scheme `Bearer`, credentials là mã truy cập |
| `sentry` | Internal Integration có webhook. Đặt Client Secret vào `SENTRY_WEBHOOK_SECRET`; Sentry tự ký từng tin |
| `cloudwatch` | SNS topic → HTTPS subscription, dạng `https://aiops:<mã>@<tên miền>/...`. Đăng ký được xác nhận tự động |
| `fluentbit` | Output `http`, `format json`, thêm `header X-AIOps-Token <mã>`. Chỉ dòng lỗi được giữ |
| `webhook` | Hệ thống khác, theo mẫu bên dưới |

SNS không gửi được header riêng nên phải để mã trong địa chỉ. Địa chỉ đó hiện trong AWS Console, hãy giới hạn người xem.

Alertmanager dùng địa chỉ riêng `/api/integrations/alertmanager/webhook`, với khóa `ALERTMANAGER_WEBHOOK_SECRET` gửi dạng bearer token. `./install.sh webhook` tạo cả khóa này.

## Mẫu cho hệ thống khác

```bash
curl -X POST https://aiops.example.com/api/integrations/webhook/webhook -H "X-AIOps-Token: $TOKEN" -H "Content-Type: application/json" -d '{"title":"Hàng đợi thanh toán bị dồn","service":"payments","severity":"critical","message":"12000 tin đang chờ","status":"firing"}'
```

Các trường: `title` (bắt buộc), `service`, `severity`, `message`, `status` (`firing` hoặc `resolved`), và `cluster`, `namespace` cùng `deployment`, `statefulset`, `daemonset` hoặc `pod` nếu muốn gộp vào workload. Gửi nhiều cảnh báo bằng `{"alerts": [...]}`, tối đa 100 mục và 2 MB mỗi lần.

## Khi không nhận được

| Mã trả về | Nghĩa |
|---|---|
| 401 | Sai mã truy cập |
| 503 `webhook_not_configured` | Chưa chạy `./install.sh webhook` |
| 413 | Tin lớn hơn 2 MB |
| 422 | Sai định dạng |

Nội dung cảnh báo là dữ liệu không tin cậy: mật khẩu và token bị che, độ dài bị cắt, và không bao giờ được coi là chỉ thị cho AI.
