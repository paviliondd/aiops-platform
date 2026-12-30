# GitOps và Runbook

## Vì sao cần GitOps

Khi Argo CD hoặc Flux quản lý workload, sửa thẳng trên cụm sẽ bị ghi đè. AIOps nhận ra workload như vậy và không cho chạy thay đổi trực tiếp. Thay vào đó, trang **PR GitOps** gửi thay đổi thành pull request vào repository của bạn.

- Hỗ trợ GitHub.
- Đổi được số bản sao, CPU và bộ nhớ của Deployment, trong tệp manifest JSON, YAML hoặc `values.yaml` của Helm.
- Không bao giờ ghi thẳng vào nhánh chính. Người của bạn vẫn xem và merge pull request.

## Bật

1. Tạo một token GitHub chỉ có quyền **Contents** và **Pull requests** (đọc và ghi) trên đúng repository chứa manifest. Token của GitHub App hoặc fine-grained token đều được; token hết hạn thì bạn phải thay.
2. Viết tệp `targets.json`, liệt kê những tệp mà AIOps được phép sửa:

```json
[
  {"id": "shop-web", "cluster_id": "local", "namespace": "shop", "kind": "Deployment", "name": "web", "path": "apps/shop/web.yaml", "base_branch": "main"}
]
```

3. Đưa token, tên repository và danh sách vào Secret của AIOps. Các khóa đã có được giữ nguyên:

```bash
read -rsp "GitHub token: " T && kubectl create secret generic aiops-integrations --from-literal=GITHUB_APP_TOKEN="$T" --from-literal=GITOPS_REPOSITORY=to-chuc/kho-manifest --from-file=GITOPS_TARGETS=targets.json --dry-run=client -o json | kubectl -n aiops patch secret aiops-integrations --patch-file /dev/stdin; unset T
```

4. Khởi động lại API để nhận cấu hình:

```bash
kubectl -n aiops rollout restart deploy/aiops-api
```

| Trường | Ý nghĩa |
|---|---|
| `id` | Tên riêng, chữ thường |
| `cluster_id` | Mã cụm trong AIOps, xem bằng `helm -n aiops get values aiops --all`, mục `cluster.id` |
| `namespace`, `kind`, `name` | Workload trên cụm; `kind` là `Deployment` |
| `path` | Đường dẫn tệp trong repository, đuôi `.json`, `.yaml` hoặc `.yml` |
| `base_branch` | Nhánh nhận pull request |

Địa chỉ công khai của AIOps (`publicUrl`) phải là HTTPS, vì pull request chứa liên kết về sự cố.

## Gửi một thay đổi

1. Mở **Xử lý → PR GitOps**, chọn sự cố và workload, nhập số bản sao mới, bấm **Gửi duyệt**. Thay đổi CPU và bộ nhớ hiện gửi qua [API](API.md).
2. Người khác duyệt ở **Phê duyệt**.
3. Khi được cho chạy, AIOps tạo nhánh, commit đúng nội dung đã duyệt và mở pull request.

Tệp bị đổi sau khi duyệt thì yêu cầu bị từ chối. Tệp YAML phải chỉ có một tài liệu, không dùng anchor, merge key hay tag, và không chứa bí mật.

## Runbook

Runbook lưu lại **chính xác một thay đổi đã hiệu quả**, để đề xuất lại khi gặp đúng lỗi đó. Khác với [bài học](LEARNING.md), vốn là lời giải thích của con người.

Bật bằng cách thêm biến rồi khởi động lại API:

```bash
kubectl -n aiops patch secret aiops-integrations -p '{"stringData":{"RUNBOOKS_ENABLED":"true"}}' && kubectl -n aiops rollout restart deploy/aiops-api
```

1. **Lưu.** Quản trị viên chọn một thay đổi đã chạy và vẫn khỏe, chọn thời hạn 1 đến 90 ngày. Việc lưu cũng cần người khác duyệt.
2. **Tìm.** Chọn một sự cố đang mở. Runbook chỉ được gợi ý khi workload, phiên bản image, dấu hiệu và dòng lỗi giống nhau.
3. **Dùng lại.** AIOps tạo bản xem trước mới và một yêu cầu duyệt mới. Không có gì tự chạy.

Mỗi runbook cho biết đã thành công và thất bại bao nhiêu lần.
