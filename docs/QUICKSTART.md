# Chạy thử trên máy bằng Docker

Cách này dựng AIOps bằng Docker Compose để xem giao diện, không cần Kubernetes. Bản chạy thử dùng tài khoản mẫu, chỉ mở cổng trên máy của bạn, chưa nối cụm nào và tắt AI. **Đừng dùng cho môi trường thật**; hãy [cài vào cụm Kubernetes](INSTALL.md).

## Yêu cầu

- Docker Engine đang chạy và Docker Compose 2.24.4 trở lên, `make`.
- Khoảng 6 GB RAM trống. Cổng 3000, 8000 và 8080 chưa được dùng.

## Khởi động

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform
```

```bash
make community-demo-up
```

Kiểm tra đã sẵn sàng. API trả `status: ready` khi database, Redis và OPA đều trả lời:

```bash
curl -fsS http://localhost:8000/ready
```

Dịch vụ đăng nhập Keycloak có thể cần thêm một hai phút. Lệnh sau không báo lỗi là đã xong:

```bash
curl -fsS http://localhost:8080/realms/aiops/.well-known/openid-configuration >/dev/null
```

## Xem sự cố mẫu

1. Mở `http://localhost:3000`, đăng nhập bằng `viewer1` / `viewer123`.
2. Bấm **Mở sự cố mẫu** để xem một ca `CrashLoopBackOff`.
3. Lần lượt xem diễn biến, bằng chứng và phần kiểm định.

Các tài khoản mẫu khác: `operator1` / `operator123`, `approver1` / `approver123`, `admin1` / `admin123`.

## Xem trạng thái và dừng

```bash
make community-demo-status
```

```bash
make community-demo-logs
```

```bash
make community-demo-down
```

Lệnh dừng giữ lại dữ liệu để lần sau chạy tiếp.

## Khi không chạy được

| Hiện tượng | Xử lý |
|---|---|
| Báo cổng đã được dùng | Dừng dịch vụ đang giữ cổng 3000, 8000 hoặc 8080 rồi chạy lại |
| Không đăng nhập được | Keycloak chưa xong; chờ rồi kiểm tra bằng lệnh ở trên |
| `/ready` không trả lời | Xem `make community-demo-logs` |
