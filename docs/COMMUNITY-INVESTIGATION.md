# Điều tra sự cố và phân tích chi phí

## Điều tra một workload

1. Đăng nhập SSO bằng tài khoản được cấp phạm vi phù hợp. Chọn cluster và namespace trong **Overview**. Trong hàng đợi workload, chọn **Investigate** để mở đúng đối tượng trong Explorer. Liên kết giữ cluster, namespace và UID khi tải lại. Nếu workload đã được thay thế, tải lại danh sách để chọn đối tượng hiện tại.
2. Trong **Overview**, chọn **View evidence** để mở thẳng bằng chứng của incident. Liên kết giữ cluster, namespace và incident ID khi chia sẻ hoặc tải lại; người nhận cần có quyền xem phạm vi đó. Bạn cũng có thể mở **Incidents** và chọn incident theo workload và thời điểm. Đối chiếu lần quan sát gần nhất trước khi dùng trạng thái để quyết định.
3. Trong **Timeline** và **Evidence**, kiểm tra thời điểm sự cố, log và Kubernetes event. Mở **Explorer** để đối chiếu controller, Pod và revision. Trạng thái quan sát có thể thiếu hoặc cũ khi collector mất kết nối.
4. Nếu AI đã cấu hình, mở **RCA** để xem nguyên nhân được đề xuất, giải thích, độ tin cậy do mô hình báo và số thay đổi được gợi ý. Mục thiếu dữ liệu phản ánh log hoặc metrics được ghi là không khả dụng trong snapshot. Chọn **Review collected evidence** để đối chiếu và **View analysis JSON** khi cần kiểm tra bản ghi phân tích.
5. Nếu cần thay đổi, dùng preview và gửi proposal. Người tạo không tự duyệt. Production yêu cầu hai người duyệt. Sau khi thay đổi, kiểm tra lại health, revision và evidence. Xem [cấu hình Kubernetes](CONNECT-NEW-K8S-CLUSTER.md) để biết điều kiện bật executor.

Viewer có quyền đọc trong scope được cấp. Operator có thể tạo đề xuất, Approver có thể xử lý yêu cầu được phân quyền và Admin quản trị cấu hình. Quyền đọc namespace và Billing View có lớp kiểm tra riêng.

## Phân tích FinOps bằng CSV

Trong **FinOps**, chọn file UTF-8 tối đa 2 MB và 10.000 dòng. Dùng một bản ghi mỗi dòng, ngày dạng `YYYY-MM-DD`, dấu chấm thập phân và tối đa sáu chữ số sau dấu chấm. Dùng giá trị âm cho khoản hoàn tiền hoặc credit.

```csv
date,account,region,service,team,amount,currency
2026-09-01,demo-account,us-east-1,Amazon EC2,platform,20.00,USD
2026-10-01,demo-account,us-east-1,Amazon EC2,platform,24.00,USD
```

Chọn hai tháng khác nhau và một đơn vị tiền tệ. Dữ liệu trên là mẫu tổng hợp. File được xử lý trong browser. Nếu chủ động gọi trợ lý FinOps khi AI đã cấu hình, API nhận các tổng hợp phục vụ phân tích. Xem [AWS FinOps](CONNECT-AWS-FINOPS.md) để sử dụng nguồn AWS.
