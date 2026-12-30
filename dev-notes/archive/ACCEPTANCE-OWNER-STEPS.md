# Các bước cần chủ tài khoản thực hiện để nghiệm thu Giai đoạn 1–7

Cập nhật 10/11/2026. Mỗi bước dưới đây kết thúc bằng một trạng thái có thể báo lại. Khóa API, webhook URL, private key và token cần nhập trực tiếp vào hệ thống giữ bí mật tương ứng. Tiến độ code và kết quả thực tế nằm trong [checklist](CHECKLIST.md).

## 1. VPS và LLM cho RCA

Groq `openai/gpt-oss-120b` đã được cấu hình trên VPS qua Secret `aiops-groq`. Các bước dưới đây dùng khi thay khóa hoặc đổi provider.

1. Mở tài khoản nhà cung cấp muốn dùng để thử RCA. Nếu dùng Groq, mở mục API Keys và tạo một key cho lab.
2. Lưu key vào Secret trên VPS theo hướng dẫn và chọn tên model cùng hạn mức ngân sách. Cấp Secret cho API. Các ca thử dùng incident tổng hợp.
3. Báo **LLM đã cấu hình** và tên provider/model. Mình sẽ kiểm tra trạng thái, chạy RCA và eval prompt injection. [Cấu hình LLM](CONFIGURE-INTEGRATIONS.md#1-groq-free-plan-để-thử-rca)

## 2. GitHub PR cho GitOps

1. Chọn repo sandbox, base branch và đường dẫn manifest Deployment dùng riêng cho nghiệm thu. Nếu muốn dùng repo khác repo source, báo tên repo.
2. Cài GitHub App trên đúng repo sandbox, cấp quyền **Contents: Read & write** và **Pull requests: Read & write**. Dùng installation token ngắn hạn do App cấp trong Secret runtime.
3. Báo **GitOps sẵn sàng** cùng repo, nhánh, path, cluster và namespace thử nghiệm. Mình sẽ đối chiếu scope, tạo preview rồi kiểm tra PR sau phê duyệt. [Hướng dẫn GitOps](CONFIGURE-INTEGRATIONS.md#runtime-gitops-pr--checkpoint-mới-0811)

## 3. AWS Organizations và GitHub OIDC

1. Sandbox hiện tại là `009385224185` ở Sydney. Stack `aiops-sandbox-storage` đã tạo hai bucket và KMS key. Đã đọc được danh sách IAM OIDC providers trong tài khoản này. SCP `p-xj60wscm` là phát hiện trên sandbox cũ `318767730158`.
2. GitHub Environment `aws-sandbox` đã giới hạn nhánh `main` và có đủ sáu biến. Còn duyệt phạm vi tin cậy của GitHub OIDC, tạo provider và role preflight chỉ đọc, rồi đưa workflow của [draft PR #1](https://github.com/paviliondd/aiops-platform/pull/1) lên nhánh mặc định.
3. Sau khi nghiệm thu Giai đoạn 1–4 và preflight đạt, xác định riêng danh tính chạy Terraform, phạm vi state, ngân sách và người duyệt sandbox. Sau đó nghiệm thu lock và luồng plan/apply. [Chi tiết OIDC và sáu biến GitHub](CONNECT-AWS-SANDBOX.md)

## 4. Slack, Teams và Alertmanager

1. Chọn kênh Slack thử nghiệm, tạo incoming webhook và lưu URL vào Secret `SLACK_WEBHOOK_URL` trên VPS. Báo **Slack sẵn sàng** và tên kênh. Mình sẽ dùng fixture để kiểm thử sau khi adapter được rollout.
2. Chọn kênh Teams thử nghiệm, tạo Teams Workflow và lưu callback URL vào Secret `TEAMS_WEBHOOK_URL`. Báo tên kênh và nơi Alertmanager đang chạy. Adapter Teams đã có trong mã nguồn. [Tích hợp Teams](CONFIGURE-INTEGRATIONS.md#kênh-cảnh-báo-microsoft-teams)

## 5. Ngân sách và cloud sandbox

1. Xác định ngân sách USD/tháng cho project thử nghiệm và cấp quyền dùng Infracost Pricing API cho runner lab.
2. Chốt môi trường thử AWS, Azure và GCP nếu muốn nghiệm thu đủ ba provider. Cung cấp định danh môi trường, region và phạm vi tài nguyên được phép dùng.
3. Báo **Pricing sẵn sàng** và ngân sách, hoặc báo provider nào đã có sandbox. Thao tác cloud ghi sẽ dùng luồng phê duyệt gắn với plan. [Quy trình IaC](IAC-OPERATIONS.md)

## 6. Vận hành và khôi phục

1. Chọn cụm Kubernetes thử nghiệm thứ hai và namespace cấp quyền đọc để kiểm đa cluster. Chốt môi trường dành cho HA và đích lưu backup ngoài VPS nếu nghiệm thu toàn bộ 6.6.
2. Chốt phạm vi tenant thử nghiệm, người vận hành và đích cảnh báo quan sát nền tảng. Mình sẽ tách các ca cần thay đổi runtime khỏi ca kiểm thử độc lập. [Checklist Giai đoạn 6](CHECKLIST.md#6-vận-hành-thật--mở-rộng)

## 7. Kịch bản nghiệm thu toàn trình

1. Chốt cửa sổ chạy chaos và khôi phục trên sandbox. Chuẩn bị người tạo yêu cầu và người duyệt độc lập cho mỗi luồng ghi.
2. Chốt ngân sách, thời hạn và tiêu chí cleanup cho kịch bản cloud. Mình sẽ đối chiếu phê duyệt, ghi kết quả bảo mật và kiểm lại tài nguyên thử đã dọn. [Checklist Giai đoạn 7](CHECKLIST.md)
