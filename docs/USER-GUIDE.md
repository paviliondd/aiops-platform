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
3. Operator có thể yêu cầu RCA khi gateway sẵn sàng. Đọc nguyên nhân, độ tin cậy, cơ sở và JSON hành động. Kiểm evidence trước khi dùng đề xuất.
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

## 8. Watchdog và hoàn tác

1. Sau khi execution forward thành công, theo dõi cửa sổ watchdog 180 giây.
2. Tạo preview inverse chính xác. Dùng revision đích hoặc khôi phục đúng giá trị ban đầu theo loại thao tác.
3. Để người khác duyệt inverse. Mở **Gắn approval hoàn tác vào watchdog** tại approval forward rồi nhập ID và hash inverse.
4. Kiểm kết quả forward, trạng thái watchdog và ID rollback. Đối chiếu workload với preview sau khi thao tác kết thúc.

Watchdog cần inverse còn hạn và khớp forward. Metrics thiếu có thể dẫn đến unknown. Xem [Prometheus và rollback](CONFIGURE-INTEGRATIONS.md#prometheus-ca-và-rollback-temporal).

## 9. GitOps PR

1. Admin cấu hình repo, nhánh đích, target/path allowlist và credential runtime. Target hiện dùng manifest Deployment JSON.
2. Operator mở /gitops, chọn target, nhập Incident ID và số replica. Resource patch có thể dùng API.
3. Tạo proposal và kiểm file, source commit, blob, diff và hash. Để người khác duyệt ở Approvals.
4. Chọn **Tạo GitOps PR**. Review theo quy trình GitHub rồi theo dõi rollout và sync tại công cụ GitOps.
5. Với lỗi hoặc unknown, đối chiếu nhánh, PR và audit trước khi tạo proposal khác.

Danh sách target trống cần kiểm quyền và cấu hình. Repo và token thật trên VPS còn cần nghiệm thu. Xem [cấu hình GitOps](CONFIGURE-INTEGRATIONS.md).

## 10. Runbook Memory

1. Mở /runbooks, nhập Incident ID rồi bấm **Tìm runbook**.
2. Kiểm ngữ cảnh, hành động, thống kê kết quả, hạn dùng và nguồn. Gợi ý cần khớp cluster, namespace, workload UID, tín hiệu, image digest và mẫu log.
3. Operator bấm **Tạo preview và approval mới**. Kiểm diff mới và theo quy trình hot-fix.
4. Để lưu, Admin chọn source execution có incident, hot-fix thành công và watchdog healthy. Chọn hạn 1–90 ngày rồi tạo yêu cầu phê duyệt.
5. Sau khi người có thẩm quyền duyệt, Admin bấm **Thực hiện quản lý runbook đã duyệt**.
6. Với record có sẵn, dùng **Đọc record theo ID**. Chọn thay thế, gia hạn, tắt hoặc xóa rồi tiếp tục qua approval.

Nếu thiếu gợi ý, kiểm owner, digest, scope, hạn dùng và nguồn. Feedback đến từ execution và watchdog. Xem [pgvector và quản lý runbook](CONFIGURE-INTEGRATIONS.md#runbook-memory--pgvector).

## 11. Alerts và on-call

1. Admin mở /alerts để xem kênh và tổng delivery theo trạng thái.
2. Đối chiếu Audit theo Incident ID. Pending đang chờ, sending đã claim, sent được provider chấp nhận, failed thất bại, unknown chưa xác định kết quả, canceled đã hủy.
3. Khi đổi chat hoặc kênh, cập nhật destination revision. Với unknown, kiểm provider và audit trước khi can thiệp.
4. Kiểm Telegram qua incident mới được bố trí cho nghiệm thu. VPS đã bật Telegram và outbox. Lịch trực, acknowledge, escalation và thoại là phần tiếp theo.

Xem [cấu hình thông báo và retry](CONFIGURE-INTEGRATIONS.md#durable-notification-outbox--checkpoint-tiếp-nối).

## 12. FinOps CSV cục bộ

1. Mở /finops rồi chọn **CSV cục bộ** nếu thấy nút chọn nguồn.
2. Chuẩn hóa CSV UTF-8 với header bên dưới. Các dòng minh họa cho phép thử độc lập tính năng.

```csv
date,account,region,service,team,amount,currency
2026-09-01,demo,ap-southeast-1,Compute,ops,10.00,USD
2026-10-01,demo,ap-southeast-1,Compute,ops,12.50,USD
```

3. Chọn file tối đa 2 MB và 10.000 dòng. Mỗi record trên một dòng. Ngày theo YYYY-MM-DD. Amount có tối đa sáu chữ số lẻ, có thể âm cho credit hoặc refund. Dùng cùng cost basis trong một file.
4. Chọn kỳ hiện tại, kỳ so sánh, currency, account, region và team. Hai kỳ phải khác nhau.
5. Đọc tổng, delta, waterfall và phân bổ. Ví dụ trên tăng 2,50 USD, tương đương 25%.
6. Dùng **Export phân tích** để lưu JSON tổng hợp. Tải lại trang để xóa dữ liệu phiên phân tích.

CSV được xử lý trong bộ nhớ trình duyệt. Nếu kỳ thiếu dòng phù hợp, chi phí kỳ đó hiện chưa biết. Baseline bằng 0 hoặc âm khiến tỷ lệ không xác định. Đối chiếu độ đầy đủ và dòng trùng với hóa đơn nguồn trước khi báo cáo.

## 13. FinOps AWS Billing View

1. Admin chuẩn bị Billing View, role đọc, workload identity và OIDC subject cho từng scope.
2. Sau khi triển khai API và Web, mở **FinOps → AWS Billing View**. Chọn scope và hai tháng liền kề đã kết thúc.
3. Viewer bấm **Đọc snapshot**. Nếu chưa có snapshot còn hạn, Admin được cấp scope bấm **Làm mới từ AWS**.
4. Đọc timestamp thu thập, currency, cost basis, tổng từng tháng và bảng dịch vụ. Cờ ước tính lấy từ AWS. Xuất JSON để đối chiếu.
5. Với 429, kiểm quota UTC và audit. Với lỗi identity, kiểm token mount, issuer, audience, subject và trust policy. Nếu thiếu trang phản hồi, kiểm kích thước scope.

Tính năng mặc định tắt và cần nghiệm thu account thật. Yêu cầu làm mới có thể phát sinh phí khi gọi Cost Explorer. Xem [hướng dẫn cấu hình và kiểm tra AWS](CONNECT-AWS-FINOPS.md).

## 14. Secret scrubber

1. Mở /tools, nhập đoạn log hoặc manifest đã loại bớt dữ liệu nhạy cảm.
2. Bấm **Lọc bí mật** và xem văn bản kết quả cùng thống kê loại khớp.
3. Rà phần còn lại trước khi đưa vào ticket, incident hoặc prompt. Nếu bí mật đã lộ, xử lý theo quy trình xoay credential của hệ thống nguồn.

Scrubber nhận diện các mẫu được hỗ trợ. Cần kiểm thủ công các định dạng nội bộ và dữ liệu cá nhân đặc thù.

## 15. AI Gateway và usage

1. Mở /llm, xem provider, tình trạng key và ngân sách.
2. Sau khi Admin cấu hình key qua Secret runtime, Operator thử prompt ngắn trên dữ liệu lab đã lọc.
3. Kiểm provider, usage và lỗi giới hạn. Thử RCA trên incident lab để xác minh schema hành động, namespace và chất lượng giải thích.
4. Khi đổi model hoặc provider, kiểm lại chi phí, JSON output, timeout và phạm vi dữ liệu gửi đi.

VPS cần provider và key để chạy thật. Xem [tích hợp LLM](CONFIGURE-INTEGRATIONS.md).

## 16. Audit và đối soát

1. Mở /audit, xem bản ghi mới nhất hoặc bấm **Tải thêm**.
2. Đối chiếu actor, action, target, timestamp, execution ID và hash.
3. Bấm kiểm tra toàn vẹn chuỗi hash. Nếu có sai khác, giữ bằng chứng và kiểm DB, backup và deployment trước khi vận hành lại.
4. Ghép proposal, approval, dispatch, execution, watchdog và delivery bằng ID khi điều tra.

Xem [triển khai và backup VPS](DEPLOY-VPS-MINIKUBE.md).

## 17. Preview và chức năng đang phát triển

/workspace là trang tham chiếu trải nghiệm. Khi vận hành, dùng Now, Explorer, Incidents và FinOps với phạm vi thật. Chat điều tra, AWS inventory và topology, cost drivers từ change evidence, forecast, savings, ChatOps IaC và cloud apply có tiêu chí riêng trong checklist.

## 18. Tài liệu quản trị

| Việc | Tài liệu |
|---|---|
| Cài VPS, rollout, backup, rollback | [VPS Minikube](DEPLOY-VPS-MINIKUBE.md), [phiên bản VPS](REPORT-VPS-DEPLOYMENT.md) |
| Kết nối hoặc đổi quyền cluster | [Cluster mới](CONNECT-NEW-K8S-CLUSTER.md), [vận hành Kubernetes](CLUSTER-OPERATIONS.md) |
| Cấu hình LLM, GitHub, pgvector, Prometheus, Telegram hoặc SMTP | [Tích hợp](CONFIGURE-INTEGRATIONS.md) |
| Chuẩn bị Billing View và workload identity | [AWS FinOps](CONNECT-AWS-FINOPS.md) |
| Khôi phục SSO | [Phục hồi truy cập](RECOVER-ACCESS.md) |
| Tiến độ và bằng chứng | [Checklist](CHECKLIST.md), [log tiến độ](PROGRESS-LOG.md), [lộ trình dashboard](PRODUCT-CAPABILITIES.md) |


## 19. Terraform, CloudFormation, Đám mây và Báo cáo Audit

1. Mở **Cloud → Terraform (`/iac`)** để sử dụng **Trình Sinh Mã Tự Động Terraform (HCL) & AWS CloudFormation (YAML/JSON)** hoặc chọn mẫu từ Catalog:
   - Chọn **Công cụ IaC (Engine)**: **Terraform (HCL - Multi-Cloud)** (hỗ trợ AWS, Azure, GCP) hoặc **AWS CloudFormation (YAML/JSON)**.
   - Nhập yêu cầu hạ tầng bằng ngôn ngữ tự nhiên (ví dụ: *"Tạo stack payment-prod CIDR 10.60.0.0/16 tại ap-southeast-1 gồm VPC riêng, EC2 t3.medium, RDS PostgreSQL Multi-AZ và S3 bucket lưu trữ"*) rồi bấm **Tự động sinh Terraform HCL** hoặc **Tự động sinh CloudFormation YAML**.
   - Hệ thống sẽ tự động sinh toàn bộ các tệp cấu hình (`main.tf`, `variables.tf`, `outputs.tf`, `terraform.tfvars.json`, `manifest.yaml`, `scoped-iam-role.json` đối với Terraform; hoặc `template.yaml`, `parameters.json`, `manifest.yaml`, `scoped-iam-role.json` đối với CloudFormation), hiển thị trực tiếp trên **Monaco Editor**, chạy quét bảo mật **Checkov / cfn-nag + OPA**, dự phóng chi phí **Infracost ($/tháng)** và cho phép tải gói `.zip` sau khi máy chủ kiểm định lại toàn bộ nội dung tệp.
2. Ngoài tính năng tự động sinh mã, Operator vẫn có thể chọn mẫu chuẩn từ Catalog (`private-network`, `vpc-app-db`) và dùng:
   - **Tạo Scoped IAM Role (Least-Privilege)**: Sinh chính sách IAM/RBAC riêng theo từng template và scope, đảm bảo không có ký tự `*`.
   - **Dự phóng Chi phí (Infracost) & Quét Bảo mật**: Hiển thị chi phí USD/tháng, kiểm tra hạn mức ngân sách OPA và chạy vòng lặp tự sửa 3–5 vòng với Checkov + OPA.
3. Mở **Decisions (`/decisions`)** để xem bảng tổng hợp toàn bộ quyết định vận hành (kết quả phân tích RCA của AI, hàng đợi phê duyệt đang mở, lịch sử thực thi và Runbook Memory).
4. Trong **Incidents (`/incidents`)**, ngoài nút phân tích RCA (`RCAGraphAgent`), người dùng có thể đặt câu hỏi trực tiếp tại mục **Hỏi đáp điều tra sự cố (Read-Only)**; câu trả lời luôn đính kèm các trường bằng chứng được trích dẫn (`cited_evidence`).
5. Trong **FinOps (`/finops`)**, sau khi tải CSV hoặc đọc snapshot AWS Billing View, bấm **Phân tích nguyên nhân biến động (AI)** để trợ lý FinOps chỉ đọc giải thích các dịch vụ làm tăng/giảm chi phí với kiểm tra đối soát toán học (`total - previous == delta`).
6. Trong **Audit (`/audit`)**, Approver hoặc Admin có thể lọc theo người thực hiện, hành động và mốc giờ địa phương, bấm **Tải JSON** (tối đa 200 bản ghi) hoặc **Kiểm tra chuỗi hash** để xác minh tính toàn vẹn toàn bộ nhật ký. Xem thêm chi tiết tại [HANDOVER-AND-DEPLOYMENT-GUIDE.md](HANDOVER-AND-DEPLOYMENT-GUIDE.md).
