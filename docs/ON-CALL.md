# Trực sự cố, kênh cảnh báo và giảm nhiễu

## Bật kênh

```bash
./install.sh notify --channel telegram
```

Script hỏi từng giá trị cần thiết, lưu vào Secret của cụm và giữ nguyên các kênh đã có. Chạy lại lệnh với tên khác để thêm kênh.

| Tên kênh | Dùng để | Cần chuẩn bị |
|---|---|---|
| `telegram` | nhắn tin, gọi người trực | Token bot và chat ID |
| `email` | nhắn tin, gọi người trực | Tài khoản SMTP |
| `slack`, `teams`, `lark`, `discord` | nhắn tin | Địa chỉ webhook của kênh |
| `viber` | nhắn tin | Token bot và mã người nhận |
| `webhook` | gửi tới hệ thống riêng | Địa chỉ HTTPS; tin có chữ ký HMAC nếu đặt khóa |
| `pagerduty` | gọi người trực | Routing key của Events API v2 |
| `incidentio` | gọi người trực | Địa chỉ và token của alert source |
| `servicenow` | tạo phiếu sự cố | Địa chỉ, tài khoản |
| `twilio` | gọi điện thoại | Account SID, token, số gọi đi |

Trang **Cảnh báo & kênh gửi** cho thấy kênh nào còn thiếu gì, gửi thử, sửa nội dung tin và xem trước. Trang không bao giờ hiện khóa truy cập.

### Sửa nội dung tin

Dùng các trường `{heading}`, `{severity}`, `{workload}`, `{namespace}`, `{cluster}`, `{pod}`, `{signals}`, `{diagnosis}`, `{id}`, `{link}`. Để trống là dùng nội dung chuẩn.

### Báo cáo tổng hợp

Bật ở cuối trang: mỗi ngày hoặc mỗi thứ Hai, vào giờ bạn chọn. Báo cáo gồm số sự cố, thời gian xử lý, dịch vụ hay lỗi, SLO có nguy cơ và cảnh báo sớm.

## Lịch trực

1. Mở **Trực sự cố**, bấm **Lịch trực mới**. Nhập tên đăng nhập theo thứ tự trực, độ dài ca và giờ đổi ca.
2. Mỗi người tự nhập Telegram, email hoặc số điện thoại ở mục **Cách liên hệ với tôi**, rồi bấm **Gửi thử cho tôi**. Chỉ người đó và quản trị viên xem được.
3. Ở mục **Thứ tự gọi**, thêm từng bước. Ví dụ:

| Bước | Sau | Báo cho |
|---|---|---|
| 1 | 0 phút | người đang trực của lịch "Backend" |
| 2 | 10 phút | trưởng nhóm |
| 3 | 20 phút | PagerDuty |

Hệ thống ngừng gọi ngay khi có người bấm **Tôi xử lý**, hoặc khi sự cố đóng. Đổi ca đột xuất thì dùng **Có người trực thay**; ai đổi cũng được ghi vào nhật ký kiểm toán.

Thử với Telegram cần người nhận nhắn tin cho bot trước, vì Telegram không cho bot nhắn trước.

## Giảm nhiễu

- **Tắt lúc bảo trì**: chọn cụm, namespace hoặc một dịch vụ, và thời gian. Tắt cả cụm cần quyền người duyệt. Tối đa 30 ngày.
- **Cảnh báo lặp lại**: mặc định chỉ đếm, chưa giữ lại gì. Xem số lần lặp trước, rồi quản trị viên bật giới hạn số tin mỗi ngày.
- Từng cảnh báo có thể đánh dấu **Đây là cảnh báo rác** hoặc **Luôn gửi**.

Sự cố nghiêm trọng không bao giờ bị giữ lại vì lặp. Mọi sự cố bị giữ tin vẫn được ghi và vẫn hiện trên giao diện.
