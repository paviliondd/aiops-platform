# Bảo vệ VPS chạy AIOps

Áp dụng cho bản cài trên VPS bằng minikube, Caddy và Keycloak. Lần đầu dùng script cài đặt thì xem [cài vào cụm Kubernetes](INSTALL.md).

## Đang có

| Lớp | Cấu hình | Kiểm tra |
|---|---|---|
| Tường lửa | `ufw` chỉ nhận cổng 22, 80, 443 từ Internet | `ufw status` |
| Dò mật khẩu SSH | `fail2ban` chặn 1 giờ sau 5 lần sai, tăng dần tới 1 tuần | `fail2ban-client status sshd` |
| Sao lưu | 02:30 hằng ngày, tự thử khôi phục, giữ 14 bản trong `/var/backups/aiops/daily` | `systemctl status aiops-backup.service` |
| Keycloak admin | Caddy trả 404 cho `/auth/admin` và realm `master` | Mở địa chỉ đó từ ngoài |
| Trong cụm | Cơ sở dữ liệu, Redis và OPA chỉ nhận kết nối từ thành phần cần dùng, khi CNI hỗ trợ NetworkPolicy | `kubectl -n aiops get networkpolicy` |

Tệp cấu hình nằm ở `/etc/caddy/Caddyfile`, `/etc/fail2ban/jail.d/aiops-sshd.conf` và `/usr/local/lib/aiops/backup.sh`. Caddyfile trước khi sửa được giữ trong `/var/backups/aiops/`.

## Vào trang quản trị Keycloak

Mở đường hầm SSH từ máy của bạn, thay `VPS` bằng địa chỉ máy chủ:

```bash
ssh -L 8080:192.168.49.2:31808 root@VPS
```

Rồi mở `http://localhost:8080/auth/admin/`. Phải dùng đúng cổng 8080 ở máy bạn vì Keycloak được khai báo địa chỉ quản trị này.

## Tắt đăng nhập SSH bằng mật khẩu

Bước này do chủ máy tự làm, vì làm sai sẽ mất đường vào. Giữ nguyên phiên SSH hiện tại cho tới khi bước 3 thành công.

1. Trên máy của bạn, tạo khóa và chép lên VPS:

    ```bash
    ssh-keygen -t ed25519
    ```

    ```bash
    ssh-copy-id root@VPS
    ```

2. Mở cửa sổ mới và xác nhận vào được **không** hỏi mật khẩu:

    ```bash
    ssh -o PasswordAuthentication=no root@VPS
    ```

3. Trên VPS, tắt mật khẩu và nạp lại cấu hình:

    ```bash
    printf 'PasswordAuthentication no\nPermitRootLogin prohibit-password\n' > /etc/ssh/sshd_config.d/00-aiops.conf && sshd -t && systemctl reload ssh
    ```

4. Thử lại bước 2 trong một cửa sổ mới. Nếu không vào được, xóa `/etc/ssh/sshd_config.d/00-aiops.conf` từ phiên cũ rồi nạp lại.

## Sao lưu ra ngoài VPS

Bản sao lưu cùng máy không cứu được khi mất máy. Cài `rclone`, tạo một remote loại `crypt` để dữ liệu được mã hóa trước khi rời máy, rồi khai báo:

```bash
mkdir -p /etc/aiops && echo 'AIOPS_BACKUP_REMOTE=ten-remote:aiops' > /etc/aiops/backup.env && chmod 600 /etc/aiops/backup.env
```

Chạy thử và tìm dòng `offsite=ok`:

```bash
systemctl start aiops-backup.service && journalctl -u aiops-backup.service -n 20 --no-pager
```

Cất mật khẩu của remote `crypt` ở nơi khác VPS. Thiếu nó thì không giải mã được.

## Khôi phục

Mỗi bản có `aiops.dump`, `keycloak.dump` và `SHA256SUMS`. Lệnh dưới **ghi đè dữ liệu hiện tại**.

1. Kiểm tra tệp:

    ```bash
    cd /var/backups/aiops/daily/THOI_DIEM && sha256sum -c SHA256SUMS
    ```

2. Dừng ứng dụng:

    ```bash
    kubectl -n aiops scale deploy/aiops-api deploy/aiops-collector --replicas=0
    ```

3. Nạp lại:

    ```bash
    kubectl -n aiops exec -i deploy/aiops-postgres -- pg_restore -U aiops -d aiops --clean --if-exists --single-transaction < aiops.dump
    ```

4. Chạy lại:

    ```bash
    kubectl -n aiops scale deploy/aiops-api deploy/aiops-collector --replicas=1
    ```

## Kiểm tra hằng tháng

- `apt list --upgradable` và cập nhật bản vá bảo mật.
- Lần sao lưu gần nhất thành công và ổ đĩa còn trên 20%.
- Khôi phục thử một bản sao lưu.
- Xóa tài khoản không còn dùng và rà vai trò ở trang quản trị.
