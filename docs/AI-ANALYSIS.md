# AI phân tích và đề xuất xử lý

AIOps tự làm bốn việc với mỗi lỗi: **lưu lại, gom nhóm, tìm nguyên nhân, đề xuất cách xử lý**. Mọi thay đổi lên cụm vẫn phải được người có quyền duyệt.

## Log lỗi được lưu thế nào

1. Bộ thu thập đọc log mới của các pod đang theo dõi, mặc định mỗi 60 giây. Pod vừa khởi động lại thì đọc thêm log của lần chạy trước.
2. Chỉ dòng lỗi và stack trace được giữ. Mật khẩu, token và khóa bị che **trước** khi ghi vào database.
3. Số, mã định danh và địa chỉ được thay bằng ký hiệu chung, nên cùng một lỗi lặp 10.000 lần chỉ là một dòng, kèm số lần, lần đầu, lần cuối và biểu đồ theo giờ.
4. Lỗi tăng đột biến, hoặc lỗi nghiêm trọng mới xuất hiện, sẽ mở sự cố.

Xem ở mục **Log lỗi**. Lỗi đã biết và chấp nhận được thì bấm **Tắt báo mẫu này**. Log lỗi được giữ 30 ngày; đổi bằng `collector.logRetentionDays`. Đây là kho lỗi, không thay thế Loki hay Elasticsearch lưu toàn bộ log.

## Hai lớp phân tích

| Lớp | Khi nào chạy | Kết quả |
|---|---|---|
| Bộ luật có sẵn | Ngay khi phát hiện, không cần AI hay Internet | Nguyên nhân thường gặp, bằng chứng, các bước xử lý, lệnh kiểm tra chỉ đọc |
| AI | Tự chạy sau khoảng 30 giây nếu đã kết nối nhà cung cấp | Nguyên nhân gốc, độ tin cậy, trích dẫn bằng chứng, cách xử lý kèm rủi ro, cách kiểm tra và cách quay lui, việc phòng ngừa, dữ liệu còn thiếu |

Sự cố nghiêm trọng được phân tích trước. Nếu nhà cung cấp lỗi, hệ thống thử lại sau 2, 4, 8 phút, tối đa 3 lần. Mỗi lần phân tích đều được lưu trong tab **Lịch sử AI** của sự cố.

### Vì sao có thể kiểm chứng câu trả lời

- Mỗi trích dẫn của AI được so với dữ liệu gốc. Trích dẫn không tìm thấy trong bằng chứng bị đánh dấu, và độ tin cậy bị hạ.
- Log chỉ được xem là dữ liệu. Dòng log chứa "hãy chạy lệnh…" không trở thành chỉ thị.
- AI không viết lệnh. Nó chỉ chọn trong các hành động có sẵn như khởi động lại, đổi số bản sao, quay về bản trước, chỉnh CPU và bộ nhớ. Hành động nào cũng qua kiểm tra chính sách và phê duyệt.
- Bạn có thể hỏi tiếp trên từng sự cố. Câu trả lời chỉ dựa trên bằng chứng đã thu thập.

## Kết nối nhà cung cấp

**Trên giao diện:** mở **Cài đặt → Kết nối** và chọn nhà cung cấp trong phần **AI**. Có hiệu lực sau vài giây. Xem [Kết nối](CONNECTIONS.md).

Bằng dòng lệnh:

```bash
./install.sh ai
```

Script hỏi nhà cung cấp, model và khóa API. Khóa được lưu trong Secret của cụm, không hiện trên màn hình.

| Nhà cung cấp | `--provider` | Ghi chú |
|---|---|---|
| Anthropic | `anthropic` | Mặc định `claude-sonnet-5-6`. Chọn `claude-opus-5-6` khi cần phân tích sâu, `claude-haiku-5-5` khi cần rẻ |
| OpenAI | `openai` | Nhập model và đơn giá |
| Groq | `groq` | Nhập model và đơn giá |
| Tự chạy hoặc tương thích OpenAI | `openai_compatible` | Dùng `--url`, ví dụ Ollama, vLLM. Dữ liệu không rời mạng của bạn |

Chạy không cần hỏi, khóa lấy từ biến môi trường:

```bash
ANTHROPIC_API_KEY=... ./install.sh ai --provider anthropic --key-env ANTHROPIC_API_KEY --yes
```

### Giới hạn chi phí

Mức trần mặc định là **5 USD mỗi ngày**. Khi chạm trần, hệ thống ngừng gọi AI và tiếp tục dùng bộ luật. Lỗi giống hệt lần trước không bị phân tích lại. Xem chi tiêu ở mục **Nhà cung cấp AI**. Đơn giá là số bạn khai báo, nên hãy cập nhật khi nhà cung cấp đổi giá.

### Gửi ít token hơn cho cùng một bằng chứng

- Dòng log lặp lại chỉ khác thời gian, mã định danh hay bộ đếm được gom lại: giữ nguyên văn hai dòng đầu và dòng cuối, kèm số dòng đã lược. Dòng có mã trạng thái, mã thoát hay địa chỉ IP khác thì luôn được giữ. Bản lưu trong database không đổi, nên trích dẫn vẫn được đối chiếu với log đầy đủ.
- Đo trên log mẫu: log kiểm tra sức khỏe lẫn lỗi kết nối giảm 85%, stack trace lặp giảm 93%, log ngắn không đổi. Log của bạn sẽ cho con số khác.
- Với model có suy luận, thêm `"effort": "low"`, `"medium"` hoặc `"high"` vào từng mục của [`llm.providers`](CONFIGURATION.md#ai-va-thong-bao). Mức thấp dùng ít token đầu ra hơn nhưng có thể kém chính xác hơn, nên chạy [bài đo chất lượng](#o-chat-luong) trước và sau khi đổi. Bỏ trống thì giữ mặc định của nhà cung cấp. Chỉ khai báo khi model hỗ trợ, nếu không nhà cung cấp sẽ từ chối yêu cầu.

### Chọn model theo chi phí

Ước tính cho một sự cố khoảng 15.000 token đầu vào và 2.000 token đầu ra, theo bảng giá Anthropic tháng 12/2026:

| Model | Giá vào / ra cho 1 triệu token | Một sự cố | 1.000 sự cố |
|---|---|---|---|
| `claude-haiku-5-5` | 0,10 / 0,50 USD | 0,0025 USD | 2,5 USD |
| `claude-sonnet-5-6` | 2 / 10 USD | 0,05 USD | 50 USD |
| `claude-opus-5-6` | 4 / 20 USD | 0,10 USD | 100 USD |

Bắt đầu bằng `claude-haiku-5-5`, chạy bài đo bên dưới, rồi chỉ đổi lên Sonnet nếu kết quả chưa đạt:

```bash
./install.sh ai --provider anthropic --model claude-haiku-5-5
```

## Đo chất lượng

Trang **Báo cáo** có bài đo **Chất lượng chẩn đoán** trên các ca sự cố đã biết trước đáp án. Kết quả cho biết bộ luật và AI nhận đúng nguyên nhân bao nhiêu phần trăm. Các ca này do nhóm phát triển tự viết theo dạng lỗi thật, nên điểm số **không** phải tỷ lệ đúng trên hệ thống của bạn.

Khi AI chẩn đoán sai một sự cố thật:

1. Bấm **Xác nhận nguyên nhân** trong sự cố, ghi nguyên nhân thật và cho biết AI đã sai.
2. Lần sau gặp lỗi giống, [bài học](LEARNING.md) đó được đưa cho cả người xử lý và AI.
3. Với lỗi phổ biến mà bộ luật chưa nhận ra, hãy [đóng góp](https://github.com/paviliondd/aiops-platform/blob/main/CONTRIBUTING.md) một ca mẫu kèm log đã che.

## Khi AI không chạy

| Hiện tượng | Nguyên nhân thường gặp |
|---|---|
| "Chưa kết nối AI" | Thêm nhà cung cấp ở **Cài đặt → Kết nối** |
| "Hết ngân sách trong ngày" | Chạm mức trần; tăng `llm.dailyBudgetUsd` hoặc chờ sang ngày |
| Lỗi 401 hoặc 403 | Khóa sai hoặc hết hạn; sửa ở trang **Kết nối** |
| Hết thời gian chờ | Cụm không ra được Internet, hoặc NetworkPolicy đang chặn |
| Độ tin cậy thấp | Thiếu dữ liệu; xem mục **Thông tin còn thiếu** và kết nối Prometheus |
