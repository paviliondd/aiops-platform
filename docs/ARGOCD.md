# Triển khai bằng Argo CD

Với Argo CD, phiên bản và cấu hình của AIOps nằm trong Git: nâng cấp là một commit, quay lại là hoàn tác commit đó, và ai sửa tay trong cụm thì bị đưa về như cũ. Hợp với đội đã dùng GitOps hoặc có nhiều cụm. Nếu chỉ có một cụm và một người quản lý, [`install.sh`](INSTALL.md) đơn giản hơn.

Các tệp nằm ở [`deploy/argocd`](https://github.com/paviliondd/aiops-platform/tree/main/deploy/argocd):

| Tệp | Việc |
|---|---|
| `project.yaml` | Giới hạn: một kho mã, một namespace, chỉ những loại đối tượng chart cần. `Secret` không có trong danh sách |
| `application.yaml` | Phiên bản nào, cấu hình nào, đồng bộ ra sao |
| `prepare.sh` | Tạo namespace và hai Secret ngay trong cụm. Secret đã có thì giữ nguyên |

## Cài mới

### 1. Có Argo CD

Bỏ qua nếu cụm đã có. Cách cài đầy đủ ở [tài liệu Argo CD](https://argo-cd.readthedocs.io/en/stable/getting_started/).

```bash
kubectl --context TÊN_CỤM create namespace argocd
```

```bash
kubectl --context TÊN_CỤM apply -n argocd --server-side -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/install.yaml
```

### 2. Tạo bí mật trong cụm

```bash
deploy/argocd/prepare.sh --context TÊN_CỤM
```

Script sinh mật khẩu ngẫu nhiên và in ra lệnh để xem mật khẩu đầu tiên. Giá trị không đi qua Git hay Argo CD. Hãy cất một bản của hai Secret ở nơi an toàn ngoài cụm.

### 3. Chép tệp về kho của bạn và sửa

Chép `project.yaml` và `application.yaml` vào kho cấu hình của bạn. Sửa ít nhất `cluster.displayName`, `publicUrl`, `ingress.host`, `ingress.className` và `persistence.size`. `cluster.id` đặt một lần, không đổi về sau.

### 4. Áp dụng

```bash
kubectl --context TÊN_CỤM apply -f project.yaml -f application.yaml
```

Chờ tới khi Application báo **Synced** và **Healthy**. Địa chỉ của bạn là `publicUrl` cộng với phần đuôi bí mật mà `prepare.sh` chỉ cách xem.

### 5. Bật sao lưu trước mỗi lần nâng cấp

Sau lần đồng bộ đầu tiên, đặt `backup.beforeUpgrade: true` trong `application.yaml`. Từ đó mỗi lần đồng bộ, AIOps sao lưu database trước; sao lưu hỏng thì việc nâng cấp dừng lại.

Slack, Prometheus, AI và các khóa khác nhập ở [trang Kết nối](CONNECTIONS.md), không viết vào Git.

## Chuyển bản đang chạy sang Argo CD

AIOps cài bằng `install.sh` hoặc Helm chuyển được mà không mất dữ liệu và không khởi động lại database.

1. Sao lưu ra ngoài cụm:

    ```bash
    ./install.sh backup --to aiops.dump
    ```

2. Lấy cấu hình đang dùng:

    ```bash
    helm --kube-context TÊN_CỤM -n aiops get values aiops -o yaml
    ```

3. Chép các giá trị đó vào `valuesObject` của `application.yaml`. Giữ nguyên `cluster.id`, `persistence.size` và `persistence.storageClass`. Đặt `targetRevision` **đúng phiên bản đang chạy**; nâng cấp để sau. Bỏ `images.api` và `images.web` để chart tự lấy image theo phiên bản.
4. Nếu đang mở bằng cổng (`panel.expose: NodePort`), thêm `panel.tlsSecret: aiops-panel-tls` để dùng tiếp chứng chỉ đang có. Argo CD không giữ được chứng chỉ do chart tự sinh.
5. Chạy `prepare.sh`. Script giữ các Secret sẵn có.
6. Tạm bỏ khối `automated` trong `application.yaml`, áp dụng hai tệp, rồi xem phần khác biệt trong Argo CD. Danh sách chỉ nên có nhãn và chú thích. Khi đã đúng, bấm **Sync** và thêm lại `automated`.

Từ lúc này đừng chạy `install.sh install`, `fixes` hay `terraform` nữa: chúng sửa cụm trực tiếp và Argo CD sẽ đổi ngược lại. Dùng values tương ứng, ví dụ `executor.enabled` thay cho `fixes on`. Các lệnh `status`, `doctor`, `info` và `backup` vẫn dùng được.

## Nâng cấp và quay lại

- **Nâng cấp:** đổi `targetRevision` sang thẻ phiên bản mới, tạo pull request, gộp. Đọc ghi chú phát hành trước.
- **Quay lại:** hoàn tác commit. Bảng mới trong database không tự gỡ; bản cũ bỏ qua chúng.

Luôn dùng thẻ phiên bản, không dùng tên nhánh.

## Để riêng values ở kho của bạn

Khi có nhiều cụm, đặt mỗi cụm một tệp values và dùng hai nguồn. Thêm kho của bạn vào `sourceRepos` trong `project.yaml`.

```yaml
spec:
  sources:
    - repoURL: https://github.com/paviliondd/aiops-platform.git
      path: deploy/helm/aiops
      targetRevision: v0.10.0
      helm:
        releaseName: aiops
        valueFiles: [$values/clusters/production/aiops.yaml]
    - repoURL: https://github.com/example/platform-config.git
      targetRevision: main
      ref: values
```

## Vì sao cấu hình như vậy

| Thiết lập | Lý do |
|---|---|
| `selfHeal: true` | Sửa tay trong cụm bị đưa về như trong Git |
| `prune: false` | Argo CD không tự xóa gì. Đối tượng thừa hiện là *OutOfSync*, bạn tự xem rồi xóa |
| Database và ổ sao lưu mang `Prune=false,Delete=false` | Kể cả khi bật `prune` hay xóa Application, dữ liệu vẫn còn |
| Không có finalizer | Xóa Application thì AIOps vẫn chạy |
| `ServerSideApply`, `ServerSideDiff` | Giá trị mặc định do Kubernetes điền không bị báo là khác biệt |
| `FailOnSharedResource=true` | Dừng lại nếu một Application khác cũng quản lý đối tượng này |

## Cho AIOps gửi thay đổi vào Git

Khi các ứng dụng của bạn cũng do Argo CD quản lý, sửa thẳng trong cụm sẽ bị đổi ngược. Hãy để AIOps [mở pull request](GITOPS.md) thay cho sửa trực tiếp.

## Khi có lỗi

| Hiện tượng | Kiểm tra |
|---|---|
| Đứng ở **Progressing** | Thường là Ingress chưa có địa chỉ: xem `ingress.className` có đúng controller của cụm không |
| Đồng bộ dừng ở `aiops-backup-before-upgrade` | Xem `kubectl -n aiops logs job/aiops-backup-before-upgrade`. Lần cài đầu chưa có database thì để `backup.beforeUpgrade: false` |
| `Secret ... is not permitted in project` | `panel.expose` khác `none` mà chưa đặt `panel.tlsSecret` |
| Pod báo thiếu `aiops-secrets` | Chưa chạy `prepare.sh`, hoặc chạy ở namespace khác |

Việc tiếp nhận bản đang chạy, tự sửa thay đổi làm tay, sao lưu trước nâng cấp và giữ AIOps khi xóa Application được thử bằng `scripts/dev/try-argocd.sh` trên k3s với Argo CD 3.6.7.
