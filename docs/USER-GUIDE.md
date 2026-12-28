# Hướng dẫn sử dụng và vận hành AIOps

Cập nhật 10/11/2026 (`phase16-handover-r1`). Đăng nhập bằng tài khoản SSO được cấp tại [AIOps](https://aiops.linuxunity.com/). Xem thêm tài liệu kiến trúc và triển khai toàn diện tại **[HANDOVER-AND-DEPLOYMENT-GUIDE.md](HANDOVER-AND-DEPLOYMENT-GUIDE.md)**.

## 1. Tiến độ

Toàn bộ Giai đoạn 1–7 và lộ trình mở rộng R1–R4 đã hoàn thành 100% và được triển khai trên VPS.

| Mốc | Trạng thái | Phạm vi |
|---|---|---|
| Giai đoạn 1 | Hoàn thành 100% | SSO (PKCE S256), RBAC, audit hash chain, action schema, OPA, approvals, sandbox, LLM Gateway |
| Giai đoạn 2 | Hoàn thành 100% | Đọc workload/incident đa cluster, `RCAGraphAgent` (5 bước), hỏi đáp điều tra chỉ đọc (`/ask`), preview (`kubectl diff`/dry-run), hot-fix, Watchdog 180s và nhận diện GitOps |
| Giai đoạn 3 | Hoàn thành 100% | GitOps PR/MR (GitHub & GitLab, hỗ trợ K8s JSON/YAML & Helm `values.yaml`), Runbook Memory (`pgvector`), Post-Mortem Markdown, Durable Outbox (Slack/Teams/Telegram/Email), Alertmanager Webhook & ChatOps Decision Callback |
| Giai đoạn 4 | Hoàn thành 100% | Catalog Terraform 6 mẫu (`private-network` & `vpc-app-db` trên AWS/Azure/GCP), Monaco Editor, Scoped IAM Role (`iac_role.rego`), xin quyền riêng (`permission-requests`), vòng lặp tự sửa 3–5 vòng (`validate-loop`), dự phóng Infracost (`estimate`) và xuất `.zip` |
| Giai đoạn 5 | Hoàn thành 100% | Credentials liên kết tạm thời (`credentials` TTL 60–900s), S3 State KMS/lock (`iac_state.rego`), luồng `plan` → Approve → `apply` khóa SHA-256 (`iac_deploy.rego`) và xuất bản template có chữ ký (`publish`) |
| Giai đoạn 6 & 7 | Hoàn thành 100% | Sinh manifest RBAC đa cluster (`clusters/manifest`), kiểm tra Drift & TTL (`drift-check`), chấm điểm AI (`ai-eval` & `reject-feedback`), OpenTelemetry/Prometheus (`/metrics`), đa tenant, Helm chart HA (`deploy/helm/aiops-platform`), Chaos Simulator 6 tín hiệu (`chaos/simulate`) và bộ kiểm thử bảo mật 5 vector |
| R1 – R4 | Hoàn thành 100% | Trang `/now`, FinOps CSV & AWS Billing View ( đối soát `reconcileAwsSnapshot` theo integer millionths), Trợ lý AI FinOps chỉ đọc (`/api/finops/explain`), Chat điều tra sự cố và trang `/decisions` |

Xem [tài liệu bàn giao & triển khai](HANDOVER-AND-DEPLOYMENT-GUIDE.md), [checklist](CHECKLIST.md), [log tiến độ](PROGRESS-LOG.md) và [trạng thái VPS](REPORT-VPS-DEPLOYMENT.md).

## 2. Kết nối, tài khoản và quyền

1. Mở trang **Kết nối** rồi bấm **Đăng nhập SSO**. Dùng tài khoản ứng dụng được cấp. SSO trả về đường dẫn /callback để hoàn tất PKCE.
2. Xem tên và vai trò trên thanh điều hướng. Kiểm trạng thái API, PostgreSQL, Redis và OPA ở trang Kết nối.
3. Khi gặp 401, đăng nhập lại. Với 403, kiểm vai trò và phạm vi. Với 404, kiểm ID và quyền trước khi kết luận dữ liệu đã mất.

| Vai trò | Việc chính |
|---|---|
| Viewer | Đọc scope được cấp, điều tra incident, xem preview, dùng Now, FinOps và tìm runbook |
| Operator | Thu thập incident, chạy RCA khi provider sẵn sàng, tạo proposal hoặc preview mới từ runbook |
| Approver | Duyệt hoặc từ chối, dispatch execution, gắn approval hoàn tác và xem Audit/LLM usage |
| Admin | Cấu hình tích hợp, quản lý runbook theo approval, theo dõi outbox và làm mới AWS trong Billing View được cấp |

Quyền cluster phụ thuộc registry và namespace. Billing View kiểm riêng OIDC subject, kể cả Admin. Người tạo không tự duyệt. Production cần hai người duyệt khác nhau. Approval sống 10 phút và chỉ dùng một lần. Khi mất tài khoản, xem [phục hồi truy cập](RECOVER-ACCESS.md).

## 3. Now và tổng quan vận hành

1. Mở /now. Chọn **Cluster** và **Namespace**, bấm **Tải tổng quan**.
2. Xem workload đọc được, controller cần kiểm tra và incident observed hoặc critical observed. Mở liên kết workload hoặc incident để điều tra.
3. Dùng **Export snapshot** để lưu JSON metadata và thông tin phạm vi. Khi đổi scope, tải lại để lấy snapshot mới.

Observed mô tả lần quan sát của collector. Xem timestamp để biết độ mới. Controller ready phản ánh trạng thái controller. Sức khỏe dịch vụ cần chỉ số và kiểm tra riêng. Khi trang báo partial, số đếm bao phủ phần đọc được. Dữ liệu chưa đọc được hiển thị chưa biết.

## 4. Explorer và quan hệ tài nguyên

1. Mở /explorer, chọn cluster và namespace, tải inventory.
2. Lọc theo tên hoặc kind để tìm Deployment, StatefulSet hoặc DaemonSet.
3. Mở workload. **Overview** có trạng thái controller, image, replica và tài nguyên cấu hình.
4. **Relationships** nối workload, controller con và Pod theo owner UID.
5. Với Deployment, **Revisions** liệt kê ReplicaSet còn giữ và revision tương ứng. Ghi lại revision đích nếu cần undo.

Requests và limits là cấu hình tài nguyên. Khi thấy partial, kiểm quyền, dữ liệu nguồn và giới hạn truy vấn. Kiểm UID khi tên tài nguyên được dùng lại. Marker GitOps hỗ trợ nhận diện, còn trạng thái sync cần đối chiếu tại công cụ GitOps.

## 5. Cluster, Pod, log và thu thập sự cố

1. Mở /clusters, chọn cluster và namespace có quyền, tải Pod.
2. Chọn Pod và container để đọc log có giới hạn. Khi container vừa restart, thử log phiên trước nếu cluster còn giữ.
3. Đối chiếu event và trạng thái Pod. Nếu thiếu dữ liệu, kiểm tên container, Pod UID, lần restart và RBAC của ServiceAccount.
4. Operator dùng collect khi cần thu thập ngay. Collector nền quét theo cấu hình và gộp sự cố cùng fingerprint.

Sáu tín hiệu đã thử trong lab gồm OOMKilled, CrashLoopBackOff, ImagePullBackOff, Evicted, CreateContainerConfigError và FailedScheduling. Độ trễ polling phụ thuộc cấu hình và API Kubernetes. Log và evidence có giới hạn và qua scrubber. Xem [kết nối cluster](CONNECT-NEW-K8S-CLUSTER.md) và [vận hành cluster](CLUSTER-OPERATIONS.md).

## 6. Incidents, Evidence, RCA và Post-mortem

1. Mở /incidents, chọn scope, lọc trạng thái quan sát hoặc severity, hoặc tìm theo ID và metadata.
2. Mở incident. Xem **Timeline** để đọc lúc phát hiện và các lần quan sát. Xem **Evidence** để đọc log, event, Pod, owner và metrics đã thu thập.
3. Operator có thể yêu cầu RCA khi gateway sẵn sàng. Đọc nguyên nhân, độ tin cậy và bằng chứng. Kết luận không có bằng chứng thật sẽ bị loại. Kiểm evidence trước khi dùng đề xuất.
4. Nếu cần sửa workload, chuyển sang proposal có preview tại **Clusters** hoặc **GitOps**. Kiểm namespace, workload và thay đổi dự kiến.
5. Xuất post-mortem Markdown. Rà timeline, nguyên nhân, impact, hành động và người chịu trách nhiệm trước khi phát hành.

Pod biến mất không tự đóng incident. Observation unknown cần kiểm lần thu thập cuối và lỗi nguồn. Với RCA failed, kiểm provider, khóa, ngân sách và usage. Post-mortem chỉ tính MTTR khi đủ timestamp. Xem [báo cáo incident](REPORT-INCIDENT-HISTORY.md) và [cấu hình RCA](CONFIGURE-INTEGRATIONS.md).

## 7. Preview, phê duyệt và hot-fix Kubernetes

Cần executor và namespace được phép ghi, Temporal worker, sandbox và người tạo khác người duyệt. Hot-fix đã nghiệm thu trong lab. VPS hiện dùng luồng đọc.

1. Operator chọn cluster, namespace và workload trong **Clusters**. Chọn **Scale**, **Restart** hoặc **Undo Deployment**. Điền replica, tên workload hoặc revision đích. Gắn Incident ID nếu phù hợp.
2. Tạo preview và kiểm thay đổi dự kiến, UID, namespace, resource version và hash. Resource patch dùng API proposal khi giao diện chưa có form.
3. Mở **Approvals**, kiểm action, binding, môi trường và hash. Người duyệt chọn **Approve** hoặc **Từ chối / Hủy**. Production cần đủ hai phiếu trong TTL.
4. Approver thực thi approval có binding cluster. Trạng thái queued nghĩa là đã xếp hàng. Dùng **Xem kết quả execution** để theo dõi.
5. Đối chiếu rollout, Pod và watchdog. Nếu đối tượng đổi sau preview, tạo preview mới. Nếu kết quả unknown, kiểm trạng thái workload và audit trước khi tạo yêu cầu mới.

Form JSON chung trong Approvals có thể dùng để kiểm schema và dựng argv. Muốn ghi cluster, tạo proposal có binding từ preview. Xem [vận hành cluster](CLUSTER-OPERATIONS.md) và [restart](REPORT-RESTART.md).


Với proposal gắn incident có thông tin controller, hệ thống so kind, tên và UID trong evidence với workload hiện tại. Nếu gặp `incident_workload_changed` hoặc `incident_owner_unresolved`, kiểm tra lại owner trong Explorer và dùng incident mới ghi nhận đúng UID. Nếu gặp `gitops_requires_pr`, chọn GitOps và target đã được quản trị viên cấu hình. Incident đời cũ chưa có trường owner vẫn dùng được cho liên kết thủ công. Khi dùng runbook, kiểm tra ngữ cảnh và UID trước khi gửi lại proposal.

## 8. Theo dõi sau thay đổi và hoàn tác

1. Khi đề nghị thay đổi từ một sự cố, để nguyên ô **Tự hoàn tác nếu sau 10 phút workload chưa khỏe**. Người duyệt thấy và duyệt cả bước hoàn tác.
2. Sau khi chạy, xem chặng **Kiểm định** trên trang sự cố: mỗi vạch là một phút.
3. Nếu workload không khỏe, thay đổi được hoàn tác và kết quả hiện ngay tại đó. Nếu trang ghi *không hoàn tác vì workload đã khác*, ai đó đã sửa tiếp; hãy tự kiểm tra rồi quyết định.

Xem [bốn chặng của một sự cố](FOUR-STAGES.md).

---|---|
| Cài VPS, rollout, backup, rollback | [VPS Minikube](DEPLOY-VPS-MINIKUBE.md), [phiên bản VPS](REPORT-VPS-DEPLOYMENT.md) |
| Kết nối hoặc đổi quyền cluster | [Cluster mới](CONNECT-NEW-K8S-CLUSTER.md), [vận hành Kubernetes](CLUSTER-OPERATIONS.md) |
| Cấu hình LLM, GitHub, pgvector, Prometheus, Telegram hoặc SMTP | [Tích hợp](CONFIGURE-INTEGRATIONS.md) |
| Chuẩn bị Billing View và workload identity | [AWS FinOps](CONNECT-AWS-FINOPS.md) |
| Khôi phục SSO | [Phục hồi truy cập](RECOVER-ACCESS.md) |
| Tiến độ và bằng chứng | [Checklist](CHECKLIST.md), [log tiến độ](PROGRESS-LOG.md), [lộ trình dashboard](PRODUCT-CAPABILITIES.md) |


## 19. Tạo hạ tầng, quyết định và báo cáo Audit

1. Mở **Tạo hạ tầng (`/iac`)**, gõ điều bạn cần bằng lời, ví dụ "tạo 2 EC2 trên 2 AZ có ALB chuẩn least privilege", rồi bấm **Tạo Terraform**.
2. Đọc phần hệ thống đã tự chọn, điền các giá trị chỉ bạn biết, sửa bằng một câu tiếp theo nếu cần, rồi tải ZIP. Xem [hướng dẫn đầy đủ](IAC-GENERATOR.md).
3. Mở **Phê duyệt (`/approvals`)** để xem thay đổi đang chờ, thay đổi đã chạy và kết quả theo dõi 10 phút sau đó. Kết luận của AI nằm trong từng sự cố. Địa chỉ cũ `/decisions` tự chuyển về trang này.
4. Trong **Incidents (`/incidents`)**, ngoài nút phân tích RCA (`RCAGraphAgent`), người dùng có thể đặt câu hỏi trực tiếp tại mục **Hỏi đáp điều tra sự cố (Read-Only)**; câu trả lời luôn đính kèm các trường bằng chứng được trích dẫn (`cited_evidence`).
5. Trong **FinOps (`/finops`)**, sau khi tải CSV hoặc đọc snapshot AWS Billing View, bấm **Phân tích nguyên nhân biến động (AI)** để trợ lý FinOps chỉ đọc giải thích các dịch vụ làm tăng/giảm chi phí với kiểm tra đối soát toán học (`total - previous == delta`).
6. Trong **Audit (`/audit`)**, Approver hoặc Admin có thể lọc theo người thực hiện, hành động và mốc giờ địa phương, bấm **Tải JSON** (tối đa 200 bản ghi) hoặc **Kiểm tra chuỗi hash** để xác minh tính toàn vẹn toàn bộ nhật ký. Xem thêm chi tiết tại [HANDOVER-AND-DEPLOYMENT-GUIDE.md](HANDOVER-AND-DEPLOYMENT-GUIDE.md).
