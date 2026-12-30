# VPS cá nhân: minikube Docker/containerd, 3 node

Cấu hình theo dữ liệu VPS ngày 07/11/2026: Ubuntu 24, 10 GB RAM/12 CPU, profile/context `minikube`, node IP `192.168.49.2`, StorageClass `standard`, chưa có Ingress. Domain `aiops.linuxunity.com`.

**Trạng thái mới:** đã triển khai pilot read-only trên VPS sau khi người dùng xác nhận cài cụm mới; xem [báo cáo thực tế](../../docs/REPORT-VPS-DEPLOYMENT.md). Cụm thực tế 1 node 8 CPU/7168 MB, namespace đọc `aiops-demo`; các ví dụ `default`/3 node bên dưới giữ để đối chiếu thông tin ban đầu, cần chọn theo môi trường. Chưa nghiệm thu toàn bộ production hoặc GĐ2. Không cài lại/minikube start/delete, không chạy các script lab trên VPS.

## Kiến trúc

Internet → Caddy **trên host Ubuntu** (TLS 80/443) → private Docker bridge NodePort → Web/API/Keycloak. Không cần Ingress controller, tunnel hoặc expose Kubernetes API. Caddy chạy trực tiếp trên host để truy cập `192.168.49.2`; không đặt trong container network khác rồi giả định sẽ tới được IP này.

| Đường dẫn | NodePort private | Dịch vụ |
|---|---|---|
| `/api`, `/api/*` (giữ prefix) | 31800 | API |
| `/auth`, `/auth/*` (giữ prefix) | 31808 | Keycloak |
| phần còn lại | 31300 | Web |

8 Deployment, mỗi loại 1 replica: API, collector, Web, Keycloak, OPA, Redis và 2 Postgres. Temporal/Vault/executor chưa bật; LLM mặc định tắt, chưa có gọi LLM thật. Collector polling 15 giây, dữ liệu namespace trống thì chưa có workload/incident để hiển thị.

Các Pod yêu cầu tổng khoảng 1.4 GiB RAM, giới hạn cộng khoảng 5 GiB; đây là cấu hình ban đầu, chưa phải đo tải. 3 node Docker vẫn chia sẻ tài nguyên của một VPS, không tạo HA. Kiểm tra RAM/disk thực tế trước rollout. Hai PVC 5 GiB dùng hostpath `standard`; DB pin vào node `minikube` để không chuyển sang dữ liệu rỗng ở node khác. Không đổi data node sau khi PVC có dữ liệu. Xóa PVC với reclaim policy Delete có thể mất DB.

## 1. Chuẩn bị source, namespace và image

Chạy dưới **cùng tài khoản Linux đang quản lý profile minikube**, từ repo trên VPS. Không dùng `sudo minikube` để tạo nhầm profile khác.

```bash
kubectl --context minikube get nodes -o wide
kubectl --context minikube get svc -A
free -h
df -h
sudo ss -ltnp '( sport = :80 or sport = :443 )'
```

Xác nhận tên node lưu DB là `minikube`; cổng NodePort 31300/31800/31808 chưa bị chiếm; 80/443 dùng được hoặc có reverse proxy cần tích hợp. Nếu Nginx/Apache/Caddy đang phục vụ site khác, giữ nguyên site đó và tích hợp routing tương đương; không cài proxy thứ hai tranh cổng.

Namespace hiện có chỉ `default` và namespace hệ thống. Ví dụ dưới đây **chỉ cấp đọc `default`**; nếu app nằm ở namespace khác, thay `--target-namespace` và xác nhận namespace đã tồn tại. Không tự cấp toàn cluster.

Sau khi commit/push và clone/pull source GitHub:

```bash
AIOPS_IMAGE_TAG=$(git rev-parse --short=12 HEAD)
docker build -t "aiops-api:$AIOPS_IMAGE_TAG" -f apps/api/Dockerfile .
docker build \
  --build-arg NEXT_PUBLIC_API_URL=https://aiops.linuxunity.com \
  --build-arg NEXT_PUBLIC_KEYCLOAK_URL=https://aiops.linuxunity.com/auth \
  -t "aiops-web:$AIOPS_IMAGE_TAG" apps/web
minikube -p minikube image load "aiops-api:$AIOPS_IMAGE_TAG"
minikube -p minikube image load "aiops-web:$AIOPS_IMAGE_TAG"
minikube -p minikube image ls
```

Runtime là containerd: build Docker trên host chưa đồng nghĩa image có trong cluster. Xác nhận image có trên **cả 3 node** nếu gặp ImagePullBackOff, dùng `minikube -p minikube ssh --node NODE_NAME -- sudo crictl images`. Tag SHA có `IfNotPresent`, không dùng `latest`. Image third-party có version tag; chưa pin digest hoặc chạy vulnerability scan, cần kiểm tra trước khi dùng lâu dài.

## 2. Render, kiểm tra và apply

```bash
python3 scripts/render_minikube.py \
  --target-namespace default \
  --data-node minikube \
  --node-ip 192.168.49.2 \
  --image-tag "$AIOPS_IMAGE_TAG"

kubectl --context minikube apply --dry-run=client --validate=strict -f .local/vps/manifests.json
```

Script chỉ tạo file, không gọi Kubernetes. `.local/vps/manifests.json` không chứa mật khẩu; `.local/vps/secrets.json` chứa bí mật, quyền 0600, thư mục 0700, không in ra console/Git/chat. Lần render sau giữ nguyên mật khẩu. Không xóa secrets để “reset” khi PVC đã được init: thay Secret không đổi mật khẩu trong Postgres. Sao lưu mã hóa secrets ở nơi riêng; Kubernetes Secret chỉ base64, không tự mã hóa dữ liệu at rest.

Kiểm tra manifests trước apply: chỉ `aiops` và Role/RoleBinding ở namespace đích; không ClusterRole, không quyền Secret/exec/write, không Docker socket. Các lệnh sau là bước **thực hiện thay đổi cluster** do bạn chạy trên VPS:

```bash
kubectl --context minikube create namespace aiops --dry-run=client -o yaml | kubectl --context minikube apply -f -
kubectl --context minikube apply -f .local/vps/secrets.json
kubectl --context minikube apply -f .local/vps/manifests.json
kubectl --context minikube -n aiops get pods,pvc,svc
kubectl --context minikube -n aiops wait --for=condition=Available deployment --all --timeout=600s
```

Postgres/Keycloak khởi tạo có thể mất vài phút. `wait` chỉ chứng minh Pod/Deployment đạt điều kiện, không thay nghiệm thu SSO/collector. Không bật shell tracing hoặc in Secret khi debug.

## 3. Caddy và DNS HTTPS

Tạo DNS A `aiops.linuxunity.com` → public IPv4 VPS. Chỉ tạo AAAA khi IPv6 thực sự hoạt động. Mở inbound TCP 80/443 ở firewall nhà cung cấp và host; giữ SSH hoạt động. Không mở 31300/31800/31808, 5432/6379/8181 hoặc Kubernetes API ra Internet. NodePort có thể nghe trên nhiều interface của node; firewall/host Docker rules phải chặn truy cập ngoài đường Caddy. Manifest này không chứng minh isolation mạng toàn cluster, và chưa có CNI NetworkPolicy enforcement được xác minh.

Cài Caddy theo [hướng dẫn Ubuntu chính thức](https://caddyserver.com/docs/install#debian-ubuntu-raspbian), nếu host chưa có reverse proxy. Kiểm tra upstream trước TLS:

```bash
curl --fail http://192.168.49.2:31300/
curl --fail http://192.168.49.2:31800/ready
curl --fail http://192.168.49.2:31808/auth/realms/aiops/.well-known/openid-configuration
```

Nếu không kết nối được, kiểm tra IP bằng `minikube -p minikube ip`, Service/Pod/kube-proxy/routing; không dùng `minikube tunnel` như một dịch vụ nền ngầm.

File `.local/vps/Caddyfile` đã có ba routes, không bật access log chứa OIDC code/query. Nếu đang dùng Caddy: **merge site block vào cấu hình hiện có**, giữ các site khác. Nếu đây là Caddy mới chỉ dành cho AIOps, sau khi kiểm tra file:

```bash
sudo install -m 644 .local/vps/Caddyfile /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
curl --fail https://aiops.linuxunity.com/auth/realms/aiops/.well-known/openid-configuration
```

Caddy tự cấp/gia hạn certificate khi DNS và inbound 80/443 đúng. Caddy overwrite forwarded headers; Keycloak dùng `KC_PROXY_HEADERS=xforwarded`, backend HTTP chỉ ở mạng private. Admin Caddy API giữ mặc định loopback; không public 2019.

## 4. Tài khoản thật và namespace ACL

Keycloak chạy `start`, Postgres riêng, không import user demo, không cho đăng ký tự do, PKCE S256, callback chính xác `/callback`. Version 26.8.2 theo [download chính thức](https://www.keycloak.org/downloads) tại thời điểm chuẩn bị; image/runtime chưa kiểm chứng trên VPS.

Lấy thông tin bootstrap bằng cách đọc **cục bộ** Secret/file trên VPS, không gửi vào chat. Vào `https://aiops.linuxunity.com/auth/admin/`, đăng nhập bootstrap admin, tạo admin lâu dài cho quản trị Keycloak rồi bỏ tài khoản bootstrap theo hướng dẫn Keycloak. Trong realm `aiops`, tạo user cá nhân, mật khẩu mạnh, bật OTP, gán realm role `admin` cho tài khoản quản trị AIOps. Quản trị Keycloak và role `admin` của AIOps là hai quyền khác nhau.

Registry ban đầu `subjects: []`: chỉ AIOps admin đọc được cluster. Với viewer/operator/approver, thêm **OIDC user ID/sub**, không dùng username, vào `K8S_CLUSTERS` trong ConfigMap `aiops-api`. API/collector đọc registry từ env, cần rollout restart sau đổi ConfigMap. Subject ACL dùng chung namespace đã cấu hình; chưa có ACL riêng từng namespace cho cùng một cluster record.

Không tạo user/mật khẩu demo từ Compose để đăng nhập public. Rule requester khác approver và production hai approver giữ nguyên; bản này chưa bật worker ghi.

## 5. Nghiệm thu và vận hành

```bash
kubectl --context minikube auth can-i get pods -n default --as system:serviceaccount:aiops:aiops-reader
kubectl --context minikube auth can-i get pods/log -n default --as system:serviceaccount:aiops:aiops-reader
kubectl --context minikube auth can-i get secrets -n default --as system:serviceaccount:aiops:aiops-reader
kubectl --context minikube auth can-i patch deployments.apps -n default --as system:serviceaccount:aiops:aiops-reader
kubectl --context minikube auth can-i get pods -n kube-system --as system:serviceaccount:aiops:aiops-reader
```

Mong đợi `yes, yes, no, no, no`. Thay `default` nếu namespace đích khác. Kiểm chứng HTTPS, đăng nhập/logout, viewer bị chặn thao tác cao hơn, Explorer/logs đúng namespace, incidents/audit; đợi hơn 10 phút và kiểm tra lại để xác nhận projected token tự rotate. Collector không có probe HTTP, trạng thái Running chưa chứng minh collect thành công; kiểm tra incident/audit và lỗi collector. Không tạo workload lỗi trong namespace đang phục vụ chỉ để thử.

Sao lưu riêng hai DB bằng pg_dump vào vị trí bảo mật, backup mã hóa ngoài VPS, kiểm restore ở DB riêng. PVC 5 GiB không phải backup; không xóa namespace `aiops` để cập nhật. Redis bản này là cache không persistence. Audit append-only ở ứng dụng, chưa có chống sửa bởi DB superuser.

Cập nhật: backup → build/load image tag SHA mới → render cùng thư mục giữ secrets → review diff → apply manifests → kiểm rollout/SSO/collector. Khi chỉ ConfigMap/Secret đổi mà Pod template không đổi, cần `kubectl --context minikube -n aiops rollout restart deployment/aiops-api deployment/aiops-collector deployment/aiops-opa deployment/aiops-keycloak` tùy thành phần thực sự đổi. Realm import chỉ áp dụng realm mới, không cập nhật realm đã tồn tại; thay client/users bằng Keycloak admin. DB chưa có migrations chuẩn; kiểm thay đổi schema trước nâng cấp.

Rollback ứng dụng bằng render/apply tag SHA cũ đã lưu image, không xóa PVC/Secret; rollback schema/Keycloak cần kế hoạch backup tương thích riêng. TLS host được quản lý systemd; minikube/profile cần được khởi động sau reboot theo tài khoản đúng, chưa cài service tự động trong bundle này.

## Giới hạn kiểm chứng

Test renderer kiểm input, namespace/RBAC, projected token, auth redirects, không demo user, secrets tách riêng và không đổi mật khẩu khi render lại. `kubectl --dry-run=client --validate=strict` dùng schema cluster lab; không phải server dry-run/rollout VPS Kubernetes 1.37. Chưa kiểm runtime Keycloak version mới, storage multi-node, DNS/TLS thực, memory tải, restore, image scan hoặc write executor. Chưa hoàn tất GĐ2.

## Khởi động cụm mới sau reboot

Unit mẫu `aiops-minikube.service` dùng user/group `k8s`, profile 1 node/8 CPU/7168 MB. Chỉ dùng sau khi đã xác nhận tạo cụm mới; không áp vào cụm khác để đổi topology. Trên VPS đã enable/start unit và kiểm trạng thái active, chưa reboot kiểm chứng. Không chạy song song host kubelet cũ hoặc Cilium agent cũ với minikube nếu chưa đánh giá xung đột.

## Khác biệt cấu hình VPS sau nghiệm thu

Secrets/config/accounts bền ở `/opt/aiops/shared/vps`; `.local` của release là symlink tới `/opt/aiops/shared`. Với release mới phải nối shared trước khi render, không tạo bộ secret mới trên PVC cũ. API dùng DB role `aiops_runtime`, Keycloak dùng `keycloak_runtime`, đều không có superuser/createdb/createrole/replication. `KC_DB_USERNAME` lấy từ Secret để không bị render ghi đè về bootstrap user. Renderer khởi tạo mới vẫn cấp credential bootstrap để init DB; bước tách runtime role đã thực hiện riêng trên VPS, chưa tự động hóa đầy đủ cho cài mới. Không coi manifests mới render là cấu hình production đã harden sẵn.

Password ban đầu xem riêng `/root/aiops-access.txt` qua SSH, buộc đổi lần đầu; viewer thử nghiệm và bootstrap admin đã xóa. Token rotation đã kiểm thực tế. Backup/restore mới nhất xem report; chưa có backup ngoài VPS hoặc reboot nghiệm thu. Source trên VPS là snapshot workspace, chưa push GitHub.
