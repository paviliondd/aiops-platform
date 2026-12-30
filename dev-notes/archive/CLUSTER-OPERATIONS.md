# Kết nối và vận hành Kubernetes — MVP trực tiếp

## Phạm vi hiện thực

API đọc Kubernetes chuẩn qua HTTPS (CA được xác minh), nhiều cluster trong registry, ACL theo OIDC `sub` và namespace. Không phụ thuộc nhà cung cấp; EKS/AKS/GKE/on-prem cần đường mạng và ServiceAccount token phù hợp. Connector outbound/private NAT **chưa có**. Không nhận kubeconfig upload, không chạy exec/auth-provider plugin, không đọc Secret. Registry là cấu hình quản trị phía server, không phải dữ liệu do operator gửi lên API.

Trang `/clusters` dùng dữ liệu thật. `/workspace` vẫn là thiết kế mẫu. Khả năng thực thi hiện giới hạn `scale` và `patch_resource` (resources); `rollout_restart` và `rollout_undo` ở schema legacy chưa được nối với sandbox executor mới. Yêu cầu legacy trên `/api/approvals` chỉ xác thực argv; không được hiểu là đã chạy lệnh.

## Lab đã tạo trong phiên này

- Kind cluster: `aiops-phase2`, context `kind-aiops-phase2` trong `.local/kind-config` riêng, không đổi kubeconfig mặc định của người dùng.
- Namespace: `aiops-lab`; workload `web` và `crash-demo`.
- Postgres/Redis/OPA/Keycloak/Temporal: Docker Compose local.
- Read token và write token tách biệt, TTL yêu cầu 10 phút; token được đọc lại từ file mỗi request. Credential hết hạn thì từ chối; **không tự fallback sang admin kubeconfig**.
- Proxy riêng `aiops-lab-proxy`, chỉ CONNECT tới `aiops-phase2-control-plane:6443`, nối mạng nội bộ sandbox và mạng kind. Không dùng cấu hình proxy lab cho production.
- `.local/` bị gitignore và Dockerignore. Không copy thư mục này vào artifact chia sẻ; chứa kubeconfig quản trị cluster thử nghiệm.

## Chạy lại

Từ thư mục gốc, dùng Python 3.12:

```bash
python3 -m uv venv --python 3.12 .venv
python3 -m uv pip install --python .venv/bin/python -r apps/api/requirements.txt
mkdir -p .local
kind create cluster --name aiops-phase2 --kubeconfig .local/kind-config --wait 120s
.venv/bin/python scripts/setup_lab.py
```

Chỉ chạy lệnh `kind create` nếu cluster này chưa tồn tại. Script setup tác động riêng cluster/namespace lab; setup chỉ dùng bootstrap (có apply lại workload demo). Refresh token bằng `.venv/bin/python scripts/refresh_lab_tokens.py` mỗi 10 phút trong thử nghiệm, không dùng cơ chế này để cấp credential production.

Khởi động ba terminal riêng:

```bash
.venv/bin/python scripts/run_lab.py api
.venv/bin/python scripts/run_lab.py worker
.venv/bin/python scripts/run_lab.py watcher
```

Web: `cd apps/web && npm ci && npm run dev`, mở http://localhost:3000 , đăng nhập qua Keycloak, chọn Clusters. Tránh chạy `next build` đồng thời với dev server dùng cùng `.next`.

Lab proxy nếu chưa có:

```bash
docker network create --internal aiops_sandbox_net
docker run -d --name aiops-lab-proxy --network aiops_sandbox_net -v "$PWD/deploy/k8s-rbac/lab-squid.conf:/etc/squid/squid.conf:ro" sameersbn/squid:3.5.27-2
docker network connect kind aiops-lab-proxy
```

Không tạo trùng network/container. Cần image sandbox đã build: `make sandbox-image`. Các file mount lab được Docker Desktop chia sẻ từ host; không mount Docker socket vào API container để chạy production. Hiện lab chạy executor trên host riêng qua Temporal worker; API chỉ dispatch workflow.

## Registry thực tế

`K8S_CLUSTERS` là mảng JSON. Ví dụ **không chứa token thô**:

```json
[{
  "id":"cluster-a", "display_name":"Cluster A", "environment":"staging",
  "server":"https://api.cluster.example:6443",
  "ca_file":"/run/aiops/cluster-a/ca.crt",
  "token_file":"/run/aiops/cluster-a/reader-token",
  "write_token_file":"/run/aiops/cluster-a/execution-token",
  "sandbox_server":"https://api.cluster.example:6443",
  "sandbox_proxy":"http://egress-proxy:3128",
  "namespaces":["shop"], "subjects":["oidc-sub-for-operator","oidc-sub-for-approver"]
}]
```

CA/token files phải được mount đúng đường dẫn trên API/worker. Worker Docker sandbox cần đường dẫn nguồn mount mà Docker daemon nhìn thấy; triển khai trên host khác cần adapter riêng. Không có upload token qua trình duyệt. Admin role thấy mọi cluster; người dùng khác phải có `sub` trong `subjects`. ACL hiện theo cluster, chưa phải tenant isolation đầy đủ.

Reader dùng Role trong `deploy/k8s-rbac/namespace-reader.yaml` sau khi điều chỉnh namespace có phê duyệt. Executor dùng identity quyền tối thiểu theo target; file lab chỉ cho Deployment `web`, không được mở rộng wildcard cho production. Token cần được issuer tin cậy cấp/rotate bên ngoài; kiểm tra `exp` nội bộ chỉ là giới hạn vòng đời, API Kubernetes vẫn xác minh chữ ký và RBAC.

## API

| API | Vai trò | Tác dụng |
|---|---|---|
| GET `/api/clusters` | viewer | Registry được phép xem, không có URL/credential |
| GET `/api/clusters/{id}/pods?namespace=...` | viewer | Pod được projection, không env |
| GET `/api/clusters/{id}/logs?namespace=...&pod=...&container=...&previous=false` | viewer | Log scrubbed, 200 dòng/24KB/15 phút |
| POST `/api/clusters/{id}/collect?namespace=...` | operator | Đọc, gom bằng chứng, dedup vào Postgres |
| GET `/api/incidents` và `/{id}` | viewer | Incident trong cluster được phép |
| POST `/api/incidents/{id}/analyze` | operator | Một lần claim phân tích, validate Plan JSON |
| POST `/api/clusters/{id}/proposals` | operator | Typed action → sandbox preview → bound approval |
| POST `/api/approvals/{id}/approve` | approver | Người khác duyệt, production hai người |
| POST `/api/executions/{approval_id}` | approver | Body `expected_hash`, dispatch Temporal |
| GET `/api/executions/{approval_id}` | viewer | Kết quả riêng biệt với trạng thái approval |

Không lưu prompt/output LLM thô. Evidence đã scrub lưu trong incident; plan đã validate được lưu làm đề xuất. Schema cho phép tối đa 5 action nhưng executor hiện cố ý một action mỗi approval. Frontend hỗ trợ tạo proposal scale; resource patch dùng API. Thay đổi config, UID hoặc spec sau preview thì phải tạo approval mới.

## Watchdog và rollback

Sau khi execution thành công, hệ thống kiểm workload mỗi phút trong 10 phút: rollout, container chết lại, lỗi kéo image và, nếu có Prometheus, hai metric (error rate, latency). Kết quả là `healthy`, `degraded` hoặc `unknown` (không đọc được cụm). Thiếu metric thì kết luận dựa trên trạng thái pod và ghi `basis: workload`. Chi tiết: [bốn chặng của một sự cố](FOUR-STAGES.md).

Tùy chọn registry: `prometheus_url` (HTTPS được xác minh theo CA hệ thống), `error_rate_query`, `latency_query`, `max_error_rate`, `max_latency_seconds`. Query do quản trị viên cấu hình cho đúng instrumentation, hỗ trợ placeholder `{namespace}`/`{name}`; cần trả đúng một series scalar-like với timestamp còn mới. Chưa có auth adapter riêng cho Prometheus/private CA.

Đề nghị thay đổi có thể kèm `auto_rollback: true`. Khi đó bước ngược lại chính xác (số bản sao, CPU/bộ nhớ hoặc revision trước đó) nằm trong nội dung được duyệt và băm. Khi `degraded`, bước này chạy đúng một lần, chỉ trong cửa sổ theo dõi, khi workload còn nguyên như lúc vừa thay đổi và OPA vẫn cho phép. Không có bước ngược lại chính xác thì API trả `no_exact_inverse`. Kết quả nằm trong `rollback` của execution. Vẫn có thể gắn một approval hoàn tác riêng qua `POST /api/executions/{id}/rollback-approval`.

## Kết quả và xử lý sự cố

Execution có claim bền vững trước khi consume approval. Mất phản hồi/crash giữ claim, không tự retry ghi. `claimed`/`running` tồn tại sau crash là trạng thái cần đối soát; `unknown` không được diễn giải là thất bại rồi chạy lại. Chưa có công cụ reconciliation tự động hoặc transactional outbox; ưu tiên fail closed, có thể cần phê duyệt mới sau điều tra.

RCA `running` hoặc `failed` không tự retry để tránh tốn token lặp. Chưa có UI reset claim; cần quy trình quản trị có audit trước khi bổ sung. LLM chưa cấu hình trả lỗi, không sinh RCA giả.


## Restart Deployment — 08/11/2026

Proposal hỗ trợ `{"type":"rollout_restart","kind":"Deployment","namespace":"aiops-lab","name":"web"}` theo namespace/target đã được cấp quyền. UI `/clusters` có Scale/Restart. Restart từ chối paused hoặc replicas=0; chưa hỗ trợ StatefulSet/DaemonSet/undo. Preview bind timestamp annotation cùng spec hash; execution dùng đúng timestamp và resourceVersion hiện tại. Approval, OPA và sandbox vẫn bắt buộc. VPS chưa cấu hình executor thì proposal vẫn fail closed, không fallback credential admin. Xem [REPORT-RESTART.md](REPORT-RESTART.md).
