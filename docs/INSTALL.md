# Cài AIOps vào một cụm Kubernetes

`install.sh` cài AIOps vào **đúng cụm mà kubectl của bạn đang trỏ tới**. Script tự nhận loại cụm, nơi lưu dữ liệu, Ingress, Prometheus và cách đưa image vào cụm. Bạn không cần Keycloak, Redis hay cơ sở dữ liệu riêng.

## Máy của bạn thuộc loại nào

| Máy | Cần có trước | Lệnh |
|---|---|---|
| Đã có cụm Kubernetes 1.26 trở lên | `kubectl` đã nối tới cụm | `./install.sh` |
| Linux chưa có Kubernetes | 2 GB RAM (nên 4 GB), 6 GB ổ đĩa trống, systemd hoặc OpenRC, root hoặc sudo | `./install.sh install --install-cluster` |
| macOS hoặc Windows | Docker Desktop, bật **Settings > Kubernetes**. Windows chạy lệnh trong WSL 2 | `./install.sh` |
| Chỉ muốn xem thử, không dùng Kubernetes | Docker và Docker Compose | `make community-demo-up`, xem [chạy thử cục bộ](QUICKSTART.md) |

Mọi máy cần `curl` và ra được internet (GitHub, ghcr.io, Docker Hub). Hỗ trợ amd64 và arm64. Chưa hỗ trợ cài trong mạng không có internet.

Với `--install-cluster`, script cài [k3s](https://k3s.io) phiên bản cố định, có kiểm checksum, chạy như dịch vụ hệ thống nên tự lên lại sau khi khởi động máy. Script không bao giờ cài khi chưa được đồng ý, hoặc khi máy đã có cụm. Cổng 80 hoặc 443 đang được dùng thì Ingress của k3s được bỏ ra để không chiếm cổng của web server có sẵn. Gỡ k3s cùng mọi dữ liệu trong đó bằng `k3s-uninstall.sh`.

## Bắt đầu nhanh

Cần `kubectl` đã kết nối tới cụm, với tài khoản được phép tạo namespace và ClusterRole. Khi cụm chạy trên máy của bạn (minikube, kind, k3d…) cần thêm Docker để build image. Helm sẽ được tải và kiểm checksum nếu máy chưa có.

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform
```

```bash
./install.sh
```

Lệnh không tham số mở bảng điều khiển trong terminal. Bảng này hiện cụm đang dùng và các việc có thể làm: cài, xem trạng thái, mở giao diện, kết nối AI, gửi cảnh báo, sao lưu, gỡ cài đặt.

Muốn chạy thẳng, không hỏi:

```bash
./install.sh install --yes --lang vi
```

Muốn xem trước mà không thay đổi gì:

```bash
./install.sh install --dry-run
```

## Sau khi cài

1. Mở địa chỉ in ở cuối phần cài, đăng nhập bằng tài khoản in kèm. Xem lại bất cứ lúc nào:

    ```bash
    ./install.sh info
    ```

2. Vào **Tài nguyên** để xem node, ổ đĩa, mạng, namespace, hạn mức và job. Số liệu đầu tiên có sau khoảng một phút.

3. Kết nối AI. Không có AI thì bộ luật có sẵn vẫn chẩn đoán được các lỗi phổ biến. Xem [phân tích bằng AI](AI-ANALYSIS.md).

    ```bash
    ./install.sh ai
    ```

4. Gửi cảnh báo tới Telegram, Slack, Teams, PagerDuty… Xem [trực sự cố và kênh cảnh báo](ON-CALL.md).

    ```bash
    ./install.sh notify
    ```

5. Thử một sự cố thật trong namespace riêng `aiops-demo`.

    ```bash
    scripts/demo-incident.sh
    ```

## Script nhận ra những gì

| Mục | Cách xử lý |
|---|---|
| Loại cụm | minikube, kind, k3d, k3s, RKE2, MicroK8s, Docker Desktop, Rancher Desktop, kubeadm, EKS, GKE, AKS, DigitalOcean, OpenShift |
| Image | Cụm trên máy bạn và có Docker: build từ mã nguồn rồi nạp vào cụm, không được thì chuyển sang image đã phát hành. Còn lại: dùng image đã phát hành kèm chart đúng phiên bản đó, hoặc registry của bạn qua `--registry` |
| Lưu trữ | StorageClass mặc định. Cụm chưa có thì script hỏi: cài local-path, chạy thử không lưu, hoặc dừng |
| Ingress | Liệt kê IngressClass để dùng với `expose` |
| Prometheus | Tìm Service quen thuộc trong cụm, hoặc nhận qua `--prometheus` |
| OpenShift | Bỏ UID cố định để theo SCC của cụm |
| Nguồn ngoài cụm | Không tự dò. Khai báo bằng tệp: [log](LOG-SOURCES.md) `--log-sources`, [trace](TRACES.md) `--trace-sources`, [AWS](AWS.md) `--aws` |
| Bản cài trước | Nâng cấp tại chỗ. Bản cài không do script tạo thì không bị ghi đè |

Mỗi thay đổi được cài thử thật trên GitHub: máy Ubuntu 22.04 và 24.04 trống (amd64 và arm64) với k3s, cụm kind không có lưu trữ, và bản Docker Compose trên cả hai kiến trúc. Mỗi bản phát hành và mỗi tuần còn được cài lại bằng image công khai trên máy không có Docker. Các loại cụm khác được nhận dạng bằng quy tắc và kiểm thử, chưa cài thử thật.

### Cụm chưa có lưu trữ

Cụm dựng bằng kubeadm không có sẵn StorageClass. Script hỏi rồi cài [local-path](https://github.com/rancher/local-path-provisioner) nếu bạn đồng ý. Khi chạy không cần hỏi:

```bash
./install.sh install --yes --install-storage
```

- Dữ liệu nằm trong `/opt/local-path-provisioner` của **một node**. Node đó tắt thì AIOps tạm dừng, ổ đĩa hỏng thì mất dữ liệu. Hãy chép bản sao lưu ra ngoài.
- local-path được cài vào namespace `local-path-storage` và không trở thành StorageClass mặc định. Gỡ AIOps không gỡ local-path.
- Cụm production quan trọng nên dùng CSI driver có nhân bản, ví dụ Longhorn, rồi chọn bằng `--storage-class TÊN`.

### Cụm ở xa cần image

Image phát hành nằm ở `ghcr.io/paviliondd/aiops-platform`, được build tự động khi có tag phiên bản mới. Script kiểm tra cả hai image trước khi cài. Khi bản mới chưa build xong, hoặc cụm không ra được Internet, hãy dùng registry của bạn:

```bash
./install.sh install --registry registry.example.com/aiops --push
```

Registry riêng cần đăng nhập thì tạo Secret loại docker-registry trong namespace `aiops` và thêm `--pull-secret TÊN`.

## Quyền AIOps nhận được

- **Đọc:** pod, log, event, workload, node, ổ đĩa (PVC), hạn mức, job và các đối tượng liên quan. Không đọc Secret.
- **Số liệu của node:** một tài khoản riêng `aiops-node-stats` chỉ có quyền `nodes/stats`, dùng token sống 10 phút để hỏi kubelet ở cổng 10250. Quyền này chỉ đọc số liệu, không chạy được lệnh. Tắt bằng `collector.readNodes: false` trong chart.
- **Ghi:** không có. Khi bạn chạy `./install.sh fixes on`, một tài khoản riêng chỉ được sửa Deployment, StatefulSet và DaemonSet trong các namespace đang theo dõi, và chỉ sau khi yêu cầu được duyệt.
- `--watch shop,api` giới hạn cả việc đọc lẫn ghi trong những namespace đó.
- `--env production` bắt buộc hai người duyệt cho mỗi thay đổi.

## Địa chỉ, tài khoản và mật khẩu

Cài xong, script in ra như một hosting panel:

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
- **Chứng chỉ HTTPS** do máy bạn tự tạo nên trình duyệt cảnh báo ở lần đầu. Đối chiếu dấu vân tay script in ra rồi chọn tiếp tục. Muốn hết cảnh báo thì dùng tên miền (bên dưới).
- **Không mở được trang?** Cho phép cổng TCP đó trong tường lửa của nhà cung cấp cloud (security group) và của máy (`ufw allow CỔNG/tcp`).
- **minikube, kind và k3d** giấu node bên trong máy, nên script tạo thêm dịch vụ systemd `aiops-panel` để giữ cổng mở. Gỡ AIOps thì dịch vụ này cũng được gỡ.
- **EKS, GKE, AKS, DigitalOcean, OpenShift** không tự mở cổng ra ngoài. Dùng `--load-balancer` hoặc tên miền.
- Để tìm IP công khai, script hỏi `checkip.amazonaws.com` hoặc `api.ipify.org`. Thêm `--panel-address IP` thì địa chỉ bạn đưa được dùng trước.

| Việc | Lệnh |
|---|---|
| Xem lại địa chỉ, tài khoản, mật khẩu | `./install.sh info` |
| Đặt mật khẩu ngẫu nhiên mới | `./install.sh password --reset` |
| Đổi phần đuôi bí mật; mọi trình duyệt phải mở địa chỉ mới | `./install.sh expose --new-entry` |
| Dùng tên miền với chứng chỉ của bạn | `./install.sh expose --host aiops.example.com --tls-secret aiops-tls` |
| Không mở ra ngoài, chỉ xem trên máy đang chạy lệnh | `./install.sh install --local-only`, rồi `./install.sh open` |

Cổng 3000 và 8080 chỉ có trong bản Docker Compose chạy thử, không phải địa chỉ của bản cài trên Kubernetes.

## Nâng cấp

Lấy mã nguồn mới rồi chạy lại lệnh cài. Mật khẩu, dữ liệu và các tùy chọn cũ được giữ.

```bash
git pull && ./install.sh install --yes
```

Nâng cấp từ 0.6.0 trở về trước: bản cài đang dùng tên miền vẫn chạy như cũ; thêm phần đuôi bí mật bằng `./install.sh expose --new-entry`. Bản cài chưa mở ra ngoài sẽ được cấp địa chỉ HTTPS mới; thêm `--local-only` nếu không muốn.

Chạy `./install.sh backup` trước khi nâng cấp bản lớn. Khi nâng cấp lỗi, `./install.sh doctor` chỉ ra pod nào đang hỏng và cách xử lý.

## Gỡ cài đặt

```bash
./install.sh uninstall
```

Lệnh này giữ cơ sở dữ liệu, bản sao lưu và mật khẩu để cài lại được. Thêm `--delete-data` để xóa hẳn; không thể khôi phục.

## Khi gặp lỗi

| Hiện tượng | Xử lý |
|---|---|
| Không kết nối được cụm | `kubectl config get-contexts`, chọn lại bằng `--context` |
| Pod `ImagePullBackOff` | Cụm không tải được image: dùng `--registry … --push` hoặc `--pull-secret` |
| `aiops-postgres-0` ở trạng thái `Pending` | Cụm không cấp được ổ đĩa: chọn `--storage-class`, hoặc `--ephemeral` để chạy thử |
| Trang Tài nguyên thiếu ổ đĩa và mạng | Cụm chặn cổng 10250 của node, hoặc tài khoản cài không phải quản trị cụm. Trang nói rõ lý do |
| Chỉ vài node thiếu ổ đĩa và mạng | Tường lửa trên node đó chặn cổng 10250. Với ufw, chạy trên từng node: `ufw allow from <mạng pod> to any port 10250 proto tcp`, và một lệnh như vậy cho IP của mỗi node khác |
| Pod không tạo được | Admission policy của cụm chặn: xem `kubectl -n aiops get events` |
| Quên mật khẩu quản trị | Xem [khôi phục truy cập](OPERATIONS-RUNBOOK.md#mat-quyen-quan-tri) |

Lệnh kiểm tra tổng quát:

```bash
./install.sh doctor
```
