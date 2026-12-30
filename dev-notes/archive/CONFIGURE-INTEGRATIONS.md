# LLM miễn phí, GitHub, Telegram/email và on-call

Cập nhật 08/11/2026. Tích hợp chỉ hoạt động sau khi có credentials và được quản trị viên bật; mã được deploy không đồng nghĩa đã gửi cảnh báo/gọi LLM/mở PR.

## Trạng thái và repo

Repo source người dùng chọn: `paviliondd/aiops-platform`. Có thể đọc Git remote qua SSH trong phiên phát triển. Runtime GitOps PR chưa bật: còn cần path manifest/Helm values được allowlist, base branch, GitHub App/PAT tối thiểu và approval gắn hash trước mọi thao tác ghi repo. Không dùng SSH root hoặc push thẳng main làm runtime GitOps adapter.

Admin xem trạng thái không chứa secrets qua `GET /api/integrations/status`; endpoint này không đổi cấu hình, gửi test alert hoặc gọi model. `pr_execution_enabled=false`, `voice_enabled=false`, `escalation_enabled=false` là trạng thái thực tế hiện tại.

## 1. Groq Free Plan để thử RCA

Tài liệu chính thức: [quota](https://console.groq.com/docs/rate-limits), [models](https://console.groq.com/docs/models), [OpenAI-compatible API](https://console.groq.com/docs/openai). Tại ngày kiểm tra, `openai/gpt-oss-120b` và `openai/gpt-oss-20b` xuất hiện trong bảng Free Plan; quota thực tế xem trên tài khoản. Không bảo đảm free tier cố định hoặc đủ tải production. Quota API và tốc độ đọc context khác chất lượng RCA.

Preset nằm ở `deploy/integrations/llm-providers.groq.json`. Model chỉ trong cấu hình. Giá 0 trong preset dành cho tài khoản free và không phải cơ chế chứng minh nhà cung cấp không tính phí; gateway báo cost tracking không có giá dương. Giữ tài khoản đúng free plan; không bật paid fallback hoặc auto-billing để vượt quota nếu chưa chủ đích.

1. Chủ tài khoản tạo API key qua console Groq và kiểm free quota; không gửi key qua chat/Git.
2. Lưu key trực tiếp trên VPS trong file riêng quyền 0600 ở `/opt/aiops/shared/vps/integrations.env`; chỉ dòng `GROQ_API_KEY=...` có giá trị thật. Dùng editor/password manager; không đặt key vào shell command/history.
3. Quản trị viên tạo/update Secret riêng từ file trên VPS, ví dụ sau khi review (đây là thao tác ghi):

```bash
kubectl --context minikube -n aiops create secret generic aiops-integrations \
  --from-env-file=/opt/aiops/shared/vps/integrations.env \
  --dry-run=client -o yaml | kubectl --context minikube -n aiops apply -f -
```

Lệnh pipeline không in Secret vào terminal nhưng truyền giữa hai kubectl; không thêm `tee`, debug trace hoặc gửi output đi nơi khác. Dùng công cụ Secret Manager của bạn thay thế khi triển khai dài hạn. Không xóa/thay Secret DB/SSO hiện có.

4. API Deployment thêm `envFrom.secretRef.name: aiops-integrations` (merge vào template hiện có). Collector không cần LLM key vì chỉ API chạy analyze.
5. Đặt `LLM_PROVIDERS` của API bằng JSON preset; `LLM_MAX_INPUT_CHARS=12000`, `LLM_MAX_OUTPUT_TOKENS=1200` là điểm bắt đầu thử nghiệm nhỏ, không bảo đảm mọi context vừa quota. Giữ ngân sách gateway hữu hạn. Rate limit trả lỗi, không gọi lặp vô hạn.
6. Rollout API, kiểm `/api/llm/status` hoặc trang AI gateway: provider groq, has_key true; chạy một incident lab đã scrubbed, xem Plan JSON/schema/namespace và usage/audit. Không bật model thật với logs production trước khi review dữ liệu ra ngoài.

Chưa có key: giữ `LLM_PROVIDERS=[]`; không bấm Analyze chỉ để thử kết nối vì RCA claim thất bại không tự reset. Chưa có reset/retry RCA có approval trong UI. Không gắn một key rỗng rồi tuyên bố RCA hoạt động.

VPS ngày 10/11/2026 đã bật Groq `openai/gpt-oss-120b` cho Deployment `aiops-api`, đọc `GROQ_API_KEY` từ Secret `aiops-groq`. API đã rollout và trả HTTP 200 cho `/health` và `/ready`. Gateway dùng giá niêm yết để ước tính chi phí và giới hạn 0,10 USD/ngày, 12.000 ký tự đầu vào, 1.200 token đầu ra. Khi phát hành lại, giữ tham chiếu Secret và cấu hình LLM trên Deployment. [Giá model Groq](https://console.groq.com/docs/model/openai/gpt-oss-120b)

### Đổi provider về sau

- Claude API: `provider=anthropic`, model được chọn trong cấu hình, `api_key_env=ANTHROPIC_API_KEY`, đơn giá hiện hành; thêm API key vào Secret runtime.
- OpenAI API: `provider=openai`, model/API key/đơn giá trong cấu hình; transport hiện dùng Chat Completions. Chọn model hỗ trợ endpoint này hoặc thêm adapter Responses riêng; không giả định mọi Codex model dùng cùng endpoint.
- Groq: `provider=groq`, fixed origin `api.groq.com`, key riêng. Không có arbitrary base URL do user gửi từ browser.
- Phần approval/OPA/sandbox không đổi khi đổi provider. Chạy lại eval JSON, injection, cross-namespace và budget trước rollout.

Claude Code/Codex login và API key là hai kiểu tích hợp. Với dịch vụ RCA tự host, ưu tiên API key/service account chính thức, không copy cookie/OAuth session token từ coding tool. Anthropic hướng dẫn ứng dụng bên thứ ba dùng API key hoặc cloud provider: [authentication and credential use](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use). OpenAI có [API credits cho subscription đủ điều kiện](https://developers.openai.com/api/docs/guides/chatgpt-api-credits) và [Codex app-server sign-in integration](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server); quyền lợi phụ thuộc tài khoản, cần kiểm tra kích hoạt, không mặc định gói Codex hiện có là key RCA. Code hiện tại chưa có app-server/OAuth adapter.

## 2. Telegram

Tạo bot qua BotFather, thêm bot vào chat do bạn quản lý, lấy numeric chat ID và cấp đúng quyền gửi. Dùng [Telegram Bot API](https://core.telegram.org/bots/api#sendmessage). Token chỉ trong Secret env `TELEGRAM_BOT_TOKEN`, chat ID trong env `TELEGRAM_CHAT_ID`; token nằm trong URL API nên không dùng curl verbose hoặc HTTP proxy/access log ghi URL.

Cấu hình:

```dotenv
NOTIFICATIONS_ENABLED=false
NOTIFICATION_CHANNELS=[{"type":"telegram"},{"type":"email"}]
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

Giữ false khi nhập/kiểm Secret. Mount env Secret vào collector và API nếu cho phép thu thập thủ công gửi alert. Bật true sau review đích nhận, nội dung và thử trong namespace lab riêng. Người dùng đã chọn Telegram/email nhưng chưa cung cấp đích nhận: không tự chọn chat hoặc gửi test message.

Adapter chỉ gửi id/cluster/namespace/Pod/severity/signals, scrubbed, không gửi logs/manifest/RCA. Plain text, không parse HTML/Markdown, tắt link preview. Chỉ gửi khi tạo incident mới (dedup DB), không gửi mỗi poll. Bị lỗi ghi audit `notification.failed` không chứa token/URL/recipient; không retry ngầm.

**Giới hạn:** best-effort first detection, chưa durable outbox/retry; crash sau ghi incident có thể mất alert. Không dùng đây làm kênh paging duy nhất. Dữ liệu metadata vẫn có thể nhạy cảm; quản trị viên chịu trách nhiệm chọn chat phù hợp.

## 3. Email SMTP

Adapter dùng SMTP implicit TLS, mặc định port 465, kiểm chứng chứng thư/hostname và login. Chưa hỗ trợ STARTTLS 587. Không dùng SMTP plaintext để workaround.

```dotenv
SMTP_HOST=smtp.example.com
SMTP_PORT=465
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=aiops@example.com
ALERT_EMAIL_TO=oncall@example.com
```

Cấu hình một địa chỉ nhận, không display name/CRLF. SMTP password/app password trong Secret env. Sender/recipient phải được SMTP provider cho phép. Bật `NOTIFICATIONS_ENABLED=true` sau review và thử trên namespace lab; audit chỉ trạng thái/channel, không raw transport errors. Không có email inbound/approval qua email.

## 4. On-call và điện thoại

Chưa bật gọi điện/SMS; không tự phát sinh phí hoặc gọi số cá nhân. Lộ trình cần thêm:

1. Durable alert outbox + dedup, retry có giới hạn và delivery receipts.
2. Lịch trực/timezone, người nhận, quiet hours và fallback chain rõ ràng.
3. Acknowledge/escalate có xác thực, audit; acknowledgement không cấp quyền mutate Kubernetes.
4. Voice/SMS provider và budget; số điện thoại có consent, chỉ gọi sau cấu hình và test có chủ đích.
5. SSO/approval vẫn bắt buộc cho hot-fix; không approve chỉ từ một nút Telegram/email/voice không xác minh actor.

Có thể tích hợp hệ thống on-call hiện có qua adapter/webhook có chữ ký sau khi chọn dịch vụ. Các cờ voice/escalation hiện trả false; chưa có vòng lặp gọi hoặc lịch trực.

## 5. GitHub GitOps và tài khoản cá nhân

Runtime repo đích: `paviliondd/aiops-platform` (cấu hình `GITOPS_REPOSITORY`, không hardcode token). Repo source và repo manifests có thể tách sau. Cần chọn base branch/path ứng dụng cụ thể trước khi viết YAML/Helm values; không chỉnh file tùy ý theo output AI. GitHub plugin được đề xuất cho review/push/PR trong môi trường phát triển nhưng chưa xác nhận đã kết nối; không coi đó là credential runtime trên VPS.

Dùng GitHub App installation token giới hạn repo, Contents + Pull requests đúng nhu cầu; không dùng PAT toàn tài khoản. Luồng đích: dry-run patch repo → bind base commit/path/content hash/incident → người khác approve → nhánh `codex/...` → commit đúng hash → PR có RCA/link incident → chờ reviewer. Không force-push/main trực tiếp. Adapter runtime hiện đã có trong checkpoint phía dưới; chưa có credential/target thì giữ `pr_execution_enabled=false`.


## Checkpoint Telegram đã bật — 08/11/2026

VPS đã dùng riêng Secret `aiops-telegram`, chỉ chứa token/chat ID, mount API/collector và bật riêng channel telegram. Numeric chat ID được xác minh bằng lệnh `/start` có challenge của chủ dự án. Không dùng bot username/ID làm người nhận; bot không tự gửi cảnh báo cho chính nó. Test vào private chat đã được Telegram trả sent. Email/Groq chưa bật, on-call voice/escalation chưa triển khai.

Khi thay giá trị Secret/ConfigMap đang dùng bằng env/envFrom, phải rollout restart API/collector liên quan; cập nhật object không tự đổi env của Pod đang chạy. Không đưa raw token vào lệnh, Git hoặc request log. Muốn tắt, đặt NOTIFICATIONS_ENABLED=false rồi restart; giữ credentials/DB/history nếu không chủ đích thu hồi.

## Kênh cảnh báo Slack

Thêm `{"type":"slack"}` vào danh sách `NOTIFICATION_CHANNELS` và cấp `SLACK_WEBHOOK_URL` qua Secret môi trường cho API/collector. Dùng webhook của một kênh thử nghiệm trên `hooks.slack.com`. Đổi `NOTIFICATION_CONFIG_REVISION` khi đổi đích nhận để hủy delivery còn chờ của cấu hình cũ. Alerts hiển thị trạng thái cấu hình và outbox. Payload chỉ có metadata dạng plain text. Thao tác duyệt tiếp tục dùng SSO ở Approvals. [Tài liệu Slack Incoming Webhooks](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/).

## Kênh cảnh báo Microsoft Teams

Tạo workflow trong kênh thử nghiệm với trigger **When a Teams webhook request is received** và bước đăng Adaptive Card vào kênh. Cấu hình trigger nhận yêu cầu bằng URL callback có chữ ký. Cấp URL qua Secret môi trường `TEAMS_WEBHOOK_URL` cho API/collector và thêm `{"type":"teams"}` vào `NOTIFICATION_CHANNELS`. Adapter hỗ trợ URL Power Automate trên `environment.api.powerplatform.com` với đường dẫn `/direct/workflows/` hoặc `/direct/cu/<id>/workflows/`. Đổi `NOTIFICATION_CONFIG_REVISION` khi đổi đích nhận. [Tài liệu trigger Teams](https://learn.microsoft.com/connectors/teams/#when-a-teams-webhook-request-is-received).

Outbox chỉ gửi metadata đã lọc dưới dạng Adaptive Card. Trạng thái `sent` xác nhận HTTP trigger đã nhận yêu cầu. Đối chiếu thêm lịch sử chạy workflow và tin nhắn trong kênh khi nghiệm thu thật. Việc duyệt thao tác vẫn diễn ra ở Approvals qua SSO.

## Runtime GitOps PR — checkpoint mới 08/11

Adapter GitHub nhận Deployment tại path JSON, YAML hoặc YML đã được allowlist và hỗ trợ scale/CPU/memory. YAML giới hạn một tài liệu `apps/v1`; từ chối duplicate keys, anchor/alias, merge key và tag. Với YAML, proposal gắn thêm SHA-256 của nội dung tệp trước và sau, kể cả comment. Tạo proposal gắn base commit, blob SHA, content hash, UID/spec workload, registry, incident và RCA đã scrub. Sau khi người khác duyệt, executor tạo branch `codex/aiops-<approval-id>` và PR. Preview kiểm cú pháp và typed patch, còn Kubernetes server dry-run thuộc đường hot-fix.

Cấu hình mẫu (thay cluster/namespace/name/path bằng đối tượng thật):

```dotenv
PUBLIC_URL=https://aiops.linuxunity.com
GITOPS_REPOSITORY=paviliondd/aiops-platform
GITOPS_TARGETS=[{"id":"demo-web","cluster_id":"vps","namespace":"aiops-demo","kind":"Deployment","name":"web","path":"deploy/gitops/demo/web.json","base_branch":"main"}]
GITOPS_TOKEN_ENV=GITHUB_APP_TOKEN
GITHUB_APP_TOKEN=
```

Path phải tồn tại trên base branch; manifest có metadata.namespace/name khớp registry. Không để literal secret trong file GitOps. Installation token GitHub App cần Contents/Pull requests write đúng repo; token ngắn hạn phải có cơ chế cấp lại bên ngoài runtime (adapter chưa tự refresh installation token). Không dùng SSH key source code làm API credential.

`GET /api/gitops/targets` chỉ trả metadata được ACL cho phép. Operator tạo `POST /api/gitops/targets/{id}/proposals` với `incident_id` và typed `action`; duyệt ở Approvals. Approver thực thi `POST /api/gitops/executions/{approval-id}` với `expected_hash`. Nếu kết quả `unknown`, kiểm branch/PR theo approval ID và audit; không retry mutation. Mọi approval chỉ dùng một lần, kể cả timeout có thể đã tạo branch/commit/PR. Sai source commit/config/current workload phải tạo proposal mới.

**Chưa nghiệm thu GitHub runtime thật:** chưa có App token/path ứng dụng do chủ repo chọn. Transport mock và hai backend đã kiểm chứng; không coi source branch đã push là PR runtime đã chạy.

## Prometheus CA và rollback Temporal

Registry cluster nhận `prometheus_ca_file` là đường dẫn tuyệt đối tới CA được mount read-only trong API/worker/collector. URL vẫn HTTPS, luôn xác minh hostname/chứng thư; thiếu CA/metrics thì phần số đo là unavailable và kết luận chỉ dựa trên trạng thái pod. `error_rate_query` và `latency_query` phải dùng labels đúng namespace/workload, trả đúng một series mới, không rỗng. Context incident dùng owner workload qua controller UID thay vì tên Pod để query.

Forward mutation chạy trước; sau khi succeeded, tạo preview inverse, người khác duyệt, rồi `POST /api/executions/{forward-id}/rollback-approval` với `rollback_approval_id` và inverse `expected_hash`. Cách này dành cho thay đổi tạo mà không chọn tự hoàn tác; bình thường hãy chọn tự hoàn tác ngay khi đề nghị. Phải gắn trong cửa sổ theo dõi 10 phút; API/worker kiểm lại TTL/hash/namespace/config/exact inverse. Không truyền rollback ID từ lúc dispatch forward. Watchdog degraded chỉ rollback khi có approval riêng hợp lệ; unknown không tự ghi. Rollout Pod đã chứng minh degraded vẫn có thể hoàn tác dù metrics unavailable; khi thiếu metrics, kết luận dựa trên trạng thái pod và được ghi là `basis: workload`. `EXECUTION_TASK_QUEUE` phải giống nhau giữa API và worker.

Lab đã kiểm chứng thật timer 181.91 giây, TLS Prometheus/HTTP probe, bad resource patch và automatic approved inverse; bằng chứng `validation/phase2-3/temporal-prometheus-lab.json`. Đây là traffic probe lab, chưa phải SLO ứng dụng production.

## Runbook Memory / pgvector

Mặc định `RUNBOOKS_ENABLED=false`. Không thay PostgreSQL image đang giữ PVC chỉ để bật extension: backup/restore thử trước, kiểm locale/kiến trúc/phiên bản, dùng image PostgreSQL tương thích có pgvector. DBA cài `CREATE EXTENSION IF NOT EXISTS vector;` trong database AIOps; API runtime không tự cài extension. Schema `runbooks` chỉ được tạo khi extension tồn tại. Sau đó bật flag và restart API. Tài liệu pgvector chính thức: https://github.com/pgvector/pgvector (lab dùng 0.8.7 trên PostgreSQL 16).

UI `/runbooks`: Admin nhập source execution đã gắn incident, thành công và watchdog healthy, chọn lưu 1–90 ngày. Người khác duyệt tại Approvals (production hai phiếu); Admin thực thi lưu qua `/api/runbooks/executions/{approval-id}`. Đây là approval mới route `runbook_save`, không thể dispatch thành Kubernetes hot-fix/GitOps. Lưu, gia hạn, tắt, xóa nội dung đều có approval/hash/TTL và audit; cập nhật dùng revision compare-and-swap. Xóa giữ tombstone metadata phục vụ truy vết; không xóa audit.

Gợi ý qua `/api/runbooks/suggestions/{incident-id}` chỉ khi trùng cluster/namespace/workload UID/signals/image digest và hash mẫu log chuẩn hóa; thiếu owner hoặc immutable image digest thì từ chối. Tag image đơn lẻ không đủ để tái sử dụng. Pod mới của cùng Deployment vẫn có thể match; Deployment bị tạo lại UID khác thì phải điều tra lại. Vector 64 chiều là **lexical feature hashing cục bộ**, không phải semantic embedding của LLM. Không lưu log thô trong bảng runbook. Mỗi gợi ý bắt buộc tạo preview/approval mới; không có auto-execute. Nguồn bị rollback sau khi lưu sẽ không còn được gợi ý; Admin vẫn có thể tắt/xóa.

Tái sử dụng bằng nút “Tạo preview và approval mới” hoặc `POST /api/runbooks/{id}/reuse` với incident_id: backend kiểm lại context/source/TTL, tạo Kubernetes preview mới và binding origin runbook/revision. Thành công = ca nguồn + các execution origin cùng revision đã succeeded, watchdog healthy và không rollback; failed/degraded/rollback tính thất bại, các trạng thái khác tính unknown. Đọc lại không tăng bộ đếm. Thống kê dùng SQL aggregate/index, không nhận feedback tự khai từ browser.

Admin chỉnh phương án bằng operation `replace`: cung cấp source execution mới đã healthy, cùng context, giữ runbook ID và tăng revision; action không được sửa tự do. Gia hạn chỉ TTL, disable chặn proposal tái sử dụng mới, delete xóa nội dung action và giữ tombstone. `GET /api/runbooks/{id}` dành Admin giúp tìm record đã tắt. Proposal hot-fix đã preview/duyệt là quyền riêng, không tự mất hiệu lực chỉ vì runbook về sau bị tắt; vẫn qua TTL/OPA/UID/spec khi thực thi.

VPS ở release 0d0cb9b vẫn chưa bật extension/flag; xem checkpoint rollout mới nhất trước khi cấu hình. Bật chỉ sau backup/restore thử; không thay DB/PVC để cài extension.

## Durable notification outbox — checkpoint tiếp nối

Đã có outbox PostgreSQL lưu **cùng transaction** với incident mới; dedup không tạo thêm delivery. Không backfill incident cũ để tránh gửi lại cảnh báo đã gửi trước rollout. Worker/API collect drain tối đa 5 mục/lượt, claim `FOR UPDATE SKIP LOCKED`, lease 240s và trạng thái pending/sending/sent/failed/unknown/canceled. Metadata được scrub, không lưu bot token/chat ID/email recipient/log/RCA trong queue.

```dotenv
NOTIFICATIONS_ENABLED=true
NOTIFICATION_OUTBOX_ENABLED=true
NOTIFICATION_CONFIG_REVISION=telegram-reviewed-20261108
NOTIFICATION_CHANNELS=[{"type":"telegram"}]
```

Thêm ConfigMap env cho API/collector rồi restart để nhận cấu hình. Không bỏ Secret Telegram hiện có. Khi **đổi người nhận/channel**, đổi NOTIFICATION_CONFIG_REVISION sang giá trị mới (chữ/số/_/- tối đa 64 ký tự): các mục cũ còn chờ sẽ bị canceled thay vì chuyển sang đích mới. Rotate token cùng một đích không nhất thiết đổi revision. Tắt NOTIFICATIONS_ENABLED để pause; không xóa queue hoặc audit. Đổi flag outbox false là quay về chế độ best-effort cho ca mới, không xử lý backlog; chỉ dùng trong rollback có đối chiếu queue.

Retry chỉ khi Telegram xác nhận HTTP/API 429, tuân theo retry_after (tối thiểu 5s, tối đa chấp nhận 24h), tối đa 3 lần. 4xx xác định là failed; mất phản hồi/5xx/malformed response/SMTP lỗi chưa xác định là unknown, không tự gửi lại. Worker chết sau claim: lease hết hạn thành unknown, không retry mù. Late completion không được ghi đè unknown. Không khẳng định exactly-once hoặc mọi cảnh báo chắc chắn đến người trực.

Admin xem UI `/alerts`, hoặc `GET /api/notifications/outbox` (chỉ counts tổng hợp), rồi đối chiếu audit `notification.delivery_started`, sent/failed/unknown/pending/canceled. Sent nghĩa là provider chấp nhận, **không phải acknowledge của người trực**. Không gửi test message liên tiếp để “kiểm tra” một ca unknown; đối chiếu kênh/nhà cung cấp trước. Chưa có requeue/ack bằng người dùng, lịch trực/escalation/voice; không dùng làm kênh paging duy nhất.

Phần giới hạn best-effort ở checkpoint cũ chỉ còn áp dụng khi NOTIFICATION_OUTBOX_ENABLED=false. Adapter Slack/Teams và Alertmanager inbound có xác thực chưa triển khai; lựa chọn đang dùng là Telegram, email chờ cấu hình, gọi điện chờ provider/đích nhận và consent.

## Nhận cảnh báo từ Alertmanager

Mọi cảnh báo có nhãn `namespace` và một nhãn chỉ workload (`pod`, `deployment`, `statefulset`, `daemonset`, `cronjob`, `job_name`, `service`) đều trở thành sự cố: tỷ lệ lỗi 5xx, độ trễ, đầy đĩa, SLO. Cảnh báo về workload đã có sự cố thì được gộp vào sự cố đó.

1. Tạo khóa ngẫu nhiên từ 16 ký tự trở lên, đặt vào biến `ALERTMANAGER_WEBHOOK_SECRET` của API. Bản cài bằng script đọc biến này từ Secret `aiops-integrations`.
2. Khai báo trong Alertmanager:

```yaml
receivers:
  - name: aiops
    webhook_configs:
      - url: https://DIA_CHI_AIOPS/api/integrations/alertmanager/webhook
        send_resolved: true
        http_config:
          authorization:
            credentials: KHOA_VUA_TAO
```

Khi theo dõi nhiều cụm, thêm nhãn `cluster` trùng mã cụm trong AIOps.

## Duyệt từ Slack, Teams hoặc Telegram

AIOps nhận quyết định từ một bot trung gian của bạn; dự án chưa kèm bot này. Vai trò không bao giờ lấy từ nội dung tin nhắn. Quản trị viên khai báo trước mã người dùng nào ứng với tài khoản nào:

```json
{"slack:U012ABCDEF": {"username": "lan", "role": "approver"}}
```

- Đặt JSON trên vào `CHATOPS_IDENTITIES` (với Helm là `chatopsIdentities`) và khóa ký từ 16 ký tự vào `CHATOPS_SIGNING_SECRET`.
- Bot gửi `POST /api/integrations/chatops/decision` với hai header `X-ChatOps-Timestamp` (giây Unix) và `X-ChatOps-Signature: sha256=HMAC`, trong đó HMAC-SHA256 tính trên `timestamp + "." + body`.
- Yêu cầu cũ hơn 5 phút, chữ ký sai hoặc người dùng chưa khai báo đều bị từ chối và ghi audit. Quy tắc người tạo không được tự duyệt vẫn áp dụng.
