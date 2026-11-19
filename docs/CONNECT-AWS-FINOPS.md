# Kết nối AWS FinOps chỉ đọc

AIOps hỗ trợ đọc snapshot Cost Explorer theo Billing View, dùng phiên STS ngắn hạn. AWS transport mặc định tắt. Trước khi bật, chuẩn bị một scope thử nghiệm và xác định ngân sách truy vấn.

## 1. Chuẩn bị Billing View và role

1. Chọn linked account cần báo cáo và Billing View giới hạn đúng dữ liệu. Account sở hữu view có thể khác linked account được lọc. Nếu view chia sẻ qua account, kiểm quyền chia sẻ ở hai phía. [AWS Billing View](https://docs.aws.amazon.com/cost-management/latest/userguide/billing-view.html)
2. Tạo role riêng cho AIOps. Policy quyền đọc cấp đúng action và ARN. Ví dụ dùng ARN minh họa bên dưới. [AWS Cost Explorer service authorization](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ce.html)

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "ce:GetCostAndUsage",
    "Resource": "arn:aws:billing::222222222222:billingview/custom-shop"
  }]
}
```

3. Thiết lập IAM OIDC provider cho issuer workload đã được tổ chức tin cậy. Trust policy dùng đúng provider ARN và action sts:AssumeRoleWithWebIdentity. Dùng StringEquals cho audience và subject cụ thể. Với Kubernetes, subject thường có dạng system:serviceaccount:NAMESPACE:SERVICE_ACCOUNT. Kiểm issuer discovery và JWKS AWS truy cập được trước khi dùng cluster tự quản. [AWS STS Web Identity](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRoleWithWebIdentity.html)
4. Tạo token workload có audience trùng trust policy. Mount token đọc riêng vào **API**, dùng path tuyệt đối trong container. Nếu dùng projected ServiceAccount token, mount cả volume để rotation hoạt động. Khóa tĩnh và token SSO của người dùng không nằm trong cấu hình này.

Khi làm mới, API yêu cầu phiên 900 giây qua STS. Session policy giới hạn riêng action đọc và ARN Billing View. API đối chiếu ARN assumed role và thời hạn trước khi ký request Cost Explorer. Endpoints cố định ở us-east-1. [AWS Cost Explorer endpoint](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-api.html)

## 2. Cấu hình runtime

Ví dụ môi trường API. Giá trị bên dưới là placeholder. Trong Kubernetes, gán env và mount token vào Deployment API theo cách quản lý manifest của môi trường.

```dotenv
AWS_BILLING_SCOPES='[{"id":"shop-cost","account_id":"111111111111","billing_view_arn":"arn:aws:billing::222222222222:billingview/custom-shop","reader_role_arn":"arn:aws:iam::222222222222:role/aiops-cost-reader","subjects":["replace-with-oidc-sub"]}]'
AWS_COST_TOKEN_FILE=/run/aiops-identity/token
AWS_COST_DAILY_LIMIT=1
AWS_COST_TRANSPORT_ENABLED=false
```

- Mỗi scope là một linked account. Alias duy nhất. Cấp OIDC subject cụ thể cho từng người cần đọc. Admin cũng cần grant. Dùng định danh sub ổn định từ IAM của ứng dụng.
- Hạn mức 1–10 lần thử mỗi ngày UTC, dùng chung cho toàn deployment qua cùng một Postgres. Mỗi scope và cặp tháng chỉ được claim một lần mỗi ngày. Cache còn hạn 24 giờ được trả lại, kể cả khi bấm làm mới.
- Bản ghi claim tồn tại khi lỗi. Nếu AWS đã nhận request nhưng response bị mất, quota vẫn đã được giữ. Tra audit trước khi thử ngày khác. Bảng cache dọn bản ghi quá 30 ngày trong lần reserve kế tiếp.
- Cost Explorer có phí theo request. Billing View tổng hợp có thể tính theo số nguồn. Xác nhận phạm vi và ngân sách trước khi đổi flag thành true. [Giá AWS Cost Explorer](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/)

Với chart Community, dùng [cấu hình AWS FinOps trong Helm](COMMUNITY-HELM.md#3-bat-aws-finops). Ví dụ bên dưới dành cho bản cài quản lý manifest riêng.

Ví dụ phần volume và mount trong Pod template API. Tên ServiceAccount hiện dùng phải khớp trust policy. Giữ các volume/mount Kubernetes reader hiện có khi hợp nhất manifest.

```yaml
volumes:
  - name: aws-finops-identity
    projected:
      sources:
        - serviceAccountToken:
            audience: sts.amazonaws.com
            expirationSeconds: 900
            path: token
containers:
  - name: aiops-api
    volumeMounts:
      - name: aws-finops-identity
        mountPath: /run/aiops-identity
        readOnly: true
```

Audience trong ví dụ phải trùng cấu hình IAM. Kiểm mount bằng quyền runtime và chỉ in kết quả tồn tại hoặc quyền đọc của file.

Khởi động API với flag false trước. Xác nhận readiness và danh sách Billing View cho người có quyền. Chỉ chuyển flag true ở môi trường nghiệm thu sau khi token mount, trust và quyền Billing View đã được xác nhận. Mount phải có quyền đọc với UID chạy API. Container Compose cần override volume phù hợp khi thử identity.

## 3. Sử dụng giao diện

1. Đăng nhập rồi mở **FinOps → AWS Billing View**.
2. Chọn alias, tháng báo cáo và tháng liền trước. Ví dụ tháng 10 và tháng 09 khi đã sang tháng 11 UTC.
3. Bấm **Đọc snapshot** để xem dữ liệu còn hạn. Nếu chưa có, Admin được cấp scope bấm **Làm mới từ AWS**.
4. Xem currency, UnblendedCost, timestamp, tổng và chi phí dịch vụ cho từng tháng. Giữ cờ Estimated khi báo cáo. Kỳ không có dòng hiện chưa có dữ liệu.
5. Bấm **Xuất JSON** để đối chiếu số decimal với Cost Explorer console theo đúng Billing View, metric, account và kỳ.

Chế độ CSV có phân tích waterfall, account và team theo file. Chế độ AWS hiện cung cấp snapshot hai tháng và bảng theo service. Hai nguồn có thể khác cost basis, time window và completeness.

## 4. API cho quản trị viên

| Phương thức và đường dẫn | Quyền và kết quả |
|---|---|
| GET /api/cloud/aws/billing-scopes | Viewer. Trả alias của scope được cấp và trạng thái cấu hình |
| GET /api/cloud/aws/billing-scopes/shop-cost/snapshot?month=2026-10&compare=2026-09 | Viewer được cấp scope. Trả snapshot còn hạn |
| POST /api/cloud/aws/billing-scopes/shop-cost/snapshot?month=2026-10&compare=2026-09 | Admin được cấp scope. Dùng snapshot còn hạn hoặc giữ quota trước khi gọi STS và Cost Explorer |

Dùng bearer token phiên SSO theo quy trình vận hành hiện có. Response riêng tư và no-store. Registry không trả account ID, ARN hoặc subject. Audit ghi alias, kỳ và mã trạng thái. Snapshot chỉ giữ projection đã chuẩn hóa. Role ARN, Billing View ARN và request xác định key cache qua hash.

## 5. Kiểm tra dương và âm

1. Với flag false, xác nhận registry báo tắt và thao tác snapshot trả 503.
2. Thử tài khoản Viewer được cấp scope. GET cache miss trả 404. POST bị 403.
3. Thử Admin ngoài scope. Snapshot trả 404. Sau khi cấp đúng scope, chạy một lần làm mới có chủ đích.
4. Đối chiếu tổng và service breakdown với nguồn console. Kiểm timestamp, Estimated và audit completed.
5. Đọc lại cùng kỳ. Audit và quota phải cho thấy chỉ lần đầu cần gọi upstream. Đổi Billing View, account hoặc role làm cache key đổi. Thu hồi subject phải chặn truy cập mới.
6. Kiểm case từ chối trong lab hoặc mock gồm sai role, TTL ngoài giới hạn, redirect, response quá lớn, sai linked account, sai kỳ, group lặp, currency lẫn và còn page token. Hợp đồng lấy hai tháng liền kề đã đóng. AWS tính start inclusive, end exclusive. [GetCostAndUsage](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_GetCostAndUsage.html)

| Lỗi | Kiểm tra |
|---|---|
| aws_transport_disabled | Flag và Deployment API hiện hành |
| aws_scope_not_found | Alias và subject grant |
| aws_snapshot_unavailable | Cặp tháng và snapshot còn hạn 24 giờ |
| aws_identity_unavailable | File mount, quyền đọc và định dạng JWT |
| aws_invalid_role_session | ARN role, account, thời hạn và đồng hồ |
| aws_provider_unavailable | IAM trust, audience, quyền view và đường ra tới AWS |
| aws_response_limit hoặc cost_response_incomplete | Kích thước phản hồi và phạm vi view. Tránh dùng tổng từ một trang |
| aws_refresh_already_attempted hoặc aws_daily_quota_exhausted | Lần thử trong ngày UTC, quota và audit |
| aws_snapshot_store_unavailable | Postgres, schema và quyền runtime |

Để dừng truy vấn, đổi flag false và rollout API. Có thể thu hồi role trust hoặc token mount theo quy trình quản trị AWS. Giữ nhật ký audit để đối soát các lần thử trước đó.
