# Đối chiếu Versus Incident và hướng AIOps dùng cá nhân

Ngày 07/11/2026. Repo được đọc tại commit `6bcc26df908d7cddcefe25007e3ce307e3a14f4c`:
https://github.com/VersusControl/versus-incident/tree/6bcc26df908d7cddcefe25007e3ce307e3a14f4c . Đây là review kiến trúc/tính năng chọn lọc, không phải security audit hoặc chứng nhận chất lượng. Không chạy code hay cài dependency của repo tham chiếu; clone nằm trong `.local/reference/` ignored. Không copy source, asset hoặc giao diện của repo.

## 1. Điều chỉnh mục tiêu sản phẩm

AIOps là bàn điều khiển DevOps/SRE self-hosted dùng cá nhân cho một hoặc vài cluster. Ưu tiên: biết đang lỗi gì, xem bằng chứng, xác định tài nguyên liên quan, biết các revision còn giữ lại, đề xuất thay đổi an toàn và xác minh kết quả. Không thêm billing, subscription, customer onboarding, tenant management hoặc nhiều kênh on-call mặc định.

Dùng cá nhân không đồng nghĩa giảm guardrail. Quy tắc hiện hành vẫn yêu cầu người tạo khác người duyệt và hai người duyệt production. Điều này có nghĩa một cá nhân duy nhất không thể tự thực thi toàn bộ quy trình production theo chính sách hiện tại. Phiên này không tạo chế độ bypass/self-approve. Chế độ read-only Explorer/log/incident vẫn hữu ích với một tài khoản được cấp quyền.

## 2. Những phần đã đọc

- README và ROADMAP: phạm vi detection, investigation, webhook, on-call, storage và UI được dự án mô tả. Không coi mọi mục trong roadmap/docs là tính năng đã tự chạy kiểm chứng.
- `pkg/controllers/kubernetes_resource_detail.go`: query validation, bounded workload log stream và resource detail controller.
- `ui/src/pages/kubernetes-resource-detail/Relations.tsx`: cách trình bày quan hệ và tình trạng thiếu quyền/dữ liệu.
- `pkg/servicetopology/manager.go`: bounded graph, availability/partial coverage, phân biệt dữ liệu static/provider.
- `src/agent/tools/recent-changes.md`: kết hợp Kubernetes changes và Git history trong điều tra chỉ đọc; tương quan không phải bằng chứng đủ để kết luận nguyên nhân.
- `pkg/controllers/chat_admin.go`: chat service factory, streaming và audit; đọc chọn lọc, chưa audit toàn bộ tool execution.
- `pkg/agent/shadow.go`, các test/nguồn detection: training/shadow/detect, sample bounds và pattern catalog.
- LICENSE: repo có MIT license. Phiên này chỉ tham khảo ý tưởng, không nhập code/ảnh vào dự án.

Links cố định theo commit được dùng để tái kiểm tra, tránh đánh giá theo tên project hoặc số sao.

## 3. Quyết định theo tính năng

| Tính năng tham khảo | Quyết định cho cá nhân | Trạng thái trong AIOps |
|---|---|---|
| Workload resource explorer | Làm ngay, không dùng LLM cho dữ kiện sẵn có | **Đã thêm** `/explorer` với Deployment/StatefulSet/DaemonSet |
| Resource relationships | Dùng owner UID/controller, không cần graph database | **Đã thêm** workload → ReplicaSet → Pod; có bounds/partial coverage |
| Recent changes | Bắt đầu từ ReplicaSet revisions, phân biệt snapshot với change audit | **Đã thêm** Deployment revision snapshot; chưa có Git/K8s watch change index |
| GitOps/Helm context | Marker giúp nhận diện quản lý; không đọc release Secret | **Đã thêm** markers trong Explorer; chưa có Argo sync/Helm release history |
| Explicit missing data | Không đổi thiếu quyền/stale thành healthy/0 | **Đã thêm** coverage per kind và controller state unknown/progressing |
| Incident history/search/lifecycle | Nên làm sau Explorer; gộp và theo dõi qua restart/redeploy | Hiện có incident list/dedup; search/status/timeline đầy đủ còn backlog |
| Training → shadow → detect | Hữu ích cho phát hiện mẫu log mới; không thay detector lỗi K8s đã biết | Chưa triển khai; cần baseline/eval và giới hạn lưu trữ trước |
| Read-only investigation chat | Một agent có tool allowlist, evidence refs, token/call budgets | Chưa triển khai chat; hiện có RCA JSON một lượt |
| Related logs + recent Git changes | Đáng làm, chỉ đọc repo đã cấu hình, giới hạn cửa sổ | Log hiện tại/previous có; Git integration chưa có |
| Runbook search | Dùng Markdown/approved runbook trước khi mở pgvector rộng | Chưa triển khai; việc lưu/publish vẫn qua approval |
| Webhook Alertmanager/Grafana | Hợp lý hơn tự xây mọi detector; phải auth/signature/replay/rate limit | Chưa triển khai |
| Notification | Một adapter tùy chọn, ưu tiên Telegram hoặc email nếu người dùng chọn | Không gửi thông báo/không kết nối tài khoản trong phiên này |
| Team/on-call escalation | Không cần ở bản cá nhân mặc định | Không triển khai mới |
| Multi-tenant/billing/SaaS portal | Không phù hợp mục tiêu hiện tại | Không bổ sung |
| Full cloud topology/APM/traces | Chỉ thêm khi có nhu cầu thực; không dùng dữ liệu mẫu để coi là đã có | Backlog |

## 4. Phần đã nâng cấp trong phiên này

### Kubernetes Explorer

`GET /api/clusters/{id}/workloads?namespace=...` đọc ba workload kind được allowlist, trả projection nhỏ: desired/ready, generation/observedGeneration, container image/resources, GitOps/Helm markers và coverage. Không trả env, command, annotation tùy ý, kubeconfig hoặc token. Không cấp thêm quyền K8s so với Role reader hiện có.

`GET /api/clusters/{id}/investigate?namespace=...&kind=Deployment&name=...` đọc workload, ReplicaSets và Pods trong namespace được cấp quyền, nối bằng controller owner UID. Workload còn giữ UID cụ thể; tên trùng hoặc label giống nhau không đủ để nối quan hệ. Đối tượng sai namespace bị loại khỏi collection; response target sai tên/namespace bị từ chối.

Giới hạn: tối đa 10 trang × 100 item mỗi collection; response HTTP 1 MB; graph 200 nodes, revisions 50. Có omitted counts; không giữ edge trỏ tới node đã bỏ. Việc một kind bị deny vẫn hiển thị coverage partial thay vì báo namespace khỏe.

### Timeline và marker

Revision được lấy từ ReplicaSet annotation chuẩn và thời gian tạo. Đây không phải audit mọi edit/scale, không phải commit Git, không suy luận “revision mới là nguyên nhân incident”. StatefulSet/DaemonSet history được ghi rõ chưa hỗ trợ, không trả danh sách rỗng như một lịch sử hoàn chỉnh. Marker ArgoCD/Flux/Helm không chứng minh tình trạng sync hoặc Helm version.

### UX cá nhân

Trang Explorer gồm chọn cluster/namespace, tìm workload/image, lọc kind, count theo dữ liệu quan sát, detail Overview/Relationships/Revisions, requests/limits và timestamp. Không dựng biểu đồ utilization giả từ requests/limits. Không gọi AI và không có nút ghi trong Explorer. Navigation đưa Explorer lên chính, giữ Incidents & logs/Approvals/Audit; trang preview vẫn tồn tại tại URL cũ nhưng không đứng trong luồng chính.

## 5. Giữ kiến trúc vừa đủ

Giữ FastAPI/Next.js/Postgres/OPA và auth hiện tại, không rewrite sang Go hoặc nhập engine của dự án khác. Không thêm graph DB, vector DB khác, agent framework hoặc microservice chỉ để có tên tính năng tương tự.

Chạy read-only có thể không khởi động Temporal UI/Vault dev hoặc execution worker; chưa cần xóa service/config gốc. API readiness vẫn cần Postgres, Redis, OPA và SSO cần Keycloak. Khi cần mutation thì bật Temporal + worker + sandbox. Không thay đổi `/ready` thành success để che dependency chưa chạy.

Trước khi tự rút bớt service bắt buộc, cần một thay đổi kiến trúc riêng có kiểm thử; không quảng bá đây là binary một container hoặc zero-setup.

## 6. Thứ tự tiếp theo

1. Hoàn thiện các DoD GĐ2 còn thiếu (restart/undo, rollback, metrics/chaos), tránh nợ nền bị che bởi giao diện.
2. Incident lifecycle/search/timeline, liên kết incident với owner workload và revision tại thời điểm xảy ra; giữ original evidence bất biến.
3. Webhook có xác thực từ monitoring sẵn có; thêm một kênh thông báo tùy chọn sau khi người dùng chỉ định đích.
4. Điều tra chat chỉ đọc với 3–5 tool calls, bounded context, cached evidence và tổng ngân sách/incident. Không dùng agent swarm mặc định.
5. Shadow detection/log patterns dựa trên log đã scrub, retention/cap rõ ràng; benchmark trước khi detect thật. Novelty không mặc nhiên bằng incident severity cao.
6. Git history/GitOps PR và runbooks được duyệt. Không cho agent tự chạy shell hoặc sửa trực tiếp theo log.

Model routing còn theo roadmap hiện hành. Phiên này không phát sinh API LLM hoặc phí model. Các facts Explorer/relations/revisions nên luôn deterministic; chỉ gọi model khi cần giải thích/correlation có đủ evidence.

## 7. Xác minh

Kết quả kiểm thử phiên này được ghi ở `docs/validation/versus-personal/`. Mốc GĐ1–2 trước đó giữ nguyên tính lịch sử; không ghi đè số test cũ. Không tuyên bố parity với Versus, không coi repo tham chiếu đã được security audit, và không đánh dấu toàn bộ GĐ2 hoàn thành.

## 8. Lệnh chạy cá nhân

- `make personal-up`: build/chạy Postgres, Redis, OPA, Keycloak, API, Web. Không tự khởi động Vault/Temporal UI/execution worker. Registry vẫn phải cấu hình phía server, không tự lấy kubeconfig của máy.
- `make personal-status`: xem container hiện có.
- `make personal-execution-up`: bật Temporal khi cần, không tự cấp quyền hoặc khởi chạy mutation. Worker, sandbox và credential vẫn cần cấu hình theo `CLUSTER-OPERATIONS.md`.

Các lệnh này không tự dừng service đang chạy từ trước. Với lab hiện tại, API/web host đang dùng port 8000/3000; không chạy chồng `personal-up` vào cùng port. Hướng dẫn này là lựa chọn cách khởi động, không phải một lần triển khai mới hoặc claim đã giảm tài nguyên đo được.

## Kết quả cuối phiên

- Postgres: **494 passed, 14 skipped**. Memory: **424 passed, 84 skipped**. Guardrails mới: scope/namespace, controller UID, pagination/oversize, projection không secret, thiếu dữ liệu và graph bounds.
- Web production build/TypeScript đạt; build trong `.next-validation` riêng để không ghi đè `.next` của dev server đang chạy.
- Kubernetes thật: namespace lab có 1 workload, quan hệ Deployment → ReplicaSet → 2 Pods, 1 revision được giữ lại. Không tạo thêm mutation để làm đẹp lịch sử.
- Browser thật: SSO → Explorer → chọn namespace → inventory → Overview/Relationships/Revisions → tìm kiếm không có kết quả. Kiểm ở viewport hẹp hiện có; chưa full accessibility audit.
- `make -n personal-up personal-execution-up` và `docker compose config -q` đạt. Chưa khởi chạy thêm stack container trên các port API/web host đang dùng.
- Không gọi LLM, không gửi notification, không chạy repo tham chiếu và không thay đổi quyền triển khai.

Bằng chứng: [summary](validation/versus-personal/summary.json), [Postgres tests](validation/versus-personal/pytest-postgres.log), [memory tests](validation/versus-personal/pytest-memory.log), [web build](validation/versus-personal/web-build.log), [live cluster](validation/versus-personal/explorer-live.json).

![Explorer ownership trên dữ liệu thật](images/explorer-relationships.png)
