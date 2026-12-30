# Đóng góp cho AIOps

Cảm ơn bạn đã quan tâm. Báo lỗi và đề xuất qua [Issues](https://github.com/paviliondd/aiops-platform/issues). Lỗ hổng bảo mật thì báo riêng theo [SECURITY.md](SECURITY.md).

*Contributions in English are welcome too.*

## Báo lỗi

Nêu phiên bản (cuối menu, hoặc `./install.sh status`), loại cụm, việc bạn đã làm, kết quả mong đợi và kết quả thật. Che mật khẩu, token và tên nội bộ trước khi dán log.

## Gửi thay đổi

1. Với thay đổi lớn, hãy mở issue để thống nhất trước.
2. Đọc [kiến trúc](docs/ARCHITECTURE.md) và [mười nguyên tắc](docs/SECURITY.md#mười-nguyên-tắc). Thay đổi làm yếu một nguyên tắc sẽ không được nhận.
3. Tạo nhánh từ `main`.
4. Viết kiểm thử cho cả trường hợp phải chạy được và trường hợp phải bị từ chối.
5. Chạy toàn bộ kiểm tra. Chỉ cần Docker, không cần cài Python hay Node:

    ```bash
    scripts/dev/check.sh all
    ```

6. Đặt tên commit theo [Conventional Commits](https://www.conventionalcommits.org), ví dụ `fix:` hoặc `feat:`. Số phiên bản được tính từ đó, xem [phiên bản và phát hành](docs/RELEASING.md).
7. Mở pull request vào `main`.

## Quy ước

| Phần | Quy ước |
|---|---|
| Chữ trên giao diện | Sửa cả `apps/web/lib/vi.ts` và `apps/web/lib/en.ts` |
| Database | Chỉ thêm migration mới vào cuối `apps/api/app/db.py`, không sửa cái cũ |
| Endpoint mới | Khai báo vai trò tối thiểu, ghi audit khi thay đổi dữ liệu |
| Tài liệu | Thay đổi người dùng thấy được thì cập nhật `docs/` trong cùng pull request |
| Dữ liệu | Không đưa mật khẩu, token, địa chỉ email hay log thật vào kho |

Khi gửi đóng góp, bạn đồng ý phát hành phần đó theo [giấy phép MIT](LICENSE).
