# GĐ2 tiếp nối / GĐ3 khởi đầu — 08/11/2026

## Trạng thái thực tế

**Chưa nghiệm thu trọn GĐ2 hoặc GĐ3.** Đây là các phần đã code/test và chuẩn bị triển khai; bảng dưới giữ riêng những phần cần cấu hình hoặc hạ tầng thật. Không biến unit test/mock thành bằng chứng tích hợp thật.

| Phần | Đã bổ sung | Còn thiếu để nghiệm thu rộng |
|---|---|---|
| Undo | Deployment revision tường minh; controller UID/namespace; ReplicaSet UID/template hash bind; JSON Patch test UID/RV + replace template qua file tạm sandbox | StatefulSet/DaemonSet undo; encrypted full snapshot/restore manifest tùy ý |
| Restart | RollingUpdate StatefulSet/DaemonSet ở API; chặn OnDelete, partition>0, DS không có node | Chưa chạy thật hai controller này trong phiên |
| Preview | Chạy dry-run/diff thật; chỉ persist projection image/resources/replicas/hashes và typed action | `kubectl diff` apply semantics không diễn tả đủ JSON Patch deletion; template review đầy đủ qua kênh quản trị |
| Recovery | Inverse resource CPU/memory về giá trị cũ đã tồn tại, approval riêng; forward phải succeeded | Chưa hỗ trợ xóa field, arbitrary restore, kiểm Prometheus/patch rollback thật |
| Read-only UX | Public execution_configured; báo read-only, khóa preview khi thiếu tham chiếu; flag không phải readiness | Remote preview adapter/worker production, Temporal/executor VPS |
| Watcher | Poll mặc định 5s, config 1–60s | Sáu ca lab với watcher độc lập đã đạt; latency lấy mẫu 5s, chưa đo SLO dưới tải |
| GitOps detection | Marker ở Pod template, Flux annotations | Argo/Flux thật và owner chain đầy đủ |
| GĐ3.3 | Post-mortem Markdown draft, authenticated namespace ACL, audit; timeline/RCA/hash/action correlation | MTTR/resolved workflow chưa có nên xuất unknown; giới hạn 200 approval gần nhất |
| GĐ3.4 | Telegram/email opt-in, first detection dedup, TLS, minimal payload, no raw errors | Credentials/đích nhận, live delivery, durable outbox/retry, inbound/approval, phone/on-call |
| LLM | Groq compatible provider + Free Plan preset; model/key/rates cấu hình | Key chưa có; chưa RCA thật/eval semantic; free quota theo tài khoản |
| GitHub | Repo người dùng chọn paviliondd/aiops-platform, SSH remote đọc được | Runtime PR adapter/content-bound approval/path allowlist/GitHub App chưa triển khai |
| Runbook Memory | Chưa triển khai | pgvector + lifecycle/approval/recovery/admin consent/eval |

## An toàn và thay đổi API

- Undo không lưu Pod template nguyên văn trong approval/DB. Chỉ UID/name/revision/hash của ReplicaSet; khi execute đọc lại và so sánh. Patch có thể chứa literal env nên truyền bằng file read-only tạm trong sandbox, không qua argv.
- Raw kubectl diff có thể in env/annotation ở các dòng ngữ cảnh. Mọi preview nay giữ exit code/timed_out và projection an toàn, không persist raw stdout/stderr. Nếu dry-run/diff timeout, không tạo approval.
- Spec/UID/config/namespace/GitOps guard, approval TTL/production votes, OPA, sandbox và one-use vẫn bắt buộc. Không retry mutation unknown.
- JSON Patch undo khác apply semantics: kubectl diff có thể exit 0 dù template replacement loại một annotation. Review hash trước/sau và schema action; server dry-run dùng chính JSON Patch có precondition.
- `POST /api/clusters/{id}/proposals`: optional `incident_id`, phải đọc được incident và cùng cluster/namespace. Đây là correlation do operator chọn, không xác nhận nguyên nhân.
- `GET /api/incidents/{id}/postmortem`: viewer + registry/namespace ACL; export không có raw evidence/diagnostics; untrusted RCA nằm trong code block Markdown; không suy diễn MTTR/healthy từ Pod biến mất.
- `GET /api/integrations/status`: admin-only, không có key/recipient; báo rõ GitOps PR/voice/escalation chưa bật.
- Notification delivery best-effort sau first insert. Lỗi gửi không làm hỏng evidence; audit channel/status, không exception text. Không có command hoặc quyền phê duyệt nhận từ Telegram/email. Không có thông báo thật được gửi trong phiên khi chưa cấu hình đích nhận.

## Kiểm chứng

- Full Postgres suite: **650 passed / 14 skipped**, database fixture riêng `aiops_test`, không chạy reset fixture vào DB vận hành.
- Web build/TypeScript đạt. OPA **31/31**. Memory **540 passed / 124 skipped**; auth **3/3**.
- Kind `aiops-phase2`, namespace `aiops-lab`: script tạo restart fixture bằng approval riêng, rồi undo revision được giữ lại; server dry-run/diff/sandbox thật, chưa approve bị chặn, template khôi phục đúng, replicas giữ nguyên, rollout ready, replay bị chặn, audit hợp lệ. `validation/phase2-3/undo-lab.json`.
- Generator onboarding **10 test** dương/âm; reader RBAC server dry-run trên kind đạt, không apply quyền mới. `scripts/render_cluster_onboarding.py` không kết nối cluster hoặc tạo credentials.
- Groq/Telegram/SMTP tests dùng transport giả. Không tính đây là gọi model hoặc gửi alert thật.
- Các lần đầu script lab đã phát hiện test harness quá chặt về diff exit1 và việc revision annotation có thể được controller đánh số lại sau undo; đã sửa capture template trước execution. Có lần dry-run bị resourceVersion churn: chỉ tạo lại read-only preview giới hạn, không retry execution. Lần cuối full script đạt.

## Hướng dẫn cấu hình

- [Kết nối cluster mới](CONNECT-NEW-K8S-CLUSTER.md): RBAC reader/executor opt-in, namespace identity, projected token và rotation, remote credential broker, registry/ACL, checks dương/âm, metrics/AI, sandbox/Temporal, rollback và gỡ connector.
- [LLM/GitHub/Telegram/email/on-call](CONFIGURE-INTEGRATIONS.md): preset free, API key và tài khoản coding khác nhau, Secret env, repo target, adapter limits và cấu hình đích nhận.
- VPS đã có file `/opt/aiops/shared/vps/integrations.env` quyền 0600, giữ nguyên nếu đã có; chưa đọc/in giá trị. Chủ tài khoản cần điền credentials trực tiếp rồi mới bật/tự kiểm thử.

Các checkpoint cũ là lịch sử. Xem phần rollout bổ sung ở cuối báo cáo để biết bản nào thực sự chạy trên VPS.


## Bổ sung nghiệm thu và rollout thật

- Source ứng dụng `fec34b1` đã push nhánh `codex/phase2-3-20261108`. API/Web/collector build/load/rollout trên VPS đạt, 8/8 Deployment Ready và 2 PVC Bound. Source deployment lấy từ commit, bỏ ảnh QA khỏi archive build; archive SHA256 `e4946994e9c8eabf3eb455f349ebb98dbd15f26f7504364d9a6a34889559a6b0`. Shared secrets giữ nguyên, DB backup tại `/var/backups/aiops/fec34b1`, rollback deployment/config tại release này; chưa restore/offsite backup mới.
- Browser SSO hiện có được tái xác thực bình thường, không đọc mật khẩu. Post-mortem tải thật thành Markdown 1897 bytes, không raw evidence và MTTR chưa xác định; ảnh `images/postmortem-vps.png`. UI Undo hiện revision đích, read-only notice và nút preview disabled khi executor chưa cấu hình.
- Telegram: cấu hình ban đầu dùng username của chính bot làm đích. getChat phân giải ra ID bot và test gửi thất bại; không coi là delivery đạt. Đã tắt tạm, đối chiếu duy nhất tin `/start` có mã setup do chủ dự án gửi trong private chat, cập nhật đúng numeric chat ID mà không in đích nhận. Secret riêng chỉ token/chat được mount API/collector; enable riêng Telegram rồi rollout restart để nhận Secret/ConfigMap mới. Test tối thiểu được Telegram trả sent, audit hợp lệ. Groq/email/phone/GitOps PR vẫn chưa bật. Không ghi bot token/chat ID vào Git/artifacts.
- Audit runtime đã ghi release/configuration và hai kết quả test notification (failed/sent) bằng actor bảo trì `deployment-admin`; sau cấu hình có 50 entries hợp lệ. Reader đọc được Pod demo; HTTP public 200, anonymous integrations 401. VPS không có write credential Kubernetes và không gọi LLM thật.
- Sáu Pod lỗi thật: CrashLoopBackOff, OOMKilled, ImagePullBackOff, CreateContainerConfigError, FailedScheduling, Evicted bằng giới hạn ephemeral storage của riêng Pod. Watcher chạy process độc lập polling 5s, harness không tự collect; 6/6 incident được lưu, fake env secret không có trong evidence, audit valid. Tổng fixture 64.1s, latency lấy mẫu 5s (0 nghĩa là worker thấy trước harness, không phải độ trễ bằng 0). Đã dừng worker thử và dọn đúng Pod nonce; không gây node-wide memory/disk pressure. Artifact `validation/phase2-3/chaos-lab.json`.
- Resource patch + inverse approved thật trong sandbox đạt, giữ giá trị cũ chính xác và chặn replay; cuối cùng khôi phục baseline Pod template bằng exact approved revision và rollout Ready. Artifact `validation/phase2-3/resource-rollback-lab.json`. Đây là direct approved rollback integration, chưa automatic timer/Prometheus.
- Watchdog được bổ sung guard: thiếu generation => unknown; rollout còn surge/old replicas, thiếu updated/ready hoặc Progressing=False không được coi healthy dù metric tốt. Test dương/âm đạt. Phần source API bổ sung này được rollout theo commit kế tiếp; không suy ra đã chạy từ tag fec34b1.
- Hạn chế kỹ thuật còn lại: RCA orchestration hiện direct gateway, chưa LangGraph/eval provider thật; Temporal rollback cần cơ chế gắn approval sau forward (binding hiện tại chỉ hợp lệ với spec lúc propose), chưa nghiệm thu automatic rollback end-to-end; chưa có encrypted full snapshot/arbitrary restore. Không tick các DoD đó vì có resource inverse hoặc unit test.

### Rollout guard watchdog đã hoàn tất

API/collector `82c3094`, Web `fec34b1`; `/opt/aiops/current` trỏ release `82c3094`, `.local` nối shared. 8 Deployment ready/2 PVC Bound, HTTPS/readiness/reader đạt; runtime guard old-ready/new-rollout trả degraded; audit 51 entries hợp lệ. Telegram bật/test sent; LLM/email/executor vẫn chưa bật. Backup hai DB mới ở `/var/backups/aiops/82c3094`, rollback deployment YAML ở release tương ứng. Chưa restore/offsite backup mới.

## Checkpoint Temporal/GitOps/Memory — mới nhất 08/11

Các giới hạn Temporal ở phần lịch sử phía trên đã được bổ sung: API gắn inverse approval sau forward, durable workflow 180s, CA riêng cho Prometheus, link rollback trong execution/post-mortem. Lab thật xác nhận resource forward degraded → approved inverse succeeded → healthy, audit hợp lệ, baseline restored. Owner UID chain được kiểm tra trước khi dùng tên workload cho metrics/RCA; không cho AI nhắm workload khác cùng namespace.

GitOps runtime đã có service/API/UI `/gitops`, fixed GitHub API, Deployment JSON allowlist, content-bound PR không main push/auto-merge/cluster-write, unknown không replay. Chưa có installation token/path thật nên chưa tạo PR runtime. Source branch push không được dùng thay nghiệm thu PR của sản phẩm.

Runbook đã có service/API/UI `/runbooks`, storage memory và pgvector thật, lưu/quản lý sau approval Admin riêng, healthy/no rollback/TTL/revision, chỉ gợi ý exact context và không tự chạy. Vector dùng lexical feature hashing cục bộ. Chưa có feedback các lần tái sử dụng hoặc chỉnh action tự do; action mới cần ca thực thi đã kiểm chứng. Flag VPS giữ false, không thay DB image/PVC. PostgreSQL VPS thực tế dùng image pgvector nhưng extension chưa cài trong database; chưa nghiệm thu cấu hình này từ việc image tồn tại.

Regression cuối lát cắt: 720 passed / 14 skipped trên PostgreSQL 16 + pgvector 0.8.7; 581 passed / 153 skipped memory; OPA 31/31; Web production build/TypeScript đạt 14 routes. Skips gồm test backend khác và phần tùy chọn, không coi là tất cả đã chạy. Artifact summary được cập nhật; các số cũ giữ làm lịch sử.

## Checkpoint cuối phiên — 5036269

API/collector/Web cùng commit `5036269`, branch đã push GitHub. Runbook bổ sung reuse qua fresh preview/approval, origin revision trong execution, feedback success/failure/unknown từ kết quả thật (SQL aggregate, không tự khai), Admin replace bằng source healthy cùng context, immutable image digest + workload UID guard. Extension pgvector 0.8.7 đã được DBA cài trên image sẵn có sau backup/restore thử; runtime aiops_runtime query được bảng trống và flag bật. Chưa có ca source hot-fix healthy trên VPS vì executor chưa cấu hình.

Notifications chuyển sang durable outbox admission atomic với incident mới, SKIP LOCKED claim, lease, tối đa 3 retries chỉ khi provider 429 xác định, unknown không replay và revision guard khi đổi người nhận. `/alerts` là admin dashboard thật, không hiển thị credentials/recipient. VPS bật outbox/Telegram, queue trống; không backfill incident cũ và không gửi thêm test. Telegram test sent trước đây là adapter trực tiếp, **chưa thay nghiệm thu live provider send qua outbox**. Ack/requeue/escalation/voice và Alertmanager inbound còn thiếu.

Regression: 757 Postgres/pgvector passed +14 skipped; 602 memory passed +169 skipped; 31 OPA; Web build/TypeScript đạt 15 routes. 8/8 Deployment Ready, 2 PVC Bound, API ready nội bộ postgres/redis/opa true, reader 1 Pod; anonymous outbox 401. Audit 61 entries valid. Backup `/var/backups/aiops/5036269` restore thật vào DB tạm đạt (AIOps 7 bảng với vector/runbooks, Keycloak 101), dọn DB tạm. Outbox là schema additive sau backup trước rollout; queue mới vẫn trống. Chưa có offsite backup/reboot nghiệm thu.

Chủ tài khoản yêu cầu reset khi quên mật khẩu. Đã reset **riêng aiops-admin**, ghi `/root/aiops-access.txt` 0600, login SSO thật thành công. Credential Keycloak admin cũ không xác thực được nên dùng recovery service account chính thức trong cửa sổ SSO dừng ngắn; đã xóa client/service user/Job/Secret tạm và file credential tạm, platform-admin không đổi. File handoff đánh dấu credential Keycloak cũ không còn được xác minh. Không có password/token trong Git/report/audit. Runbook khôi phục: RECOVER-ACCESS.md.

Browser: GitOps không target → proposal disabled; Memory controls/read-only not-found đúng storage; Alerts hiển thị channel/outbox enabled và counts 0. Cả ba ở 390px không tràn ngang, viewport đã trả về mặc định. Ảnh `images/{gitops,runbooks,alerts}-vps.png` và `-mobile.png`.

**Chưa nghiệm thu toàn bộ GĐ2/GĐ3:** LLM thật/semantic injection eval và LangGraph orchestration; snapshot/restore rộng hơn và Argo/Flux thật; runtime GitHub PR bằng token/path ứng dụng; executor production với đúng identities/approvers; Memory source live trên VPS và delivery outbox thật; ack/on-call còn thiếu. Không sửa tick tổng thể để che các phần này. Email/Groq chưa có keys, GitOps chưa target/token, voice là nhu cầu tương lai của chủ dự án. Hướng dẫn cluster/integrations đã có đủ các bước cấu hình hiện hỗ trợ và giới hạn.


## Đối chiếu owner khi tạo proposal — 09/11/2026

Hot-fix liên kết incident, GitOps PR và tái sử dụng runbook cùng kiểm tra UID từ evidence trước khi tạo approval. Nếu controller đã bị thay thế hoặc evidence ghi nhận owner không phân giải được, hệ thống từ chối. Kiểm thử GitOps xác nhận không gọi GitHub khi UID đã đổi. Incident cũ thiếu trường owner giữ khả năng liên kết thủ công. Approval mới vẫn gắn UID/spec/config hiện tại và execution kiểm tra lại trước khi ghi.

API `f12b408` chạy trên VPS. Hai backend đã kiểm tra các trường hợp khớp UID, UID đổi, sai workload, thiếu owner và marker Flux. Xem [bằng chứng rollout](REPORT-VPS-DEPLOYMENT.md). Executor, LLM và GitOps targets vẫn chưa cấu hình trên VPS. Chưa nghiệm thu đầy đủ GĐ2 và GĐ3.
