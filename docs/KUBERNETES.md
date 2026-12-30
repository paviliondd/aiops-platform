# Kết nối Kubernetes

Bản cài bằng script theo dõi **đúng cụm mà nó chạy trong đó** và tự có đủ quyền đọc. Trang này nói về phạm vi theo dõi, quyền, và cách làm khi có nhiều cụm.

## Chọn namespace

Mặc định AIOps theo dõi mọi namespace, kể cả namespace tạo sau, trừ namespace của chính nó. Giới hạn lại:

```bash
./install.sh install --watch shop,api
```

Khi có danh sách cố định, AIOps dùng Role trong từng namespace thay cho ClusterRole. Muốn theo dõi tất cả trừ vài namespace, đặt `cluster.excludeNamespaces` trong [values](CONFIGURATION.md#cum).

## Quyền được cấp

| Nhóm | Đối tượng | Hành động |
|---|---|---|
| Lõi | pod, `pods/log`, event | get, list |
| Lõi | Service, PVC, ResourceQuota, namespace | list |
| `apps` | Deployment, StatefulSet, DaemonSet, ReplicaSet | get, list |
| `batch` | Job, CronJob | list |
| `networking.k8s.io`, `autoscaling` | Ingress, HorizontalPodAutoscaler | list |
| `metrics.k8s.io`, `cert-manager.io` | số đo pod, Certificate | list |
| Node (tùy chọn) | node, số đo node, `nodes/stats` | list, get |

Không có quyền đọc Secret. Kiểm tra lại trên cụm của bạn:

```bash
kubectl auth can-i get secrets --all-namespaces --as system:serviceaccount:aiops:aiops-reader
```

Kết quả phải là `no`.

### Số liệu của node

Ổ đĩa, mạng và volume lấy từ kubelet ở cổng 10250 của từng node. Trang Tài nguyên thiếu các số này thì thường do tường lửa trên node; xem [khi cài bị lỗi](INSTALL.md#khi-cai-bi-loi). Tắt hẳn bằng `collector.readNodes: false`.

### Khi thiếu quyền

Mở **Phát hiện → Độ phủ dữ liệu**. Mỗi nguồn bị từ chối có mục **Xem quyền cần thêm** với đúng quyền nhỏ nhất. Đừng cấp `cluster-admin` để sửa lỗi 403.

## Cho phép thay đổi

```bash
./install.sh fixes on
```

Lệnh tạo tài khoản `aiops-executor` chỉ được đọc và sửa Deployment, StatefulSet, DaemonSet trong phạm vi đang theo dõi. Mỗi thay đổi vẫn cần người khác duyệt. Thu lại bằng `./install.sh fixes off`.

## Nhiều cụm

Cài mỗi cụm một bản AIOps. Dùng `--context` để chọn cụm và `--name` để phân biệt:

```bash
./install.sh install --context prod-a --name "Production A" --env production
```

Cách này giữ quyền và dữ liệu của từng cụm tách biệt, và không cần cho cụm này gọi vào API của cụm kia. Các bản cài có thể gửi vào cùng một kênh cảnh báo; mỗi tin ghi rõ tên cụm.

### Một bản đọc nhiều cụm

API đọc được nhiều cụm qua biến `K8S_CLUSTERS`, dành cho bản tự quản lý manifest. Bạn phải tự lo đường mạng, chứng chỉ và token ngắn hạn cho từng cụm.

```json
[{
  "id": "prod-a", "display_name": "Production A", "environment": "production",
  "server": "https://api.prod-a.example.com:6443",
  "ca_file": "/run/aiops/prod-a/ca.crt", "token_file": "/run/aiops/prod-a/token",
  "namespaces": ["shop"], "subjects": ["*"]
}]
```

| Trường | Ý nghĩa |
|---|---|
| `server`, `ca_file` | Địa chỉ HTTPS và chứng chỉ của API server. Không tắt được việc kiểm tra chứng chỉ |
| `token_file` | Tệp chứa token của tài khoản chỉ đọc, sống tối đa 1 giờ. AIOps đọc lại tệp mỗi lần gọi |
| `namespaces` | Danh sách namespace, hoặc `["*"]` |
| `subjects` | Ai được xem cụm: `["*"]` là mọi tài khoản, `local:ten` cho tài khoản nội bộ, hoặc `sub` của OIDC |

Đặt cùng một giá trị cho cả `aiops-api` và `aiops-collector`. Script sau sinh sẵn RBAC chỉ đọc cho cụm mới và không thay đổi gì trên cụm:

```bash
python3 scripts/render_cluster_onboarding.py --cluster-id prod-a --namespace shop --identity-namespace aiops --server https://api.prod-a.example.com:6443 --environment production --subject '*' --output .local/onboarding/prod-a
```

Xem `rbac.json` trong thư mục kết quả trước khi áp dụng.

## Ngừng theo dõi

Bỏ namespace khỏi `--watch` rồi cài lại, hoặc [gỡ AIOps](INSTALL.md#go-cai-at). Sự cố và nhật ký cũ được giữ theo [thời hạn lưu](ARCHITECTURE.md#du-lieu-uoc-luu).
