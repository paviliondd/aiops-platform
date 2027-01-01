# Trực và kênh cảnh báo

Trang này hướng dẫn gửi cảnh báo tới đúng người, đúng lúc và không thừa.

## Bật kênh

**Trên giao diện:** mở **Cài đặt → Kết nối** và bấm tên kênh trong phần **Gửi cảnh báo**. Có hiệu lực sau vài giây. Xem [Kết nối](CONNECTIONS.md).

**Bằng dòng lệnh**, khi muốn cài tự động:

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

1. Mở **Xử lý → Trực**, bấm **Lịch trực mới**. Chọn người trực theo thứ tự từ danh sách tài khoản (khi đăng nhập qua hệ thống khác thì nhập tên đăng nhập), độ dài ca và giờ đổi ca.
2. Mỗi người tự nhập Telegram, email hoặc số điện thoại ở mục **Cách liên hệ với tôi**, rồi bấm **Gửi thử cho tôi**. Chỉ người đó và quản trị viên xem được.
3. Ở mục **Thứ tự gọi**, thêm từng bước. Ví dụ:

| Bước | Sau | Báo cho |
|---|---|---|
| 1 | 0 phút | người đang trực của lịch "Backend" |
| 2 | 10 phút | trưởng nhóm |
| 3 | 20 phút | PagerDuty |

Hệ thống ngừng gọi ngay khi có người bấm **Tôi nhận xử lý**, hoặc khi sự cố đóng. Đổi ca đột xuất thì dùng **Có người trực thay**; ai đổi cũng được ghi vào **Nhật ký audit**.

Thử với Telegram cần người nhận nhắn tin cho bot trước, vì Telegram không cho bot nhắn trước.

## Giảm nhiễu

Thiết lập ở **Cài đặt → Cảnh báo lặp**.

- **Tắt lúc bảo trì**: chọn cụm, namespace hoặc một dịch vụ, và thời gian. Tắt cả cụm cần quyền người duyệt. Tối đa 30 ngày.
- **Cảnh báo lặp lại**: mặc định chỉ đếm, chưa giữ lại gì. Xem số lần lặp trước, rồi quản trị viên bật giới hạn số tin mỗi ngày.
- Từng cảnh báo có thể đánh dấu **Đây là cảnh báo rác** hoặc **Luôn gửi**.

Sự cố nghiêm trọng không bao giờ bị giữ lại vì lặp. Mọi sự cố bị giữ tin vẫn được ghi và vẫn hiện trên giao diện.

## AIOps tự báo khi có phần ngừng chạy

Khi bộ thu thập, việc quét log, việc tự phân tích hoặc sao lưu dừng quá lâu, API gửi một tin tới các kênh nhắn tin, và một tin nữa khi đã chạy lại. Nếu cả API cũng dừng thì không còn ai gửi tin, nên hãy theo dõi thêm [từ Prometheus](OPERATIONS-RUNBOOK.md#theo-doi-aiops-bang-prometheus).

## Duyệt từ ứng dụng chat

AIOps nhận quyết định từ một bot trung gian do bạn tự viết; dự án chưa kèm bot này. Vai trò không bao giờ lấy từ nội dung tin nhắn. Quản trị viên khai báo trước người dùng chat nào ứng với tài khoản nào:

```yaml
chatopsIdentities:
  "slack:U012ABCDEF": {username: lan, role: approver}
```

- Thêm đoạn trên vào [values của chart](CONFIGURATION.md#cach-oi-mot-thiet-lap), và khóa ký từ 16 ký tự vào `CHATOPS_SIGNING_SECRET` trong Secret `aiops-integrations`.
- Bot gửi `POST /api/integrations/chatops/decision` với hai header `X-ChatOps-Timestamp` (giây Unix) và `X-ChatOps-Signature: sha256=HMAC`. HMAC-SHA256 tính trên `timestamp + "." + body`.
- Yêu cầu cũ hơn 5 phút, chữ ký sai hoặc người dùng chưa khai báo đều bị từ chối và ghi audit. Người gửi vẫn không được tự duyệt.
