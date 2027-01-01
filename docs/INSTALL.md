# Cài vào cụm Kubernetes

`install.sh` cài AIOps vào **đúng cụm mà kubectl của bạn đang trỏ tới**. Script tự nhận loại cụm, nơi lưu dữ liệu, Ingress, Prometheus và cách đưa image vào cụm. Bạn không cần chuẩn bị database hay hệ thống đăng nhập riêng.

## Yêu cầu

| Máy | Cần có trước | Lệnh |
|---|---|---|
| Đã có cụm Kubernetes 1.26 trở lên | `kubectl` đã nối tới cụm, tài khoản được tạo namespace và ClusterRole | `./install.sh` |
| Linux chưa có Kubernetes | 2 GB RAM (nên 4 GB), 6 GB ổ đĩa trống, systemd hoặc OpenRC, root hoặc sudo | `./install.sh install --install-cluster` |
| macOS hoặc Windows | Docker Desktop, bật **Settings > Kubernetes**. Trên Windows chạy lệnh trong WSL 2 | `./install.sh` |
| Chỉ muốn xem thử, không dùng Kubernetes | Docker và Docker Compose | Xem [chạy thử trên máy](QUICKSTART.md) |

- Hỗ trợ amd64 và arm64.
- Cần `curl` và Internet tới GitHub, ghcr.io, Docker Hub. Chưa hỗ trợ cài trong mạng không có Internet.
- Cụm chạy ngay trên máy bạn (minikube, kind, k3d…) có Docker thì script build image từ mã nguồn; không có Docker thì dùng image đã phát hành.
- Helm được tải và kiểm checksum nếu máy chưa có.

Với `--install-cluster`, script cài [k3s](https://k3s.io) phiên bản cố định, có kiểm checksum, chạy như dịch vụ hệ thống. Script không cài khi chưa được đồng ý hoặc khi máy đã có cụm. Nếu cổng 80 hoặc 443 đang được dùng, Ingress của k3s được bỏ ra để không chiếm cổng của web server có sẵn. Gỡ k3s cùng mọi dữ liệu trong đó bằng `k3s-uninstall.sh`.

## Cài đặt

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform
```

```bash
./install.sh
```

Lệnh không tham số mở bảng điều khiển trong terminal: cài, xem trạng thái, mở giao diện, kết nối AI, gửi cảnh báo, sao lưu, khôi phục, gỡ cài đặt.

| Muốn | Lệnh |
|---|---|
| Xem script nhận ra gì, không thay đổi | `./install.sh detect` |
| Xem trước những gì sẽ cài | `./install.sh install --dry-run` |
| Xem trước `expose`, `fixes`, `terraform` hay `uninstall` sẽ làm gì | Thêm `--dry-run`, ví dụ `./install.sh uninstall --dry-run`. Lệnh khác từ chối tùy chọn này và không làm gì |
| Cài thẳng, không hỏi | `./install.sh install --yes --lang vi` |
| Chỉ theo dõi vài namespace | `./install.sh install --watch shop,api` |
| Cụm production, mỗi thay đổi cần hai người duyệt | `./install.sh install --env production` |

Toàn bộ lệnh và tùy chọn nằm ở [bảng cấu hình](CONFIGURATION.md#lenh-cua-installsh).

## Sau khi cài

1. **Đăng nhập.** Mở địa chỉ in ở cuối phần cài. Xem lại bất cứ lúc nào:

    ```bash
    ./install.sh info
    ```

2. **Xem độ phủ dữ liệu.** Vào **Phát hiện → Độ phủ dữ liệu** sau khoảng một phút. Trang cho biết AIOps chưa đọc được gì và cần thêm quyền nào.

3. **Kết nối AI**, nếu muốn. Không có AI thì bộ luật có sẵn vẫn chẩn đoán được các lỗi phổ biến. Xem [AI phân tích](AI-ANALYSIS.md).

    ```bash
    ./install.sh ai
    ```

4. **Thêm kênh cảnh báo.** Không có kênh thì sự cố chỉ hiện trên giao diện. Xem [Trực và kênh cảnh báo](ON-CALL.md).

    ```bash
    ./install.sh notify
    ```

5. **Tạo tài khoản cho đồng đội** ở **Cài đặt → Tài khoản & nhóm**. Xem [vai trò](USER-GUIDE.md#ang-nhap-va-vai-tro).

6. **Thử một sự cố thật** trong namespace riêng `aiops-demo`. Script triển khai một ứng dụng mẫu, làm hỏng, chờ AIOps phát hiện, sửa lại rồi dọn sạch:

    ```bash
    scripts/demo-incident.sh
    ```

7. **Cho phép chạy thay đổi đã duyệt**, khi bạn đã sẵn sàng. Mặc định tắt.

    ```bash
    ./install.sh fixes on
    ```

## Địa chỉ, tài khoản và mật khẩu

```text
Truy cập AIOps
────────────────────────────────────────────────────────────────
  Địa chỉ từ internet: https://203.0.113.7:31281/k7Rm2VxQp9TbWz4N
  Tên đăng nhập: admin
  Mật khẩu: (20 ký tự ngẫu nhiên)
────────────────────────────────────────────────────────────────
```

- **Phần đuôi ngẫu nhiên** là chìa khóa đầu tiên. Ai vào mà không có nó chỉ thấy lỗi 404, kể cả trang đăng nhập. Trình duyệt đã mở đúng địa chỉ thì nhớ trong 30 ngày.
- **Cổng** được chọn ngẫu nhiên trong khoảng 30000–32767 và giữ nguyên khi nâng cấp. Tự chọn bằng `--node-port 30080`.
- **Chứng chỉ HTTPS** do máy bạn tự tạo nên trình duyệt cảnh báo ở lần đầu. Đối chiếu dấu vân tay script in ra rồi chọn tiếp tục. Muốn hết cảnh báo thì dùng tên miền.
- **minikube, kind và k3d** giấu node bên trong máy, nên script tạo thêm dịch vụ systemd `aiops-panel` để giữ cổng mở. Gỡ AIOps thì dịch vụ này cũng được gỡ.
- **EKS, GKE, AKS, DigitalOcean, OpenShift** không tự mở cổng ra ngoài. Dùng `--load-balancer` hoặc tên miền.
- Để tìm IP công khai, script hỏi `checkip.amazonaws.com` hoặc `api.ipify.org`. Thêm `--panel-address IP` thì địa chỉ bạn đưa được dùng trước.

| Việc | Lệnh |
|---|---|
| Đặt mật khẩu ngẫu nhiên mới | `./install.sh password --reset` |
| Đổi phần đuôi bí mật; mọi trình duyệt phải mở địa chỉ mới | `./install.sh expose --new-entry` |
| Dùng tên miền với chứng chỉ của bạn | `./install.sh expose --host aiops.example.com --tls-secret aiops-tls` |
| Dùng Load Balancer của cloud (thường có phí) | `./install.sh expose --load-balancer` |
| Không mở ra ngoài, chỉ xem trên máy đang chạy lệnh | `./install.sh expose --local-only`, rồi `./install.sh open` |

## Script chọn gì cho bạn

| Mục | Cách xử lý |
|---|---|
| Loại cụm | minikube, kind, k3d, k3s, RKE2, MicroK8s, Docker Desktop, Rancher Desktop, kubeadm, EKS, GKE, AKS, DigitalOcean, OpenShift |
| Image | Cụm trên máy bạn và có Docker: build rồi nạp vào cụm. Còn lại: image đã phát hành, hoặc registry của bạn qua `--registry` |
| Lưu trữ | StorageClass mặc định. Cụm chưa có thì script hỏi: cài local-path, chạy thử không lưu, hoặc dừng |
| Prometheus | Tìm Service quen thuộc trong cụm, hoặc nhận qua `--prometheus` |
| OpenShift | Bỏ UID cố định để theo SCC của cụm |
| Bản cài trước | Nâng cấp tại chỗ. Bản cài không do script tạo thì không bị ghi đè |
| Nguồn ngoài cụm | Không tự dò. Khai báo bằng tệp: [log](LOG-SOURCES.md), [trace](TRACES.md), [AWS](AWS.md) |

### Cụm chưa có lưu trữ

Cụm dựng bằng kubeadm không có sẵn StorageClass. Script hỏi rồi cài [local-path](https://github.com/rancher/local-path-provisioner) nếu bạn đồng ý. Khi chạy không cần hỏi:

```bash
./install.sh install --yes --install-storage
```

- Dữ liệu nằm trong `/opt/local-path-provisioner` của **một node**. Node đó tắt thì AIOps tạm dừng, ổ đĩa hỏng thì mất dữ liệu. Hãy [chép bản sao lưu ra ngoài](BACKUP.md).
- local-path được cài vào namespace `local-path-storage` và không trở thành StorageClass mặc định. Gỡ AIOps không gỡ local-path.
- Cụm production quan trọng nên dùng CSI driver có nhân bản, ví dụ Longhorn, rồi chọn bằng `--storage-class TÊN`.

### Dùng registry riêng

Khi cụm không tải được image từ `ghcr.io/paviliondd/aiops-platform`:

```bash
./install.sh install --registry registry.example.com/aiops --push
```

Registry cần đăng nhập thì tạo Secret loại docker-registry trong namespace `aiops` và thêm `--pull-secret TÊN`.

## Nâng cấp

Lấy mã nguồn mới rồi chạy lại lệnh cài. Mật khẩu, dữ liệu và các tùy chọn cũ được giữ.

```bash
./install.sh backup --to truoc-khi-nang-cap.dump
```

```bash
git pull && ./install.sh install --yes
```

Muốn dùng một phiên bản cụ thể thì `git checkout` tag của nó trước. Xem [phiên bản và phát hành](RELEASING.md). Bản cài từ 0.6.0 trở về trước đang dùng tên miền vẫn chạy như cũ; thêm phần đuôi bí mật bằng `./install.sh expose --new-entry`.

## Gỡ cài đặt

```bash
./install.sh uninstall
```

Lệnh này giữ database, bản sao lưu, mật khẩu và địa chỉ truy cập để cài lại được; cổng cũ được dùng lại nếu còn trống. Quyền thực thi thay đổi và quyền chạy Terraform không tự bật lại: sau khi cài, chạy `./install.sh fixes on` hoặc `terraform on` nếu cần. Xem trước những gì sẽ bị gỡ bằng `--dry-run`. Thêm `--delete-data` để xóa hẳn; không thể khôi phục.

## Khi cài bị lỗi

Chạy lệnh kiểm tra tổng quát trước, lệnh này chỉ ra pod nào hỏng và cách xử lý:

```bash
./install.sh doctor
```

| Hiện tượng | Xử lý |
|---|---|
| Không kết nối được cụm | `kubectl config get-contexts`, chọn lại bằng `--context` |
| Pod `ImagePullBackOff` | Cụm không tải được image: dùng `--registry … --push` hoặc `--pull-secret` |
| `aiops-postgres-0` ở trạng thái `Pending` | Cụm không cấp được ổ đĩa: chọn `--storage-class`, hoặc `--ephemeral` để chạy thử |
| Pod không được tạo | Admission policy của cụm chặn: xem `kubectl -n aiops get events` |
| Không mở được trang | Cho phép cổng TCP đó trong security group của cloud và tường lửa của máy (`ufw allow CỔNG/tcp`) |
| Trang Tài nguyên thiếu ổ đĩa và mạng | Cụm chặn cổng 10250 của node, hoặc tài khoản cài không phải quản trị cụm. Trang nói rõ lý do |
| Chỉ vài node thiếu ổ đĩa và mạng | Tường lửa trên node đó chặn cổng 10250. Với ufw: `ufw allow from <mạng pod> to any port 10250 proto tcp`, và một lệnh như vậy cho IP của mỗi node khác |
| Quên mật khẩu quản trị | Xem [mất quyền quản trị](OPERATIONS-RUNBOOK.md#mat-quyen-quan-tri) |
