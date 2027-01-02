# Kết nối

Trang **Cài đặt → Kết nối** là nơi khai báo mọi hệ thống mà AIOps nói chuyện cùng: kênh cảnh báo, Prometheus, log, trace, AI và AWS. Không cần sửa tệp hay khởi động lại; thay đổi có hiệu lực sau khoảng 10 giây. Chỉ quản trị viên không bị giới hạn theo nhóm dùng được trang này.

![Trang Kết nối](images/connections.png)

## Thêm một kết nối

1. Bấm tên hệ thống trong phần **Thêm kết nối**.
2. Điền các mục được hỏi. Dòng trên cùng cho biết lấy khóa ở đâu.
3. Bấm **Lưu và kiểm tra**. AIOps thử ngay và ghi kết quả cạnh kết nối.

| Nhóm | Hệ thống | Khi bấm Kiểm tra |
|---|---|---|
| Gửi cảnh báo | Slack, Telegram, Microsoft Teams, Discord, Lark, Email, Viber, webhook có chữ ký | Gửi một tin thử tới kênh |
| Gửi cảnh báo | PagerDuty, incident.io, ServiceNow, Twilio | Không có nút này, vì tin thử sẽ gọi người trực thật |
| Số liệu | Prometheus, mỗi cụm một địa chỉ | Hỏi một truy vấn nhỏ |
| Log | Loki, Elasticsearch, Graylog, Splunk | Đọc 5 phút log gần nhất |
| Trace | Tempo, Jaeger | Hỏi dịch vụ có trả lời không |
| AI | Anthropic, OpenAI, Groq, mô hình tự chạy có địa chỉ kiểu OpenAI | Hỏi danh sách mô hình, không tốn token |
| AWS | Chỉ xem; tạo tài nguyên | Đổi khóa lấy phiên và so số tài khoản |
| Nhận cảnh báo | Alertmanager, Sentry, và một mã chung cho Grafana, Datadog, CloudWatch và hệ thống khác | Không có gì để thử; hệ thống kia gửi vào |

Với nhóm **Nhận cảnh báo**, bấm **Tạo ngẫu nhiên** để có mã bí mật, rồi chép mã và địa chỉ hiện trên trang sang hệ thống kia trước khi lưu.

## Sửa, tắt, xóa

- **Sửa:** ô bí mật để trống nghĩa là giữ khóa đã lưu. Nếu bạn đổi địa chỉ, AIOps bắt nhập lại khóa. Nhờ vậy không ai lấy được khóa cũ bằng cách trỏ kết nối sang máy khác.
- **Tắt:** ngừng dùng nhưng vẫn giữ thiết lập.
- **Bỏ:** xóa hẳn, gồm cả khóa. Kết nối AWS còn tài nguyên do nó tạo ra thì chưa xóa được.

## Kết nối đặt lúc cài

Những gì khai báo bằng `install.sh` hoặc values của Helm vẫn dùng được và hiện ở dòng **Đặt lúc cài AIOps**. Muốn đổi thì đổi ở đúng nơi đã khai báo. Khi cùng một kênh, một nhà cung cấp AI hay Prometheus của một cụm có ở cả hai nơi, bản trên trang Kết nối được dùng.

## Khóa được giữ thế nào

- Khóa được mã hóa bằng AES-256-GCM trước khi vào database. Khóa mã hóa nằm trong Secret `aiops-secrets`, không nằm trong database: `CONNECTIONS_KEY` nếu có, nếu không thì `LOCAL_AUTH_SECRET`.
- Mỗi bản mã gắn với đúng kết nối của nó; chép sang dòng khác thì không giải mã được.
- API không có đường nào trả lại khóa. Trang chỉ cho biết khóa đã có.
- Ai thêm, sửa, thử, tắt hay xóa đều được ghi vào **Nhật ký audit**, không kèm giá trị.
- Địa chỉ trỏ về chính máy chạy AIOps hoặc dịch vụ siêu dữ liệu của cloud bị từ chối.

!!! warning "Giữ một bản của Secret aiops-secrets ở ngoài cụm"
    Bản sao lưu database chứa khóa đã mã hóa. Thiếu Secret này thì khôi phục được mọi thứ trừ các khóa, và bạn phải nhập lại. Thêm `CONNECTIONS_KEY` vào bản đang dùng cũng làm các khóa đã lưu không đọc được nữa.

## Khi báo lỗi

| Trang hiện | Kiểm tra |
|---|---|
| Không có Service này trong namespace | Trang gợi ý các Service cùng tên hoặc gần giống mà AIOps thấy. Sửa tên hoặc namespace trong địa chỉ |
| Service có thật nhưng không mở cổng này | Dùng một trong các cổng trang liệt kê |
| Không tìm thấy tên máy chủ | Gõ sai tên, hoặc DNS của cụm không biết tên này |
| Không có gì nhận kết nối ở cổng này | Service có thật nhưng pod phía sau chưa chạy, hoặc sai cổng |
| Cổng không trả lời | Thường do NetworkPolicy của namespace kia hoặc tường lửa chặn |
| Không tới được địa chỉ này từ cụm | Địa chỉ được gọi từ trong cụm, không phải từ máy bạn. Dùng tên Service, ví dụ `http://loki.monitoring.svc:3100`, và xem NetworkPolicy của namespace kia |
| Dịch vụ từ chối khóa hoặc mật khẩu | Khóa hết hạn, thiếu quyền, hoặc chép thiếu ký tự |
| AWS không cho user này dùng role | Một trong bốn điều chưa đúng: ARN của role, trust policy của role, quyền `sts:AssumeRole` của user, hoặc External ID. AWS không nói rõ điều nào |
| AWS không nhận access key này | Khóa bị gõ sai, đã tắt hoặc đã xóa. Tạo khóa mới cho user đó |
| Địa chỉ có trả lời nhưng không phải dịch vụ này | Sai cổng hoặc trỏ vào trang đăng nhập phía trước dịch vụ |
| Chưa có khóa để mã hóa | Secret `aiops-secrets` thiếu cả `CONNECTIONS_KEY` lẫn `LOCAL_AUTH_SECRET`. Thêm `CONNECTIONS_KEY` dài từ 32 ký tự |
| Không giải mã được khóa đã lưu | Secret `aiops-secrets` đã bị thay. Khôi phục Secret cũ hoặc nhập lại khóa |

Gợi ý Service gần giống và danh sách cổng lấy từ những namespace AIOps đang đọc. Với namespace khác, trang vẫn nói được Service có tồn tại hay không, nhưng không gợi ý.
