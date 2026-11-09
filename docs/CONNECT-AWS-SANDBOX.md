# Chuẩn bị AWS sandbox cho AIOps

Mục tiêu đầu tiên là kiểm tra AWS nhận đúng danh tính thử nghiệm và hai bucket được cấu hình đúng. Job preflight chỉ đọc metadata của bucket. AIOps tiếp tục chạy trên VPS. Terraform apply là bước nghiệm thu riêng, qua phê duyệt gắn với plan.

Minikube hiện phát hành token từ issuer nội bộ `https://kubernetes.default.svc.cluster.local`. AWS IAM cần truy cập tài liệu OIDC discovery và JWKS của issuer qua HTTPS. Dùng GitHub OIDC cho preflight để tránh thay đổi issuer hoặc mở Kubernetes API ra Internet. Job preflight dùng GitHub runner tạm. Quyền của job này không chuyển sang Pod AIOps. [Yêu cầu issuer của AWS IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html) · [GitHub OIDC cho AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws).

## 1. Chuẩn bị trong AWS Console

1. Đăng nhập **tài khoản AWS sandbox riêng** bằng IAM Identity Center hoặc quyền quản trị của tổ chức. Ghi lại account ID 12 chữ số. Chọn một region cho lần thử đầu tiên, chẳng hạn `ap-southeast-1` nếu tổ chức cho phép.
2. Trong **KMS → Customer managed keys**, tạo khóa đối xứng để mã hóa state. Lưu **Key ARN** dạng `arn:aws:kms:REGION:ACCOUNT:key/UUID`. Người quản trị key và role Terraform tương lai nên tách riêng. Preflight chỉ kiểm tra bucket đang trỏ đến ARN này và không cần dùng key.
3. Trong **S3 → General purpose buckets → Create bucket**, tạo bucket **state** trong region trên. Giữ **Block all public access**, chọn **Bucket owner enforced**, bật **Bucket Versioning** và chọn **SSE-KMS** với đúng customer managed key. Chưa cần upload file. Tên bucket phải duy nhất. [Terraform S3 backend và yêu cầu versioning](https://developer.hashicorp.com/terraform/language/backend/s3).
4. Tạo bucket **flow logs** riêng, cùng region và account. Giữ Block all public access, Bucket owner enforced và bật mã hóa mặc định. Có thể chọn SSE-S3 cho bước chuẩn bị; nếu tổ chức yêu cầu SSE-KMS, cấu hình thêm quyền key dành cho dịch vụ giao log. Sau khi chọn prefix log, quản trị viên bucket cấu hình policy cho `delivery.logs.amazonaws.com`, khóa theo account nguồn, region và prefix đích theo tài liệu AWS. Quyền delivery này nằm ở bucket flow logs, không nằm trong role preflight. Thống nhất thời hạn giữ log trước khi tạo VPC Flow Logs. [Quyền bucket cho VPC Flow Logs](https://docs.aws.amazon.com/vpc/latest/userguide/flow-logs-s3-permissions.html) · [Giao VPC Flow Logs vào S3](https://docs.aws.amazon.com/vpc/latest/userguide/flow-logs-s3.html).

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
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "s3:GetBucketLocation",
      "s3:GetBucketPublicAccessBlock",
      "s3:GetBucketPolicyStatus",
      "s3:GetEncryptionConfiguration",
      "s3:GetBucketVersioning"
    ],
    "Resource": [
      "arn:aws:s3:::REPLACE-STATE-BUCKET",
      "arn:aws:s3:::REPLACE-FLOW-LOGS-BUCKET"
    ]
  }]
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

3. Review và đưa mẫu [preflight.workflow.yml](../deploy/aws-sandbox/preflight.workflow.yml) vào `.github/workflows/aws-sandbox-preflight.yml` trên nhánh mặc định. Chạy từ **Actions → AWS sandbox preflight → Run workflow**. Workflow lấy phiên STS 15 phút và gọi script kiểm tra đúng role, account, region, public access, mã hóa và versioning. [GitHub về chạy workflow thủ công](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow).
4. Kết quả thành công là `AWS sandbox role, region, bucket access, encryption and state versioning verified`. Bước này không kiểm được quyền ghi log của dịch vụ AWS, quyền state lock hoặc khả năng tạo VPC. Các quyền đó sẽ được kiểm riêng.

| Triệu chứng | Cách kiểm tra |
| --- | --- |
| STS từ chối assume role | Đối chiếu audience, subject chính xác, tên environment và trust policy của đúng account |
| STS caller sai role | Kiểm role ARN và thông tin account trong environment |
| AWS operation failed | Đối chiếu action trong policy và tên bucket. Một lỗi khác với `NoSuchBucketPolicy` làm preflight thất bại |
| KMS mismatch | Chọn customer managed key đúng ARN cho bucket state, không nhập alias vào biến preflight |
| Public access chưa xác minh | Bật cả bốn cờ Block Public Access trên từng bucket và kiểm tra policy của bucket |

Sau khi tạo xong, gửi **account ID, region, ARN role preflight, tên hai bucket và ARN KMS key** hoặc báo đã khai báo đủ sáu biến trong GitHub Environment. Giữ token, access key và session credentials trong hệ thống đã cấp chúng.

## 4. Nghiệm thu Giai đoạn 5 sau preflight

1. Chốt role riêng cho phiên Terraform trên runner được cấp quyền. Giới hạn account, region, template, state object, lock object và key. Giữ role preflight chỉ đọc. Luồng này cần danh tính ngắn hạn dành riêng cho runner; issuer Minikube hiện tại chưa đáp ứng điều kiện IAM.
2. Cấu hình backend S3 theo [hướng dẫn IaC](IAC-OPERATIONS.md). Kiểm thử tranh chấp lock và khôi phục state trong sandbox.
3. Đóng các phát hiện Checkov còn mở của mẫu AWS gồm security group mặc định và VPC Flow Logs. Đối chiếu policy delivery ở bucket flow logs, rồi kiểm chứng log thật trong sandbox.
4. Chạy plan trên đúng account. Quét OPA/Checkov và đánh giá chi phí. Luồng apply cần approval gắn hash của chính file plan và cơ chế thực thi một lần. Chưa chạy apply ở bước thiết lập này.
