# Harness cho AI coding agent

Bộ khung này giúp Claude Code (và agent khác đọc `AGENTS.md`) làm việc trên dự án với ít token hơn mà vẫn chạy đủ kiểm tra.

## Cách dùng

Mở Claude Code **trong thư mục của dự án**. Nếu mở ở thư mục khác, ví dụ `/root`, thì hướng dẫn, skill và giới hạn dưới đây không được nạp.

```bash
cd /home/aiops-platform && claude
```

Lần đầu Claude Code hỏi có tin thư mục này không, chọn có.

## Token đã đi đâu

Đo một phiên làm việc dài trên dự án này bằng `scripts/dev/tokens.py`:

| Chỉ số | Giá trị |
|---|---|
| Số yêu cầu | 392 |
| Ngữ cảnh trung bình mỗi yêu cầu | 244.000 token |
| Token đọc lại từ bộ nhớ đệm | 91,9 triệu |
| Token đầu ra | 1,1 triệu |
| Phần kết quả công cụ nằm trong các lần in trên 12.000 ký tự | 58% |

Mỗi yêu cầu gửi lại toàn bộ hội thoại, nên một lần in cả file lớn bị tính tiền lại hàng trăm lần. Giữ ngữ cảnh nhỏ là cách tiết kiệm lớn nhất.

## Các phần của harness

| Phần | Tác dụng |
|---|---|
| `AGENTS.md` | Nguyên tắc, bản đồ mã nguồn, thói quen tiết kiệm. Tối đa 6.000 ký tự |
| `.claude/skills` | Quy trình triển khai, xem trước giao diện, thêm tính năng. Chỉ nạp khi cần |
| `.claude/settings.json` | Kết quả lệnh dài hơn 12.000 ký tự được ghi ra file và chỉ hiện phần đầu. Hội thoại được tóm tắt ở mốc 200.000 token |
| `scripts/dev/check.sh` | Mọi kiểm tra chạy song song, chỉ in lỗi |
| `scripts/dev/preview.sh` | Chạy web với dữ liệu mẫu và chụp màn hình |
| `scripts/dev/deploy_vps.sh` | Xem trước, sao lưu, triển khai, kiểm tra, quay lại bản cũ |
| `scripts/dev/tokens.py` | Báo cáo token của một phiên |

`apps/api/tests/test_agent_harness.py` chạy trong CI. Test báo lỗi khi hướng dẫn phình to, trỏ tới file không còn, hoặc khi file cấu hình chung mở thêm quyền.

## Tiết kiệm được bao nhiêu

Dựng lại phiên trên với mốc tóm tắt khác nhau, tổng token đầu vào là:

| Mốc tóm tắt | Token đầu vào | So với thực tế |
|---|---|---|
| Thực tế | 95,8 triệu | |
| 300.000 | 73,4 triệu | giảm 23% |
| 200.000 (đang dùng) | 52,6 triệu | giảm 45% |
| 150.000 | 39,6 triệu | giảm 59% |

Đây là ước tính, giả định mỗi lần tóm tắt còn lại 45.000 token. Con số chưa tính phần tiết kiệm từ giới hạn kết quả lệnh, cũng chưa tính việc phải đọc lại vài file sau khi tóm tắt. Mốc thấp hơn tiết kiệm hơn nhưng agent quên chi tiết nhiều hơn. Đổi ở `autoCompactWindow`, tối thiểu 100.000.

## Thói quen giúp tiết kiệm thêm

- Xong một việc thì mở phiên mới, đừng dùng một phiên cho nhiều việc không liên quan.
- Nêu rõ trang, file hoặc lỗi cần sửa.
- Việc nhỏ có thể chọn model nhẹ hơn bằng `/model` hoặc giảm mức suy luận bằng `/effort`.
