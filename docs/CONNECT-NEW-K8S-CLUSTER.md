# Kết nối cụm Kubernetes mới

Hướng dẫn cho source hiện tại, không thay quy trình quản trị cụm của bạn. Bắt đầu chỉ đọc, kiểm scope, sau đó mới cân nhắc preview/execution. Không đưa cluster-admin kubeconfig, root SSH password hoặc token dài hạn vào AIOps, Git, chat hay ticket.

## 1. Chuẩn bị thông tin

Ghi riêng thông tin không bí mật:

| Giá trị | Ví dụ | Cách quyết định |
|---|---|---|
| Cluster ID | `prod-a` | DNS label duy nhất trong registry |
| Context quản trị | `company-prod-a` | Chọn tường minh, không dùng current-context ngầm |
| Namespace theo dõi | `shop` | Không dùng namespace hệ thống |
| Namespace chạy AIOps | `aiops` | Đã tồn tại; dùng `--identity-namespace` |
| API origin | `https://api.example:6443` | Có đường mạng từ API/collector; TLS/hostname hợp lệ |
| Environment | `production` | Do server cấu hình; không tin lựa chọn phía browser |
| OIDC subjects | UUID `sub` của user | Lấy từ IdP/admin, không thay bằng username |
| CA | file CA đúng cluster | Mount read-only; không tắt verify TLS |

Với nhiều namespace, tạo Role/RoleBinding riêng cho từng namespace và sửa `namespaces` trong registry sau review. Với nhiều cluster, mỗi cluster có entry/CA/token path riêng. Registry không tự tạo kết nối hoặc cấp quyền.

## 2. Sinh bundle RBAC và registry

Ví dụ dưới dùng context và namespace minh họa; thay bằng giá trị của bạn. Generator không kết nối cluster, không tạo namespace, không tạo credentials và không apply gì:

```bash
.venv/bin/python scripts/render_cluster_onboarding.py \
  --cluster-id prod-a --namespace shop --identity-namespace aiops \
  --server https://api.example:6443 --environment production \
  --subject USER_OIDC_SUB \
  --output .local/onboarding/prod-a
```

Kết quả:

- `rbac.json`: ServiceAccount ở namespace identity, Role/RoleBinding ở namespace theo dõi; chỉ đọc Pod/log/events/Deployment/StatefulSet/DaemonSet/ReplicaSet.
- `registry-entry.json`: đường dẫn CA/token mẫu, namespace và subject ACL; không có token hoặc write credential.

Output có sẵn sẽ bị từ chối để tránh ghi đè cấu hình đã sửa. Dùng thư mục mới khi render lại; review diff trước áp dụng.

```bash
kubectl --context company-prod-a get namespace shop aiops
kubectl --context company-prod-a apply --dry-run=server -f .local/onboarding/prod-a/rbac.json
# Sau review/approve của người quản trị:
kubectl --context company-prod-a apply -f .local/onboarding/prod-a/rbac.json
```

Không tạo ClusterRoleBinding/cluster-admin để sửa lỗi 403. Bổ sung đúng resource/namespace cần thiết sau review.

## 3. Cấp token ngắn hạn và mount CA

### AIOps chạy trong chính cluster được đọc

API/collector Pod dùng `serviceAccountName: aiops-reader` ở namespace identity. Thêm volume/mount **vào cấu hình Deployment hiện có**, giữ Secret/DB/SSO/probes khác:

```yaml
spec:
  template:
    spec:
      serviceAccountName: aiops-reader
      automountServiceAccountToken: false
      volumes:
        - name: cluster-reader
          projected:
            sources:
              - serviceAccountToken:
                  path: reader-token
                  expirationSeconds: 600
              - configMap:
                  name: kube-root-ca.crt
                  items:
                    - key: ca.crt
                      path: ca.crt
      containers:
        - name: aiops-api
          volumeMounts:
            - name: cluster-reader
              mountPath: /run/aiops/prod-a
              readOnly: true
```

Đây là đoạn merge mẫu, không phải Deployment hoàn chỉnh. Với collector, dùng đúng tên container `aiops-collector`. `server` nội bộ có thể là `https://kubernetes.default.svc` nếu CA/DNS hợp lệ. Projected token chỉ được cấp cho ServiceAccount của Pod, không thể chỉ đổi một field để lấy identity của cluster khác.

Adapter yêu cầu token còn hạn trên 5 giây và tối đa 3600 giây; kiểm token issuer thực sự cấp TTL phù hợp. Kubelet rotate token; runtime đọc lại file mỗi request. Xác minh sau hơn 10 phút bằng request đọc; không in token/hash claims vào chat. Không dùng `subPath` cho projected token vì sẽ cản cập nhật file.

### AIOps đọc cluster từ xa

Cần CA, đường mạng private/TLS và issuer/credential broker độc lập cấp TokenRequest TTL 600s cho `aiops-reader` ở cluster đích. Broker cập nhật token file atomically với quyền hạn chế; mount read-only cho API/collector. Không cấp Kubernetes admin token cho API để nó tự tạo credentials. `kubectl create token` bằng context quản trị chỉ phù hợp bootstrap/lab thủ công, không phải cơ chế rotate production.

Nếu chưa có broker/identity federation, giữ connector chưa bật; cân nhắc đặt API/collector riêng cạnh cluster rồi truy cập qua SSO/private network. Hiện chưa có private-agent/tunnel adapter hoàn chỉnh, không giả định TokenRequest xuyên cluster tự hoạt động.

## 4. Đăng ký cluster và ACL

Thêm nội dung `registry-entry.json` như một phần tử trong JSON array `K8S_CLUSTERS` của **cả API và collector**. Giữ các entry cũ. Chỉnh đường dẫn mount đúng runtime. Không cho người dùng tải kubeconfig lên UI.

```json
[{
  "id":"prod-a", "display_name":"Production A", "environment":"production",
  "server":"https://api.example:6443",
  "ca_file":"/run/aiops/prod-a/ca.crt",
  "token_file":"/run/aiops/prod-a/reader-token",
  "namespaces":["shop"], "subjects":["USER_OIDC_SUB"]
}]
```

API admin thấy các cluster trong registry; viewer/operator/approver cần `sub` nằm trong `subjects`. Vai trò RBAC của AIOps và Kubernetes RBAC đều phải đúng. Thay registry/namespace/environment làm invalid binding của approval cũ: tạo proposal mới, không sửa hash.

Sau review cấu hình, rollout API/collector; giữ image, DB credentials và CA hiện có nếu không chủ đích thay. VPS hiện tại dùng config/secrets bền `/opt/aiops/shared/vps`; không render secrets mới trên PVC cũ. `/opt/aiops/current` là source nền, có thể khác image API/Web đang chạy; kiểm `kubectl get deployment -o jsonpath` trước update.

## 5. Nghiệm thu chỉ đọc

```bash
kubectl --context company-prod-a auth can-i get pods -n shop --as system:serviceaccount:aiops:aiops-reader
kubectl --context company-prod-a auth can-i get pods/log -n shop --as system:serviceaccount:aiops:aiops-reader
kubectl --context company-prod-a auth can-i list replicasets.apps -n shop --as system:serviceaccount:aiops:aiops-reader
kubectl --context company-prod-a auth can-i get secrets -n shop --as system:serviceaccount:aiops:aiops-reader
kubectl --context company-prod-a auth can-i patch deployments.apps -n shop --as system:serviceaccount:aiops:aiops-reader
kubectl --context company-prod-a auth can-i get pods -n kube-system --as system:serviceaccount:aiops:aiops-reader
```

Mong đợi: **yes, yes, yes, no, no, no**. Chạy thêm negative check namespace khác chưa cấp quyền. Cần quyền impersonate để chạy `--as`; nếu quản trị viên không có, kiểm bằng identity thử có kiểm soát thay vì cấp quyền impersonate cho AIOps.

UI: đăng nhập viewer/operator, chọn cluster/namespace, tải Pod/log, xem Explorer/relationships/revisions và Incidents. Sau token rotation vẫn phải đọc được. Collector mặc định polling 5s (`WATCHER_POLL_SECONDS`, 1–60); latency còn phụ thuộc API/log/DB. Test lỗi chỉ ở namespace lab được duyệt; không gây memory pressure/eviction trên production để nghiệm thu.

Xem Audit verify và xác nhận không có log chứa raw token. Empty list hoặc `unknown` không phải healthy.

## 6. Prometheus và AI

Prometheus hiện nhận fixed HTTPS origin và hai PromQL do admin cấu hình: `prometheus_url`, `error_rate_query`, `latency_query`, `max_error_rate`, `max_latency_seconds`. Placeholder `{namespace}`/`{name}` phải khớp nhãn instrumentation; context collector dùng owner workload được xác minh qua controller UID; khi không resolve được mới dùng tên Pod, watchdog dùng tên workload. Thiết kế label/query theo workload, không để fallback Pod trả nhầm series. Mỗi query phải trả đúng một series với timestamp trong 120s. Empty/stale/NaN/đa series => unavailable; không có metrics thì không báo healthy (unknown nếu rollout chưa có lỗi xác định; rollout lỗi vẫn degraded). Adapter dùng system CA mặc định hoặc `prometheus_ca_file` trỏ tới CA riêng tuyệt đối được mount read-only trong API/collector/worker; không tắt TLS verify. Chưa hỗ trợ Prometheus auth. Xem CONFIGURE-INTEGRATIONS.md cho timer Temporal/inverse approval và kiểm chứng lab TLS thật. Chưa coi metrics kiểm thử là SLO ứng dụng.

AI cấu hình `LLM_PROVIDERS` theo hướng dẫn gateway hiện có; model nằm trong config, API key chỉ trong biến môi trường/Secret runtime. Bắt đầu ngân sách nhỏ và eval prompt injection với dữ liệu scrubbed. Chưa chọn provider thì giữ `[]`; không gọi model giả hoặc ghi nhận RCA đạt nghiệm thu.

## 7. Bật ghi: quy trình riêng, không chỉ bật một checkbox

Renderer có tùy chọn `--executor-deployment web` để chuẩn bị identity executor chỉ get/patch Deployment `web` và get/update/patch scale subresource của đúng tên. Registry đầu ra **vẫn chỉ đọc**. Không có wildcard, delete, exec hoặc Secret. Chỉ apply sau review thay đổi quyền.

Để thực thi còn cần:

1. Token executor ngắn hạn riêng, broker/rotation riêng và mount đúng worker/preview runtime.
2. Docker sandbox runner và mạng egress proxy chỉ tới Kubernetes API đã chọn, CA hợp lệ; không gắn Docker socket vào API public.
3. `write_token_file`, `sandbox_server`, `sandbox_proxy` cố định trong registry. `execution_configured` chỉ phản ánh có tham chiếu, không chứng minh runner/Temporal đã sẵn sàng.
4. Temporal + worker trên host executor riêng, đúng registry/DB/audit/OPA; workload identity quyền tối thiểu. Không dùng SSH root làm backend executor.
5. Preview hiện chạy đồng bộ ở API qua Docker adapter. Nếu API chạy trong Kubernetes không có Docker daemon, cần executor/preview host riêng hoặc xây remote preview adapter có auth, không bypass sandbox bằng chạy kubectl trực tiếp trong API.
6. Operator tạo proposal; người khác approve; production hai người. Kiểm TTL/hash/spec/UID/revision, thử replay/OPA down/credential expired đều bị chặn. Không dùng legacy approval chỉ trả argv để chạy thật.

VPS pilot hiện chưa có toàn bộ hạ tầng ghi này. UI thông báo read-only và khóa nút preview khi thiếu cấu hình. Không cấp cluster-admin hoặc Docker socket để làm nút chạy được nhanh.

## 8. Undo, rollback và post-mortem

Undo chỉ hỗ trợ Deployment với `to_revision` tường minh. ReplicaSet phải còn trong cluster, cùng namespace và controller UID; revision/template đổi sau preview thì từ chối. Không lưu full template vào DB. Preview hiển thị hash/image/resources, ẩn env/command/volumes/metadata tùy ý. Review template đầy đủ qua kênh quản trị an toàn nếu cần.

Watchdog đợi 180s. Rollback cần approval riêng, cùng scope và khớp inverse: scale về replica snapshot; resource patch về giá trị CPU/memory đã có. Nếu forward thêm field trước đó không có, schema hiện chưa biểu diễn xóa field nên rollback bị chặn, không đoán giá trị mặc định. Chưa tự khôi phục manifest tùy ý hoặc restart/undo inverse.

Incident có thể xuất post-mortem Markdown (bản nháp). Liên kết proposal qua `incident_id` cùng cluster/namespace, hoặc chọn incident trong `/clusters` trước khi tạo proposal. Liên kết là do operator chọn, không chứng minh nguyên nhân; báo cáo chỉ xét 200 approval gần nhất, không chứa raw evidence/diagnostics và chưa tự tính MTTR khi thiếu resolved workflow.

## 9. Vận hành và gỡ kết nối

- Backup/restore DB ở database riêng; backup mã hóa ngoài máy, theo retention của bạn. PVC không phải backup.
- Giữ log tiến độ và audit runtime riêng. Ghi rõ image tag/digest, source SHA, ngày, test đã chạy và phạm vi chưa kiểm.
- Muốn thu hồi: bỏ entry/subject trong registry, rollout API/collector/worker, thu hồi RoleBinding/token issuer của đúng cluster. Giữ incident/audit lịch sử theo chính sách, không DELETE audit.
- Không tự xóa namespace, PVC hoặc user khi chỉ muốn ngắt connector.


## Script nghiệm thu lab riêng

`verify_chaos_lab.py` dùng context `kind-aiops-phase2`, namespace duy nhất `aiops-lab`, server localhost và environment dev; từ chối remote/production/scope rộng. Preload image chính thức `python:3.12-alpine` vào node trước chạy. Script tạo sáu Pod nonce có CPU/memory/ephemeral-storage giới hạn, chạy watcher process độc lập với notifications/LLM tắt, ghi incident vào DB lab và cleanup. Không chỉnh script để nhắm production; với cluster mới cần lab/namespace/harness được review riêng.

Eviction dùng giới hạn ephemeral storage của riêng Pod (không node pressure). Kết quả đo lấy mẫu 5s, không phải benchmark MTTR hoặc SLO. Script resource rollback dùng `verify_resource_rollback_lab.py`: các mutation đều qua proposal/approve/sandbox, cuối cùng restore baseline bằng approved revision; không retry mutation unknown.
