# Tạo Terraform từ mô tả

![Trang Tạo hạ tầng](images/infrastructure.png)

Mở **Xử lý → Tạo hạ tầng**, gõ điều bạn cần rồi bấm **Sinh Terraform**. Ví dụ:

> tạo 2 EC2 trên 2 AZ có ALB chuẩn least privilege

AIOps dựng một bộ Terraform mới cho đúng yêu cầu đó. Không có danh sách mẫu để chọn. Hỗ trợ AWS, Azure và Google Cloud, bằng tiếng Việt hoặc tiếng Anh.

## Cách hoạt động

1. **Hiểu yêu cầu.** AI (hoặc bộ phân tích có sẵn khi chưa kết nối AI) chuyển câu của bạn thành bản thiết kế có cấu trúc: máy chủ, số vùng, cân bằng tải, database… AI không viết Terraform.
2. **Kiểm lại.** Những con số và thành phần bạn nêu rõ được đối chiếu với bản thiết kế. AI bỏ sót thì phải làm lại.
3. **Đưa về mức an toàn.** Yêu cầu không an toàn được chỉnh lại và ghi rõ trong mục **Hệ thống đã tự chọn**.
4. **Dựng mã.** Mã được ghép từ các khối đã kiểm thử với Terraform và Checkov, chỉ gồm những khối bạn cần.

Phần nào hệ thống chưa hỗ trợ thì được liệt kê, trong mục **Chưa có trong bản này**.

## Bảo mật có sẵn

- Máy chủ và database nằm trong mạng riêng, không có IP công khai, không mở SSH. Truy cập AWS qua Session Manager.
- Chỉ bộ cân bằng tải nhận kết nối từ Internet, dùng HTTPS. Mỗi tầng chỉ nhận kết nối từ tầng ngay trước nó.
- Quyền IAM ghi rõ từng hành động và tài nguyên. Hành động nào của nhà cung cấp không giới hạn được theo tài nguyên thì có giải thích.
- Mã hóa ổ đĩa, database và kho lưu trữ bằng khóa riêng, có xoay khóa. Mật khẩu do dịch vụ quản lý, không nằm trong mã.
- Nhật ký mạng, sao lưu và chống xóa nhầm được bật.

Trang kết quả liệt kê từng biện pháp, chi phí ước tính theo tháng, và những cảnh báo Checkov được chấp nhận kèm lý do.

## Sửa bản thiết kế

Gõ tiếp vào ô **Thay đổi thiết kế này**, ví dụ "thêm Postgres và tăng lên 3 máy". Bạn cũng có thể sửa trực tiếp mã; hệ thống sẽ kiểm tra lại trước khi cho tải.

## Triển khai

Có hai cách, đều cần người duyệt:

- **Ngay trong AIOps**, với AWS: xem [Tạo tài nguyên AWS từ AIOps](PROVISIONING.md). Phần này tắt sẵn.
- **Qua pipeline của bạn**, với cả ba nhà cung cấp, như dưới đây.

Tệp ZIP có đủ để chạy qua GitHub Actions:

| Thư mục | Nội dung |
|---|---|
| Gốc | `main.tf`, `variables.tf`, `outputs.tf`, tham số và README riêng cho bản này |
| `bootstrap/` | Chạy một lần: nơi lưu state và hai quyền tách biệt cho pipeline (chỉ xem và triển khai), đăng nhập bằng OIDC, không có khóa dài hạn |
| `.github/workflows/` | Pull request thì chạy plan và quét; merge thì chờ người duyệt rồi apply đúng plan đã xem |

1. Giải nén vào một kho mã riêng.
2. Làm theo README trong gói để chạy `bootstrap` một lần bằng tài khoản quản trị.
3. Mở pull request, đọc plan, rồi duyệt.

## Đã kiểm chứng đến đâu

17 thiết kế mẫu trên ba nhà cung cấp chạy qua `terraform test` với nhà cung cấp giả lập và Checkov 3.4.0 trong mỗi lần CI. Kiểm tra này xác nhận mã hợp lệ và cấu hình đúng, nhưng **chưa tạo tài nguyên trên tài khoản cloud thật**. Hãy triển khai lần đầu ở tài khoản thử nghiệm. Hạn mức, chính sách tổ chức và tính sẵn có của loại máy theo vùng chỉ lộ ra khi apply.

Chi phí tính từ bảng giá tham khảo đi kèm, chưa gồm lưu lượng và chiết khấu. Dùng công cụ tính giá của nhà cung cấp trước khi quyết định.
