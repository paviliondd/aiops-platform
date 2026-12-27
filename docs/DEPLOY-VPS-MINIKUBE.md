# Đưa lên GitHub và triển khai VPS/minikube

Ghi chú 09/11/2026. VPS đã triển khai. Xem [trạng thái và rollback hiện hành](REPORT-VPS-DEPLOYMENT.md), [hướng dẫn sử dụng](USER-GUIDE.md) và [bộ render Minikube](../deploy/minikube/README.md).

Thông tin khảo sát ngày 07/11/2026: **Ubuntu 24, 12 CPU, 10 GB RAM**, domain **aiops.linuxunity.com**, muốn HTTPS ngay từ đầu. Đã xác nhận profile/context `minikube`, Docker/containerd, 3 node, IP `192.168.49.2`, chưa có Ingress và StorageClass `standard`. Namespace ứng dụng chưa được chọn; hiện chỉ có `default` ngoài namespace hệ thống.

Runbook này giữ phần Git/build và thiết kế ban đầu. **Hướng dẫn rollout mới nhất và bộ render pilot đọc ở [deploy/minikube/README.md](../deploy/minikube/README.md)**: Caddy trên VPS → NodePort private, không cần Ingress. Chưa có Helm production hoặc nghiệm thu VPS. Không dùng file lab hoặc Compose localhost như cấu hình public.

## 1. Kiến trúc đích

Ưu tiên triển khai read-only trước, trong namespace riêng `aiops` của cụm minikube hiện có:

```mermaid
flowchart TD
    G[GitHub private repository] --> B[Build images theo commit SHA]
    B --> K[Namespace aiops trên minikube hiện có]
    U[Browser HTTPS aiops.linuxunity.com] --> I[TLS edge / Ingress]
    I -->|/| W[Next.js]
    I -->|/api| A[FastAPI]
    I -->|/auth| S[Keycloak]
    A --> D[Postgres / Redis / OPA nội bộ]
    A -->|ServiceAccount chỉ đọc| T[Namespace ứng dụng được cấp quyền]
    C[Collector worker] -->|ServiceAccount chỉ đọc| T
    C --> D
```

API + collector dùng projected ServiceAccount token ngắn hạn và CA trong Pod, endpoint Kubernetes `https://kubernetes.default.svc`. Không copy kubeconfig admin vào API, không cho quyền cluster-admin và không cần mở Kubernetes API ra Internet.

Lần đầu chưa bật execution worker/credentials ghi. Sau khi đọc logs/incidents/Explorer và auth hoạt động ổn mới nghiệm thu mutation trên namespace thử nghiệm. Temporal/UI/Vault không bắt buộc cho luồng đọc; API readiness hiện vẫn cần Postgres/Redis/OPA.

Minikube là nền single-node/dev-oriented, không phải HA. Nếu VPS này phục vụ dịch vụ quan trọng, đánh giá k3s hoặc Kubernetes phù hợp production như một việc riêng; **không đổi hoặc xóa cụm đang dùng chỉ để cài AIOps**.

## 2. Đẩy code lên GitHub private

Tạo repository trống, private, ví dụ `aiops-platform`. Không khởi tạo thêm README/license ở remote nếu muốn push lịch sử local mới.

Trên Mac, chỉ chạy `git init` nếu chưa có Git repo:

```bash
cd /Users/philong/Documents/AIOps
git init -b main
git status --short
git add .
git diff --cached --stat
git diff --cached --name-only
```

Trước commit, kiểm tra danh sách staged: không có `.env`, `.local/`, `.venv/`, node_modules, `.next*`, kubeconfig, token, private key hoặc source archive cũ. `.gitignore` hiện đã bỏ `.local/`, `.env`, archive `aiops-platform.zip` và build metadata. `.gitignore` không tự bỏ file đã được track trước đó; nếu có file nhạy cảm đã staged/tracked cần xử lý trước khi push. Private repo vẫn không phải kho chứa secret.

Sau khi kiểm tra:

```bash
git commit -m "Bootstrap personal AIOps platform"
git remote add origin git@github.com:YOUR_ACCOUNT/aiops-platform.git
git push -u origin main
```

Thay `YOUR_ACCOUNT` và repo bằng giá trị của bạn. Nếu đã có remote `origin`, kiểm tra `git remote -v` thay vì thêm trùng. Repo chứa demo realm với password demo; đây không phải tài khoản sẽ dùng cho môi trường public.

## 3. Kiểm tra VPS mà không thay đổi cụm

Dùng user hiện đang quản lý minikube, không tự chuyển sang root rồi tạo profile mới:

```bash
cat /etc/os-release
minikube profile list
kubectl config get-contexts -o name
```

Chọn context đúng từ kết quả rồi chạy các lệnh đọc sau (thay `YOUR_CONTEXT`):

```bash
kubectl --context YOUR_CONTEXT get nodes -o wide
kubectl --context YOUR_CONTEXT get namespaces
kubectl --context YOUR_CONTEXT get ingressclass
kubectl --context YOUR_CONTEXT get storageclass
kubectl --context YOUR_CONTEXT get ingress -A
kubectl --context YOUR_CONTEXT top nodes
```

Nếu `top` chưa có metrics-server, báo là chưa có metrics, không tự coi node còn dư tài nguyên. Cần xem mức RAM đang dùng bởi workload hiện tại trước khi đặt limits. 10 GB/12 CPU là điểm khởi đầu phù hợp để thử bản cá nhân, chưa phải bảo đảm mọi service mới đều đủ RAM.

Không chạy `minikube delete`, không đổi driver/profile, không apply `lab-workloads.yaml` hoặc chạy `setup_lab.py` trên VPS. Các script lab dành riêng kind `aiops-phase2`.

## 4. DNS và HTTPS

Tạo/kiểm tra DNS:

- `A aiops.linuxunity.com` → IPv4 public của VPS.
- Chỉ thêm AAAA khi IPv6 đã hoạt động và route tới ingress đúng.
- Chỉ public edge HTTP/HTTPS theo cách cấp chứng chỉ đã chọn; Postgres/Redis/OPA/Temporal/Kubernetes API không cần public.

Dùng ingress controller đang có nếu phù hợp. Với Docker driver, minikube có mạng riêng: DNS trỏ về VPS **không tự làm port 80/443 của VPS đi vào ingress**. Cần xác nhận đường đi thật: host reverse proxy tới ingress, hoặc port mapping/tunnel có quản lý phù hợp với driver. Không giả định `minikube addons enable ingress` là domain public đã chạy, và không tự ghi đè reverse proxy đang phục vụ app khác.

Nếu có cert-manager, khai báo certificate/issuer phù hợp cho `aiops.linuxunity.com`; nếu TLS đang được terminate ở reverse proxy host, dùng certificate/renewal của tầng đó. Chỉ chọn một nơi terminate TLS chủ đạo để tránh vòng redirect và sai forwarded headers.

Ingress/routes đích phải giữ nguyên path:

| Path | Backend | Ghi chú |
|---|---|---|
| `/api` | API service :8000 | Giữ prefix `/api`, không strip |
| `/auth` | Keycloak service :8080 | Keycloak thực sự chạy dưới `/auth` |
| `/` | Web service :3000 | `/callback` cũng vào Web |

Đặt rule cụ thể `/api` và `/auth` trước fallback `/`. Không route `/auth` sang Web.

## 5. Build images đúng public URL

Clone private repo trên VPS bằng SSH key/deploy key chỉ đọc phù hợp; không đặt GitHub PAT vào remote URL hoặc command line.

```bash
git clone git@github.com:YOUR_ACCOUNT/aiops-platform.git
cd aiops-platform
git rev-parse --short=12 HEAD
```

Dùng commit SHA vừa đọc làm tag. Ví dụ shell variables không chứa credential:

```bash
AIOPS_IMAGE_TAG=$(git rev-parse --short=12 HEAD)
AIOPS_MINIKUBE_PROFILE=YOUR_PROFILE

docker build -t "aiops-api:$AIOPS_IMAGE_TAG" -f apps/api/Dockerfile .

docker build \
  --build-arg NEXT_PUBLIC_API_URL=https://aiops.linuxunity.com \
  --build-arg NEXT_PUBLIC_KEYCLOAK_URL=https://aiops.linuxunity.com/auth \
  -t "aiops-web:$AIOPS_IMAGE_TAG" apps/web

minikube -p "$AIOPS_MINIKUBE_PROFILE" image load "aiops-api:$AIOPS_IMAGE_TAG"
minikube -p "$AIOPS_MINIKUBE_PROFILE" image load "aiops-web:$AIOPS_IMAGE_TAG"
```

Thay `YOUR_PROFILE` trước khi chạy. Cách trên cần Docker Engine trên host; `image load` đưa image vào đúng runtime minikube, không giả định Docker daemon host và runtime cluster là một. Nếu host không có Docker, có thể build trong CI/registry rồi pull vào minikube, hoặc chọn `minikube image build` phù hợp phiên bản/driver. Không đổi runtime của cluster hiện hữu để phục vụ bước build.

Deployment dùng đúng tag và `imagePullPolicy: IfNotPresent` khi image đã được load vào minikube. Không dùng `latest` để đối soát release. Khi đã ổn có thể chuyển sang GitHub Actions build/scan → GHCR → deploy digest, chưa cần pipeline auto-deploy ngay từ lần đầu.

`NEXT_PUBLIC_*` được nhúng lúc build. Đổi chỉ environment trên Pod Web sau khi build không sửa URL trong bundle. Không đặt API key LLM/secret vào các biến public này.

## 6. Runtime configuration bắt buộc

Các service name dưới đây là tên dự kiến cho bộ manifests sẽ chốt; **không phải các resource đã tồn tại trên VPS**.

### Web

- Build: `NEXT_PUBLIC_API_URL=https://aiops.linuxunity.com`
- Build: `NEXT_PUBLIC_KEYCLOAK_URL=https://aiops.linuxunity.com/auth`
- Build: realm `aiops`, client `aiops-web` (defaults hiện có).
- Runtime: `API_INTERNAL_URL=http://aiops-api:8000` cho SSR trong cluster.

### API và collector

- `OIDC_ISSUER=https://aiops.linuxunity.com/auth/realms/aiops`
- `OIDC_JWKS_URL=http://aiops-keycloak:8080/auth/realms/aiops/protocol/openid-connect/certs`
- `OIDC_CLIENT_ID=aiops-web`
- `CORS_ORIGINS=https://aiops.linuxunity.com`
- `DATABASE_URL`, `REDIS_URL`, `OPA_URL` trỏ service nội bộ, không localhost.
- `LLM_PROVIDERS=[]` ban đầu theo lựa chọn chưa gọi LLM thật. Sau này key chỉ từ environment server qua secret manager/Kubernetes Secret, không nằm trong Git hoặc browser.

Registry ví dụ (thay namespace thật, giữ read-only):

```json
[{
  "id":"vps-minikube",
  "display_name":"VPS Minikube",
  "environment":"production",
  "server":"https://kubernetes.default.svc",
  "ca_file":"/run/aiops-reader/ca.crt",
  "token_file":"/run/aiops-reader/token",
  "namespaces":["YOUR_APP_NAMESPACE"],
  "subjects":["OIDC_SUB_OF_ALLOWED_USER"]
}]
```

Không đặt `write_token_file`/`sandbox_server` ở lần đầu. `production` ở đây bảo thủ cho VPS đang phục vụ app thật, không tự đổi thành dev để giảm số người duyệt. Admin hiện thấy mọi cluster trong registry; user khác cần đúng OIDC sub.

API và collector dùng ServiceAccount trong namespace `aiops`. Role/RoleBinding ở từng namespace ứng dụng chỉ cấp get/list/watch cho pods, pods/log, events và workload/ReplicaSet; không Secret/Node/RBAC/write. Từ bản 0.5 có thêm quyền chỉ liệt kê Service, Ingress, HorizontalPodAutoscaler, số liệu pod và chứng chỉ cert-manager; thiếu quyền nào thì trang tương ứng ghi rõ là không đọc được. RoleBinding trỏ về ServiceAccount của namespace `aiops`, không copy nguyên namespace `aiops-lab` trong file mẫu. Token projected `expirationSeconds: 600`, mount kèm CA; kubelet tự rotate, ứng dụng đọc lại file mỗi request. Không dùng file token 10 phút rồi quên gia hạn.

### Keycloak

- Chạy production mode `start`, không `start-dev`.
- Dùng Postgres riêng database/user và credential, lưu bền vững; không dùng H2 ephemeral.
- `KC_HOSTNAME=https://aiops.linuxunity.com/auth`
- `KC_HTTP_RELATIVE_PATH=/auth`
- Nếu terminate TLS tại reverse proxy tin cậy: `KC_HTTP_ENABLED=true`, `KC_PROXY_HEADERS=xforwarded`; proxy phải overwrite header, không để client đi thẳng vào backend port.
- Client redirect URI: `https://aiops.linuxunity.com/callback`
- Web origin: `https://aiops.linuxunity.com`
- Post logout redirect: `https://aiops.linuxunity.com/`
- Giữ PKCE S256. Tạo tài khoản thật, bỏ/disable user demo, không dùng password demo cho public deployment.

Tài khoản tạo action vẫn khác người duyệt; production vẫn cần hai approver theo AGENTS.md, dù mục tiêu sử dụng là cá nhân. Giai đoạn read-only không cần giả lập các danh tính để bypass rule này.

## 7. Phần manifests cần chuẩn bị trước rollout

- Namespace `aiops`; ServiceAccount reader/projected volume; RoleBinding theo namespace thật.
- ConfigMaps: registry/OPA policy/runtime public URLs; Secrets server-side; không raw credential trong Git.
- Postgres PVC + backup/restore, Redis, OPA, Keycloak production/Postgres, API, Web và collector Deployment/Service.
- Resource requests/limits sau khi xem tải còn lại; readiness/liveness, restart policy và storage class đúng VPS.
- Ingress và TLS cho domain hiện hữu, không phá routes của app đang chạy.

Đã có `scripts/render_minikube.py`, xuất public manifests và secrets riêng trong `.local/vps/`; không apply thẳng thư mục `deploy/minikube`. Xem [hướng dẫn cụ thể](../deploy/minikube/README.md). Bộ này cho pilot đọc, collector polling, chưa bật executor. Backup/restore, TLS và runtime vẫn cần nghiệm thu trên VPS.

## 8. Nghiệm thu sau rollout

1. HTTPS certificate đúng, Web/API/auth đều đi qua domain này; không còn URL localhost trong bundle.
2. Đăng nhập/logout bằng user thật; API kiểm issuer/role; viewer không tạo/execute action.
3. `/health` OK, `/ready` có Postgres/Redis/OPA true.
4. Explorer đọc đúng namespace; reader can-i đọc Secret và patch workload đều “no”.
5. Collector ghi incident có evidence đã lọc; history/timeline và audit verify hoạt động.
6. Chạy liên tục qua ít nhất một lần projected token rotation để xác nhận không hết quyền sau 10 phút.
7. Backup DB và diễn tập restore ở DB riêng trước khi dựa vào lịch sử/audit cho vận hành.

Chưa bật execution thật trên ứng dụng đang phục vụ người dùng. Cần nghiệm thu worker/sandbox network/credential và các DoD GĐ2 còn thiếu trên namespace thử nghiệm trước. Docker runner local hiện tại không tự trở thành Kubernetes Job runner khi API đưa vào minikube; không mount Docker socket vào API để giải quyết tắt.

## 9. Nguồn đối chiếu

- GitHub import source: https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github
- Minikube image loading/building: https://minikube.sigs.k8s.io/docs/handbook/pushing/
- Minikube image command: https://minikube.sigs.k8s.io/docs/commands/image/
- ServiceAccount/projected tokens: https://kubernetes.io/docs/tasks/configure-pod-container/configure-service-account/
- Keycloak production/reverse proxy: https://www.keycloak.org/server/configuration-production , https://www.keycloak.org/server/reverseproxy
- Minikube scope/remote traffic: https://minikube.sigs.k8s.io/docs/faq/
