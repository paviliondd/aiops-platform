# Sao lưu và khôi phục

Mọi dữ liệu của AIOps nằm trong một database PostgreSQL: sự cố, log lỗi, bài học, phê duyệt, tài khoản và nhật ký audit. Bản cài bằng script tự sao lưu mỗi đêm lúc 02:30 theo giờ của cụm (thường là UTC) vào ổ riêng `aiops-backup` và giữ 14 bản.

## Sao lưu ngay

```bash
./install.sh backup
```

Mỗi bản được đọc lại sau khi ghi để chắc chắn dùng được.

## Chép một bản ra ngoài cụm

Ổ `aiops-backup` vẫn nằm trong cụm, nên mất cụm hoặc hỏng ổ đĩa là mất cả bản sao lưu. Hãy chép ra ngoài định kỳ:

```bash
./install.sh backup --to aiops-backup.dump
```

Script chép về máy bạn rồi đọc lại toàn bộ tệp để kiểm tra. Tệp này chứa mọi dữ liệu của AIOps, kể cả mật khẩu đã băm, nên hãy cất ở nơi có kiểm soát truy cập và mã hóa.

AIOps chưa tự đẩy bản sao lưu lên S3 hay kho bên ngoài. Bạn có thể đặt lệnh trên vào cron của một máy quản trị, với tên tệp theo ngày vì lệnh không ghi đè tệp đã có.

## Khôi phục

Từ một bản trong cụm; script liệt kê để bạn chọn:

```bash
./install.sh restore
```

Từ tệp trên máy bạn:

```bash
./install.sh restore --from aiops-backup.dump
```

Khôi phục **thay toàn bộ dữ liệu hiện tại**. AIOps ngừng trong lúc chạy. Thứ tự thực hiện:

1. Đọc thử toàn bộ bản sao lưu. Bản hỏng hoặc không phải của AIOps bị từ chối, chưa có gì thay đổi.
2. Hỏi bạn xác nhận.
3. Dừng API, bộ thu thập và bộ chạy thay đổi.
4. Giữ dữ liệu hiện tại thành `before-restore-….dump` trong ổ sao lưu. Hai bản gần nhất loại này được giữ.
5. Nạp bản sao lưu trong một giao dịch: hoặc thay hết, hoặc giữ nguyên dữ liệu cũ.
6. Chạy lại AIOps và chờ sẵn sàng.

Sau khi khôi phục:

- Mật khẩu là mật khẩu vào lúc sao lưu. Không vào được thì chạy `./install.sh password --reset`.
- Kiểm tra danh sách sự cố đúng thời điểm, và ở **Nhật ký audit** bấm **Kiểm tra có bị sửa không**.
- Khôi phục nhầm bản thì chạy lại `./install.sh restore` và chọn bản `before-restore-…`.

Nên tập khôi phục mỗi quý một lần trên cụm thử.

## Khi bản sao lưu bị lỗi

AIOps báo qua kênh cảnh báo khi bản tốt gần nhất cũ hơn 30 giờ. Trang **Tổng quan** và **Độ phủ dữ liệu** cũng ghi rõ. Xem lỗi bằng cách chạy ngay:

```bash
./install.sh backup
```

| Nguyên nhân thường gặp | Xử lý |
|---|---|
| Ổ `aiops-backup` đầy | Giảm `backup.keep` hoặc tăng `backup.size` |
| Pod sao lưu ở trạng thái `Pending` | Ổ đĩa nằm trên node khác hoặc node hết chỗ: `kubectl -n aiops describe pod -l app.kubernetes.io/name=aiops-backup` |
| Không nối được database | Xem `aiops-postgres-0` còn chạy không: `./install.sh status` |

Thời điểm, số bản giữ và ngưỡng báo đổi ở [bảng cấu hình](CONFIGURATION.md#sao-luu). Nếu giãn lịch sao lưu, hãy tăng `backup.maxAgeHours` theo.

## Bản cài dùng database riêng

Khi [cài bằng chart rời](HELM.md), AIOps không sao lưu giúp bạn. Dùng cơ chế sao lưu của database đó, ví dụ:

```bash
pg_dump --dbname='service=aiops-source' --format=custom --file=aiops.dump
```
