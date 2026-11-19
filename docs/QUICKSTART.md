# Chạy thử AIOps Community

AIOps Community được định hướng miễn phí hoàn toàn. Bản chạy thử dưới đây dựng Web, API, Keycloak, OPA, PostgreSQL và Redis trên máy của bạn. Nó dùng tài khoản mẫu và cấu hình loopback. Chỉ dùng cấu hình này để đánh giá cục bộ.

## 1. Chuẩn bị

Cần mã nguồn AIOps, Docker Engine đang chạy và Docker Compose 2.24.4 trở lên. Cần để trống các cổng máy chủ 3000, 8000 và 8080. Chạy các lệnh từ thư mục gốc của repository.

## 2. Khởi động

### Dùng image OCI đã build

Lấy hai OCI tar và file `SHA256SUMS` cùng phiên bản với source. Kiểm tra checksum từ thư mục tải xuống, rồi nạp hai image vào Docker. Ví dụ với bản ứng viên `v0.1.0-rc.5`:

```bash
shasum -a 256 -c SHA256SUMS
docker load -i api.oci.tar
docker load -i web.oci.tar
```

Từ thư mục source đã giải nén:

```bash
make community-demo-images-up COMMUNITY_IMAGE_TAG=v0.1.0-rc.5
```

Dùng đúng tag mà `docker load` in ra. Lệnh lấy image phụ thuộc PostgreSQL, Redis, OPA và Keycloak nếu máy chưa có. Web và API dùng image vừa nạp.

### Dựng từ source

```bash
make community-demo-up
```

Sau khi khởi động theo một trong hai cách:

```bash
make community-demo-status
curl -fsS http://localhost:8000/ready
```

API trả `status: ready` khi PostgreSQL, Redis và OPA phản hồi. Keycloak có thể cần thêm thời gian để import realm. Kiểm tra endpoint OIDC trước khi đăng nhập.

```bash
curl -fsS http://localhost:8080/realms/aiops/.well-known/openid-configuration >/dev/null
```

## 3. Mở sự cố mẫu

Mở `http://localhost:3000`, chọn kết nối local nếu được hỏi và đăng nhập Keycloak bằng tài khoản mẫu `viewer1` / `viewer123`. Chọn **Open sample incident** để xem một ca `CrashLoopBackOff` tổng hợp. Lần lượt mở **Timeline**, **Evidence** và **Verification**. Ca mẫu chỉ có trong chế độ demo và tách khỏi danh sách incident thật. Bản chạy thử khởi động với danh sách cluster rỗng, AWS transport và AI tắt. Để xem incident thật, dùng một cụm lab riêng theo [hướng dẫn kết nối Kubernetes](CONNECT-NEW-K8S-CLUSTER.md). Với FinOps, bắt đầu bằng file CSV trong [hướng dẫn sử dụng](COMMUNITY-INVESTIGATION.md).

## 4. Kiểm tra và dừng

```bash
make community-demo-status
make community-demo-logs
make community-demo-down
```

Nếu cổng đã được dùng, dừng dịch vụ đang giữ cổng trước khi khởi động lại. Các địa chỉ Web, API và OIDC dùng cùng cấu hình localhost. Lệnh dừng giữ dữ liệu PostgreSQL của project demo.

Chi phí tài nguyên AWS, hạ tầng tự host hoặc API từ bên thứ ba do nhà cung cấp tính khi bạn chủ động bật và sử dụng. [Mục lục tài liệu](INDEX.md)
