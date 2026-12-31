# Đọc log lỗi từ Loki, Elasticsearch, Graylog, Splunk, CloudWatch

Log của pod trong cụm được đọc sẵn. Trang này dành cho log nằm ở nơi khác. Dòng lỗi được che bí mật, gom nhóm và học giống log của pod, và nằm trong nhóm **Hệ thống khác**.

**Trên giao diện:** mở **Cài đặt → Kết nối** và chọn Loki, Elasticsearch, Graylog hoặc Splunk. CloudWatch Logs khai báo bằng tệp như dưới đây. Có hiệu lực sau vài giây. Xem [Kết nối](CONNECTIONS.md). Khai báo bằng tệp khi cần đủ mọi trường.

1. Viết tệp `sources.json`:

```json
[
  {"id": "loki-prod", "type": "loki", "url": "http://loki.monitoring.svc:3100", "query": "{env=\"prod\"} |= \"error\"", "service_field": "app"},
  {"id": "elk", "type": "elasticsearch", "url": "https://elastic.example.com", "index": "logs-*", "token_env": "ELASTIC_API_KEY", "service_field": "service.name"},
  {"id": "aws-api", "type": "cloudwatch", "region": "ap-southeast-1", "log_group": "/ecs/api", "query": "ERROR"}
]
```

2. Đưa khóa truy cập vào Secret của cụm. Tệp JSON chỉ ghi **tên biến**, không ghi khóa.

```bash
read -rs KEY && kubectl -n aiops patch secret aiops-integrations -p "{\"stringData\":{\"ELASTIC_API_KEY\":\"$KEY\"}}"; unset KEY
```

3. Áp dụng:

```bash
./install.sh install --log-sources sources.json
```

| Trường | Ý nghĩa |
|---|---|
| `id` | Tên riêng, chữ thường. Không dùng `grafana`, `sentry`, `cloudwatch`, `fluentbit`, `webhook` |
| `type` | `loki`, `elasticsearch` (cả OpenSearch), `graylog`, `splunk`, `cloudwatch` |
| `url` | Phải là HTTPS, trừ địa chỉ trong cụm có đuôi `.svc` |
| `query` | Câu lọc theo cú pháp của hệ thống đó. Hãy lọc sẵn dòng lỗi |
| `service_field` | Trường chứa tên dịch vụ |
| `token_env`, `username_env` | Tên biến chứa khóa. Có cả hai thì dùng Basic |
| `tenant` | Tổ chức của Loki nhiều người dùng |
| `index`, `message_field`, `time_field` | Riêng cho Elasticsearch |
| `region`, `log_group` | Riêng cho CloudWatch |

CloudWatch dùng danh tính của pod (IRSA hoặc Pod Identity) với quyền `logs:FilterLogEvents` trên đúng log group; không có access key nào được lưu.

Mỗi lượt đọc tối đa 1.000 dòng một nguồn và tiếp tục từ chỗ đã dừng. Nguồn nào lỗi thì các nguồn khác vẫn chạy; lỗi được ghi vào nhật ký audit và chỉ số `aiops_worker_heartbeat_age_seconds{worker="log-sources"}`.
