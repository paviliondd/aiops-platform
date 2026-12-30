# Chuẩn bị AWS sandbox cho AIOps

Mục tiêu đầu tiên là kiểm tra AWS nhận đúng danh tính thử nghiệm và hai bucket được cấu hình đúng. Job preflight chỉ đọc metadata của bucket. AIOps tiếp tục chạy trên VPS. Terraform apply là bước nghiệm thu riêng, qua phê duyệt gắn với plan.

Minikube hiện phát hành token từ issuer nội bộ `https://kubernetes.default.svc.cluster.local`. AWS IAM cần truy cập tài liệu OIDC discovery và JWKS của issuer qua HTTPS. Dùng GitHub OIDC cho preflight để tránh thay đổi issuer hoặc mở Kubernetes API ra Internet. Job preflight dùng GitHub runner tạm. Quyền của job này không chuyển sang Pod AIOps. [Yêu cầu issuer của AWS IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html) · [GitHub OIDC cho AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws).

## 1. Chuẩn bị trong AWS Console

1. Đăng nhập **tài khoản AWS sandbox riêng** bằng IAM Identity Center hoặc quyền quản trị của tổ chức. Ghi lại account ID 12 chữ số. Chọn một region cho lần thử đầu tiên, chẳng hạn `ap-southeast-1` nếu tổ chức cho phép.
2. Trong **KMS → Customer managed keys**, tạo khóa đối xứng để mã hóa state. Lưu **Key ARN** dạng `arn:aws:kms:REGION:ACCOUNT:key/UUID`. Người quản trị key và role Terraform tương lai nên tách riêng. Preflight chỉ kiểm tra bucket đang trỏ đến ARN này và không cần dùng key.
3. Trong **S3 → General purpose buckets → Create bucket**, tạo bucket **state** trong region trên. Giữ **Block all public access**, chọn **Bucket owner enforced**, bật **Bucket Versioning** và chọn **SSE-KMS** với đúng customer managed key. Chưa cần upload file. Tên bucket phải duy nhất. [Terraform S3 backend và yêu cầu versioning](https://developer.hashicorp.com/terraform/language/backend/s3).
4. Tạo bucket **flow logs** riêng, cùng region và account. Giữ Block all public access, Bucket owner enforced và bật mã hóa mặc định. Có thể chọn SSE-S3 cho bước chuẩn bị; nếu tổ chức yêu cầu SSE-KMS, cấu hình thêm quyền key dành cho dịch vụ giao log. Sau khi chọn prefix log, quản trị viên bucket cấu hình policy cho `delivery.logs.amazonaws.com`, khóa theo account nguồn, region và prefix đích theo tài liệu AWS. Quyền delivery này nằm ở bucket flow logs, không nằm trong role preflight. Thống nhất thời hạn giữ log trước khi tạo VPC Flow Logs. [Quyền bucket cho VPC Flow Logs](https://docs.aws.amazon.com/vpc/latest/userguide/flow-logs-s3-permissions.html) · [Giao VPC Flow Logs vào S3](https://docs.aws.amazon.com/vpc/latest/userguide/flow-logs-s3.html).

### Trạng thái tài khoản đang kết nối

Sandbox hiện tại là `009385224185`, region `ap-southeast-2`. Stack `aiops-sandbox-storage` đã tạo bucket state `aiops-state-009385224185-ap-southeast-2`, bucket flow logs `aiops-flow-009385224185-ap-southeast-2` và KMS key tự xoay vòng. Hai bucket đã xác minh ownership, Block Public Access và mã hóa. Bucket state đã bật versioning. GitHub Environment `aws-sandbox` đã giới hạn nhánh `main` và có đủ sáu biến. Còn tạo provider và role OIDC, đưa workflow lên nhánh mặc định và chạy preflight.

### Lịch sử tài khoản sandbox cũ

Ngày 09-11-2026, CloudShell xác nhận account `318767730158`, region `ap-southeast-2`. Bucket state `aiops-state` đã có versioning, Block Public Access, Bucket owner enforced và SSE-KMS bằng customer managed key `arn:aws:kms:ap-southeast-2:318767730158:key/784cae87-2e41-4cb1-a13e-669014bd3235`. Đã bật automatic key rotation, chu kỳ 365 ngày. Bucket flow `aiops-flow` có Block Public Access, Bucket owner enforced và SSE-S3. Hai bucket không có bucket policy riêng tại thời điểm kiểm tra.

Role `aiops-sandbox-preflight` chưa tồn tại. AWS Organizations SCP `p-xj60wscm` hiện explicit-deny thao tác IAM OIDC, bao gồm `iam:ListOpenIDConnectProviders`, `iam:GetOpenIDConnectProvider` và `iam:CreateOpenIDConnectProvider`. Do đó chưa thể tạo/kiểm tra provider, tạo role hay chạy GitHub preflight. Đây là rào chắn ở cấp Organizations; quyền `AdministratorAccess` trong account cũng không vượt qua được explicit deny của SCP. Quản trị viên Organizations cần điều chỉnh SCP gắn với account `318767730158` để cho phép đúng các thao tác IAM được liệt kê ở mục 2. Không gỡ SCP rộng hoặc mở quyền ghi AWS cho workflow.

### Tiếp tục không cần GitHub OIDC

Có thể dùng AWS CloudShell đang đăng nhập bằng SSO để chạy các thao tác AWS trực tiếp trong giới hạn quyền phiên hiện tại. CloudShell nhận credentials tạm thời từ phiên console; không chép chúng vào repo, file cấu hình lâu dài hoặc GitHub Secrets. AWS khuyến nghị credentials tạm thời thay cho access key dài hạn. [Credentials CloudShell](https://docs.aws.amazon.com/cloudshell/latest/userguide/security_iam_service-with-iam.html).

Preflight metadata của hai bucket và trạng thái KMS bên trên đã được xác nhận bằng CloudShell. Để chạy lại thủ công, chọn `ap-southeast-2` rồi thực thi:

```bash
aws sts get-caller-identity
aws s3api get-bucket-location --bucket aiops-state
aws s3api get-bucket-versioning --bucket aiops-state
aws s3api get-bucket-encryption --bucket aiops-state
aws s3api get-public-access-block --bucket aiops-state
aws s3api get-bucket-ownership-controls --bucket aiops-state
aws s3api get-bucket-location --bucket aiops-flow
aws s3api get-bucket-encryption --bucket aiops-flow
aws s3api get-public-access-block --bucket aiops-flow
aws s3api get-bucket-ownership-controls --bucket aiops-flow
aws kms get-key-rotation-status --key-id arn:aws:kms:ap-southeast-2:318767730158:key/784cae87-2e41-4cb1-a13e-669014bd3235
```

Các bước AWS tiếp theo có thể chạy thủ công từ CloudShell nếu API được SCP và role hiện tại cho phép. Trước mỗi bước ghi, cần xem `terraform plan`, chi phí và phạm vi tài nguyên; không dùng CloudShell để bỏ qua approval của ứng dụng. GitHub Actions OIDC và deploy tự động vẫn chờ Organizations cho phép tạo/đọc IAM OIDC provider và role. Không thay thế bằng access key IAM dài hạn trong GitHub Secrets.

Nếu bạn chỉ muốn chuẩn bị tài nguyên trước, dừng ở đây rồi gửi tên hai bucket và region. Không cần tạo AWS access key.

## 2. Tạo role OIDC chỉ đọc

Trong AWS Console mở **IAM → Identity providers**. Nếu chưa có provider GitHub, chọn **Add provider → OpenID Connect**. URL là `https://token.actions.githubusercontent.com`, audience là `sts.amazonaws.com`. Dùng lại provider này nếu tài khoản đã có. [Hướng dẫn AWS IAM OIDC](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_create_for-idp_oidc.html).

Mở **IAM → Roles → Create role**, chọn custom trust policy hoặc chọn web identity rồi sửa **Trust relationships**. Đặt tên `aiops-sandbox-preflight`. Thay `111122223333` trong ví dụ bằng account ID sandbox. Thay repo nếu bạn dùng fork. Đây là ví dụ cho subject GitHub dạng cũ của repo; nếu repo dùng immutable subject hoặc subject tùy chỉnh, lấy đúng định dạng subject GitHub công bố cho repo và giữ điều kiện so khớp chính xác. [Định dạng subject GitHub OIDC](https://docs.github.com/en/actions/reference/security/oidc).

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {
      "Federated": "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com"
    },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:paviliondd/aiops-platform:environment:aws-sandbox"
      }
    }
  }]
}
```

Trong **Permissions → Add permissions → Create inline policy → JSON**, dán policy bên dưới. Thay tên bucket bằng tên thật. Lưu ARN của role. Policy chỉ đọc các thuộc tính cần kiểm tra trên hai bucket. [AWS S3 service authorization](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazons3.html).

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:GetBucketLocation",
        "s3:GetBucketPublicAccessBlock",
        "s3:GetBucketPolicyStatus",
        "s3:GetEncryptionConfiguration",
        "s3:GetBucketVersioning",
        "s3:GetBucketOwnershipControls"
      ],
      "Resource": [
        "arn:aws:s3:::REPLACE-STATE-BUCKET",
        "arn:aws:s3:::REPLACE-FLOW-LOGS-BUCKET"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "kms:GetKeyRotationStatus",
      "Resource": "arn:aws:kms:REGION:ACCOUNT:key/KEY-ID"
    }
  ]
}
```

## 3. Kiểm tra từ GitHub

1. Trong repo GitHub, mở **Settings → Environments → New environment**, đặt tên chính xác `aws-sandbox`. Giới hạn deployment branches/tags vào nhánh đã review. Bật required reviewer nếu gói GitHub và cấu hình repo hỗ trợ. Dùng đúng environment này trong workflow. [GitHub về environment và trust OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws).
2. Trong **Environment variables** của environment, khai báo sáu biến sau. Các giá trị này là định danh cấu hình.

| Biến | Giá trị |
| --- | --- |
| `AWS_SANDBOX_ACCOUNT_ID` | ID tài khoản thử nghiệm, 12 chữ số |
| `AWS_SANDBOX_PREFLIGHT_ROLE_ARN` | IAM ARN của `aiops-sandbox-preflight` |
| `AWS_SANDBOX_REGION` | Region của cả hai bucket và KMS key |
| `AWS_SANDBOX_STATE_BUCKET` | Tên bucket Terraform state |
| `AWS_SANDBOX_FLOW_LOGS_BUCKET` | Tên bucket nhận VPC Flow Logs |
| `AWS_SANDBOX_STATE_KMS_KEY_ARN` | ARN của customer managed key cho state |

3. Workflow và script preflight đã có tại [aws-sandbox-preflight.yml](../.github/workflows/aws-sandbox-preflight.yml) và [aws_sandbox_preflight.py](../scripts/aws_sandbox_preflight.py). Đưa hai file lên nhánh mặc định sau khi review. Chạy từ **Actions → AWS sandbox preflight → Run workflow**. Workflow lấy phiên STS 15 phút và script chỉ đọc, kiểm tra đúng role, account, region, public access, ownership, encryption, key rotation và versioning. Mỗi lượt đọc bucket yêu cầu AWS đối chiếu chủ sở hữu với account sandbox. [AWS về ExpectedBucketOwner](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetBucketOwnershipControls.html), [GitHub về chạy workflow thủ công](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow).
4. Kết quả thành công là `AWS sandbox role, region, bucket access, encryption and state versioning verified`. Bước này không kiểm được quyền ghi log của dịch vụ AWS, quyền state lock hoặc khả năng tạo VPC. Các quyền đó sẽ được kiểm riêng.

| Triệu chứng | Cách kiểm tra |
| --- | --- |
| STS từ chối assume role | Đối chiếu audience, subject chính xác, tên environment và trust policy của đúng account |
| STS caller sai role | Kiểm role ARN và thông tin account trong environment |
| AWS operation failed | Đối chiếu action trong policy và tên bucket. Một lỗi khác với `NoSuchBucketPolicy` làm preflight thất bại |
| KMS mismatch | Chọn customer managed key đúng ARN cho bucket state, không nhập alias vào biến preflight |
| Public access chưa xác minh | Bật cả bốn cờ Block Public Access trên từng bucket và kiểm tra policy của bucket |

### Xử lý SCP nếu dùng lại sandbox cũ

SCP explicit-deny đang chặn thao tác đọc và tạo OIDC provider, nên hiện không thể xác minh provider có sẵn. Quản trị viên AWS Organizations cần xem policy `p-xj60wscm`, xác nhận nó đang gắn vào account/OU chứa `318767730158`, rồi loại trừ account sandbox khỏi explicit deny IAM OIDC hoặc sửa deny cho phép hẹp các hành động cần thiết: `iam:ListOpenIDConnectProviders`, `iam:GetOpenIDConnectProvider`, `iam:CreateOpenIDConnectProvider`, `iam:CreateRole`, `iam:GetRole`, `iam:UpdateAssumeRolePolicy`, `iam:PutRolePolicy`, `iam:TagRole` và `iam:TagOpenIDConnectProvider`. Giới hạn tài nguyên role vào `arn:aws:iam::318767730158:role/aiops-sandbox-preflight`, provider vào `arn:aws:iam::318767730158:oidc-provider/token.actions.githubusercontent.com`; chỉ cho phép tạo inline policy đọc đúng hai bucket ở trên và gọi `kms:GetKeyRotationStatus` trên key state. Không cần cấp `s3:Put*`, `s3:Delete*`, `kms:Decrypt`, quyền tạo hạ tầng hoặc quyền sửa SCP cho GitHub role. Sau khi SCP được cập nhật, có thể tạo/kiểm tra provider và role theo hướng dẫn này.

Sau khi tạo xong, gửi **account ID, region, ARN role preflight, tên hai bucket và ARN KMS key** hoặc báo đã khai báo đủ sáu biến trong GitHub Environment. Giữ token, access key và session credentials trong hệ thống đã cấp chúng.

## 4. Nghiệm thu Giai đoạn 5 sau preflight

1. Chốt role riêng cho phiên Terraform trên runner được cấp quyền. Giới hạn account, region, template, state object, lock object và key. Giữ role preflight chỉ đọc. Luồng này cần danh tính ngắn hạn dành riêng cho runner; issuer Minikube hiện tại chưa đáp ứng điều kiện IAM.
2. Cấu hình backend S3 theo [hướng dẫn IaC](IAC-OPERATIONS.md). Kiểm thử tranh chấp lock và khôi phục state trong sandbox.
3. Đóng các phát hiện Checkov còn mở của mẫu AWS gồm security group mặc định và VPC Flow Logs. Đối chiếu policy delivery ở bucket flow logs, rồi kiểm chứng log thật trong sandbox.
4. Chạy plan trên đúng account. Quét OPA/Checkov và đánh giá chi phí. Luồng apply cần approval gắn hash của chính file plan và cơ chế thực thi một lần. Chưa chạy apply ở bước thiết lập này.

### Sinh cấu hình backend và IAM policy cho state

Sau khi xác định scope, chạy công cụ từ repo với OPA trong `PATH`. Thay giá trị ví dụ bằng account, bucket và KMS key đã đối chiếu:

```bash
PYTHONPATH=apps/api:packages/actions-schema:packages/scrubber \
  .venv/bin/python scripts/render_aws_iac_state.py \
  --account 111122223333 --region ap-southeast-2 --bucket example-state \
  --tenant lab --environment dev --project network --template private-network \
  --kms-key arn:aws:kms:ap-southeast-2:111122223333:key/00000000-0000-0000-0000-000000000000
```

Output chứa `template_sha256`, `backend_tf_json` và `iam_policy`. Đưa phần backend vào `backend.tf.json` của workspace Terraform đã được duyệt. State dùng workspace `default` và key theo tenant, môi trường, project và template. Policy yêu cầu SSE-KMS trên tệp state và lock, kiểm account sở hữu bucket và chỉ cấp xóa cho tệp `.tflock`. Dùng phần IAM làm policy cho quyền state của role sandbox. Quyền quản lý VPC và trust policy workload identity được cấu hình riêng. [Terraform S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3).

Trước khi dùng cho plan, nghiệm thu `terraform init` trên một state mới trong sandbox, hai runner tranh chấp lock, sai account/KMS, ghi thiếu mã hóa và thử xóa state. Xác minh bootstrap theo quyền được duyệt nếu S3 trả 403 khi state chưa tồn tại. Terraform 1.11.4 liệt kê prefix workspace riêng, nên giữ `workspace_key_prefix` từ output và dùng workspace `default`. [Mã backend Terraform 1.11.4](https://github.com/hashicorp/terraform/blob/v1.11.4/internal/backend/remote-state/s3/backend_state.go).
