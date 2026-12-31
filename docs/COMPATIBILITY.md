# Phạm vi hỗ trợ

Trang này nêu AIOps chạy ở đâu và đã được kiểm chứng tới mức nào.

## Kubernetes

Cần Kubernetes 1.26 trở lên, node `amd64` hoặc `arm64`.

| Môi trường | Mức kiểm chứng |
|---|---|
| k3s trên Ubuntu 22.04 và 24.04, amd64 và arm64 | Cài thật trên máy trống ở mỗi thay đổi |
| kind, không có sẵn lưu trữ | Cài thật ở mỗi thay đổi, gồm sao lưu và khôi phục |
| kubeadm 3 node | Đã chạy với sự cố thật, xem bên dưới |
| minikube, k3d, RKE2, MicroK8s, Docker Desktop, Rancher Desktop | Nhận dạng bằng quy tắc có kiểm thử, chưa cài thử thật |
| EKS, GKE, AKS, DigitalOcean, OpenShift | Nhận dạng bằng quy tắc có kiểm thử, chưa cài thử thật |
| Docker Compose, amd64 và arm64 | Chạy thật ở mỗi thay đổi, chỉ để xem thử |
| Argo CD 3.6 trên k3s một node | Đã chạy trọn vòng: tiếp nhận, tự sửa, nâng cấp, gỡ. Chưa thử trên cụm nhiều node |

Mỗi bản phát hành và mỗi tuần, bản công khai còn được cài lại trên máy không có Docker.

## Kết nối ngoài cụm

| Kết nối | Mức kiểm chứng |
|---|---|
| Nhà cung cấp AI | Đã chạy với dịch vụ thật |
| Telegram | Đã gửi tin thật |
| Các kênh cảnh báo khác, nguồn log, Tempo, Jaeger, AWS, GitHub | Kiểm thử với máy chủ giả lập theo tài liệu của nhà cung cấp, chưa chạy với dịch vụ thật |
| Terraform sinh ra | `terraform test` với nhà cung cấp giả lập và quét Checkov, chưa tạo tài nguyên thật |
| Tạo tài nguyên từ AIOps | Terraform thật với AWS giả lập: tạo, lập lại kế hoạch, xóa. Chưa chạy trên tài khoản AWS thật |

Hãy thử những kết nối ở mức giả lập trong môi trường thử nghiệm trước.

## Độ chính xác khi phát hiện và chẩn đoán

Đo ngày 27/12/2026 trên cụm kubeadm 1.37 có 3 node, chưa kết nối AI. Sự cố được cố ý tạo ra trong hai namespace riêng.

| Nhóm sự cố | Kết quả |
|---|---|
| Lỗi thường gặp, bộ luật nêu đúng nguyên nhân | 36/36 |
| Lỗi thường gặp, tìm đúng bài học đã lưu từ dịch vụ khác | 18/18 |
| Lỗi riêng của công ty, bộ luật nêu đúng nguyên nhân | 0/8 |
| Lỗi riêng của công ty, tìm đúng bài học | 4/4 |
| Sự cố lạ bị nhận nhầm là đã biết | 0/3 |
| Sự cố khó, nêu đúng nguyên nhân sau khi sửa bộ luật | 8/9 |

Cách đọc bảng này:

- Sự cố do nhóm phát triển soạn, nên tỷ lệ thực tế sẽ thấp hơn. Dòng cuối đo trên chính các tình huống đã dùng để sửa.
- Bộ luật không biết lỗi riêng của công ty bạn. Phần đó cần AI hoặc [bài học](LEARNING.md) do bạn xác nhận.
- Phần lớn sự cố hiện ra sau 55 đến 70 giây ở namespace mới; namespace đã theo dõi thì nhanh hơn.
- Chất lượng phần AI chưa nằm trong bảng. Đo với mô hình của bạn ở **Cải thiện → Báo cáo**.

## Trình duyệt

Giao diện được kiểm tra trên Chromium, ở cỡ màn hình máy tính và điện thoại. Firefox và Safari bản mới dự kiến chạy được nhưng chưa có kiểm tra riêng.

## Quy mô và giới hạn

| Mục | Giới hạn |
|---|---|
| Số bản chạy | Mỗi thành phần một bản, chưa có chế độ nhiều bản song song |
| Mạng không có Internet | Chưa hỗ trợ cài |
| Xác thực hai lớp | Chỉ qua hệ thống OIDC của bạn |
| Đăng nhập OIDC | Chỉ có ở [chart rời](HELM.md#chart-roi-dung-oidc-va-database-co-san) |
