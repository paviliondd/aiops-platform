# Chuẩn bị AWS FinOps chỉ đọc

Trạng thái 09/11/2026: registry và kiểm tra hợp đồng Cost Explorer đã có trong source. Chưa có transport, chưa kết nối account, chưa phát sinh truy vấn AWS. FinOps trên VPS vẫn dùng CSV cục bộ.

## Chuẩn bị phạm vi

1. Chọn account tiêu thụ chi phí, Billing View có phạm vi phù hợp và IAM role dành riêng cho đọc chi phí. Payer sở hữu view có thể khác account được lọc.
2. Cấp quyền `ce:GetCostAndUsage` với **ARN Billing View chính xác**. Không dùng wildcard để xử lý lỗi quyền. Kiểm tra quyền thực tế ở môi trường thử nghiệm, gồm cả điều kiện chia sẻ view nếu khác account. Tham khảo [AWS Cost Explorer service authorization](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ce.html) và [Billing View](https://docs.aws.amazon.com/cost-management/latest/userguide/billing-view.html).
3. Chốt identity ngắn hạn bằng federation/workload identity cho transport sau này. ARN role không phải credential. Không cấp access key dài hạn cho Web, không gửi key vào chat.
4. Xác định OIDC subject được đọc từng scope. App admin cũng cần subject grant rõ ràng. Mỗi entry chỉ có một linked account.

Cấu hình mẫu phía server (ARN và subject minh họa):

```dotenv
AWS_BILLING_SCOPES='[{"id":"shop-cost","account_id":"111111111111","billing_view_arn":"arn:aws:billing::222222222222:billingview/custom-shop","reader_role_arn":"arn:aws:iam::222222222222:role/aiops-cost-reader","subjects":["replace-with-oidc-sub"]}]'
```

`GET /api/cloud/aws/billing-scopes` yêu cầu viewer, chỉ trả alias/source cho subject được cấp, ghi audit. Không trả account ID, ARN role, ARN view hoặc danh sách subjects. Cấu hình sai trả 503 không lộ giá trị. `transport_enabled:false` là trạng thái hiện tại, kể cả khi registry đã có scope.

## Hợp đồng truy vấn và điều kiện bật

- Mỗi request được dựng từ cấu hình server: hai tháng đã kết thúc, liền kề, Start inclusive/End exclusive; `UnblendedCost`, `MONTHLY`, filter và group theo `LINKED_ACCOUNT`, group theo `SERVICE`. Luôn gắn `BillingViewArn`. Xem [GetCostAndUsage](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_GetCostAndUsage.html).
- Từ chối response sai account/kỳ/group, lẫn currency, dòng trùng hoặc còn page token. Không suy luận tổng từ trang đầu. Thiếu dòng → unknown, giữ cờ `Estimated`, tiền là decimal string.
- Chưa cho browser gọi trực tiếp AWS. Transport cần kiểm TTL và role của credential ngắn hạn, endpoint cố định, giới hạn kích thước/thời gian, cache theo scope/kỳ và quota chung có kiểm soát đồng thời. Cache lỗi không được gọi vượt quota. Không auto-refresh theo mỗi lần mở trang hoặc câu hỏi AI.
- Cost Explorer có phí theo request; Billing View tổng hợp có thể tính theo số nguồn. Xem [AWS Cost Explorer pricing](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/) và [khuyến nghị cache của AWS](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-api-best-practices.html). Chốt ngân sách gọi, nguồn và phạm vi trước khi bật transport.
- Nghiệm thu bằng account thử nghiệm: role thiếu quyền và account ngoài scope bị từ chối; báo cáo đối soát với đúng Billing View/metric/currency/kỳ trong console. Chưa tự cấp IAM, tạo Billing View, đổi budget hoặc ghi cloud resource.
