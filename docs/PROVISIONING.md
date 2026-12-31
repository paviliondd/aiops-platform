# Tạo tài nguyên AWS từ AIOps

AIOps có thể chạy luôn bản Terraform vừa thiết kế, bằng access key AWS của bạn. Phần này **tắt sẵn**. Khi bật, không có gì được tạo, sửa hay xóa trước khi một quản trị viên khác duyệt đúng kế hoạch đã hiện trên màn hình.

![Trang Tạo hạ tầng với kế hoạch đang chờ](images/provisioning.png)

## Chuẩn bị một lần

### 1. Bật phần chạy Terraform

Trên máy đã cài AIOps:

```bash
./install.sh terraform on
```

Dùng Helm hoặc Argo CD thì đặt `provisioner.enabled: true`. Cụm cần ra được `registry.terraform.io`, `releases.hashicorp.com` và AWS.

### 2. Tạo role và access key trên AWS

Mở **Cài đặt → Kết nối**, bấm **AWS, tạo tài nguyên**, rồi **Xem các bước trên AWS**. Điền số tài khoản, vùng và phần đầu của tên (ví dụ `tf`). AIOps soạn sẵn bốn đoạn JSON và chỉ rõ dán từng đoạn vào đâu, kèm một đoạn lệnh nếu bạn thích dùng CloudShell.

| Tài liệu | Dán vào | Nói điều gì |
|---|---|---|
| Policy của user `aiops` | Inline policy của user | User chỉ được dùng role, không làm được gì khác |
| `aiops-boundary` | IAM, Policies | Giới hạn trên cho mọi role mà Terraform tạo ra |
| `aiops-deployer` | IAM, Policies | Role được làm gì: chỉ các dịch vụ AIOps biết thiết kế, chỉ trong một vùng |
| Trust policy | IAM, Roles, **Custom trust policy** | Ai được dùng role |

### 3. Nhập khóa

Quay lại AIOps, bấm **Đã làm xong bên AWS, nhập khóa**, dán access key rồi **Lưu và kiểm tra**. Khóa được [mã hóa trước khi lưu](CONNECTIONS.md#khoa-uoc-giu-the-nao).

!!! tip "Bắt đầu bằng tài khoản thử nghiệm"
    Hãy dùng một tài khoản AWS riêng, đặt cảnh báo ngân sách trong AWS Billing, và tạo thử một hạ tầng nhỏ trước.

## Tạo hạ tầng

1. Mở **Xử lý → Tạo hạ tầng**, mô tả điều bạn cần, xem bản thiết kế và chi phí ước tính.
2. Trong phần **Tạo trên AWS**, chọn tài khoản và tên rồi bấm **Lập kế hoạch**. Bước này chỉ đọc AWS.
3. Đọc kế hoạch: tạo mới, sửa, xóa bao nhiêu và là những gì. Bấm **Gửi duyệt**.
4. Một quản trị viên khác mở **Phê duyệt**, thấy cùng kế hoạch đó, và duyệt. `production` cần hai người. Khi đã có tài nguyên thì không đổi được môi trường của hạ tầng đó nữa.
5. Bấm **Thực thi thay đổi đã duyệt**. Trang hiện số tài nguyên đã xong và các giá trị đầu ra như địa chỉ.

Sửa thiết kế rồi lập kế hoạch lại với cùng tên thì AIOps chỉ thay đổi phần khác. **Xóa khỏi AWS** cũng đi qua đủ kế hoạch và phê duyệt.

## Các lớp bảo vệ

- **Duyệt gắn với kế hoạch.** Lượt duyệt chứa mã băm của kế hoạch, mã nguồn, tài khoản và vùng. Đổi bất cứ thứ gì thì lượt duyệt cũ không dùng được. Lượt duyệt hết hạn sau 10 phút và chỉ dùng một lần.
- **Mã Terraform được kiểm theo danh sách cho phép.** Chỉ provider AWS và `random`, chỉ các loại tài nguyên AIOps biết thiết kế. Mã đọc tệp trên máy, chạy lệnh, dùng module lạ hay đổi backend bị từ chối, kể cả khi bạn tự sửa mã.
- **Phiên ngắn.** Terraform chỉ nhận phiên một giờ của role, không thấy access key hay mật khẩu database.
- **Tiến trình tách riêng.** Phần này không có quyền trên Kubernetes, không mở cổng nào, chỉ lấy việc từ database.
- **State được mã hóa** và lưu liên tục trong lúc tạo. Nếu máy hỏng giữa chừng, lần lập kế hoạch sau làm tiếp từ phần đã có.

## Giới hạn

- Chỉ AWS. Azure và Google Cloud dùng [pipeline trong gói ZIP](IAC-GENERATOR.md#trien-khai).
- Mỗi lúc chạy một việc. Một hạ tầng thuộc về một tài khoản và một vùng suốt đời.
- State nằm trong database của AIOps, nên [bản sao lưu](BACKUP.md) càng quan trọng. Mất cả database lẫn bản sao lưu thì phải tự xóa tài nguyên trên AWS.
- Đã chạy trọn vòng tạo, lập lại, xóa bằng Terraform thật với AWS giả lập. Chưa chạy trên tài khoản AWS thật trong bộ kiểm thử.

## Khi không thành công

| Trang hiện | Việc cần làm |
|---|---|
| AWS từ chối vì role thiếu quyền | Đọc dòng lỗi bên dưới, xem hành động nào thiếu, thêm vào `aiops-deployer` nếu bạn đồng ý |
| Tên phải bắt đầu đúng như kết nối AWS quy định | Đặt tên bắt đầu bằng phần đầu đã khai báo, ví dụ `tf-orders` |
| Kế hoạch đã khác với lúc xin duyệt | Lập kế hoạch lại rồi gửi duyệt lại |
| Lần chạy bị ngắt giữa chừng | Lập kế hoạch lại để xem còn thiếu gì |
| Dịch vụ Terraform đang không chạy | Xem `kubectl -n aiops logs deployment/aiops-provisioner` |

Tắt lại bằng `./install.sh terraform off`. Tài nguyên đã tạo vẫn chạy trên AWS và AIOps vẫn nhớ chúng.
