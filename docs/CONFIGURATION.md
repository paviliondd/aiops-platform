# Bảng cấu hình

## Cách đổi một thiết lập

Nên đổi theo thứ tự ưu tiên sau.

1. **Trên giao diện**: tài khoản, lịch trực, nội dung tin nhắn, ngưỡng cảnh báo sớm, chế độ phát hiện lỗi, cách dùng bài học.
2. **Bằng `install.sh`**: cụm, địa chỉ truy cập, AI, kênh cảnh báo, nguồn dữ liệu. Các tùy chọn cũ được giữ khi chạy lại.
3. **Bằng values của chart**: những thiết lập còn lại. Viết các giá trị muốn đổi vào một tệp, ví dụ `my-values.yaml`, rồi chạy từ thư mục mã nguồn **đúng phiên bản đang cài**:

```bash
helm upgrade aiops deploy/helm/aiops --namespace aiops --reset-then-reuse-values -f my-values.yaml
```

Những lần `./install.sh install` sau giữ lại các giá trị này. Khóa bí mật không viết vào values; chúng nằm trong Secret `aiops-integrations`.

## Lệnh của install.sh

| Lệnh | Việc |
|---|---|
| (không có) | Mở bảng điều khiển |
| `detect` | Xem cụm và những gì script sẽ chọn, không thay đổi gì |
| `install` | Cài hoặc nâng cấp |
| `status`, `doctor` | Tình trạng; tìm lỗi và cách sửa |
| `info` | Xem địa chỉ, tài khoản, mật khẩu |
| `password` | Như `info`; thêm `--reset` để tạo mật khẩu mới |
| `open` | Mở giao diện tạm qua một cổng trên máy này |
| `expose` | Đổi cách truy cập: cổng, tên miền, load balancer; `--new-entry` đổi phần đuôi bí mật |
| `ai` | Kết nối nhà cung cấp AI |
| `notify` | Thêm kênh cảnh báo |
| `webhook` | Xem địa chỉ và mã để hệ thống khác gửi cảnh báo vào |
| `fixes on`, `fixes off` | Cho phép hoặc ngừng chạy thay đổi đã duyệt |
| `terraform on`, `terraform off` | Bật hoặc tắt việc [tạo tài nguyên AWS](PROVISIONING.md) từ kế hoạch đã duyệt |
| `backup`, `restore` | [Sao lưu và khôi phục](BACKUP.md) |
| `uninstall` | Gỡ, giữ dữ liệu, mật khẩu và địa chỉ; `--delete-data` xóa hẳn; `--dry-run` chỉ liệt kê |

### Tùy chọn

| Tùy chọn | Ý nghĩa |
|---|---|
| `--context TÊN`, `--namespace TÊN` | Cụm trong kubeconfig; namespace để cài, mặc định `aiops` |
| `--watch a,b` | Chỉ theo dõi các namespace này |
| `--env dev`, `staging`, `production` | `production` cần hai người duyệt |
| `--name "TÊN"` | Tên cụm hiển thị |
| `--storage-class TÊN`, `--install-storage`, `--ephemeral` | Nơi lưu database; cài local-path; không lưu gì |
| `--install-cluster` | Máy Linux chưa có Kubernetes: cài k3s trước |
| `--host TÊN --tls-secret TÊN --ingress-class TÊN` | Mở qua Ingress bằng tên miền |
| `--node-port SỐ`, `--panel-address IP` | Cổng HTTPS 30000–32767; địa chỉ mọi người sẽ dùng |
| `--load-balancer`, `--local-only` | Mở qua Load Balancer; không mở ra ngoài |
| `--port SỐ`, `--address IP` | Dùng với `open`, mặc định `127.0.0.1:8080` |
| `--prometheus URL` | [Prometheus](PROMETHEUS.md) |
| `--log-sources TỆP`, `--trace-sources TỆP` | [Nguồn log](LOG-SOURCES.md), [nguồn trace](TRACES.md) |
| `--aws TỆP`, `--aws-web-identity` | [Tài khoản AWS](AWS.md) |
| `--watch-configmaps` | Ghi cả thay đổi ConfigMap; cấp thêm quyền liệt kê ConfigMap |
| `--registry KHO --push --tag THẺ --pull-secret TÊN` | Dùng registry riêng |
| `--build`, `--no-build` | Luôn build từ mã nguồn, hoặc không bao giờ |
| `--provider`, `--model`, `--key-env`, `--url`, `--price-in`, `--price-out` | Dùng với `ai` |
| `--channel TÊN` | Dùng với `notify` |
| `--to TỆP`, `--from TỆP` | Dùng với `backup`, `restore` |
| `--lang vi`, `--lang en` | Ngôn ngữ của script và mặc định của giao diện |
| `--yes`, `--dry-run` | Không hỏi; chỉ xem trước |

## Values của chart

Chart nằm ở `deploy/helm/aiops`. Các giá trị trong bảng là mặc định.

### Cụm

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `cluster.id` | `local` | Mã cụm; `install.sh` đặt theo tên cụm. Đừng đổi sau khi đã có dữ liệu |
| `cluster.displayName` | `Kubernetes` | Tên hiển thị |
| `cluster.environment` | `dev` | `production` cần hai người duyệt |
| `cluster.namespaces` | `["*"]` | Mọi namespace, kể cả tạo sau. Danh sách cố định thì dùng Role thay cho ClusterRole |
| `cluster.excludeNamespaces` | `[]` | Bỏ qua các namespace này |

### Thu thập và phát hiện

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `collector.pollSeconds` | `10` | Khoảng cách giữa hai lần xem pod, 1–60 giây |
| `collector.logScanSeconds` | `60` | Khoảng cách giữa hai lần đọc log, 15–3600 giây |
| `collector.logSpikeThreshold` | `20` | Số dòng lỗi tối thiểu để coi là tăng đột biến |
| `collector.logRetentionDays` | `30` | Giữ log lỗi, 1–365 ngày |
| `collector.autoResolveMinutes` | `10` | Tự đóng sự cố khi ổn định; `0` là không tự đóng |
| `collector.escalateMinutes` | `15` | Nhắc lại khi chưa ai nhận; `0` là không nhắc |
| `collector.inventorySeconds` | `60` | Ghi nhận workload và thay đổi |
| `collector.warningScanSeconds` | `600` | Chạy cảnh báo sớm |
| `collector.telemetryRetentionDays` | `35` | Giữ số đo theo giờ, 2–400 ngày |
| `collector.incidentRetentionDays` | `365` | Giữ sự cố đã xử lý; `0` là giữ mãi |
| `collector.readNodes` | `true` | Đọc số liệu node, ổ đĩa, mạng |
| `collector.podUsageHours` | `48` | Giữ biểu đồ từng pod, tối đa 336 giờ |
| `collector.watchConfigMaps` | `false` | Ghi thay đổi ConfigMap |

### AI và thông báo

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `llm.providers` | `[]` | Danh sách mô hình, thử lần lượt từ trên xuống. Xem [AI phân tích](AI-ANALYSIS.md) |
| `llm.dailyBudgetUsd` | `5` | Mức trần chi phí mỗi ngày |
| `llm.autoAnalyze` | `true` | Tự phân tích sự cố mới |
| `notifications.channels` | `[]` | Kênh gửi. Nên thêm ở [trang Kết nối](CONNECTIONS.md) |
| `notifications.sendResolved` | `true` | Gửi tin khi sự cố kết thúc |
| `chatopsIdentities` | `{}` | Người dùng chat được phép duyệt. Xem [duyệt từ ứng dụng chat](ON-CALL.md#duyet-tu-ung-dung-chat) |

### Nguồn dữ liệu

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `prometheus.url`, `.errorRateQuery`, `.latencyQuery` | trống | [Prometheus](PROMETHEUS.md) |
| `logSources`, `traceSources` | `[]` | [Log](LOG-SOURCES.md) và [trace](TRACES.md) ngoài cụm |
| `aws.accounts` | `[]` | [Tài khoản AWS](AWS.md) |
| `aws.webIdentity` | `false` | Vào AWS bằng danh tính của cụm |
| `aws.scanSeconds` | `600` | Khoảng cách giữa hai lần đọc AWS, từ 120 giây |
| `aws.openIncidents` | `true` | Mở sự cố khi AWS có lỗi nặng |
| `readerServiceAccountAnnotations` | `{}` | Dùng cho IRSA trên EKS |

### Thực thi

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `executor.enabled` | `false` | Tạo tài khoản có quyền ghi và phần chạy thay đổi. Đổi bằng `./install.sh fixes on` |
| `provisioner.enabled` | `false` | Chạy Terraform cho kế hoạch đã duyệt. Đổi bằng `./install.sh terraform on` |
| `images.api`, `images.web` | trống | Trống là image công khai đúng phiên bản của chart |
| `images.terraform` | xem `values.yaml` | Image chứa Terraform, ghim theo mã băm |

### Lưu trữ

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `persistence.enabled` | `true` | `false` là mất dữ liệu khi pod khởi động lại |
| `persistence.size` | `10Gi` | Ổ đĩa của database |
| `persistence.storageClass` | trống | Trống là dùng StorageClass mặc định |

### Sao lưu

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `backup.enabled` | `true` | Sao lưu mỗi đêm |
| `backup.schedule` | `30 2 * * *` | Lịch cron, theo giờ của cụm |
| `backup.keep` | `14` | Số bản giữ lại |
| `backup.maxAgeHours` | `30` | Báo khi bản tốt gần nhất cũ hơn mức này; `0` là không báo |
| `backup.size` | `5Gi` | Ổ đĩa của bản sao lưu |
| `backup.beforeUpgrade` | `false` | Sao lưu trước mỗi lần `helm upgrade` hoặc đồng bộ của [Argo CD](ARGOCD.md); hỏng thì dừng nâng cấp. Chỉ bật sau lần cài đầu |

### Truy cập và mạng

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `publicUrl` | trống | Địa chỉ dùng trong liên kết của tin nhắn |
| `panel.expose` | `none` | `NodePort`, `LoadBalancer` hoặc `none` |
| `panel.nodePort`, `panel.addresses`, `panel.tlsSecret` | trống | Cổng, địa chỉ ghi trong chứng chỉ, chứng chỉ riêng |
| `ingress.enabled`, `.className`, `.host`, `.tlsSecret`, `.annotations` | tắt | Mở qua Ingress |
| `networkPolicy.enabled` | `true` | Chặn kết nối không cần thiết giữa các pod |
| `openshift` | `false` | Để nền tảng tự chọn mã người dùng |
| `language` | `vi` | Ngôn ngữ mặc định |
| `adminUsername` | `admin` | Tài khoản quản trị đầu tiên |
| `resources.*` | xem `values.yaml` | CPU và bộ nhớ của từng phần |

## Khóa trong Secret aiops-integrations

Cách dễ nhất là nhập ở [trang Kết nối](CONNECTIONS.md); khóa nhập ở đó không nằm trong Secret này. `install.sh` cũng ghi giúp phần lớn. Tự thêm thì dùng `kubectl patch` rồi khởi động lại `aiops-api` và `aiops-collector`.

| Biến | Dùng cho |
|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY` | Nhà cung cấp AI |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `ALERT_EMAIL_TO` | Email, TLS cổng 465 |
| `SLACK_WEBHOOK_URL`, `TEAMS_WEBHOOK_URL`, `LARK_WEBHOOK_URL`, `DISCORD_WEBHOOK_URL` | Kênh nhắn tin |
| `VIBER_AUTH_TOKEN`, `VIBER_RECEIVER_ID` | Viber |
| `ALERT_WEBHOOK_URL`, `ALERT_WEBHOOK_SECRET` | Gửi tới hệ thống riêng |
| `PAGERDUTY_ROUTING_KEY`, `INCIDENTIO_ALERT_URL`, `INCIDENTIO_ALERT_TOKEN` | Gọi người trực |
| `SERVICENOW_URL`, `SERVICENOW_USERNAME`, `SERVICENOW_PASSWORD` | ServiceNow |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | Gọi điện thoại |
| `ALERT_INTAKE_TOKEN`, `SENTRY_WEBHOOK_SECRET`, `ALERTMANAGER_WEBHOOK_SECRET` | [Nhận cảnh báo](ALERT-SOURCES.md) |
| `CHATOPS_SIGNING_SECRET` | Duyệt từ ứng dụng chat |
| `GITHUB_APP_TOKEN`, `GITOPS_REPOSITORY`, `GITOPS_TARGETS` | [GitOps](GITOPS.md) |
| `RUNBOOKS_ENABLED` | [Runbook](GITOPS.md#runbook) |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | [AWS](AWS.md), khi không dùng danh tính của cụm. Mã riêng nằm ở tên biến ghi trong `external_id_env` |
| `AWS_BILLING_SCOPES`, `AWS_COST_TRANSPORT_ENABLED`, `AWS_COST_TOKEN_FILE`, `AWS_COST_DAILY_LIMIT` | [Chi phí AWS](FINOPS.md) |
