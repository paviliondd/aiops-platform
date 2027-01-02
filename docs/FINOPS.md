# Phân tích chi phí

Trang **Cải thiện → Chi phí** trả lời câu hỏi: chi phí thay đổi bao nhiêu, và vì dịch vụ nào. Có hai nguồn dữ liệu.

| Nguồn | Cần gì | Có gì |
|---|---|---|
| Tệp CSV | Không cần cài thêm | So sánh hai kỳ theo dịch vụ, tài khoản, vùng, nhóm |
| AWS Billing View | Role AWS chỉ đọc | Hai tháng liền kề, theo dịch vụ, đọc thẳng từ AWS |

Phần này khác với trang [AWS](AWS.md), nơi theo dõi tình trạng EC2, RDS và load balancer. Muốn giảm chi phí của cụm, xem [Tối ưu tài nguyên](RELIABILITY.md#toi-uu-tai-nguyen).

## Tệp CSV

1. Lấy tệp xuất chi phí từ nhà cung cấp cloud, hoặc tự làm một bảng. Tối đa 20 MB và 200.000 dòng, mã hóa UTF-8.
2. Mở **Chi phí** và chọn tệp.
3. Nếu trang hỏi **Cột nào là gì?**, chọn cột tương ứng, xem các dòng mẫu rồi bấm **Đọc tệp**.
4. Chọn kỳ hiện tại, kỳ so sánh và một loại tiền.

### Tệp được nhận ra ngay

AIOps nhận cột qua tên, nên các tệp sau không cần chọn gì:

- AWS Cost and Usage Report và AWS Data Exports
- Tệp xuất chi phí của Azure Cost Management
- Bảng xuất chi phí của Google Cloud lưu thành CSV
- Tệp theo chuẩn [FOCUS](https://focus.finops.org/)
- Bảng tự làm theo mẫu này:

```csv
date,account,region,service,team,amount,currency
2026-09-01,demo-account,us-east-1,Amazon EC2,platform,20.00,USD
2026-10-01,demo-account,us-east-1,Amazon EC2,platform,24.00,USD
```

Tệp bảng chéo tải từ màn hình AWS Cost Explorer (mỗi dịch vụ một cột) không dùng được. Hãy dùng Data Exports hoặc [AWS Billing View](#aws-billing-view).

### Cách đọc từng cột

| Cột | Bắt buộc | Cách đọc |
|---|---|---|
| Ngày | Có | `2026-10-01`, `2026-10`, `20261001`, có hoặc không kèm giờ. Với `03/04/2026`, AIOps dựa vào các dòng khác để biết ngày hay tháng đứng trước; không đủ căn cứ thì hỏi bạn |
| Dịch vụ | Có | Tên bất kỳ |
| Số tiền | Có | `1,234.56` hoặc `1.234,56`. Khoản tín dụng và hoàn tiền là số âm. Làm tròn tới sáu chữ số thập phân |
| Tiền tệ | Có | Một cột trong tệp, hoặc một loại tiền bạn gõ cho cả tệp |
| Tài khoản, vùng, nhóm | Không | Ô trống hiện là `—` |

Dấu phân cách cột là dấu phẩy, chấm phẩy hoặc tab. Dòng không có ngày, thường là dòng tổng, bị bỏ qua và trang ghi rõ số dòng đó. Một dòng sai ở chỗ khác làm cả tệp dừng lại kèm số thứ tự dòng, để tổng không bị thiếu mà bạn không biết.

Muốn đọc lại theo cột khác, chẳng hạn lấy cột chi phí sau giảm giá, bấm **Đổi cột**.

Tệp được xử lý ngay trong trình duyệt, không gửi lên máy chủ. Khi bạn bấm nhờ AI giải thích, chỉ các số đã cộng gộp được gửi đi. Câu trả lời phải khớp với phép tính (tổng kỳ này trừ kỳ trước bằng mức thay đổi) mới được hiện.

## AWS Billing View

AIOps đọc Cost Explorer theo một Billing View, bằng phiên đăng nhập ngắn hạn. Phần này tắt sẵn. AWS tính phí mỗi lần gọi Cost Explorer; xem [bảng giá](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/).

### 1. Tạo role trong AWS

1. Chọn Billing View chỉ gồm dữ liệu cần xem. Xem [tài liệu Billing View](https://docs.aws.amazon.com/cost-management/latest/userguide/billing-view.html).
2. Tạo role chỉ có một quyền, trên đúng Billing View đó:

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

3. Khai báo OIDC issuer của cụm trong IAM và dùng trust policy giống [cách A của trang AWS](AWS.md#2-cho-aiops-dung-role-o): audience `sts.amazonaws.com`, subject `system:serviceaccount:aiops:aiops-reader`.

### 2. Bật trong AIOps

1. Cho AIOps nhận token của cụm:

```bash
./install.sh install --aws-web-identity
```

2. Viết `billing.json`. `subjects` là những tài khoản được xem; tài khoản nội bộ viết dạng `local:ten`. Quản trị viên cũng phải có tên ở đây.

```json
[{"id": "shop-cost", "account_id": "111111111111", "billing_view_arn": "arn:aws:billing::222222222222:billingview/custom-shop", "reader_role_arn": "arn:aws:iam::222222222222:role/aiops-cost-reader", "subjects": ["local:admin"]}]
```

3. Đưa vào Secret rồi khởi động lại API:

```bash
kubectl create secret generic aiops-integrations --from-file=AWS_BILLING_SCOPES=billing.json --from-literal=AWS_COST_TOKEN_FILE=/run/aiops/aws-token --from-literal=AWS_COST_TRANSPORT_ENABLED=true --from-literal=AWS_COST_DAILY_LIMIT=1 --dry-run=client -o json | kubectl -n aiops patch secret aiops-integrations --patch-file /dev/stdin && kubectl -n aiops rollout restart deploy/aiops-api
```

Với [chart rời](HELM.md#chart-roi-dung-oidc-va-database-co-san), đặt `awsFinOps.enabled: true` và `awsFinOps.billingScopesSecret` thay cho bước 1 và 3; subject của ServiceAccount là `system:serviceaccount:<namespace>:<tên release>-finops`.

`AWS_COST_DAILY_LIMIT` là số lần được gọi AWS mỗi ngày (giờ UTC), từ 1 đến 10, dùng chung cho cả hệ thống. Lần gọi lỗi vẫn được tính, vì AWS có thể đã thu phí.

### 3. Sử dụng

1. Mở **Chi phí**, chọn **AWS Billing View**, chọn phạm vi và tháng báo cáo.
2. Đọc bản chụp còn hạn 24 giờ. Chưa có thì quản trị viên được cấp phạm vi làm mới từ AWS.
3. Xem tổng và chi phí từng dịch vụ. Số AWS còn ghi là ước tính thì trang cũng ghi như vậy.
4. Xuất JSON để đối chiếu với Cost Explorer theo cùng Billing View, tài khoản và kỳ.

### Khi không đọc được

| Mã lỗi | Kiểm tra |
|---|---|
| `aws_transport_disabled` | `AWS_COST_TRANSPORT_ENABLED` và đã khởi động lại API |
| `aws_scope_not_found` | Tên phạm vi, và tài khoản có trong `subjects` |
| `aws_snapshot_unavailable` | Chưa có bản chụp còn hạn cho hai tháng này |
| `aws_identity_unavailable` | Đã cài với `--aws-web-identity` chưa |
| `aws_invalid_role_session` | ARN của role, tài khoản, đồng hồ máy chủ |
| `aws_provider_unavailable` | Trust policy, audience, quyền trên Billing View, đường ra Internet |
| `cost_response_incomplete`, `aws_response_limit` | Billing View quá rộng |
| `aws_daily_quota_exhausted`, `aws_refresh_already_attempted` | Đã hết lượt trong ngày UTC |

Tắt bằng `AWS_COST_TRANSPORT_ENABLED=false`. Mỗi lần gọi được ghi vào nhật ký audit với tên phạm vi và kỳ, không ghi ARN hay số tài khoản.
