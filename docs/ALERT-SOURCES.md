# Nhận cảnh báo từ hệ thống khác

AIOps nhận cảnh báo từ Alertmanager, Grafana, Sentry, AWS CloudWatch, Fluent Bit và mọi hệ thống gửi được JSON.

**Trên giao diện:** mở **Cài đặt → Kết nối** và chọn hệ thống trong phần **Nhận cảnh báo**. Trang tạo mã bí mật và cho sẵn địa chỉ để chép. Có hiệu lực sau vài giây. Xem [Kết nối](CONNECTIONS.md).

Bằng dòng lệnh:

```bash
./install.sh webhook
```

Lệnh tạo mã truy cập nếu chưa có, rồi in địa chỉ và mã. Cảnh báo tự đóng khi nguồn báo đã hết.

Cách ghép cảnh báo vào sự cố:

- Nhiều cảnh báo về cùng một dịch vụ trong lúc sự cố còn mở nằm chung một sự cố. Sự cố chỉ hết lỗi khi **mọi** cảnh báo của nó đã hết.
- Sự cố đã xử lý xong mà đúng cảnh báo đó quay lại thì được mở lại.
- Sự cố đã xử lý xong mà cảnh báo **khác** tới thì thành sự cố mới. Hai sự cố có liên kết tới nhau.

Cảnh báo có đủ `namespace` và workload đang được theo dõi sẽ gộp vào sự cố của workload đó. Cảnh báo khác nằm trong nhóm **Hệ thống khác**. Chỉ người xem được mọi cụm mới thấy nhóm này.

## Địa chỉ

Các địa chỉ nhận cảnh báo không cần phần đuôi bí mật; mã truy cập bảo vệ chúng.

`https://<địa chỉ AIOps>/api/integrations/webhook/<nguồn>`

| Nguồn | Cách điền |
|---|---|
| `grafana` | Contact point loại Webhook. Authorization scheme `Bearer`, credentials là mã truy cập |
| `sentry` | Internal Integration có webhook. Đặt Client Secret vào `SENTRY_WEBHOOK_SECRET`; Sentry tự ký từng tin |
| `cloudwatch` | SNS topic → HTTPS subscription, dạng `https://aiops:<mã>@<địa chỉ AIOps>/...`. Đăng ký được xác nhận tự động |
| `fluentbit` | Output `http`, `format json`, thêm `header X-AIOps-Token <mã>`. Chỉ dòng lỗi được giữ |
| `webhook` | Hệ thống khác, theo mẫu bên dưới |

SNS không gửi được header riêng nên phải để mã trong địa chỉ. Địa chỉ đó hiện trong AWS Console, hãy giới hạn người xem.

## Alertmanager

Alertmanager dùng địa chỉ và khóa riêng; `./install.sh webhook` in ra cả hai.

```yaml
receivers:
  - name: aiops
    webhook_configs:
      - url: https://aiops.example.com/api/integrations/alertmanager/webhook
        send_resolved: true
        http_config:
          authorization:
            credentials: KHOA_IN_RA_TU_LENH_TREN
```

Cảnh báo cần nhãn `namespace` và một nhãn chỉ workload: `pod`, `deployment`, `statefulset`, `daemonset`, `cronjob`, `job_name` hoặc `service`. Cảnh báo về workload đã có sự cố thì được gộp vào sự cố đó. Khi theo dõi nhiều cụm, thêm nhãn `cluster` trùng mã cụm trong AIOps.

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
