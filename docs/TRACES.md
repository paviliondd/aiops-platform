# Xem request hỏng ở đâu, từ Tempo hoặc Jaeger

Trace theo một request đi qua từng service. Khi ứng dụng của bạn đã gửi trace vào Tempo hoặc Jaeger, trang sự cố có thêm mục **Request bị lỗi**: request vào từ đâu, đi qua những service nào, hỏng ở service nào.

**Trên giao diện:** mở **Cài đặt → Kết nối** và chọn Tempo hoặc Jaeger. Có hiệu lực sau vài giây. Xem [Kết nối](CONNECTIONS.md). Khai báo bằng tệp khi cần đủ mọi trường.

AIOps chỉ hỏi khi có người mở sự cố hoặc AI phân tích, trong khoảng 15 phút trước và sau lúc bắt đầu. Trace không được lưu lại.

1. Viết tệp `traces.json`:

```json
[
  {"id": "tempo", "type": "tempo", "url": "http://tempo.monitoring.svc:3200", "link": "https://grafana.example.com/explore?traceId={id}"},
  {"id": "jaeger-old", "type": "jaeger", "url": "https://jaeger.example.com", "clusters": ["staging"], "token_env": "JAEGER_TOKEN"}
]
```

2. Áp dụng:

```bash
./install.sh install --trace-sources traces.json
```

| Trường | Ý nghĩa |
|---|---|
| `id` | Tên riêng, chữ thường |
| `type` | `tempo` hoặc `jaeger` |
| `url` | Phải là HTTPS, trừ địa chỉ trong cụm có đuôi `.svc` |
| `clusters` | Mã các cụm dùng nguồn này. Để trống là mọi cụm. Mỗi cụm dùng nguồn khớp đầu tiên |
| `link` | Địa chỉ mở một trace trong giao diện của bạn, có `{id}` |
| `token_env`, `username_env` | Tên biến chứa khóa, đặt trong Secret `aiops-integrations`. Có cả hai thì dùng Basic |
| `tenant` | Tổ chức của Tempo nhiều người dùng |

## Cách tìm chỗ hỏng

Khi service cuối báo lỗi, các service gọi nó cũng báo lỗi theo. AIOps tìm lỗi sâu nhất trong chuỗi, tức lỗi không có service nào bên dưới giải thích.

Tên service trong trace phải trùng tên workload, tên Service trỏ tới nó, hoặc nhãn `k8s.deployment.name` (Tempo).

## Giới hạn

- Chỉ tên service, tên bước và dòng báo lỗi (đã che bí mật) được hiện. Thuộc tính của span bị bỏ qua vì có thể chứa token hoặc dữ liệu cá nhân.
- Mỗi lần xem đọc tối đa 8 trace từ Tempo, 20 từ Jaeger.
- Trang **Độ phủ dữ liệu** cho biết nguồn có trả lời không, kiểm tra lại mỗi 5 phút.
- Đã kiểm thử bằng máy chủ giả lập, **chưa chạy với Tempo hay Jaeger thật**.
