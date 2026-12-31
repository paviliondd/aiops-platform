# Kiến trúc

Trang này dành cho người cần biết AIOps gồm những phần nào, dữ liệu đi đâu và phần nào có quyền gì.

![Các thành phần của AIOps và đường đi của dữ liệu](images/architecture.svg)

## Các thành phần

Tất cả chạy trong một namespace, mặc định là `aiops`.

| Thành phần | Loại | Nhiệm vụ | Quyền trên cụm |
|---|---|---|---|
| `aiops-web` | Deployment | Giao diện web. Có thêm container `panel` mở HTTPS và giữ phần đuôi bí mật của địa chỉ | Không |
| `aiops-api` | Deployment | API, đăng nhập, phê duyệt, gọi AI, nhận cảnh báo từ ngoài. Trông chừng các phần khác còn chạy không | Chỉ đọc |
| `aiops-collector` | Deployment | Quét pod, log, node, thay đổi, cảnh báo sớm và gửi thông báo | Chỉ đọc |
| `aiops-provisioner` | Deployment, chỉ có khi bật `terraform on` | Chạy Terraform cho kế hoạch AWS đã duyệt | Không có |
| `aiops-executor` | Deployment, chỉ có khi bật `fixes on` | Chạy thay đổi đã được duyệt | Đọc và sửa Deployment, StatefulSet, DaemonSet |
| `aiops-postgres` | StatefulSet | PostgreSQL 16, giữ mọi dữ liệu | Không |
| `aiops-opa` | Deployment | Kiểm tra chính sách trước khi duyệt và trước khi chạy | Không |
| `aiops-backup` | CronJob | Sao lưu database mỗi đêm vào ổ riêng | Không |

## Đường đi của một sự cố

1. `aiops-collector` đọc trạng thái pod và event mỗi 10 giây, đọc log mỗi 60 giây.
2. Mật khẩu, token và khóa bị che trước khi ghi vào database.
3. Bộ luật có sẵn chẩn đoán ngay. Nếu đã kết nối AI, phần phân tích chạy sau khoảng 30 giây.
4. Mỗi câu trích dẫn của AI được so với dữ liệu gốc. Kết luận không có trích dẫn thật bị loại.
5. Người vận hành gửi yêu cầu thay đổi. OPA kiểm tra, người khác duyệt.
6. `aiops-executor` so lại nội dung với đúng bản đã duyệt rồi mới chạy.
7. `aiops-collector` theo dõi workload 10 phút và báo kết quả.

## Dữ liệu được lưu

| Dữ liệu | Thời hạn mặc định | Thiết lập |
|---|---|---|
| Sự cố đã xử lý | 365 ngày; sự cố đã thành bài học được giữ lại | `collector.incidentRetentionDays` |
| Mẫu log lỗi | 30 ngày | `collector.logRetentionDays` |
| Số đo theo giờ của workload | 35 ngày | `collector.telemetryRetentionDays` |
| Số đo từng pod, node, ổ đĩa theo bước 5 phút | 48 giờ | `collector.podUsageHours` |
| Bài học, phê duyệt, tài khoản, nhật ký audit | Không tự xóa | |
| Bản sao lưu | 14 bản gần nhất | `backup.keep` |

Trace không được lưu; AIOps hỏi Tempo hoặc Jaeger lúc bạn mở sự cố. Secret không bao giờ được đọc, và giá trị biến môi trường của workload không được lưu.

## Kết nối ra ngoài

AIOps chỉ gọi ra ngoài khi bạn bật phần tương ứng.

| Đích | Khi nào |
|---|---|
| Nhà cung cấp AI | Đã thêm ở trang Kết nối hoặc bằng `./install.sh ai` |
| Telegram, Slack, email… | Đã thêm kênh bằng `./install.sh notify` |
| Prometheus, Loki, Elasticsearch, Tempo, Jaeger… | Đã khai báo nguồn |
| AWS | Đã khai báo tài khoản hoặc phạm vi chi phí |
| GitHub | Đã cấu hình [GitOps](GITOPS.md) |

Lúc cài, `install.sh` tải Helm, chart và image từ GitHub, ghcr.io và Docker Hub, và hỏi `checkip.amazonaws.com` hoặc `api.ipify.org` để tìm IP công khai.

## Khả năng chịu lỗi

- Mỗi thành phần chạy một bản. Pod hỏng thì Kubernetes dựng lại; khi `aiops-postgres` dừng, giao diện tạm ngừng.
- Bộ thu thập treo quá 10 phút sẽ tự khởi động lại.
- API kiểm tra mỗi phút xem bộ thu thập, việc quét log, việc tự phân tích và bản sao lưu còn đúng hạn không, và báo qua kênh cảnh báo nếu có phần nào dừng.
- OPA không trả lời được coi là từ chối: không duyệt và không chạy thay đổi nào.
- Một namespace không trả lời không làm chậm việc quét các namespace khác.

## Công nghệ

Python 3.12 và FastAPI, Next.js 15, PostgreSQL 16, Open Policy Agent, Helm. Image có cho `amd64` và `arm64`.

## Mã nguồn nằm ở đâu

| Thư mục | Nội dung |
|---|---|
| `apps/api` | API, bộ thu thập, bộ chạy thay đổi |
| `apps/web` | Giao diện web và container `panel` |
| `packages/actions-schema` | Danh mục hành động được phép |
| `packages/scrubber` | Bộ che bí mật |
| `packages/policies` | Chính sách OPA |
| `deploy/helm/aiops` | Chart mà `install.sh` dùng |
| `install.sh` | Cài đặt và quản trị |
