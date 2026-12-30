# Cài bằng Helm

`install.sh` là cách nên dùng: script tự chọn cấu hình rồi gọi đúng chart ở đây. Dùng Helm trực tiếp khi bạn quản lý mọi thứ bằng GitOps hoặc cần hệ thống đăng nhập riêng.

| Chart | Hợp với | Đăng nhập | Database, OPA |
|---|---|---|---|
| `deploy/helm/aiops` | Hầu hết trường hợp. Đủ mọi tính năng | Tài khoản nội bộ | Đi kèm |
| `deploy/helm/aiops-community` | Tổ chức đã có OIDC và PostgreSQL. Theo dõi một namespace, chỉ đọc | OIDC (ví dụ Keycloak) | Bạn chuẩn bị |

Cần Helm 3.14 trở lên và mã nguồn đúng phiên bản muốn cài.

## Chart chính

1. Tạo namespace và các bí mật. Chart không tự sinh mật khẩu:

```bash
kubectl create namespace aiops
```

```bash
DB=$(openssl rand -hex 20) && kubectl -n aiops create secret generic aiops-secrets --from-literal=POSTGRES_PASSWORD="$DB" --from-literal=DATABASE_URL="postgresql://aiops:$DB@aiops-postgres:5432/aiops" --from-literal=LOCAL_AUTH_SECRET="$(openssl rand -hex 32)" --from-literal=LOCAL_ADMIN_PASSWORD="$(openssl rand -base64 18)"; unset DB
```

2. Viết `my-values.yaml`. Đặt image theo phiên bản muốn cài:

```yaml
images:
  api: ghcr.io/paviliondd/aiops-platform/aiops-api:0.8.0
  web: ghcr.io/paviliondd/aiops-platform/aiops-web:0.8.0
cluster:
  id: prod
  displayName: Production
  environment: production
publicUrl: https://aiops.example.com
ingress:
  enabled: true
  className: nginx
  host: aiops.example.com
  tlsSecret: aiops-tls
```

3. Cài:

```bash
helm upgrade --install aiops deploy/helm/aiops --namespace aiops -f my-values.yaml --wait
```

4. Lấy mật khẩu của tài khoản `admin`:

```bash
kubectl -n aiops get secret aiops-secrets -o jsonpath='{.data.LOCAL_ADMIN_PASSWORD}' | base64 -d
```

Mọi khóa của chart nằm ở [bảng cấu hình](CONFIGURATION.md#values-cua-chart). Muốn có phần đuôi bí mật như khi cài bằng script, tạo Secret `aiops-panel` với khóa `PANEL_ENTRY` gồm 8 đến 64 chữ và số.

## Chart rời, dùng OIDC và database có sẵn

Chart này cài web và API, thêm một bộ thu thập chỉ đọc **một namespace** nếu bật `reader`. Không có phần chạy thay đổi.

### Chuẩn bị

- PostgreSQL 16 có thể tạo bảng, và Redis. Secret trong namespace cài đặt với hai khóa `DATABASE_URL` và `REDIS_URL`.
- OPA đã nạp các chính sách trong `packages/policies`. Khi mount bằng ConfigMap, truyền đường dẫn từng tệp `.rego` để tránh đọc trùng.
- Một client OIDC loại public dùng PKCE, redirect URI là địa chỉ web kèm `/callback`. Bốn vai trò trong token: `viewer`, `operator`, `approver`, `admin`.
- Địa chỉ HTTPS cho web và API.

### Cài

```yaml
images:
  api: ghcr.io/paviliondd/aiops-platform/aiops-api:0.8.0
  web: ghcr.io/paviliondd/aiops-platform/aiops-web:0.8.0
runtime:
  connectionSecret: aiops-connections
  opaUrl: http://opa.policy.svc.cluster.local:8181
  oidcIssuer: https://sso.example.com/realms/aiops
  oidcJwksUrl: https://sso.example.com/realms/aiops/protocol/openid-connect/certs
  oidcClientId: aiops-web
  webOrigin: https://aiops.example.com
web:
  publicApiUrl: https://api.example.com
  keycloakUrl: https://sso.example.com
  keycloakRealm: aiops
  keycloakClientId: aiops-web
reader:
  enabled: true
  clusterID: prod
  namespace: shop
  subjects: ["OIDC_SUB_CUA_NGUOI_XEM"]
```

Namespace `shop` phải có sẵn. `subjects` là giá trị `sub` trong token của người được xem, không phải tên đăng nhập.

```bash
helm upgrade --install aiops deploy/helm/aiops-community --namespace aiops -f my-values.yaml --wait
```

Chart tạo hai Service ClusterIP. Bạn tự cấu hình Ingress cho đúng hai địa chỉ đã khai báo.

## Nâng cấp và quay lại

1. Sao lưu: `./install.sh backup --to TỆP` với chart chính, hoặc cơ chế của database riêng.
2. Lấy mã nguồn của phiên bản mới, đổi thẻ image trong values, chạy lại `helm upgrade`.
3. Kiểm tra đăng nhập, danh sách sự cố và **Độ phủ dữ liệu**.

Quay lại bản trước bằng `helm rollback aiops`. Bảng mới trong database không tự gỡ; bản cũ bỏ qua chúng.
