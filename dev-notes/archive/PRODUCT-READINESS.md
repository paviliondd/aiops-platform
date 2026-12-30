# AIOps — lộ trình phát hành Community miễn phí

Rà soát working tree ngày 18/11/2026, bao gồm các thay đổi chưa commit. Phạm vi gồm source, tài liệu vận hành, kiểm thử cục bộ và tài liệu công khai của Versus Incident. Các mốc pilot bên dưới là tiêu chí đề xuất.

## Phạm vi phát hành miễn phí

AIOps dành cho đội DevOps/SRE vận hành Kubernetes cần trả lời ba câu hỏi khi có sự cố. Dịch vụ nào bị ảnh hưởng? Bằng chứng nào giải thích sự cố? Một thay đổi đã duyệt có khôi phục được dịch vụ không?

- **Community self-hosted:** một tổ chức, Kubernetes ở chế độ chỉ đọc mặc định, overview, incident/evidence, runbook, postmortem và demo dữ liệu tổng hợp. Đóng gói một đường cài chuẩn và một bài hướng dẫn từ cài đặt đến incident đầu tiên.
- **Pilot vận hành miễn phí:** một instance riêng cho mỗi đội. Nghiệm thu SSO, GitOps, audit export và backup/restore. Thương mại hóa được xem xét sau.
- **SaaS dùng chung:** chỉ mở sau khi kiểm chứng cô lập tenant trên toàn bộ luồng. Ưu tiên sản phẩm có thể vận hành, backup và nâng cấp trước khi mở đăng ký công khai.

## Đối chiếu với Versus Incident

| Điều đáng học | AIOps hiện có | Nâng cấp đề xuất |
|---|---|---|
| Kubernetes quickstart dẫn thẳng tới health, thay đổi, capacity và độ mới dữ liệu | Registry, collector, Explorer, incident evidence và tổng quan theo scope | Onboarding theo bước, hiển thị quyền và lần sync cuối, chuyển thẳng tới workload hoặc incident được chọn |
| Incident tự phát hiện gắn với log và thay đổi | Watcher, dedup, timeline, RCA, postmortem và Q&A theo incident | Thêm service owner, ảnh hưởng, trạng thái xử lý, link tới revision và checklist xác minh |
| Webhook có kênh nhận và acknowledgment | Alertmanager inbound, outbox và bề mặt on-call trong source | Theo dõi từ nhận đến giao, ack và escalation. Nghiệm thu retry với provider thật |
| Shadow mode có danh sách cảnh báo giả định để review | Runbook Memory, Decisions và bộ eval | Replay dữ liệu, shadow theo service, review false positives rồi mới bật cảnh báo |
| AWS quickstart đưa người dùng tới resource và chi phí | CSV FinOps, Billing View và Cost Explorer transport trong source | Một luồng AWS read-only đã nghiệm thu với tài khoản thật. Hiện rõ coverage, nguồn, currency và kỳ dữ liệu |

Nguồn chính thức của Versus mô tả chức năng và ảnh minh họa. Rà soát này dùng tài liệu công khai để chọn mẫu tương tác. [Kubernetes Quickstart](https://docs.versusincident.com/#/agent/kubernetes/quickstart) · [Webhook Quickstart](https://docs.versusincident.com/#/webhook/quickstart) · [Shadow Mode](https://docs.versusincident.com/#/agent/shadow-mode) · [AWS Quickstart](https://docs.versusincident.com/#/agent/aws/quickstart)

## Thiết kế dashboard

**Điều hướng chính:** Overview, Incidents, Workloads, Changes, FinOps. Đặt Approvals trong Changes và dùng liên kết từ incident. Đặt kết nối, AI provider và audit trong Settings theo quyền. Giữ URL có thể chia sẻ cho incident, workload và các bộ lọc đủ điều kiện.

**Overview:** thanh chọn cluster, namespace và thời gian. Trên cùng là sự cố đang cần xử lý, workload suy giảm và tình trạng kết nối. Hàng đợi incident chiếm phần chính của màn hình, ưu tiên severity, workload, owner, tuổi sự cố và bước tiếp theo. Khu vực bên cạnh hiển thị thay đổi liên quan và approval đang chờ. Từng nguồn hiển thị thời điểm thu thập và trạng thái đang tải, rỗng, một phần, cũ hoặc lỗi. Chỉ hiện số đo tổng hợp khi có nguồn đủ phạm vi.

**Incident workspace:** tiêu đề nêu service/workload, severity, ảnh hưởng đã ghi nhận, owner và trạng thái xử lý. Timeline hợp nhất các observation, release và quyết định có liên kết đến nguồn. Tab Evidence đưa đến đoạn log/event cụ thể. RCA trình bày kết luận có bằng chứng, giả thuyết và dữ liệu còn thiếu dưới dạng nội dung đọc được. Hành động chính theo trạng thái dẫn tới runbook, preview, approval hoặc xác minh. Phân biệt trạng thái quan sát của collector với trạng thái xử lý của con người.

**FinOps:** dùng chung bộ lọc phạm vi, đặt nguồn CSV/AWS và độ mới cạnh tiêu đề. Ưu tiên tổng chi phí, chênh lệch, waterfall và bảng drill-down theo account/service/team. Tách dự báo, giả định và độ phủ khỏi số đã ghi nhận. Giữ AWS inventory và bản đồ phụ thuộc ở giai đoạn sau để xây trên dữ liệu có nguồn.

**Khả năng sử dụng:** thiết kế cho desktop có bảng dữ liệu và mobile có hàng đợi rồi trang chi tiết riêng. Kiểm tra bàn phím, focus, screen reader, contrast và trạng thái mạng chậm. Chọn ngôn ngữ và múi giờ theo tùy chọn người dùng thay cho chuỗi tiếng Anh/Việt trộn lẫn và timestamp cố định trong màn hình incident.

## Các mốc triển khai và nghiệm thu

| Mốc | Phạm vi | Tiêu chí bàn giao đề xuất |
|---|---|---|
| **0. Xác lập phạm vi phát hành** | Lập bảng capability theo demo/lab/đã nghiệm thu live, sửa nhãn tenant và IaC gây hiểu nhầm, khóa tính năng thử nghiệm trong bản phát hành. Chốt giấy phép trước khi công bố source và rà nội dung sẽ đóng gói | Hướng dẫn phát hành khớp source và artifact được kiểm thử. Demo dùng dữ liệu tổng hợp. CI chạy API memory/Postgres, web build, OPA và smoke test |
| **1. Community beta** | Onboarding cluster read-only, Overview + Incident workspace, owner và vòng đời incident, Alertmanager, runbook/postmortem. Tái sử dụng endpoint và quyền hiện có | Người mới cài sạch và thấy incident mẫu trong 15 phút; link giữ scope đúng sau refresh; viewer không có đường thực hiện thay đổi; luồng điều tra dùng được ở 390px và bằng bàn phím |
| **2. Pilot vận hành miễn phí** | Instance riêng, Helm release có nâng cấp, backup/restore, SSO, cảnh báo qua một provider và GitOps pilot. AWS FinOps read-only theo nhu cầu khách đầu tiên | Có biên bản test cài mới, nâng cấp, restore, mất kết nối collector, retry/ack và audit. Một ca khách hàng đi từ điều tra đến xác minh có bằng chứng. Đo thời gian triage, tỷ lệ giao thông báo và thời gian restore để chốt cam kết hỗ trợ |
| **3. SaaS và mở rộng** | Cô lập dữ liệu, webhook, job, cache, export, audit, AI quota, credential và dữ liệu backup theo tenant. Sau đó cân nhắc AWS inventory, SLO và anomaly detection | Kiểm thử âm xuyên tenant cho từng bề mặt đọc/ghi và từng job nền; diễn tập khôi phục và xóa dữ liệu theo phạm vi tenant; chạy shadow có review trước khi bật cảnh báo |

Mọi thay đổi vận hành giữ nguyên approval hash, TTL, phân tách người tạo/người duyệt, hai người duyệt production, execute một lần, OPA fail closed, sandbox, scrubber và audit append-only. Test dương và âm đi cùng từng guardrail. Cloud apply thật cần một đợt nghiệm thu riêng cho plan artifact, identity, state locking, runner và xác minh kết quả.

## Phát hiện ảnh hưởng đến phát hành

- [Tenant scope API](../apps/api/app/routes_ops.py#L239) hiện báo `deployment_mode: single_tenant` và `isolated: false`. Cô lập nhiều khách hàng vẫn nằm ngoài phạm vi release Community.
- [IaC endpoint](../apps/api/app/routes_iac_cloud.py#L580) ghi `iac.plan_validated` khi metadata đã qua policy và approval. Yêu cầu cloud apply thật bị từ chối trước khi consume approval. Xem [hướng dẫn IaC](IAC-OPERATIONS.md).
- [Màn hình incident](../apps/web/app/incidents/page.tsx) có timeline, Evidence và bản tóm tắt RCA. [Overview](../apps/web/app/now/page.tsx) liên kết đúng scope và workload hoặc incident. Vòng đời ack/resolve thủ công còn mở.
- [Checklist](CHECKLIST.md) còn các mục nghiệm thu cloud identity, state, RCA và Helm/HA. Lần rà soát này chưa tìm thấy file LICENSE của dự án. Các claim trong README và báo cáo lịch sử cần đối chiếu với một release cụ thể.
- **Kiểm chứng cục bộ:** 755 pytest đạt, 197 bỏ qua; 24 test web đạt; Next.js production build và `docker compose config -q` đạt. Docker daemon chưa kết nối, chưa chạy mới Postgres, OPA hay sandbox tích hợp. Chưa nghiệm thu browser, VPS, cloud hoặc luồng provider trong đợt này.

## Lộ trình bản tải về cho Kubernetes và AWS

AIOps cần hỗ trợ hai chế độ độc lập. Chế độ Kubernetes kết nối một hoặc nhiều cụm mà không cần tài khoản AWS. Chế độ AWS kết nối tài khoản được cấp quyền mà không cần kết nối một cụm Kubernetes của khách hàng. Đội vận hành EKS có thể bật cả hai và liên kết dữ liệu khi có định danh tài nguyên đối chiếu được.

| Mốc | Phần triển khai | Điều kiện qua mốc |
|---|---|---|
| **A. Gói tải về tái lập được** | Phát hành từ tag, image OCI theo phiên bản, Helm chart cho cụm quản lý và đường Compose cho demo/đánh giá cục bộ. Có cấu hình mẫu, demo tổng hợp, checksum, SBOM và hướng dẫn cài/gỡ/nâng cấp. Kiểm tra giấy phép và phạm vi đóng gói | Từ máy sạch, cài qua tài liệu và xem incident mẫu trong 15 phút. Cài lại bằng cùng phiên bản cho kết quả tương đương. Kiểm tra upgrade và giữ dữ liệu |
| **B. Kubernetes read-only** | Onboarding kiểm tra DNS/TLS, kết nối API, RBAC và namespace. Thử kind, EKS và một cụm tự quản lý theo ma trận phiên bản đã công bố. Làm Overview, Workloads, Incident workspace và deep link theo scope | Gắn cụm demo và phát hiện incident thật từ workload thử nghiệm. Test ACL, token hết hạn, lỗi API và dữ liệu cũ. Hai cụm có namespace trùng tên vẫn giữ đúng phạm vi. Qua browser QA desktop/mobile và bàn phím |
| **C. AWS read-only** | Bắt đầu với một tài khoản và một vùng đã xác thực, dùng STS role ngắn hạn. Nghiệm thu Cost Explorer/Billing View, sau đó thêm inventory và thay đổi từ nguồn được cấp quyền. Mở nhiều account/region sau khi quota, ACL và dữ liệu thiếu hoạt động đúng | Xác nhận account đang đọc, phạm vi billing và region. Mất quyền, role hết hạn, throttling và dữ liệu billing chưa có được hiển thị đúng. Số liệu FinOps đối chiếu được với nguồn trong cùng kỳ, currency và cost basis |
| **D. Pilot vận hành miễn phí** | Một instance riêng mỗi đội tham gia. Alertmanager và một kênh nhận thực tế, owner/ack/resolve, postmortem, SSO và audit export. Bổ sung Prometheus/SLI/SLO cho dịch vụ pilot và GitOps có approval | Diễn tập incident từ cảnh báo tới xác minh. Ghi nhận thời gian triage và restore. Test TLS/SSO, mất kết nối collector, retry/ack, nâng cấp và backup/restore |
| **E. Mở rộng có bằng chứng** | Mở rộng phiên bản/distro Kubernetes, kiến trúc image và vùng/partition AWS theo nhu cầu và kết quả CI. Bổ sung topology, cost anomaly và shadow detection. Nghiệm thu riêng thực thi Kubernetes và IaC production | Mỗi môi trường được công bố có smoke test và known limitations. Mọi write action đạt guardrail hiện hành và xác minh được kết quả tại môi trường mục tiêu |

### Ma trận hỗ trợ và cấu hình trước khi kết nối

- **Kubernetes:** công bố phiên bản API, distro, kiến trúc CPU và chế độ kết nối đã kiểm thử. Khởi đầu bằng kết nối API cho cụm có đường mạng phù hợp. Với private cluster, bổ sung collector triển khai trong cụm và kết nối outbound sau khi kiểm chứng định danh, TLS, rotation và cách ly scope.
- **AWS:** công bố account/region/partition, nguồn chi phí và quyền theo từng tính năng. Bắt đầu từ AWS commercial partition. AWS Organizations, nhiều account, GovCloud và China đi theo các hàng riêng trong ma trận sau nghiệm thu. Với triển khai managed, role cross-account theo khách hàng cần binding và xác minh riêng.
- **Preflight:** kiểm tra được identity, quyền, endpoint, dữ liệu và giới hạn trước khi bật connector. Trang Connections chỉ rõ khả năng nào đã sẵn sàng và lần thu thập thành công gần nhất. Khuyến nghị cài demo bằng dữ liệu tổng hợp trước khi nhập production.
- **Kênh phát hành:** một tài liệu support matrix gắn với phiên bản release, changelog, hướng dẫn backup/restore và nâng cấp. Tài liệu của mỗi bản phát hành ghi rõ phạm vi hỗ trợ và quy trình bàn giao. Cloud write và môi trường ngoài ma trận phải có mốc nghiệm thu riêng.
