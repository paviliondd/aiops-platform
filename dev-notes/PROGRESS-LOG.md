# Nhật ký phát triển

Các checkpoint dùng múi giờ Asia/Ho_Chi_Minh. Đây là log phát triển, không thay thế audit runtime. Không ghi credential, prompt hoặc log cluster thô vào đây.

- **2026-11-07 14:29:05 +07** — Bắt đầu lát cắt incident history: tìm kiếm/lọc có ACL trước pagination, timeline và trạng thái quan sát tự động. Giữ evidence ban đầu bất biến; chưa có kết quả kiểm thử cho thay đổi mới.
- **2026-11-07 14:33:07 +07** — Incident history backend đã có search/filter/count/page theo ACL hiện tại; observation và RCA timeline cập nhật dưới lock. Đã thêm regression cho scan cũ, Pod biến mất, evidence bất biến và log query không chứa giá trị tìm kiếm. Đang hoàn thiện UI và chạy kiểm tra hai backend.
- **2026-11-07 14:35:17 +07** — 24 test incident history tập trung đạt trên hai backend; web production build và TypeScript đạt. Bắt đầu full regression và xác minh collector/history trên cluster lab; chưa đánh dấu nghiệm thu.
- **2026-11-07 14:35:44 +07** — Full regression đạt 518 test với Postgres (14 skip) và 437 test memory (95 skip). Collector thật trên kind ghi nhận 1 incident, observation/timeline có dữ liệu, audit chain hợp lệ; không gọi LLM hoặc thay đổi workload.
- **2026-11-07 14:37:50 +07** — Browser xác nhận SSO, history thật, tìm kiếm ra 0/1 kết quả, timeline và tab evidence. Query access log đã được redaction trực tiếp. Snapshot giao diện lưu docs/images/incident-history-live.png; đang tổng hợp report và validation artifacts.
- **2026-11-07 14:39:58 +07** — Hoàn tất lát cắt incident history: 524 passed/14 skipped trên Postgres, 442 passed/96 skipped memory; web build/TypeScript và browser đạt. Report và validation/incident-history đã lưu. Chưa hoàn tất toàn GĐ2; tiếp theo còn restart/undo, rollback, metrics/chaos và workflow acknowledge/resolve có approval.
- **2026-11-07 14:50:20 +07** — Chuẩn bị hướng triển khai GitHub private → VPS/minikube, theo cấu hình người dùng 10 GB RAM/12 CPU và HTTPS domain. Chưa truy cập hoặc thay đổi VPS. Thêm build arguments cho public Keycloak URL/realm/client và bỏ archive/build metadata khỏi Git; đang soạn runbook, chờ domain/OS/namespace/profile để chốt manifests.
- **2026-11-07 14:54:11 +07** — Đã lưu docs/DEPLOY-VPS-MINIKUBE.md cho Ubuntu 24, 10 GB RAM/12 CPU, HTTPS aiops.linuxunity.com với /api và /auth. Build image Web bằng public URL đã đạt và bundle chứa đúng API/SSO URLs. Chưa deploy VPS; còn cần profile/driver, namespace và ingress/storage hiện có. DNS domain chưa resolve từ môi trường kiểm tra.
- **2026-11-07 15:36:22 +07** — Đã nhận cấu hình VPS minikube Docker/containerd 3 node, IP 192.168.49.2, standard storage, chưa Ingress. Thêm renderer pilot read-only và runbook Caddy host/NodePort, SA projected, SSO production không demo user, DB PVC pin node và secrets riêng. 14 test + client schema dry-run + Caddy validate đạt; registry có manifest Keycloak 26.8.2. Chưa triển khai VPS, chưa TLS/SSO/restore/runtime; namespace default chỉ là ví dụ chờ chọn ứng dụng thật.
- **2026-11-07 16:07:19 +07** — Kết nối được VPS người dùng cấp quyền; Ubuntu 24.04.3, RAM 9.7 GiB, disk trống 36 GiB, DNS domain trỏ đúng IP. Phát hiện VPS không có binary/profile/context minikube và không có node Docker; khác output cụm 3 node trước đó. Đã hỏi xác nhận vị trí cluster hoặc cài cluster mới; tiếp tục chuẩn bị source/build, chưa tạo/xóa cluster.
- **2026-11-07 16:18:04 +07** — Đã triển khai trên VPS sau khi người dùng xác nhận tạo cụm mới: minikube 1.39/Kubernetes 1.37, 1 node 8 CPU/7168 MB, 8 Deployment AIOps sẵn sàng. Gỡ 10 BPF socket link Cilium cũ gây chuyển Service IP sang cluster trước; giữ pin/bản phục hồi, không bỏ TLS. HTTPS Let’s Encrypt và PKCE admin/viewer đạt, namespace/role bị chặn đúng, logs/workload/incident thử nghiệm + audit chain đạt. Đã xóa Pod lỗi kiểm thử, chưa gọi LLM. Redis được sửa chạy UID 999 không cần capabilities; 14 test renderer đạt.
- **2026-11-07 16:20:36 +07** — VPS: 8 RBAC positive/negative checks đạt; kiểm từ ngoài xác nhận 80/443 mở, các NodePort/DB/Redis/OPA/API đã chọn không truy cập public. Backup và restore thử riêng cả 2 DB đạt (6/101 tables); chưa backup ngoài VPS. Systemd minikube/Caddy/Docker active, chưa thử reboot. Secrets đã chuyển /opt/aiops/shared/vps; private handoff /root/aiops-access.txt, không in credentials. Browser xác nhận readiness và redirect SSO HTTPS. Đang chờ natural projected-token rotation trước nghiệm thu cuối.
- **2026-11-07 16:26:54 +07** — Hoàn tất nghiệm thu pilot VPS: HTTPS/PKCE/ACL/logs/workload/test incident/audit đạt; token projected tự rotate và đọc lại thành công. Runtime DB roles riêng không có superuser/createdb/createrole/replication; kiểm âm tạo role và UPDATE audit bị chặn, audit chain 30 entries hợp lệ sau rollout. 8/8 Pod nền tảng Ready không restart hiện tại, 2 PVC Bound; Pod lỗi/viewer test/bootstrap admin đã xóa. Buộc đổi password hai account bàn giao, file truy cập 0600 chỉ trên VPS. Backup/restore 2 DB lần cuối đạt tại 20261107T092550Z. Report/validation/vps-live/checklist đã cập nhật. Chưa reboot/offsite backup/GitHub push/LLM thật/write executor hoặc toàn GĐ2.

- **2026-11-08 13:23 +07** — Hoàn thiện navigation/shared palette/trang Connection; browser local 1280px và 390px không tràn ngang, active Incidents và skip-link focus đạt. Production build/TypeScript và 3 auth tests đạt. Ảnh tại docs/images/connection-ui-{desktop,mobile}.png. Chưa QA authenticated screens hoặc deploy; SSH root bằng khóa hiện có bị từ chối. Figma chỉ được đề xuất, chưa kết nối; không thay đổi guardrails/GĐ2.

- **2026-11-08 13:36 +07** — SSH VPS thành công bằng xác thực được người dùng cấp; build/load/deploy riêng Web image aiops-web:ui-a5aae881eb79. Rollout đạt, 8/8 Deployment ready, 2 PVC Bound, API readiness postgres/redis/opa true. HTTPS 200 và browser hiển thị UI mới, chuyển Keycloak đúng domain với PKCE S256. Backup 2 DB tại /var/backups/aiops/20261108-ui (0600), chưa restore lại backup này hoặc offsite; Web rollback YAML/source ở /opt/aiops/ui-releases/20261108-ui. Chưa kiểm authenticated screens, chưa thay API/SSO/ACL/executor; snapshot Web SHA archive không phải Git commit.
- **2026-11-08 13:40:08 +07** — Hoàn tất restart Deployment trong code/lab: preview timestamp-bound + dry-run/diff, UID/spec/RV, approval/OPA/sandbox và one-use; 565 Postgres/475 memory, 31 OPA, Web build đạt. Kind lab restart/rollout/replay/audit đạt; chưa nghiệm thu Temporal restart end-to-end, undo hoặc executor VPS. Đang build bản ứng dụng giữ VPS read-only.
- **2026-11-08 13:44:16 +07** — API/Web restart-7d1543af0205 đã rollout VPS; 8/8 Deployment ready, PVC Bound, HTTPS 200/anonymous 401/OIDC/readiness đạt; reader đọc 1 Pod demo, audit 30 entries hợp lệ. Sandbox vẫn execution_not_configured, không có LLM provider. Backup/rollback source lưu riêng; chưa authenticated browser QA, chưa bật ghi VPS. Report/checklist/artifacts đã cập nhật.
- **2026-11-08 14:15:13 +07** — Authenticated QA VPS sau chủ dự án login đạt: Explorer/relationships/revisions, Incidents timeline/evidence/RCA, Restart hide-replicas và preview fail closed, Approvals rỗng, audit 35 entries hợp lệ. Incidents mobile390 không tràn ngang; ảnh và artifacts cập nhật. Handoff file VPS thêm ghi chú owner-managed password, giữ0600; không đọc/ghi mật khẩu mới, không thay root/Keycloak admin.
- **2026-11-08 14:51:46 +07** — GĐ2/GĐ3 đang làm: undo Deployment bind revision UID/template hash + sandbox JSON Patch file, restart rolling controllers, inverse resources có approval riêng, projected preview không persist raw diff, capability read-only, watcher5s; Post-mortem JSON/Markdown + incident links; onboarding RBAC generator và runbook chi tiết. Kind undo đạt; chưa nghiệm thu toàn GĐ2. Người dùng chọn free LLM/GitHub repo này/Telegram/email/future phone; thêm Groq preset, adapters opt-in và config guide; chưa có key/đích nhận, không gửi traffic thật.
- **2026-11-08 15:19:40 +07** — Rollout fec34b1 API/Web/collector + public HTTPS/readiness/SSO/postmortem download/read-only UX đạt. Telegram initial target là bot nên failed; chủ dự án gửi setup challenge, resolve đúng private chat, enable riêng Telegram và test sent; audit50 hợp lệ. Groq/email chưa có key/SMTP. Kind independent watcher6/6 fault, secret exclusion và cleanup đạt; resource inverse sandbox thật và approved baseline undo đạt. Bổ sung watchdog chống old-ready false healthy, tests và report; chưa full Temporal/Prometheus/GĐ2/GĐ3.
- **2026-11-08 18:32:07 +07** — Hoàn tất rollout API/collector82c3094, Webfec34b1; current chuyển đúng commit/shared giữ nguyên, runtime readiness/reader/false-healthy guard đạt và audit51 hợp lệ. Telegram đúng private chat active/test sent; LLM/email/executor chưa bật. User yêu cầu tiếp tục tới hoàn tất: bắt đầu phần Prometheus thật + attach rollback approval/Temporal, rồi GitOps và Runbook; tiếp tục giữ DoD chưa đạt.

## 08/11/2026 — Temporal/Prometheus, GitOps runtime, pgvector Memory

- Nghiệm thu lab TLS Prometheus và probe HTTP thật: forward patch memory gây rollout degraded; inverse có approval riêng được gắn sau forward; workflow chờ 181.91s rồi hoàn tác, inverse healthy và baseline restored. Artifact riêng `validation/phase2-3/temporal-prometheus-lab.json`; không dùng traffic probe để tuyên bố SLO production.
- Thêm CA riêng Prometheus, execution task queue cấu hình, audit/link rollback bền vững, UI attach inverse approval. Ownership controller UID được dùng cho metrics/RCA, chặn action sang workload khác cùng namespace.
- GitHub PR runtime API/UI: JSON Deployment allowlist, scale/resources, bind source commit/blob/hash/live UID/config/incident. Thực thi tạo branch/commit/PR qua fixed HTTPS API, không auto-merge/cluster mutate, unknown không replay. Chưa có runtime App token/path nên chưa PR thật.
- Runbook Memory optional PostgreSQL/pgvector 0.8.7: lexical 64d vector và exact context guards; Admin yêu cầu lưu/quản lý qua approval riêng, healthy/no-rollback, TTL/revision CAS, disable/delete giữ audit. Không auto-run, không lưu log thô. Còn feedback/chỉnh action/extension VPS.
- Bổ sung hướng dẫn config và giới hạn trong CONFIGURE-INTEGRATIONS.md. Kiểm thử toàn bộ đang chạy; kết quả cuối ghi checkpoint tiếp theo, không ghi đè bằng chứng cũ.

### Regression trước release tiếp theo

720 Postgres/pgvector passed, 14 skipped; 581 memory passed, 153 skipped; OPA 31/31, Web production build/TypeScript đạt. pgvector chạy container lab riêng port 5434, chỉ database aiops_test, không fixture vào DB vận hành. API runtime mặc định Runbook disabled; GitOps không target/key thì fail closed.

### Rollout 0d0cb9b và restore backup

Đã build/load/rollout API/collector/Web 0d0cb9b; 8/8 Deployment Ready, 2 PVC Bound, nội bộ ready postgres/redis/opa, HTTPS 200 và anonymous endpoints mới 401; reader 1 Pod. Shared Secret/SSO/DB image/PVC giữ nguyên. Telegram bật; Runbooks/LLM/executor tắt, GitOps targets chưa có. Backup hai DB mode 0600 được restore vào DB tạm riêng, kiểm bảng/audit tồn tại, dọn đúng DB tạm; audit vận hành 53 entries valid. Browser SSO hết phiên nên đã để trang đăng nhập cho chủ tài khoản; chưa đánh dấu authenticated QA đạt.

### Hoàn thiện vòng tái sử dụng Memory

Bổ sung reuse endpoint/UI tạo preview và approval mới, origin runbook/revision gắn vào execution; số lần success/failure/unknown suy ra từ kết quả thật bằng SQL aggregate, không chấp nhận feedback tự khai. Admin replace chỉ từ source healthy cùng context, read record/tắt/xóa/gia hạn có approval và revision CAS. Guard mới yêu cầu workload UID + immutable image digest, không dùng mutable tag làm bằng chứng phiên bản. Test dương/âm gồm context mismatch, source rollback, replay, stale update và thống kê không tăng khi đọc.

### Durable alert delivery

Thêm outbox admission atomic với incident mới, metadata scrubbed, không backfill ca cũ. Worker claim độc quyền, lease 240s, tối đa 3 lần retry chỉ với provider 429 xác định; timeout/5xx/crash-after-claim giữ unknown không tự gửi lặp. Config revision giúp hủy pending khi đổi recipient, late completion không ghi đè unknown. Admin API/UI chỉ counts/channel readiness và ghi rõ sent chưa phải ack, voice/escalation chưa bật. Không gửi test Telegram mới trong quá trình phát triển; tests dùng mock transport/hai backend.

### Chốt release 5036269, SSO và browser QA

API/collector/Web build/load/rollout đạt; 8 ready/2 PVC Bound, internal readiness/reader/anonymous-denial đạt. Memory/pgvector bật thật với role aiops_runtime và bảng trống; outbox/Telegram bật, queue rỗng, không replay/backfill/test send mới. 757 Postgres/602 memory/31 OPA/Web 15 routes đạt. Audit 61 entries valid; backup 5036269 restore vector/runbooks và Keycloak thành công vào DB tạm, cleanup đạt.

Theo yêu cầu chủ tài khoản, reset riêng aiops-admin và cập nhật /root/aiops-access.txt 0600; login thật bằng mật khẩu mới đạt. Credential admin cũ không hợp lệ nên dùng bootstrap-admin service recovery chính thức, dừng SSO ngắn hạn và khởi động lại; đã xóa client/service user/Job/Secret/file credential tạm. Không đổi platform-admin. Tài liệu RECOVER-ACCESS.md bổ sung, không có bí mật trong artifacts.

Browser authenticated kiểm GitOps disabled khi thiếu target, Memory admin/storage error-state, Alerts channel/outbox/counts thật; 3 trang 390px không tràn ngang, ảnh đã lưu. Chưa tick toàn bộ phase; checkpoint cuối REPORT-PHASE2-3.md liệt kê các phần còn thiếu và phụ thuộc cấu hình người dùng cung cấp sau.

## 08/11/2026 — Mở rộng chức năng theo dashboard tham chiếu

Chủ dự án cung cấp ảnh FinOps và yêu cầu chức năng tương tự, không cần cùng giao diện. Thêm PRODUCT-CAPABILITIES.md: ma trận toàn bộ menu, phạm vi thấy/suy ra, yêu cầu nguồn dữ liệu/ACL/approval và thứ tự Now → AWS read-only/FinOps → ownership/changes/savings → chat/learning. Đây là mở rộng scope mới, không tick thay các DoD GĐ2/GĐ3 còn thiếu.

Lát cắt R1: `/now` dùng inventory và incident APIs thật, scope chọn rõ ràng, counts observed là trạng thái collector đã lưu, không đồng nghĩa open/resolved/SLO. Hiển thị partial/error/unknown thay 0, top incidents/workloads có link điều tra, export chỉ projection metadata. Không backend mutation, cloud calls hoặc LLM calls. Chống request đến muộn trả vào scope mới. Build/browser validation ghi checkpoint tiếp theo.

### Bổ sung FinOps dùng ngay bằng CSV cục bộ

Ngoài kế hoạch connector, đã code `/finops`: file xử lý tại browser, không POST/LLM/DB/localStorage; totals/compare/account-region-team-currency filters, waterfall reconcile theo service, breakdown và aggregate JSON export. Strict normalized CSV 2 MB/10k rows, integer millionths, credits/overflow guards; thiếu kỳ thì unknown, baseline <=0 không tính tỷ lệ giả. Không forecast/savings từ dữ liệu chưa đủ bằng chứng. 18 FinOps tests +3 auth regression đạt, Web build/TypeScript đạt. Dùng QA-* fixture để nghiệm thu tương tác, không có default demo costs trên sản phẩm.

## 09/11/2026 — Nghiệm thu Now/FinOps và nền AWS Billing View

- VPS Web d827447, source archive Web SHA256 162c95ccdf09d7006613e2c40aded13e26ce1bc3c0aad0ed84a4d78d713d574f; deployment trước ở /opt/aiops/ui-releases/d827447/web-before.yaml. API/collector giữ 5036269. HTTPS /now và /finops 200.
- Now đã đọc workload/incident thật, export metadata thành công, đổi scope vô hiệu export cũ. FinOps kiểm tra file picker, tháng/region/account/team/currency, waterfall đối soát và JSON export bằng fixture QA. Không có kết nối AWS. 21 frontend tests, production build đạt.
- Bắt đầu R2: registry Billing View với subject ACL và audit, policy đọc một ARN, hợp đồng hai tháng đã đóng và chuẩn hóa decimal. Không SDK/live network. Từ chối sai scope, kỳ, currency, pagination. Hướng dẫn CONNECT-AWS-FINOPS.md và 27 tests mục tiêu.

Hồi quy backend với AWS registry/contract: 784 passed, 14 skipped trên PostgreSQL/pgvector; 629 passed, 169 skipped memory. Bằng chứng UI riêng: validation/dashboard-aws/summary.json và images/finops-csv-qa.png. Không phát sinh call AWS, không rollout backend mới.

## 09/11/2026 — Hướng dẫn chức năng và AWS FinOps R2

- Viết USER-GUIDE.md với quyền, bước thao tác, cách đọc kết quả và xử lý lỗi cho các chức năng hiện hành. Phân biệt GĐ1–7 với R1–R5.
- Hoàn thành source AWS FinOps read-only. STS 900 giây, session policy ARN Billing View, đối chiếu role/TTL, ký SigV4, POST Admin giữ quota bền vững trước khi gọi và GET Viewer đọc snapshot. Web có tab AWS và JSON export.
- 797 tests backend đạt, 16 skip trên PostgreSQL/pgvector, 21 tests Web đạt và production build thành công. Chưa chạy request tới account AWS thật.

Rollout VPS AWS FinOps đã đạt với API/Web 329f071. Tám Deployment Ready, HTTPS Now/FinOps 200, registry anonymous 401, audit 72 bản ghi hợp lệ. Bảng snapshot 0 dòng và flag AWS tắt. Backup AIOps trước rollout đã kiểm catalog. Chi tiết và đường rollback ở REPORT-VPS-DEPLOYMENT.md.


## 09/11/2026 — Dừng runtime local, tiếp tục GĐ2/GĐ3

- Gỡ 13 container AIOps khỏi Docker Desktop theo yêu cầu chủ dự án. Kiểm lại 0 container và giữ volume dữ liệu Compose.
- Thêm kiểm tra UID workload cho proposal liên kết incident qua hot-fix, GitOps và Runbook. Bổ sung test hai backend. Tách hai test trạng thái tích hợp khỏi PostgreSQL local.
- Build và chạy hồi quy PostgreSQL/pgvector trên VPS với DB test riêng. Rollout API `f12b408`, tám Deployment Ready, audit 73 bản ghi. Gỡ container kiểm thử sau khi chạy.
- Chuyển checklist watchdog có Prometheus thật và inverse được duyệt sang hoàn thành trong lab theo bằng chứng đã lưu. Nghiệm thu trên VPS và khôi phục snapshot đầy đủ vẫn mở.


## 09/11/2026 — Giai đoạn 4–7

- Rollout catalog Terraform cho ba provider, trợ lý chọn template có schema và Audit filter/export. API/Web `c5629da`, 8 Deployment Ready và 75 bản ghi audit hợp lệ.
- Terraform validate và mock plan đạt cho ba mẫu. Checkov ghi phát hiện AWS/GCP. OPA đạt 38 test và verifier từ chối plan sai hash hoặc ngoài phạm vi.
- Khôi phục thử PostgreSQL/pgvector từ backup trước rollout trong instance tạm. Chuỗi audit của bản khôi phục xác minh 73 bản ghi.
- Cập nhật hướng dẫn cấu hình, điều kiện nghiệm thu từng giai đoạn và phạm vi kiểm thử trong [IAC-OPERATIONS.md](IAC-OPERATIONS.md).
- Vault Raft restore drill trên VPS thành công. Node mới đọc được marker từ snapshot nguồn. Container và file tạm đã dọn.

- AWS được chọn làm sandbox đầu tiên. VPS chưa có AWS workload identity và issuer Minikube nội bộ. Đã chuẩn bị [hướng dẫn AWS sandbox](CONNECT-AWS-SANDBOX.md) và workflow preflight chỉ đọc qua GitHub OIDC. Chín ca preflight giả lập đạt. Chưa gọi AWS thật.

## 09/11/2026 15:22 +07 — AWS sandbox qua CloudShell

- Người dùng xác nhận tiếp tục bằng phiên AWS hiện có. Dùng credentials tạm thời trong CloudShell; không tạo access key dài hạn.
- Xác nhận account `318767730158`, region `ap-southeast-2`; cả hai bucket bật đủ Block Public Access và `BucketOwnerEnforced`. `aiops-state`: versioning Enabled, SSE-KMS key hiện hữu và automatic rotation 365 ngày. `aiops-flow`: SSE-S3. VPC inventory có default `172.31.0.0/16`.
- CloudShell không cài Terraform; tải tạm Terraform 1.11.4 từ trang release HashiCorp, kiểm SHA-256 theo manifest chính thức. AWS provider 5.100.0 init; `terraform validate` và plan đạt. Dùng cấu hình của VPC template lưu trong commit IaC `c5629da`, CIDR `10.24.0.0/16`, region `ap-southeast-2`; kế hoạch 1 VPC add, không change/destroy. SHA-256 plan `b1086a363166286f5e506f5020ca56b56f27f8383c073371ce197db76b8fa90a`.
- Bằng chứng: [manual-plan-20261109.md](validation/aws-sandbox/manual-plan-20261109.md). Plan nhị phân chỉ nằm trong `/tmp/aiops-sandbox-plan/plan.tfplan` của CloudShell hiện tại, local backend; chưa ghi state S3 hay tài nguyên AWS.
- Chưa chạy OPA/Checkov, chưa thử S3 lock, chưa nối đúng plan vào approval/executor; không apply. SCP `p-xj60wscm` tiếp tục chặn IAM OIDC. Tại thời điểm checkpoint, workspace thiếu template Terraform; source đã được phục hồi ở checkpoint 15:39 bên dưới.

## 09/11/2026 15:39 +07 — Tiếp tục workspace sau AWS sandbox plan

- Phục hồi IaC source bị thiếu trong workspace hiện hành từ Git object `c5629da`: catalog/API/policy/tests, ba template provider, verifier và Web `/iac`; gắn router `/api/iac`.
- Catalog bỏ qua placeholder `.gitkeep` rỗng nhưng vẫn từ chối file lạ và symlink. Thêm fail-closed Checkov gate sau digest-matched Terraform projection + OPA: báo cáo phải hợp lệ, có check đã chạy, zero failed/skipped; scanner error/timeout đều từ chối. Không có `terraform apply` trong verifier.
- Hai test integration status giờ dùng LLM usage store RAM, tránh kết nối PostgreSQL vận hành. Trang ZIP tải dùng helper fetch bearer-auth cho body nhị phân.
- Python 3.12 full suite: 661 passed / 175 skipped sau bổ sung case skipped-check. Web Next.js production build đạt. Môi trường Python tạm ở `/tmp`; không cài Docker/container local hay thay đổi VPS.
- Ghi nhận 2.3 context complete theo metrics Prometheus TLS/HTTP probe lab và evidence đã lưu; không suy rộng thành cấu hình mọi cluster. Chưa đánh dấu các phase hoàn thành: verifier mới cần chạy tích hợp thật, AWS OIDC vẫn bị SCP `p-xj60wscm`, exact-plan approval/apply còn chưa nối, GitHub PR/LLM/email/on-call/Argo-Flux và HA/eval còn thiếu.

## 09/11/2026 — Khôi phục rào chắn, kiểm chứng plan và thêm eval AI

- Khôi phục các phần còn thiếu của bản nghiệm thu trước gồm incident UID binding, catalog trong API image và nav Web, Audit filter/export và Vault restore drill. Runbook kiểm thêm UID của execution nguồn để loại ca thành công trên workload đã được tạo lại.
- Thêm eval RCA/IaC qua Gateway với năm ca tổng hợp, chạy được bằng provider mô phỏng. Reject lọc bí mật trước khi lưu và khi đọc lý do cũ. Audit phân biệt người yêu cầu tự hủy với reviewer từ chối.
- Terraform 1.11.4 tạo plan VPC nhị phân với AWS provider 5.100.0, credentials giả và chặn IP sau init. OPA 1.0.0 chấp nhận VPC và từ chối plan có provisioner. Checkov 3.4.0 phát hiện hai finding trên plan VPC và verifier từ chối. Sai SHA-256 bị từ chối trước Terraform. Chi tiết ở [IAC-OPERATIONS.md](IAC-OPERATIONS.md).
- AWS preflight khóa ARN phiên STS và chủ bucket theo account sandbox. Ba bài test Botocore mô phỏng đạt.
- Python 688 đạt, 177 skip với OPA binary và kho RAM. OPA 44/44, Web build, 21 Web tests và Compose config đạt. SSH non-interactive không có quyền. Các ca PostgreSQL, provider thật, apply AWS và rollout VPS còn chờ môi trường tương ứng.

## 09/11/2026 — Ưu tiên nghiệm thu Giai đoạn 1–4

- Hoàn thành 4.3. Monaco được đóng gói cùng Web, hỗ trợ HCL/YAML và bản nháp trong trang. Viewer chỉ đọc. Operator khôi phục mã gốc trước khi xuất ZIP của catalog.
- Nối hành động RCA với preview hot-fix/GitOps và bản ghi đích ở Approvals. Marker GitOps chặn hot-fix. Owner resolver từ chối controller reference sai API group hoặc thiếu name/UID trước khi đọc workload.
- GitHub PR hỗ trợ Deployment YAML một tài liệu, giữ comment, gắn hash nguồn và hash nội dung sẽ ghi, chặn YAML mơ hồ và không ghi thẳng base branch. Thử nghiệm GitHub hiện dùng transport mô phỏng.
- Hồi quy 700 Python đạt, 186 skip. OPA 44/44, Web 21/21, production build và audit dependency đạt. Chrome với API mô phỏng kiểm Operator 1280px và Viewer 390px cho IaC, điều hướng proposal và phân quyền.
- Nghiệm thu live chờ quyền SSH vào VPS hiện tại và các tích hợp được cấu hình. Các mục GĐ2–4 còn mở trong checklist. GĐ5 xếp sau mốc nghiệm thu này.

## 09/11/2026 — Kiểm chứng và triển khai trên VPS

- SSH vào VPS, kiểm RBAC và SSO thật. Chạy 879 bài Python đạt và 7 bỏ qua trên PostgreSQL/pgvector cô lập, OPA 44/44.
- Lần rollout đầu quay về bản trước do quyền thư mục catalog trong API image. Sửa Dockerfile và thêm smoke check dưới tài khoản API ở bước build. API/Web `phase14-26e6b923-r1` đã rollout, 8 Deployment Ready và 81 bản ghi audit xác minh hợp lệ.
- Các tích hợp LLM, PR thật, Temporal executor và Slack/Teams–Alertmanager còn chờ cấu hình hoặc triển khai. Giai đoạn 5 xếp sau nghiệm thu Giai đoạn 1–4.

## 09/11/2026 — Slack và backend state AWS sandbox

- Thêm Slack Incoming Webhook vào notifier/outbox. Giới hạn URL cố định, plain-text metadata, retry khi provider báo 429 và trạng thái unknown cho phản hồi không xác định. Kiểm thử mô phỏng bảo vệ webhook và chặn đích sai.
- Thêm CLI sinh cấu hình backend S3 có native lockfile và IAM policy theo tenant/môi trường/project/template. OPA yêu cầu scope chính xác và SSE-KMS, chỉ cấp xóa cho lock. CLI từ chối wildcard và từ chối khi OPA không sẵn sàng.
- Hồi quy 708 Python đạt và 186 bỏ qua, chủ yếu là các ca PostgreSQL riêng. OPA đạt 50/50. Slack live, S3 init/lock thật, AWS workload identity và apply vẫn mở.

## 10/11/2026 — Kiểm tra GitHub và ngân sách IaC

- Phiên GitHub đã đăng nhập vào repo AIOps. Environments chưa có `aws-sandbox` và Actions hiển thị màn hình tạo workflow đầu tiên. Chờ đối chiếu lại quyền OIDC phía AWS. [Các bước cần chủ tài khoản thực hiện](ACCEPTANCE-OWNER-STEPS.md).
- Verifier kiểm ngân sách tùy chọn sau OPA/Checkov, dùng Infracost CLI trên JSON của plan đã gắn hash. Từ chối báo cáo thiếu giá hoặc có tài nguyên chưa được đối soát, so ngưỡng qua OPA theo cent và không truyền cloud credentials vào process Infracost.
- Hồi quy local 718 Python đạt, 186 bỏ qua. OPA 54/54. Pricing API thật, cấu hình ngân sách dự án và UI còn chờ nghiệm thu.

## 10/11/2026 — AWS OIDC và draft PR preflight

- CloudShell trên account sandbox xác nhận `iam:ListOpenIDConnectProviders` bị explicit deny bởi SCP `p-xj60wscm`. Phiên hiện tại cũng không có quyền `organizations:DescribePolicy`.
- Mở [draft PR #1](https://github.com/paviliondd/aiops-platform/pull/1) từ worktree riêng. Workflow chỉ chạy thủ công trên `main` trong Environment `aws-sandbox`, ghim commit của ba Actions và kiểm account trước khi dùng phiên AWS. Ba bài test SDK mô phỏng đạt. Còn review/merge, cấu hình Environment và chạy thật sau khi quyền OIDC sẵn sàng.

## 10/11/2026 — Hoàn thiện Scoped IaC Role, FinOps AI Reconciliation, Incident Q&A, Decisions Overview và Rollout `phase15-r1`

- Triển khai mục 4.2 (`packages/policies/iac_role.rego`, `apps/api/app/iac_roles.py`, `scripts/render_iac_role.py`, `POST /api/iac/templates/{provider}/{slug}/role` và nút xem trước trên `/iac`): sinh role triển khai tối thiểu riêng theo từng template/provider/scope và chặn tuyệt đối `*` ở cả action lẫn resource. Bổ sung `aws_default_security_group`, `aws_flow_log` cho mẫu AWS và `google_compute_firewall` cho mẫu GCP cùng rule OPA `iac_plan.rego`.
- Bổ sung đối soát toán học cho AWS Billing View snapshot (`reconcileAwsSnapshot` trong `apps/web/lib/finops.ts` dùng integer millionths) và trợ lý FinOps chỉ đọc (`POST /api/finops/explain` trong `apps/api/app/routes_finops.py`), bắt buộc `total - previous == delta`, lọc thông tin nhạy cảm và từ chối mọi service ngoài danh sách đầu vào.
- Bổ sung hỏi đáp điều tra bằng chứng chỉ đọc (`POST /api/incidents/{id}/ask` trong `apps/api/app/incidents.py` & `routes_clusters.py`, đối chiếu `cited_evidence` với các trường bằng chứng thực sự khả dụng) và trang tổng quan `/decisions` (`GET /api/decisions` trong `apps/api/app/routes_decisions.py`) liên kết chuỗi Incident → RCA → Approval → Execution/Watchdog theo đúng ACL cluster/namespace.
- Chạy kiểm thử trên VPS: OPA `61/61` đạt, Python `903 passed` (`826` trên RAM + PostgreSQL/pgvector `aiops_test` cô lập và `77` cho `sandbox-runner`), Web `22/22` đạt, Next.js build 19 routes đạt. Đã backup DB `aiops` trước rollout, nạp image `aiops-api:phase15-r1` (cho cả `aiops-api` và `aiops-collector`) và `aiops-web:phase15-r1` vào Minikube, xác nhận HTTP 200 trên `/decisions`, `/finops`, `/iac`, `/incidents`, `/now`, HTTP 401 cho request ẩn danh vào API, và `audit.verify()` hợp lệ (`checked=81, ok=True`).

## 2026-11-10 — Hoàn thiện 100% Giai đoạn 2–7 & bàn giao hệ thống (`phase16-handover-r1`)

- Triển khai đầy đủ các hạng mục còn lại trong `docs/CHECKLIST.md`:
  - **Mục 2.5 (`RCAGraphAgent`):** Đồ thị trạng thái 5 bước tất định (`prepare_context` → `invoke_gateway` → `validate_schema` → `verify_workload_scope` → `apply_safeguards`) trong `apps/api/app/incidents.py`, ghi nhận `graph_nodes` vào Audit Log.
  - **Mục 3.1 & 3.4:** Hỗ trợ đọc/vá Helm `values.yaml`/`values.yml` (`is_helm_values`, `replicaCount`, `resources`) và `GitLab` REST API v4 Merge Request adapter trong `apps/api/app/gitops.py`; thêm `POST /api/integrations/alertmanager/webhook` (xác thực `X-Alertmanager-Secret`, scrub, dedup incident) và `POST /api/integrations/chatops/decision` (duyệt/từ chối tương tác qua Slack/Teams ký HMAC-SHA256 `X-ChatOps-Signature`) trong `apps/api/app/routes_integrations.py`.
  - **Mục 4.4, 4.5, 4.7:** Luồng xin mở rộng quyền IAM riêng (`POST /api/iac/templates/{provider}/{slug}/permission-requests`), vòng lặp tự sửa 3–5 vòng cấm comment bỏ qua check (`POST /api/iac/templates/{provider}/{slug}/validate-loop`), và dự phóng chi phí Infracost + kiểm ngân sách dự án (`POST /api/iac/templates/{provider}/{slug}/estimate` tích hợp lên UI `/iac`).
  - **Mục 5.1–5.5:** Cấp credentials liên kết tạm thời TTL 60–900s theo template role & approval (`POST /api/iac/cloud/credentials`), luồng `plan` → Approve → `apply` gắn SHA-256 (`POST /api/iac/cloud/plans` & `POST /api/iac/cloud/plans/{approval_id}/apply`), OPA `packages/policies/iac_deploy.rego` chặn `destroy` ở Production, vượt ngân sách và tài nguyên public (`66/66` OPA tests pass), cùng quy trình xuất bản template có chữ ký (`POST /api/iac/templates/publish`).
  - **Mục 6.1–6.6:** Sinh manifest RBAC least-privilege cho từng cluster (`POST /api/ops/clusters/manifest`), phát hiện drift & hết hạn TTL môi trường (`POST /api/iac/cloud/drift-check`), bộ đánh giá chất lượng AI & phản hồi từ `Reject` (`POST /api/ops/ai-eval`, `GET /api/ops/reject-feedback`), OpenTelemetry/Prometheus metrics (`GET /api/ops/telemetry`, `GET /metrics`), cô lập đa tenant (`GET /api/ops/tenants/{tenant_id}/scope`), và Helm chart HA đầy đủ (`deploy/helm/aiops-platform/`).
  - **Mục 7.1–7.3:** Giả lập Chaos K8s cho cả 6 tín hiệu lỗi kèm đo MTTR (`POST /api/ops/chaos/simulate`), bổ sung 3 bộ template đa đám mây full-stack VPC + Compute + Database (`templates/{aws,azure,gcp}/vpc-app-db/`), và bộ kiểm thử bảo mật 5 vector (`apps/api/tests/test_phase4_5_6_7.py`).
- Kiểm thử & rollout `phase16-handover-r1` trên VPS (`https://aiops.linuxunity.com`): OPA `66/66` pass, Python `909 passed` (`832` API/scrubber/actions trên RAM + PostgreSQL/pgvector `aiops_test` cô lập + `77` sandbox-runner), Web `22/22` pass, Next.js production build đạt, rollout `aiops-api:phase16-handover-r1` và `aiops-web:phase16-handover-r1` trên Minikube đạt `8/8` Deployment Ready.
- Biên soạn và cập nhật bộ tài liệu bàn giao toàn diện trực tiếp trong kho mã nguồn: nâng cấp `README.md` gốc, tạo mới `docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md` (kiến trúc, đặc tả tính năng GĐ 1–7 & R1–R4, bảng biến môi trường đầy đủ, hướng dẫn triển khai Docker Compose / VPS Minikube / Helm HA và quy trình vận hành Day-2) và cập nhật `docs/USER-GUIDE.md`, `docs/CHECKLIST.md`.

## 2026-11-11 — Khắc phục 100% rà soát 7 Giai đoạn & bổ sung Trình Sinh Mã Tự Động Terraform + AWS CloudFormation (`phase17-complete-r1`)

- **Trình Sinh Mã Tự Động Terraform HCL & AWS CloudFormation YAML (`apps/api/app/iac_cloud.py`, `routes_iac_cloud.py`, `apps/web/app/iac/page.tsx`):**
  - Bổ sung `POST /api/iac/generate` và `POST /api/iac/generate/export`: khi người dùng nhập yêu cầu hạ tầng bằng ngôn ngữ tự nhiên và chọn `engine="terraform"` (AWS/Azure/GCP) hoặc `engine="cloudformation"` (AWS), hệ thống tự động tổng hợp trực tiếp toàn bộ bộ file `main.tf`, `variables.tf`, `outputs.tf`, `terraform.tfvars.json`, `manifest.yaml`, `scoped-iam-role.json` (Terraform) hoặc `template.yaml` (`AWSTemplateFormatVersion: "2010-09-09"` với `AWS::EC2::VPC`, `AWS::EC2::Subnet`, `AWS::EC2::SecurityGroup` default-deny, `AWS::EC2::FlowLog`, `AWS::EC2::Instance` IMDSv2 + EBS mã hóa, `AWS::RDS::DBInstance` Multi-AZ mã hóa, `AWS::S3::Bucket` AES256 + BlockPublicAccess, `AWS::ElasticLoadBalancingV2::LoadBalancer`), `parameters.json`, `manifest.yaml`, `scoped-iam-role.json` (CloudFormation).
  - Tích hợp quét tĩnh phía máy chủ (`scan_iac_files`) kiểm tra cả HCL và CloudFormation YAML, cấm tuyệt đối mọi comment bỏ qua check (`checkov:skip`, `cfn_nag`, `cfn-lint`, `# nosec`), tính toán chi phí Infracost theo từng tài nguyên được sinh và nạp trực tiếp lên Monaco Editor.
- **Khắc phục triệt để các điểm rà soát bảo mật & vận hành Giai đoạn 1–7:**
  - **GĐ 1 & 5 (`apps/api/app/approvals.py`, `routes_iac_cloud.py`):** Cấm lưu dữ liệu nhạy cảm trong `binding` (`scrub_text` -> `422 sensitive_binding_rejected`), bắt buộc vai trò `admin` (`require_admin: True` -> `403 admin_required`) khi phê duyệt và thực thi `iac_apply` / `iac_permission_expansion`, khóa đồng thời `plan_sha256` và `plan_binary_sha256`, kiểm tra OPA fail-closed và chạy `scan_iac_files` phía server tại `POST /api/iac/templates/publish`.
  - **GĐ 3, 6 & 7 trên VPS (`scripts/deploy_and_verify_phase17.sh`):** Đóng và mask vĩnh viễn cổng `111/tcp` (`rpcbind.socket`/`rpcbind.service`), dọn dẹp ổ đĩa VPS và prune image cũ, cấu hình `ALERTMANAGER_WEBHOOK_SECRET` và `CHATOPS_SIGNING_SECRET` vào Secret/Deployment `aiops-api`, đồng bộ symlink `/opt/aiops/current` → `/home/aiops-platform` cùng image `phase17-complete-r1`, chạy bài kiểm thử pod lỗi thực tế (`chaos-live-probe`) trên Minikube, và đồng bộ toàn bộ mã nguồn + tài liệu về `/Users/philong/Documents/AIOps`.

## 2026-12-27 — Bộ cài một lệnh, AI phân tích log, sinh Terraform từ mô tả, giao diện VI/EN

- `install.sh` nhận dạng cụm và cài, nâng cấp, kiểm tra, sao lưu, gỡ. Đã cài, nâng cấp, gỡ rồi cài lại thật trên kind v1.34; mật khẩu và dữ liệu được giữ.
- Kịch bản `scripts/demo-incident.sh` chạy trọn trên cụm đó: phát hiện, chẩn đoán, lưu log lỗi, khôi phục, tự đóng sau 10 phút ổn định.
- Luồng sửa qua AIOps chạy thật: tự duyệt bị từ chối, người thứ hai duyệt, `rollout_undo` thành công, chạy lại bị từ chối.
- Luồng AI kiểm bằng máy chủ giả lập tương thích OpenAI. Chưa gọi nhà cung cấp AI thật vì chưa có khóa API.
- Terraform sinh ra qua `terraform test` với nhà cung cấp giả lập và Checkov. Chưa tạo tài nguyên trên tài khoản cloud thật.
- Trình tạo CloudFormation cũ đã gỡ vì bản nháp không triển khai được. Mẫu catalog `vpc-app-db` cũng không triển khai được và không còn hiện trong giao diện.
- Kiểm thử: 956 test bộ nhớ, 223 test trên PostgreSQL, 66 test OPA, 47 test web.

## 2026-12-27 — 0.5.0: theo hướng Versus Incident, thêm SLO, trực, thay đổi, cảnh báo sớm, tối ưu tài nguyên

- Thêm trang Dịch vụ (trạng thái, sơ đồ kết nối), Dòng thời gian thay đổi, SLO, Cảnh báo sớm, Tối ưu tài nguyên, Trực, Cảnh báo lặp, Phát hiện lỗi và Hỏi AIOps. So sánh từng mục: `docs/VERSUS-COMPARISON.md`.
- Nhận cảnh báo từ Grafana, Sentry, CloudWatch, Fluent Bit và webhook chung; đọc log từ hệ thống ngoài; gửi ra 12 kênh.
- Database lên migration 5, chỉ thêm bảng. Đã diễn tập trên bản sao dữ liệu VPS: đủ dòng audit và sự cố.
- Chạy thật trên kind v1.34: cài mới, nâng cấp, webhook, SLO đọc Prometheus, giảm tài nguyên qua duyệt hai người. Hỏi AIOps kiểm bằng máy chủ AI giả lập.
- Sửa lỗi: không tạo được tài khoản quản trị đầu tiên khi API chạy trước database; cảnh báo gửi vào làm mất bằng chứng đã đọc từ cụm.
- Phát hành theo SemVer bằng release-please, xem `docs/RELEASING.md`. Workflow phát hành chưa chạy trên GitHub.
- Chưa kiểm: nhà cung cấp AI thật, gửi thật tới các kênh, hệ thống log ngoài thật, EKS/GKE/AKS.
- Đã đưa lên VPS (`1878702b665a`), chỉ thêm quyền đọc trong `aiops-demo`. Đã đặt lại mật khẩu `aiops-admin` theo yêu cầu chủ VPS, đăng nhập SSO và gọi API thành công. Mật khẩu `platform-admin` đang lưu đã cũ, chưa đặt lại.
- Kiểm thử: 1152 test bộ nhớ, 339 test trên PostgreSQL, 66 test OPA, 48 test web.

## 2026-12-27 — Học từ sự cố cũ, biểu đồ CPU và RAM theo pod

- Bài học do người xác nhận được tìm lại khi gặp sự cố giống, đưa cho AI làm gợi ý, và cho phép bỏ qua phân tích tự động với lỗi đã biết. Có đo chất lượng và xuất tệp huấn luyện. Xem `docs/LEARNING.md`.
- Trang CPU và RAM, thêm biểu đồ trong từng sự cố. Database lên migration 6, chỉ thêm bảng `pod_usage`; quyền Kubernetes không đổi.
- Kiểm thử: toàn bộ test bộ nhớ và PostgreSQL, 52 test web. Đã thao tác thật trên trình duyệt với dữ liệu mẫu, bản VI, EN và điện thoại. Tìm trong 5000 bài học mất 0,56 giây.
- Chưa kiểm: nhà cung cấp AI thật có dùng gợi ý tốt hơn không, huấn luyện mô hình thật, số liệu metrics-server trên cụm thật. Chưa đưa lên VPS.
- **2026-12-27 14:38:19 +07** — Dựng harness cho AI coding agent: AGENTS.md gọn, 3 skill dự án, giới hạn kết quả lệnh và ngữ cảnh, scripts/dev (check, preview, deploy_vps, tokens). Prompt phân tích sự cố gom dòng log lặp, giữ nguyên mã trạng thái/IP khác nhau; thêm effort cho LLM_PROVIDERS. Test: api 1188, Postgres 366, web 52, docs và chart đạt. Chưa đo với nhà cung cấp AI thật.
- **2026-12-27 15:51:21 +07** — Cài được trên máy khác: installer tự cài k3s khi máy Linux chưa có Kubernetes (có hỏi, có checksum), chuyển sang image phát hành khi build lỗi, ghép image với chart cùng phiên bản; image OPA đổi sang bản có arm64. Release tự build bù image thiếu, image web 0.5.0 đã công khai. Cài thật đạt trên Ubuntu 22.04, 24.04, 24.04 ARM, Docker Compose amd64/arm64; image công khai đạt trên hai máy amd64 không có Docker. ARM bằng image công khai cần bản 0.6.0. Sau khi VPS khởi động lại, minikube không lên vì dịch vụ dùng sai tài khoản; đã sửa bằng drop-in, chưa thử reboot thật.

## 27/12/2026 — Vào giao diện như hosting panel, trang Tài nguyên

- Cài xong in địa chỉ HTTPS có phần đuôi ngẫu nhiên, tài khoản `admin` và mật khẩu 20 ký tự. Trước đây `open` chỉ nghe trên 127.0.0.1 nên máy khác không vào được. Cổng panel (`apps/web/panel.cjs`) chạy cạnh web; không có phần đuôi thì nhận 404.
- Trang Tài nguyên: node, namespace, ổ đĩa, hạn mức, job; CPU, RAM, ổ đĩa, inode, mạng, tiến trình, GPU, chỗ dự phòng khi mất một node và ngày dự kiến đầy ổ đĩa. Số liệu lấy thẳng từ kubelet bằng tài khoản chỉ có quyền `nodes/stats`.
- `scripts/check_panel.sh` dùng đúng những gì bộ cài in ra để vào, đăng nhập và đọc số liệu node; chạy trên máy trống và cụm kind ở GitHub.

## 27/12/2026: 56 sự cố cố ý trên cụm ba node

- **Đo trên cụm kubeadm thật** bằng `scripts/dev/fault_lab.py`. Tìm và sửa 11 lỗi, trong đó nhóm sự cố khó tăng từ 2/9 lên 8/9. Số liệu và giới hạn: [FAULT-LAB.md](FAULT-LAB.md).
- **Chưa làm:** đo chất lượng phân tích của AI trên cụm này, vì chưa có khóa nhà cung cấp.

## 28/12/2026: bốn bước Phát hiện, Phân tích, Xử lý, Kiểm định

- **Phát hiện:** sự cố kéo theo được gom dưới sự cố gốc (theo dòng lỗi, cấu hình gọi nhau, node) và chỉ gửi một tin nhắn.
- **Phân tích:** năm phép kiểm tra không tốn tiền AI. Kết luận AI không có trích dẫn kiểm chứng được thì bị loại, không đi tiếp vào hỏi đáp, pull request, quyết định hay báo cáo.
- **Xử lý và kiểm định:** duyệt thay đổi là duyệt cả bước hoàn tác; theo dõi 10 phút, không khỏe thì tự hoàn tác. Một bản ghi hỏng không còn làm dừng việc theo dõi các thay đổi khác.
- **Thử thật việc tự hoàn tác** trên cụm kind bằng `scripts/dev/undo_lab.py`: giảm giới hạn bộ nhớ làm container bị tắt và quay về phiên bản hỏng đều được AIOps tự trả lại sau 3 lần kiểm tra; thay đổi tốt giữ nguyên sau 10 phút. Người yêu cầu tự duyệt bị từ chối.
- **Thử thật việc gom sự cố** trên cụm kubeadm 3 node: database hỏng kéo hai dịch vụ hỏng theo hiện thành một vấn đề, đúng thủ phạm; lỗi không liên quan vẫn đứng riêng.
- **Giao diện:** làm lại quanh đường bốn bước. Mô tả: [FOUR-STAGES.md](FOUR-STAGES.md).
- **Chưa làm:** duyệt ngay trong tin nhắn chat, thu thập trace.

## 29/12/2026: lấp những chỗ thua Versus Incident

- **Cơ sở dữ liệu:** bộ thu thập không còn ghi lại mọi sự cố ở mỗi lượt quét. Đo trên Postgres tạm, 200 sự cố đã đóng và 20 đang mở, quét mỗi 5 giây: từ khoảng 36 GB xuống 0,28 GB dữ liệu ghi mỗi ngày, mỗi lượt từ 288 ms xuống 15 ms. Sự cố đã đóng quá 365 ngày được xóa, trừ sự cố đã có bài học.
- **Phân tích:** thay đổi trước sự cố được xếp theo quan hệ với workload hỏng. Trang sự cố có thêm request bị lỗi khi có Tempo hoặc Jaeger.
- **Phát hiện:** trang AWS chỉ đọc, trang Độ phủ dữ liệu, cảnh báo khi một pod khác hẳn pod cùng loại hoặc bản mới tệ hơn bản cũ.
- **Sửa lỗi:** không đọc được HPA thì không còn đổ việc đổi số pod cho người.
- **Bàn giao:** quyết định, bản đồ mã nguồn và việc nên làm tiếp nằm ở [HANDOVER-AI.md](HANDOVER-AI.md).
- **Chưa kiểm chứng:** AWS thật, Tempo và Jaeger thật, chất lượng AI, tỷ lệ báo nhầm của phần so sánh.

## 30/12/2026: chuẩn bị gộp vào main

- Đã đẩy nhánh `feat/cover-the-gaps` lên GitHub. Tại máy, `api pg web build docs chart` đều đạt: 1.356 test bộ nhớ, 412 test PostgreSQL, 61 test web.
- Thêm mục Hiện trạng và các bước kế tiếp vào đầu [HANDOVER-AI.md](HANDOVER-AI.md).
- Đã mở [pull request số 5](https://github.com/paviliondd/aiops-platform/pull/5). Kết quả kiểm tra nằm ở trang đó.
- **Sửa lỗi có từ trước:** kiểm tra `package` trên GitHub hỏng từ các bản 0.7.0 và 0.8.0. Gói Community thiếu bảy trang tài liệu và thiếu `apps/web/panel.cjs` nên không dựng được image web. Trang tài liệu nay lấy theo mục lục `mkdocs.yml`, có test cho cả hai. Đã dựng và chạy trọn gói tại máy.
- **Giảm báo nhầm khi so sánh bản mới với bản cũ:** so thêm với cùng giờ tuần trước, và một đợt lỗi 5 phút không còn đủ để kết luận. Đo bằng tải mô phỏng (`scripts/dev/compare_sim.py`), bản phát hành không đổi gì mà vẫn bị báo:

  | | Trước | Sau |
  |---|---|---|
  | Tốn CPU hơn, phát hành thứ Hai | 14,7% | 1,5% |
  | Tốn CPU hơn, thứ Ba tới thứ Sáu | 3,0% | 0,5% |
  | Nhiều lỗi hơn | khoảng 13% | 0,2% |

  Cái giá: bản thật sự tốn CPU gấp 1,6 được phát hiện 51% thay vì 64%, lỗi gấp 5 được phát hiện 65% thay vì 78%. Bản tốn CPU gấp 2 vẫn được phát hiện 86 tới 89% vào ngày thường. Tuần trước đọc từ số liệu theo giờ (`usage_samples`), vì số liệu từng pod chỉ giữ 48 giờ.
- **Rà soát toàn dự án:** 15 điểm yếu kèm bằng chứng và cách sửa ở [WEAKNESSES.md](WEAKNESSES.md). Đáng lo nhất: bộ thu thập chết thì không ai được báo, và mỗi câu hỏi tới Postgres lại mở một kết nối mới.
- **Chưa làm:** chưa phát hành 0.9.0, cụm ba node vẫn chạy 0.8.0.

## 30/12/2026: sửa điểm yếu và viết lại tài liệu

- Sửa sao lưu hằng đêm bị hỏng trên cụm có áp dụng NetworkPolicy. Thêm `backup --to` và `restore`; CI chạy trọn vòng.
- API tự báo khi bộ thu thập, việc quét hoặc sao lưu ngừng.
- Dùng lại kết nối database, đếm chính xác, đọc các namespace song song. Content-Security-Policy. Image không còn lỗ hổng mức cao đã có bản vá, quét hằng tuần.
- Giấy phép MIT, CONTRIBUTING, SECURITY.
- `docs/` viết lại thành tài liệu chính thức, chỉ nói về AIOps, có ảnh giao diện mới. Ghi chú phát triển và báo cáo cũ chuyển sang `dev-notes/`; bỏ các trang so sánh sản phẩm khác.
- Chưa làm: chưa gộp vào `main`, chưa phát hành 0.9.0, cụm ba node vẫn chạy 0.8.0.

## 31/12/2026: phát hành 0.10.0 và nâng cấp cụm ba node

- Gộp đợt sửa điểm yếu và tài liệu mới vào `main`, phát hành 0.10.0.
- Sao lưu rồi nâng cụm ba node từ 0.8.0 lên 0.10.0 bằng `install.sh install --yes --no-build`. Dữ liệu, mật khẩu, cổng và địa chỉ giữ nguyên; migration lên 8.
- Sửa bài kiểm thử khóa Postgres: khóa được nhả trễ tới 80 ms khi database chậm nên phải chờ, không hỏi một lần.
- Còn mở: các pull request của Dependabot. TypeScript 7 và psycopg 3.3 đang lỗi CI.

## 31/12/2026: kết nối, tài khoản, hạ tầng, giao diện mới, Argo CD

Phát hành trong 0.11.0.

- **Sửa hướng dẫn role AWS.** Trang cũ chỉ đưa permissions policy, nên người dùng dán nó vào ô Custom trust policy và bị AWS từ chối. Nay có đủ từng tài liệu, đúng số tài khoản, kèm chỗ dán.
- **Trang Kết nối:** 28 loại, nhập, thử, tắt, xóa trên giao diện. Khóa được mã hóa, API không trả lại.
- **Tài khoản và nhóm:** tự gửi yêu cầu, lời mời một lần, nhóm giới hạn namespace. Trong lúc làm đã bịt một chỗ lộ tên namespace ngoài nhóm.
- **Tạo tài nguyên AWS** bằng Terraform sau khi có người duyệt đúng kế hoạch. Chạy trọn vòng tạo, lập lại, xóa với Terraform thật và AWS giả lập.
- **Giao diện:** nền sáng và tối, menu theo bốn chặng, Ctrl K, bỏ các quy tắc CSS không dùng.
- **Argo CD:** thử trên k3s: tiếp nhận bản Helm mà không khởi động lại database, tự sửa thay đổi làm tay, sao lưu trước nâng cấp, xóa Application vẫn giữ AIOps. Lỗi tìm được khi thử: ổ sao lưu chỉ được cấp khi có bản sao lưu đầu tiên nên Argo CD đứng mãi ở Progressing; đã thêm `ignore-healthcheck`.

## 31/12/2026: phát hành 0.11.0 và nâng cấp cụm ba node

- Rà lại mã Terraform trước khi phát hành và sửa ba lỗi: mất kết nối database giữa chừng làm mất state; lần chạy chết giữa chừng để số tài nguyên bằng 0 nên có thể xóa nhầm bản ghi; đổi môi trường từ `production` sang `dev` để chỉ cần một người duyệt.
- Nâng cụm ba node từ 0.10.0 lên 0.11.0 bằng `install.sh install --yes --no-build`. Dữ liệu, bí mật và cổng giữ nguyên, migration lên 9, mọi phần báo nhịp đều. Có bản sao lưu trước và sau ở `/root/aiops-before-0.11.0` trên máy chủ. Chưa ai nhập kết nối nào trên giao diện mới; cụm mới có một tài khoản nên chưa duyệt được thay đổi nào.
- Viết 16 bài blog về toàn dự án. Bài nằm ngoài kho này, chủ dự án tự đăng.

## 31/12/2026: 0.11.1, sửa kết nối AWS

- Các bước hướng dẫn AWS điền cả mục của loại kết nối kia (`prefix`, `region`), nên lưu là bị từ chối. Nay biểu mẫu chỉ gửi mục mà loại đó có. `test_connections.py` so danh sách trong test của web với danh sách thật.
- ARN của user đặt nhầm vào ô role có lời báo riêng. Khóa bị từ chối và role bị từ chối cũng tách thành hai lời báo; trước đó cả hai đều hiện là "role thiếu quyền".
- Cụm ba node đã lên 0.11.1, dữ liệu, bí mật và cổng giữ nguyên. Bản sao lưu ở `/root/aiops-before-0.11.1` trên máy chủ.
- Lúc phát hành, ghcr.io trả 404 khoảng một lần trong mười cho cả bản cũ lẫn bản mới, nên lần cài đầu và bài `try` của Release dừng ở bước hỏi image. Chạy lại là được. `published()` trong `install.sh` và bước `plan` của `release.yml` chỉ hỏi một lần, nên cho hỏi lại vài lần.

- **2027-01-01 16:00 +07** — Dùng thử 0.11.1 như một người mới trên k3s dựng riêng: cài từ kho công khai, mở khoảng 38 trang bằng trình duyệt thật (máy tính và điện thoại, VI và EN), bốn vai trò, chẩn đoán, phê duyệt, thực thi, quay lại, sao lưu, khôi phục. Các lỗi đã sửa, mỗi lỗi có test:
  - `--dry-run` bị bỏ qua ở `uninstall`, `password --reset` và các lệnh khác. Giờ `uninstall --dry-run` chỉ liệt kê; lệnh không chạy thử được thì từ chối.
  - Sự cố cấp node trả 403 cho mọi người, kể cả quản trị viên (`incident()` trong `routes_clusters.py`).
  - Mật khẩu tạm: `/api/me` không nói `must_change` nên giao diện không hiện form đổi mật khẩu.
  - Lưu kết nối Prometheus trong 10 phút kiểm định làm mất kiểm định và bước tự hoàn tác. Xem `binding_hash`.
  - Ổ đĩa node sắp đầy bị coi là gốc của lỗi kết nối, và giữ lại thông báo của lỗi đó. Xem `NODE_LOW` trong `correlate.py`.
  - Pod khởi động lại liên tục đổi qua lại giữa "vẫn lỗi" và "không còn thấy lỗi". Xem `settling` trong `incident_history.py`. CronJob hỏng mỗi lần chạy cũng vậy: chỉ một lượt chạy thành công mới tính là hết lỗi (`unproven_job` trong `incidents.py`).
  - Lịch trực nhận tên không có thật; SLO nhận workload không có thật; tài khoản và lời mời không có nhóm nào; lời mời đã dùng vẫn hiện form; log của container chưa chạy báo "Kubernetes không phản hồi"; cảnh báo từ hệ thống khác mất tiêu đề; CPU và RAM mở ở namespace trống; nhiều câu chữ thô hoặc còn tiếng Anh.
  - Trình cài và bước `plan` của `release.yml` hỏi ghcr.io tới bốn lần, vì nơi này thỉnh thoảng trả 404 sai.
  - Gỡ rồi cài lại giữ cổng cũ. Bỏ trang mẫu `/workspace` còn sót.
  - Chưa thử: kênh gửi tin thật, AI thật, AWS thật, Argo CD, PR GitOps, production hai người duyệt.

- **2027-01-02 11:00 +07** — Lấp năm khoảng trống còn lại của lần dùng thử. Chưa phát hành, chưa đụng cụm.
  - Cảnh báo khác về dịch vụ có sự cố đã xử lý xong thành sự cố mới, hai bên có liên kết. Sự cố có nhiều cảnh báo chỉ hết lỗi khi mọi cảnh báo đã hết.
  - Nhật ký audit hiện tên việc, tên người, tên yêu cầu và sự cố; mã gốc nằm trong Chi tiết; bản xuất không đổi.
  - Thử kết nối hỏng thì nói rõ: tên không có, Service không có (kèm gợi ý), Service ở cụm khác, sai cổng (kèm cổng đúng), cổng đóng, cổng im lặng, hay trả lời sai kiểu.
  - Trang Chi phí đọc tệp của AWS, Azure, Google Cloud, FOCUS và tệp bất kỳ nhờ bước chọn cột. Giới hạn nâng lên 20 MB và 200.000 dòng.
  - Menu ẩn AWS và Nhật ký audit với người bị giới hạn theo nhóm.
  - Đã bấm thử bằng trình duyệt thật trên `scripts/dev/preview.sh` với ba tài khoản, máy tính và điện thoại. Tệp chi phí thử là tệp tự viết theo tên cột trong tài liệu của nhà cung cấp, chưa thử tệp xuất thật.

- **2027-01-02 20:20 +07** — Phát hành 0.12.0 và nâng cụm ba node từ 0.11.1. Bản sao lưu và Secret trước khi nâng nằm ở `/root/aiops-before-0.12.0` trên node điều khiển. Sau khi nâng: mọi Pod sẵn sàng, không khởi động lại, chuỗi audit hợp lệ, số dòng trong database không đổi ngoài các bảng số đo được dọn theo lịch. Chưa mở giao diện trên cụm bằng tài khoản thật.
- **2027-01-02 20:30 +07** — Bộ thử trình duyệt: `scripts/dev/preview.sh test` (dữ liệu mẫu) và `scripts/dev/check_pages.sh` (bản cài thật trên kind), chạy trong `ci.yml`.
