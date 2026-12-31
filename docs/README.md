# Tài liệu AIOps

AIOps là nền tảng tự cài đặt, mã nguồn mở, giúp đội vận hành Kubernetes **phát hiện sự cố, tìm nguyên nhân có bằng chứng, sửa có người duyệt và kiểm tra lại sau khi sửa**. Giao diện có tiếng Việt và tiếng Anh.

![Trang Tổng quan: các vấn đề đang mở và chặng đang xử lý](images/overview.png)

## AIOps làm được gì

| Việc | Cách làm |
|---|---|
| Phát hiện | Theo dõi pod, log, node, ổ đĩa, job, chứng chỉ và SLO. Gom các lỗi cùng gốc thành một vấn đề, chỉ gửi một tin nhắn |
| Phân tích | Bộ luật có sẵn chạy ngay, không cần AI. Kết nối AI thì có thêm phân tích sâu, mọi kết luận phải trích được bằng chứng thật |
| Xử lý | Đề xuất khởi động lại, quay về bản cũ, đổi số bản sao, đổi CPU và bộ nhớ. Người khác duyệt rồi mới chạy |
| Kiểm định | Theo dõi 10 phút sau thay đổi, không ổn thì tự hoàn tác |
| Học | Nhớ nguyên nhân và cách sửa mà con người đã xác nhận, gợi ý lại khi gặp lỗi giống |
| Hạ tầng và chi phí | Sinh Terraform từ mô tả bằng lời và tạo luôn trên AWS khi có người duyệt, đối chiếu cấu hình tài nguyên với mức dùng thật, phân tích chi phí cloud |

Mặc định AIOps **chỉ đọc**. Quyền thay đổi cụm và quyền tạo tài nguyên AWS phải bật riêng, và mỗi thay đổi vẫn cần người duyệt.

## Bắt đầu

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform && ./install.sh
```

1. [Cài vào cụm Kubernetes](INSTALL.md) ([English](INSTALL-EN.md)), hoặc [chạy thử trên máy bằng Docker](QUICKSTART.md).
2. [Đọc hướng dẫn sử dụng](USER-GUIDE.md) để biết từng trang và từng vai trò.
3. [Kết nối](CONNECTIONS.md) kênh cảnh báo và AI, rồi [mời đồng đội](ACCOUNTS.md).

## Tìm theo việc cần làm

| Tôi muốn | Đọc |
|---|---|
| Hiểu một sự cố được xử lý ra sao | [Một sự cố đi qua bốn chặng](FOUR-STAGES.md) |
| Xem trạng thái dịch vụ, thay đổi, hỏi bằng lời | [Dịch vụ, thay đổi, phát hiện lỗi](SERVICES-AND-LEARNING.md) |
| Đặt SLO, biết trước khi ổ đĩa đầy | [SLO, cảnh báo sớm, tài nguyên](RELIABILITY.md) |
| Nối Slack, Prometheus, AI, AWS ngay trên giao diện | [Kết nối](CONNECTIONS.md) |
| Chia quyền cho nhiều người, nhiều nhóm | [Tài khoản và nhóm](ACCOUNTS.md) |
| Phân lịch trực, giảm tin nhắn thừa | [Trực và kênh cảnh báo](ON-CALL.md) |
| Dùng lại kinh nghiệm cũ | [Học từ sự cố cũ](LEARNING.md) |
| Sửa qua pull request thay vì sửa thẳng cụm | [GitOps và Runbook](GITOPS.md) |
| Tạo hạ tầng AWS, Azure, Google Cloud | [Tạo Terraform từ mô tả](IAC-GENERATOR.md), [tạo luôn trên AWS](PROVISIONING.md) |
| Quản lý AIOps bằng GitOps | [Triển khai bằng Argo CD](ARGOCD.md) |
| Xem chi phí thay đổi vì đâu | [Phân tích chi phí](FINOPS.md) |
| Đưa thêm dữ liệu vào AIOps | [Kubernetes](KUBERNETES.md), [Prometheus](PROMETHEUS.md), [cảnh báo](ALERT-SOURCES.md), [log](LOG-SOURCES.md), [trace](TRACES.md), [AWS](AWS.md) |
| Xử lý khi có lỗi | [Runbook vận hành](OPERATIONS-RUNBOOK.md) |
| Sao lưu, khôi phục | [Sao lưu và khôi phục](BACKUP.md) |
| Đổi một thiết lập | [Bảng cấu hình](CONFIGURATION.md) |
| Đánh giá độ an toàn | [Bảo mật](SECURITY.md), [kiến trúc](ARCHITECTURE.md) |
| Tích hợp bằng mã | [API](API.md) |

## Giấy phép và chi phí

AIOps dùng [giấy phép MIT](https://github.com/paviliondd/aiops-platform/blob/main/LICENSE), miễn phí. Phí máy chủ, phí nhà cung cấp AI và phí cloud do nhà cung cấp tương ứng tính, chỉ phát sinh khi bạn bật các phần đó.
