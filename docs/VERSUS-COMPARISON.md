# So sánh với Versus Incident

[Versus Incident](https://versusincident.com/) là dự án nguồn mở (MIT) tập trung vào phân tích log và gửi cảnh báo. AIOps đi theo hướng đó, tự viết mã riêng, và giữ thêm phần Kubernetes, phê duyệt, hạ tầng và chi phí.

| Tính năng của Versus | AIOps | Ghi chú |
|---|---|---|
| Ba chế độ học, chạy thử, phát hiện | Có | [Phát hiện lỗi](SERVICES-AND-LEARNING.md) |
| Danh mục mẫu lỗi, đánh dấu đã biết | Có | Che bí mật trước khi lưu |
| Phát hiện tăng đột biến theo mức bình thường | Có | Theo từng giờ trong ngày |
| Bản đồ nhiệt dịch vụ | Có | Có lý do cho từng trạng thái |
| Bản đồ kết nối dịch vụ | Có, từ khai báo Kubernetes | Không đo lưu lượng thật |
| Hỏi đáp có dẫn nguồn | Có | 11 công cụ chỉ đọc |
| AI phân tích nguyên nhân | Có | Trích dẫn được đối chiếu với dữ liệu gốc |
| Nguồn log Loki, Elasticsearch, Graylog, Splunk, CloudWatch | Có | [Nguồn log](LOG-SOURCES.md) |
| Webhook Alertmanager, Grafana, Sentry, CloudWatch, Fluent Bit | Có | [Nhận cảnh báo](ALERT-SOURCES.md) |
| Slack, Teams, Telegram, Viber, Email, Lark | Có | Thêm Discord và webhook có chữ ký |
| Mẫu tin nhắn theo kênh | Có | Có xem trước |
| PagerDuty, ServiceNow, incident.io | Có | Thêm gọi điện qua Twilio |
| AWS Incident Manager | Không | AWS đã ngừng nhận khách hàng mới cho dịch vụ này |
| Báo cáo định kỳ vào kênh chat | Có | |
| SLO tự đề xuất (bản Enterprise) | Có | [SLO](RELIABILITY.md) |
| Giảm cảnh báo lặp (bản Enterprise) | Có | |
| Đăng nhập SSO (bản Enterprise) | Có | OIDC, hoặc tài khoản nội bộ |
| Nhiều bản chạy song song (bản Enterprise) | Một phần | API chạy nhiều bản được; bộ thu thập chạy một bản |

AIOps có thêm: lịch trực và gọi theo thứ tự, thực thi thay đổi có phê duyệt, quay về bản trước, tạo Terraform từ mô tả, chi phí cloud, cảnh báo sớm, tối ưu tài nguyên, dòng thời gian thay đổi, kiểm tra cấu hình và nhật ký kiểm toán không sửa được.
