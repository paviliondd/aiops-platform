# Báo cáo triển khai Giai đoạn 1–2

Ngày: **07/11/2026**. Môi trường: macOS Apple Silicon, Docker Desktop, Python 3.12, cluster kind riêng `aiops-phase2` (Kubernetes v1.37.0), namespace `aiops-lab`. Chưa kết nối cluster của khách hàng hoặc production. Không gọi LLM thật theo lựa chọn của chủ dự án; provider được mô phỏng trong test.

## 1. Kết luận và mức độ hoàn thành

**GĐ1 đã được bổ sung kiểm chứng thực tế quan trọng. GĐ2 có một luồng MVP chạy thật từ cluster tới incident và từ approval tới sandbox mutation/Temporal. Chưa nghiệm thu toàn bộ GĐ2 và chưa production-ready.** Không quy đổi số test hoặc giao diện thành phần trăm hoàn thiện sản phẩm.

Phần chưa đầy đủ: restart/undo trong executor mới, hoàn tác resource patch/arbitrary manifest, dữ liệu Prometheus thật, trải nghiệm PR GitOps, kiểm thử toàn bộ fault trên cluster và connector cho cluster private/NAT. Các giới hạn được tách rõ ở ma trận dưới; không đánh dấu đã hoàn tất vì chỉ có code hoặc mock.

## 2. So với trạng thái ban đầu

Ban đầu chỉ có nền approval/OPA/audit và giao diện preview; `execute` trả argv. Phiên này đã:

- Khởi động Docker, build API/web/sandbox, chạy Postgres/Redis/OPA/Keycloak/Temporal thật.
- Tạo cluster kind tách biệt, không dùng kubeconfig hiện tại hoặc cluster có sẵn của người dùng.
- Tạo reader ServiceAccount không đọc Secret/không ghi; executor lab chỉ tác động Deployment `web`.
- Đọc Pod, log/events thật qua API Kubernetes, CA verification và token ngắn hạn.
- Lưu incident và evidence đã scrub trong Postgres; dedup qua fingerprint và claim RCA nguyên tử.
- Tạo preview dry-run/diff, bind approval với cluster/config hash/UID/spec hash và snapshot resources/replicas.
- Thực thi scale thật trong container tạm thời, OPA thật, chống chạy lặp; dispatch Temporal thật.
- Thêm watchdog 180 giây, kết quả rollout + metrics, rollback scale chỉ khi có approval riêng hợp lệ.
- Thêm giao diện `/clusters` dùng API thật, xem log hiện tại/trước restart, incident/evidence/AI, đề xuất scale, xem diff/target trong Approvals và kiểm tra kết quả execution.

## 3. Ma trận Giai đoạn 1

| Mục | Kết quả phiên này | Giới hạn |
|---|---|---|
| 1.1 Monorepo/Compose | Build API/web thật, dependency containers chạy, `/ready` đạt | Compose vẫn dành cho dev |
| 1.2 OIDC/RBAC | PKCE login, JWT signature/issuer/role, code replay denial và logout trên Keycloak thật; trình duyệt admin login thành công | SessionStorage, chưa có BFF production |
| 1.3 Audit | Tests memory/Postgres, audit hash chain được verify sau mutation thật | Chưa có external anchor chống truncation |
| 1.4 Scrubber | Áp dụng cho log/evidence/prompt/output, loại env khỏi manifest projection | Regex/entropy không phải bảo đảm phát hiện mọi secret tùy ý |
| 1.5 Typed action schema | Giữ schema/build_argv, validate RCA Plan; trường shell/ngoài schema bị chặn | Executor mới chỉ scale/resources patch |
| 1.6 OPA | Policy thật đạt 31/31 test; được gọi khi create và consume | Chưa có chính sách IaC chuyên sâu |
| 1.7 Approval | TTL/hash/người khác duyệt/production hai người/one use; bổ sung cluster binding | Legacy approval không có target binding nên vẫn không chạy thật |
| 1.8 Sandbox | Image full toolchain build thật; selftest network-none/read-only/cleanup; proxy baseline allow/deny và proxy lab riêng allow API | Proxy dev cũ; chưa Kubernetes Job runner production |
| 1.9 Gateway | Hai provider/fallback, usage, giới hạn; bổ sung lock ngân sách chia sẻ, finite-price validation, giữ chi phí dự phòng khi request lỗi chưa rõ | Không gọi provider thật, chưa task routing/cached-token accounting |

### Lỗi SSO thực tế đã sửa

Navbar gọi `getAccessToken()` khi chưa có token và xóa luôn PKCE state/verifier đang chờ callback. Sửa để việc đọc phiên anonymous/expired không hủy login đang diễn ra; thêm guard tránh callback exchange hai lần trong React Strict Mode. Ba test frontend hồi quy đạt, rồi xác nhận login bằng trình duyệt thật. Proxy Squid dev còn có lỗi không ghi được `/dev/stdout` dưới user proxy; đã chuyển access log sang `/var/log/squid/access.log`, xác nhận selftest proxy allow/deny đạt. Protocol test riêng trước đó không đủ để phát hiện lỗi tương tác frontend này.

### Ngân sách LLM

Memory store dùng mutex chia sẻ; Postgres dùng advisory session lock để tuần tự hóa quyết định chi phí giữa nhiều API/worker. Input estimate dùng UTF-8 bytes thay vì ký tự/3 và có allowance framing; vẫn là ước lượng, chưa tokenizer/count API theo provider. Request thất bại chưa rõ billing giữ chi phí dự phòng và tính vào spent, giảm nguy cơ fallback gọi quá trần. Các mức giá phải được cấu hình đúng; giá 0 vẫn có nghĩa cost tracking không đầy đủ. Không tuyên bố đây là hard spend cap của nhà cung cấp.

## 4. Ma trận Giai đoạn 2

| Mục | Đã triển khai | Đã xác minh thật | Còn lại |
|---|---|---|---|
| 2.1 RBAC | Registry nhiều cluster, HTTPS/CA, token TTL, ACL theo sub/namespace; reader/executor tách biệt | `can-i`: đọc pods/log được, đọc secrets/patch/deletenamespace bị từ chối cho reader | Onboarding UI, credential federation/rotation và cluster private connector |
| 2.2 Watcher | Worker polling namespace 15s, sáu signal; BackOff restart → CrashLoop | CrashLoopBackOff trên kind được ghi vào incident | Watch resourceVersion/410/reconnect; chaos thật cho các signal còn lại; SLA vài giây chưa đo |
| 2.3 Context | Pod projection, events, log hiện tại/trước restart, scrub trước DB; context giới hạn; Prometheus adapter có freshness/finite checks | Pod/log/event thực tế; metrics thiếu được ghi unavailable | Prometheus thật/auth/private CA; UI manifest/diff sâu hơn |
| 2.4 Dedup/severity | Unique fingerprint trên Postgres, số lần ghi nhận, RCA một lần claim | Incident lặp dùng cùng ID; concurrency tests | Scoring SRE theo impact/SLO, lifecycle resolved/reopened, chống storm đa cluster |
| 2.5 RCA | Server-owned instruction, untrusted evidence wrapper, Plan JSON validation, cấm cross namespace/shell | Provider mock; invalid output bị chặn; không sinh RCA giả nếu gateway tắt | Provider thật, eval semantic adversarial; state machine gọn thay LangGraph ở MVP |
| 2.6 Preview | Sandbox server dry-run + kubectl diff cho scale/resources patch; bind hash | Scale preview thật | Restart/undo preview và UX đầy đủ |
| 2.7 Dashboard | `/clusters` live Pods/log/incidents/evidence; AI action; scale proposal; Approvals xem binding/result | SSO → chọn cluster → tải Pods → log và incident thật trên browser | GitOps PR button/integration, timeline/recovery UX/mobile QA |
| 2.8 Hot-fix | Temporal workflow, durable execution claim, snapshot trước mutation, OPA/hash/UID/spec/config checks, sandbox scale/patch, không replay | Scale Deployment lên 2 và 3 replicas; Temporal + Postgres + OPA + Docker thật | Restart/undo, reconciliation unknown, outbox, Job runner và job-scoped credentials production |
| 2.9 Watchdog | Timer 180s; rollout + error-rate/latency verdict; missing metrics = unknown; approved scale inverse | Temporal timer + kiểm rollout thật; inverse approval/deny paths ở test | Metrics thật; auto rollback toàn trình thật; resource patch/arbitrary manifest restore; UI rollback |
| 2.10 GitOps detect | Nhận ArgoCD/Flux markers; chặn hot-fix workload đã nhận diện với `gitops_requires_pr` | Unit tests markers/denial | Argo/Flux thật, owner-chain discovery đầy đủ và PR adapter |

**Không tick cả GĐ2 là hoàn thành.** Luồng MVP chạy thật không đồng nghĩa tất cả DoD phía trên đã được nghiệm thu.

## 5. Bằng chứng kiểm thử

Kết quả cuối phiên được cập nhật ở phần “Kết quả cuối” cuối báo cáo. Log máy nằm trong `.local/`, không đưa thư mục này vào artifact vì chứa credential lab. Các bản JSON đã chọn lọc và log không chứa credential được sao chép sang `docs/validation/phase-1-2/`.

Đã kiểm chứng:

- pytest trên RAM và Postgres thật; fixture chỉ reset database `aiops_test`, không dùng DB `aiops` vận hành.
- Guardrails: sai cluster/namespace, token hết hạn, redirect/oversize response, schema lạ/shell, cross-namespace RCA, budget concurrency, content/target/config thay đổi, OPA deny, no approval, replay, response lost và rollback scope mismatch.
- OPA 31/31, Node auth tests 3/3, web build/TypeScript, Docker API/web/full sandbox.
- Keycloak protocol bốn vai trò; browser thật admin login + live cluster/log/incident.
- Sandbox network-none, read-only root, tool binaries, container cleanup; lab proxy deny example.com và allow K8s API.
- Mutation scale thật và đọc lại replicas; audit chain sau chạy vẫn hợp lệ.
- Temporal dispatch/activity/timer/recovery trong môi trường thật.

Chưa gọi LLM thật theo lựa chọn của chủ dự án. Các test output AI mô phỏng chỉ chứng minh validation và control flow, **không chứng minh độ đúng RCA hoặc miễn nhiễm prompt injection của model**.

## 6. File và API chính

- `apps/api/app/clusters.py`: registry/ACL/credential validation/read-only bounded Kubernetes adapter.
- `incidents.py`: context/scrub/dedup/Postgres/RCA claim và schema validation.
- `routes_clusters.py`: authenticated cluster/log/incident APIs.
- `execution.py`: sandbox preview, bound approval, target preconditions, one-use execution and durable outcomes.
- `routes_execution.py`, `temporal_worker.py`: dispatch và Temporal worker; không đặt credential vào workflow payload.
- `watcher.py`, `watchdog.py`: read-only collector, recovery verdict và rollback gate.
- `db.py`: CREATE IF NOT EXISTS cho incidents/executions; chưa có migration engine.
- `apps/web/app/clusters/page.tsx`: live operations UI; Approvals thêm preview/target/result.
- `deploy/k8s-rbac/`: lab reader/executor/workloads và proxy config.
- `scripts/setup_lab.py`, `refresh_lab_tokens.py`, `run_lab.py`, `verify_lab.py`, `verify_temporal_lab.py`, `verify_oidc.py`: tái lập và xác minh.

API và lệnh vận hành chi tiết: [CLUSTER-OPERATIONS.md](CLUSTER-OPERATIONS.md).

## 7. Rủi ro còn lại và việc cần ưu tiên

1. Chưa production-ready: Keycloak/Vault dev, sessionStorage, chưa migration/backup drill/HA/audit anchor.
2. Reader/executor hiện lấy token ngắn hạn từ file được hệ thống bên ngoài rotate. File lab không phải dịch vụ cấp credential production; không fallback token admin.
3. Direct API chỉ dùng khi có network reachability; private/NAT outbound connector chưa có. Không thể tuyên bố đã kết nối “mọi cụm” ở mọi topology.
4. Execution claim và consume approval chưa có transactional outbox; crash có thể để `claimed`/`running` không kết thúc. Hệ thống không tự chạy lại; cần đối soát, có thể phải tạo approval mới. Retry safety được ưu tiên hơn availability.
5. Watchdog mới kiểm sau 180s, chưa sampling liên tục/baseline đầy đủ; thiếu Prometheus không xác nhận phục hồi. Automatic rollback chỉ scale inverse có approval riêng.
6. RCA claim running/failed không tự reset/retry; chưa có quy trình UI phục hồi claim có audit.
7. Snapshot chỉ giữ replicas/resources cho action đang hỗ trợ, không giữ raw env/Secret. Chưa khôi phục toàn bộ manifest.
8. Model routing/task policy/cached usage chưa triển khai. Model names vẫn chỉ ở config; không tự đổi model của cuộc chat.
9. Giới hạn collector theo namespace/list pagination và response/context cap; chưa benchmark nhiều cluster, rate-limit hay alert storm.
10. Proxy và CLI toolchain cần hardening/update theo lịch; images OPA/proxy hiện dùng amd64 emulation trên Apple Silicon. Pin dependencies/SBOM/signing còn thuộc bước production readiness.

## 8. Kế hoạch để nghiệm thu toàn bộ GĐ2

- Hoàn thiện restart/undo và inverse resource patch có preview/preconditions/approval, test dương/âm.
- Triển khai Prometheus lab với metric lỗi/latency có kiểm soát, thực hiện fault → approved fix → watchdog → approved rollback thật.
- Kiểm tra đủ sáu loại lỗi trên kind; đo event-to-incident, RCA latency, recovery time và cost/incident.
- Nối RCA provider thật khi có cấu hình; chấm trên bộ incident đã biết, kiểm semantic injection và hallucination.
- Hoàn thiện lifecycle incident, recovery timeline, UX rollback/GitOps PR và mobile/a11y.
- Thêm durable outbox/reconciliation và Job runner/federation trước khi cân nhắc production.

## 9. Cách xem và dừng môi trường lab

Web: http://localhost:3000/clusters . Đăng nhập demo local; đọc log thật. Token lab hết hạn sau 10 phút, refresh bằng `.venv/bin/python scripts/refresh_lab_tokens.py` (không thay đổi workload), không gửi token vào chat. File registry chỉ chứa đường dẫn và metadata, không token.

Giữ cluster/container/database lab để xem lại. Không tự xóa cluster, volume hay dữ liệu. Dừng API/web/worker bằng Ctrl+C ở terminal tương ứng; Compose dependencies có thể dừng bằng `docker compose stop`. Proxy lab có thể dừng bằng `docker stop aiops-lab-proxy`. Xóa cluster/volume là thao tác khác, không tự thực hiện trong phiên này.

Không có `.git` trong workspace, nên chưa tạo commit/PR. Không publish mã hoặc credential ra dịch vụ bên ngoài.

## Kết quả cuối

| Kiểm tra | Kết quả |
|---|---|
| pytest với Postgres thật | **480 passed, 14 skipped** |
| pytest memory / `make test` | **410 passed, 84 skipped** |
| Node auth regression | **3 passed** |
| OPA policies | **31/31 PASS** |
| Full sandbox tự kiểm tra | **12 đạt, 0 lỗi**, cả proxy allow/deny |
| Web production build + TypeScript | Đạt, có route `/clusters` |
| Docker API/web/full sandbox build | Đạt; kubectl sandbox cập nhật v1.37.0 theo lab |
| API image dependency check | Postgres/Redis/OPA đều true |
| `/ready` live API | ready, cả ba dependency true |
| Keycloak protocol + JWT/API role | Bốn vai trò đạt; browser admin login/read cluster/log/incident đạt |
| Lab integration | CrashLoop incident + dedup, dry-run/diff, deny unapproved, scale thật 2 replicas, deny replay, audit chain hợp lệ |
| Temporal integration | Scale thật 3 replicas, durable timer **180 giây**, recovery **unknown** vì chưa có metrics |
| npm audit | **0 vulnerabilities** sau override PostCSS |
| Live LLM / real Prometheus / production | **Chưa kiểm chứng**, không diễn giải mock thành kết quả thật |

Các skip phụ thuộc backend memory/Postgres và test integration riêng; kết quả không đồng nghĩa 494 test đều đã chạy. Có một warning tương thích Starlette TestClient/httpx, không phải test failure. Các test lab/Keycloak/sandbox/Temporal ở script độc lập, không cộng vào số pytest.

Bằng chứng đã chọn lọc: [validation summary](validation/phase-1-2/summary.json), [pytest Postgres](validation/phase-1-2/tests-db.log), [sandbox](validation/phase-1-2/sandbox-selftest-final.log), [Keycloak](validation/phase-1-2/oidc-result.json), [lab](validation/phase-1-2/lab-integration.json), [Temporal](validation/phase-1-2/temporal-integration.json).

![SSO và cluster/log/incident thật](images/clusters-live.png)

Không đánh dấu toàn bộ GĐ2 hoàn tất; các giới hạn ở mục 4, 7 và 8 vẫn là công việc cần làm.
