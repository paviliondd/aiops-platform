# Kết nối Prometheus

Prometheus là tùy chọn. Không có nó, AIOps vẫn phát hiện sự cố và đo CPU, RAM, ổ đĩa. Có Prometheus thì thêm được:

| Tính năng | Cần số liệu nào |
|---|---|
| SLO theo tỷ lệ request lỗi | ingress-nginx, Istio, Traefik, hoặc `http_requests_total` của ứng dụng |
| Tỷ lệ lỗi và độ trễ khi kiểm định sau thay đổi | Hai truy vấn bạn khai báo |
| Cảnh báo API Kubernetes cũ vẫn có nơi dùng | Số liệu của API server |

## Bật

Thêm hoặc đổi địa chỉ ở **Cài đặt → Kết nối**, mỗi cụm một Prometheus. Lúc cài, `install.sh` cũng tự tìm Service Prometheus trong cụm. Muốn chỉ rõ:

```bash
./install.sh install --prometheus http://prometheus-server.monitoring.svc:80
```

Địa chỉ phải là HTTPS, trừ địa chỉ trong cụm có đuôi `.svc`. Chưa hỗ trợ Prometheus đòi đăng nhập.

## Truy vấn dùng khi kiểm định

Sau một thay đổi, AIOps theo dõi workload 10 phút. Muốn tính cả tỷ lệ lỗi và độ trễ, đặt hai truy vấn trong values của chart:

```yaml
prometheus:
  url: http://prometheus-server.monitoring.svc:80
  errorRateQuery: 'sum(rate(http_requests_total{namespace="{namespace}",deployment="{name}",code=~"5.."}[2m])) / sum(rate(http_requests_total{namespace="{namespace}",deployment="{name}"}[2m]))'
  latencyQuery: 'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{namespace="{namespace}",deployment="{name}"}[2m])))'
```

- `{namespace}` và `{name}` được thay bằng workload đang kiểm tra. Sửa tên nhãn cho khớp số liệu của bạn.
- Mỗi truy vấn phải trả về đúng một chuỗi số liệu, mới trong vòng 2 phút.
- Workload bị coi là chưa khỏe khi tỷ lệ lỗi trên 5% hoặc độ trễ trên 1 giây.
- Truy vấn không có kết quả thì trang ghi rõ là không có số liệu, và kết luận dựa trên trạng thái pod.

Lưu thành tệp rồi áp dụng theo [cách đổi thiết lập của chart](CONFIGURATION.md#cach-oi-mot-thiet-lap).

## Kiểm tra

Mở **Phát hiện → Độ phủ dữ liệu**, tìm dòng **Prometheus**. Sau đó vào **SLO**, bấm **Đề xuất SLO**: dịch vụ có số liệu request sẽ có đề xuất dựa trên 24 giờ gần nhất.
