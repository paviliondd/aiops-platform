# Phạm vi hỗ trợ Community

Các trạng thái dưới đây ghi độ phủ kiểm chứng, dùng để chọn môi trường thử nghiệm.

| Môi trường | Trạng thái | Phạm vi |
| --- | --- | --- |
| Docker Compose trên macOS Apple Silicon | Đã chạy demo từ source | Web, PostgreSQL, Redis, OPA, API readiness và Keycloak PKCE cho bốn vai trò. Một image OPA chạy với emulation amd64. |
| kind v0.33.0, Kubernetes v1.37.0 | Đã kiểm chứng lab read-only | RBAC namespace, collector, deduplication, workload ownership, incident evidence và audit trên PostgreSQL. Phiên người dùng được mô phỏng ở lớp xác thực của API. |
| Helm 3.19.0 trên kind / Kubernetes v1.37.0 | Đã cài chart Community trong lab | Web, API và collector chạy với PostgreSQL, Redis và OPA ngoài chart. Đã kiểm readiness, anonymous 401, incident và quyền reader. OIDC và nâng cấp dữ liệu cần nghiệm thu riêng. |
| Minikube self-managed | Có checkpoint triển khai | Cần nghiệm thu lại readiness và luồng đăng nhập trên VPS hiện tại. |
| EKS và các distro khác | Chờ nghiệm thu release | Kiểm phiên bản API, RBAC namespace, CA, đường mạng và token rotation trong môi trường của bạn. |
| AWS Cost Explorer và STS | Connector AWS opt-in | Kiểm thử adapter có mock. Nghiệm thu account, Billing View và workload identity thực tế còn mở. |
| AWS nhiều account hoặc partition ngoài commercial | Chờ nghiệm thu | Chưa có cam kết tương thích release. |

Dùng [Quickstart](QUICKSTART.md) để thử local. Đối chiếu điều kiện đầu vào theo [Kubernetes](CONNECT-NEW-K8S-CLUSTER.md) hoặc [AWS](CONNECT-AWS-FINOPS.md).

## Kiểm tra dashboard với Keycloak và collector thật

Dùng cụm lab trong phần tiếp theo. Cài frontend bằng `npm ci` trong `apps/web`, sau đó chạy `.venv/bin/python scripts/run_community_browser_lab.py` từ thư mục gốc. Cần để trống cổng 3016, 8016 và 8086. Khi thấy `READY`, mở `http://localhost:3016`, đăng nhập bằng tài khoản viewer trong [Quickstart](QUICKSTART.md), rồi chọn cluster **kind-lab** và namespace **community-lab** ở Overview. Kiểm tra **Investigate** và **View evidence** trước khi tắt lab bằng Ctrl-C.

Trên Docker Desktop, có thể build `docker build -t aiops-web-lab apps/web` rồi thêm `--web-image aiops-web-lab` vào lệnh launcher. Cách này dùng image production và cấp địa chỉ API/Keycloak khi container chạy.

Lab dựng Keycloak, API, Web, collector và kho dữ liệu riêng. SSO dùng demo realm và Web chạy Next.js dev. Lần nghiệm thu trên kind v1.37.0 xác minh đăng nhập viewer, mở đúng workload và bằng chứng từ collector, quay lại Overview giữ scope, tải lại Evidence ở 390 px và từ chối namespace ngoài quyền. Triển khai production dùng cấu hình riêng.

## Chạy lại smoke test Kubernetes

Cần Docker, kind, kubectl và Python 3.12. Từ thư mục gốc, tạo cụm lab riêng và chạy:

```bash
make venv
mkdir -p .local
kind create cluster --name aiops-community-readonly \
  --image kindest/node:v1.37.0 \
  --kubeconfig "$PWD/.local/community-readonly-kubeconfig" --wait 90s
.venv/bin/python scripts/verify_community_readonly.py
kind delete cluster --name aiops-community-readonly \
  --kubeconfig "$PWD/.local/community-readonly-kubeconfig"
```

Script tạo namespace và workload lỗi mẫu trong cụm lab, cấu hình reader chỉ đọc bằng token ngắn hạn và dựng PostgreSQL riêng để kiểm tra collector. Nó xác minh bằng chứng từ log, liên kết Deployment với Pod, quyền truy cập incident và audit. Đăng nhập Keycloak qua trình duyệt và luồng Overview được kiểm tra bằng lab ở trên.
