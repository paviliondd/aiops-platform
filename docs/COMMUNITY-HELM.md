# Cài AIOps Community trên Kubernetes

Chart Community cài Web và API. Nếu bật reader, chart cài thêm một collector dùng quyền đọc trong một namespace. Chuẩn bị PostgreSQL, Redis, OPA và OIDC riêng trước khi chạy.

## 1. Chuẩn bị

- Kubernetes context đích và namespace cho bản cài. Xem [ma trận hỗ trợ](COMMUNITY-COMPATIBILITY.md).
- Secret trong namespace của release có hai key `DATABASE_URL` và `REDIS_URL`. Dùng Secret do hệ thống vận hành quản lý. Helm chỉ nhận tên Secret.
- OPA nạp các policy hiện hành trong `packages/policies`. Nếu mount policy bằng ConfigMap, truyền đường dẫn từng file runtime `.rego` cho OPA để tránh đọc trùng qua các symlink của projected volume. Cấu hình OIDC issuer và JWKS của identity provider. Dùng HTTPS cho endpoint public. Cấu hình redirect URI của client theo URL Web, bao gồm đường dẫn `/callback`.
- Image API và Web từ cùng phiên bản source. Image Web Community mới đọc địa chỉ công khai lúc chạy từ `web` trong Helm values. Các giá trị build mặc định vẫn áp dụng khi bỏ trống.

Nếu dựng từ source, ví dụ:

```bash
docker build -f apps/api/Dockerfile -t registry.example/aiops-api:v0.1.0-rc.3 .
docker build -t registry.example/aiops-web:v0.1.0-rc.3 apps/web
```

Đưa image vào registry mà node truy cập được hoặc load image vào từng node trong lab. Các trường `web` dành cho URL công khai, realm và tên client. Giữ credentials trong Secret. Khi chạy container trực tiếp, dùng các biến `AIOPS_PUBLIC_API_URL`, `AIOPS_PUBLIC_KEYCLOAK_URL`, `AIOPS_PUBLIC_KEYCLOAK_REALM` và `AIOPS_PUBLIC_KEYCLOAK_CLIENT_ID`.

## 2. Cấu hình và cài đặt

Trong `community-values.yaml`, thay các tên và URL minh họa bằng giá trị của hệ thống bạn.

```yaml
images:
  api: registry.example/aiops-api:v0.1.0-rc.3
  web: registry.example/aiops-web:v0.1.0-rc.3
runtime:
  connectionSecret: aiops-connections
  opaUrl: http://opa.policy.svc.cluster.local:8181
  oidcIssuer: https://sso.example/realms/aiops
  oidcJwksUrl: https://sso.example/realms/aiops/protocol/openid-connect/certs
  oidcClientId: aiops-web
  webOrigin: https://aiops.example
web:
  publicApiUrl: https://api.example
  keycloakUrl: https://sso.example
  keycloakRealm: aiops
  keycloakClientId: aiops-web
reader:
  enabled: true
  clusterID: k8s-main
  namespace: workloads
  subjects: ["OIDC_SUB_DEMO"]
```

Namespace `workloads` phải tồn tại. `subjects` dùng OIDC `sub` của người cần xem. ServiceAccount được tạo ở namespace release. Role và RoleBinding chỉ tạo ở namespace được cấu hình. Kubelet cấp token 600 giây qua projected volume và xoay token tự động. Giữ `reader.enabled: false` nếu chưa muốn kết nối cluster.

```bash
helm template aiops ./deploy/helm/aiops-community \
  --namespace aiops --values community-values.yaml
helm --kube-context MY_CONTEXT upgrade --install aiops ./deploy/helm/aiops-community \
  --namespace aiops --values community-values.yaml --wait
kubectl --context MY_CONTEXT --namespace aiops get deploy,svc
```

Chart tạo hai Service ClusterIP. Cấu hình Ingress hoặc reverse proxy theo hạ tầng của bạn để phục vụ đúng URL Web và API đã khai báo. Readiness API kiểm PostgreSQL, Redis và OPA. Đăng nhập để xác minh OIDC, rồi mở [Overview và Incident evidence](COMMUNITY-INVESTIGATION.md).

## 3. Bật AWS FinOps

Để dùng AWS mà không theo dõi Kubernetes, giữ `reader.enabled: false`. Chuẩn bị Billing View, role IAM và trust policy theo [hướng dẫn AWS FinOps](CONNECT-AWS-FINOPS.md). Tạo Secret trong namespace release, có key `AWS_BILLING_SCOPES` chứa JSON cấu hình scope theo hướng dẫn. Chỉ điền tên Secret vào values.

```yaml
awsFinOps:
  enabled: true
  billingScopesSecret: aiops-billing-scopes
  dailyLimit: 1
```

Trust policy của IAM dùng audience `sts.amazonaws.com` và subject `system:serviceaccount:<namespace-release>:<tên-release>-finops`. Chart tạo ServiceAccount đó và mount token 900 giây chỉ vào API. Nếu bật cả Kubernetes reader, API được cấp Role chỉ đọc trong namespace theo dõi. Collector giữ ServiceAccount Kubernetes riêng và không nhận token AWS.

Sau rollout, kiểm tra danh sách Billing View theo quyền. Một lần làm mới từ AWS có thể phát sinh phí của Cost Explorer. Nghiệm thu với account được cấp quyền và đối chiếu số liệu với nguồn trước khi đưa vào sử dụng. Với môi trường chưa có IAM/OIDC phù hợp, giữ AWS FinOps tắt và dùng CSV.

## 4. Nâng cấp và rollback

Sao lưu dữ liệu PostgreSQL bằng cơ chế của môi trường trước khi đổi phiên bản. Lưu file values và image digest đã dùng. Chạy lại `helm upgrade` với phiên bản mới, kiểm readiness và quy trình điều tra. Dùng `helm rollback` khi cần khôi phục manifest của release. Xem [hướng dẫn vận hành](COMMUNITY-OPERATIONS.md) để thực hiện kiểm tra sau khôi phục.
