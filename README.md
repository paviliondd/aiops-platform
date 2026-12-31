# AIOps

**Phát hiện sự cố Kubernetes, tìm nguyên nhân có bằng chứng, sửa có người duyệt, rồi tự kiểm tra lại.** Tự cài đặt, mã nguồn mở, giao diện tiếng Việt và tiếng Anh.

*Self-hosted incident detection, evidence-based diagnosis and approved fixes for Kubernetes. [Install guide in English](docs/INSTALL-EN.md).*

[![CI](https://github.com/paviliondd/aiops-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/paviliondd/aiops-platform/actions/workflows/ci.yml) [![Phiên bản](https://img.shields.io/github/v/release/paviliondd/aiops-platform?label=version)](https://github.com/paviliondd/aiops-platform/releases) [![Giấy phép MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![Trang Tổng quan của AIOps](docs/images/overview.png)

## Cài đặt

Cần `kubectl` đã nối tới một cụm Kubernetes 1.26 trở lên.

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform && ./install.sh
```

Script nhận loại cụm, chọn cấu hình, hỏi bạn xác nhận, rồi in địa chỉ và mật khẩu. Máy Linux chưa có Kubernetes thì thêm `install --install-cluster` để cài k3s trước. Chi tiết ở [hướng dẫn cài đặt](docs/INSTALL.md).

Chỉ muốn xem giao diện trên máy có Docker thì xem [chạy thử](docs/QUICKSTART.md).

## Tính năng

- **Phát hiện** lỗi pod, log, node, ổ đĩa, job, chứng chỉ, SLO và tài khoản AWS. Lỗi cùng gốc được gom thành một vấn đề, chỉ gửi một tin nhắn.
- **Phân tích** bằng bộ luật có sẵn, không cần AI. Kết nối Claude, OpenAI, Groq hoặc mô hình tự chạy để phân tích sâu hơn; mọi kết luận phải trích được bằng chứng.
- **Xử lý** bằng khởi động lại, quay về bản trước, đổi số bản sao, CPU và bộ nhớ, trực tiếp hoặc qua pull request.
- **Kiểm định** 10 phút sau mỗi thay đổi và tự hoàn tác khi không ổn.
- **Học** từ nguyên nhân mà con người đã xác nhận để gợi ý cho lần sau.
- **Cảnh báo sớm** trước khi ổ đĩa đầy, chứng chỉ hết hạn, bộ nhớ chạm giới hạn.
- **Kết nối ngay trên giao diện** với Slack, Prometheus, Loki, AI, AWS và hơn 20 hệ thống khác; khóa được mã hóa và không bao giờ hiện lại.
- **Nhiều tài khoản, nhiều nhóm**: mời đồng đội, mỗi nhóm chỉ thấy namespace của mình.
- **Trực và thông báo** qua Telegram, Slack, Teams, email, PagerDuty, điện thoại và nhiều kênh khác.
- **Hạ tầng và chi phí**: sinh Terraform từ mô tả bằng lời và tạo luôn trên AWS khi có người duyệt, so tài nguyên đã đặt với mức dùng thật, tìm nơi chi phí thay đổi.

## An toàn từ đầu

- Mặc định chỉ đọc, không bao giờ đọc Secret.
- Quyền thay đổi cụm và quyền tạo tài nguyên AWS phải bật riêng. Mỗi thay đổi cần người khác duyệt, `production` cần hai người.
- AI không chạy lệnh; chỉ chọn trong danh mục hành động có sẵn.
- Bí mật được che trước khi lưu và trước khi gửi cho AI.
- Mọi việc quan trọng nằm trong nhật ký chỉ thêm, có chuỗi băm.

Xem [bảo mật](docs/SECURITY.md) và [kiến trúc](docs/ARCHITECTURE.md).

## Tài liệu

| Bắt đầu | Kết nối | Sử dụng và vận hành |
|---|---|---|
| [Cài đặt](docs/INSTALL.md) | [Kubernetes](docs/KUBERNETES.md) | [Hướng dẫn sử dụng](docs/USER-GUIDE.md) |
| [Cấu hình](docs/CONFIGURATION.md) | [AI](docs/AI-ANALYSIS.md) | [Bốn chặng của một sự cố](docs/FOUR-STAGES.md) |
| [Argo CD](docs/ARGOCD.md) | [Trang Kết nối](docs/CONNECTIONS.md) | [Tài khoản và nhóm](docs/ACCOUNTS.md) |
| [Kiến trúc](docs/ARCHITECTURE.md) | [Kênh cảnh báo](docs/ON-CALL.md) | [Runbook vận hành](docs/OPERATIONS-RUNBOOK.md) |
| [Phạm vi hỗ trợ](docs/COMPATIBILITY.md) | [AWS](docs/AWS.md) | [Sao lưu và khôi phục](docs/BACKUP.md) |

[Xem tất cả tài liệu](docs/README.md)

## Đóng góp

Xem [CONTRIBUTING.md](CONTRIBUTING.md). Báo lỗ hổng bảo mật theo [SECURITY.md](SECURITY.md). Thay đổi của từng phiên bản nằm trong [CHANGELOG.md](CHANGELOG.md).

## Giấy phép

[MIT](LICENSE)
