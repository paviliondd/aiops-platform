# Hướng dẫn sử dụng

Trang này giới thiệu từng mục trong menu, ai dùng được và dùng để làm gì. Phần cài đặt ở [Cài vào cụm Kubernetes](INSTALL.md).

## Đăng nhập và vai trò

Mở địa chỉ mà `./install.sh info` in ra, đăng nhập bằng tài khoản được cấp. Tài khoản mới phải đổi mật khẩu ở lần đầu. Mật khẩu cần từ 12 ký tự; nhập sai 5 lần thì tài khoản bị khóa 5 phút. Một phiên đăng nhập kéo dài 8 giờ. Cuối menu có nút đổi ngôn ngữ (**VI**, **EN**) và đổi màu nền: theo máy, sáng, tối. Bấm **Ctrl K** (hoặc **⌘ K**) rồi gõ vài chữ, có dấu hay không đều được, để tới bất kỳ trang nào.

Chưa có tài khoản thì hỏi quản trị viên một lời mời, hoặc bấm **Gửi yêu cầu** ở trang đăng nhập nếu tính năng này được bật.

| Vai trò | Làm được | Không làm được |
|---|---|---|
| Người xem | Xem mọi trang được cấp phạm vi, tự khai báo cách liên hệ khi trực | Thay đổi bất cứ điều gì |
| Vận hành | Thêm: nhận và đóng sự cố, chạy phân tích AI, hỏi AIOps, gửi yêu cầu thay đổi, xác nhận nguyên nhân, đặt SLO, tắt cảnh báo khi bảo trì, sinh Terraform | Duyệt yêu cầu |
| Người duyệt | Thêm: duyệt và cho chạy yêu cầu, xem Nhật ký audit, chia sẻ bài học | Duyệt yêu cầu do chính mình gửi |
| Quản trị | Thêm: tài khoản, kênh cảnh báo, lịch trực, ngưỡng, cách dùng bài học | Duyệt yêu cầu do chính mình gửi |

Vì người gửi không được tự duyệt, bạn cần **ít nhất hai tài khoản** để chạy được thay đổi. Môi trường `production` cần hai người duyệt khác nhau, tức ba tài khoản. Quản trị viên quản lý ở **Cài đặt → Tài khoản & nhóm**. Nhóm giới hạn một người trong một số namespace: xem [Tài khoản và nhóm](ACCOUNTS.md).

## Mục dùng hằng ngày

### Tổng quan

Những vấn đề đang cần bạn, xếp theo mức nghiêm trọng, và mỗi vấn đề đang ở chặng nào. Bên dưới là số dịch vụ có sự cố, yêu cầu chờ duyệt, ai đang trực, cảnh báo sớm và SLO có nguy cơ. Trang tự làm mới mỗi 30 giây.

Nếu một phần của AIOps ngừng chạy hoặc bản sao lưu quá cũ, trang ghi rõ ngay trên đầu. Khi thấy dòng đó, danh sách trống **không** có nghĩa là cụm đang ổn.

### Sự cố

Bên trái là danh sách, các lỗi kéo theo nằm dưới lỗi gốc. Bên phải là chi tiết.

![Trang chi tiết sự cố](images/incident.png)

| Nút hoặc mục | Ý nghĩa |
|---|---|
| **Tôi nhận xử lý** | Báo cho đồng đội biết bạn đang làm, dừng việc gọi người trực |
| **Đánh dấu đã xử lý** | Đóng thủ công. Bình thường sự cố tự đóng khi workload ổn định 10 phút |
| **Phân tích bằng AI** | Chạy lại phân tích ngay, tính vào ngân sách AI |
| **Xuất báo cáo** | Bản nháp báo cáo sau sự cố, dạng Markdown |
| **Chẩn đoán** | Nguyên nhân, việc cần làm, bài học cũ, thay đổi ngay trước sự cố, request bị lỗi, biểu đồ CPU và RAM |
| **Bằng chứng** | Log, event và trạng thái pod đã thu thập, bí mật đã che |
| **Diễn biến và ghi chú** | Dòng thời gian và ghi chú của nhóm |
| **Lịch sử AI** | Mọi lần AI đã phân tích |
| **Xác nhận nguyên nhân** | Lưu nguyên nhân thật thành bài học |

Cách đọc bốn chặng và điều kiện tự hoàn tác: [Một sự cố đi qua bốn chặng](FOUR-STAGES.md).

### Phê duyệt

Yêu cầu đang chờ, giá trị trước và sau, kết quả theo dõi của các thay đổi đã chạy (mỗi vạch là một phút).

![Trang Phê duyệt](images/approvals.png)

1. Đọc tên workload, cụm, môi trường và giá trị thay đổi.
2. Chú ý dòng về tự hoàn tác: duyệt yêu cầu là duyệt cả bước này.
3. Bấm **Duyệt** hoặc **Từ chối**. Yêu cầu hết hạn sau 10 phút và chỉ chạy một lần.

### Hỏi AIOps

Hỏi bằng lời, ví dụ "có gì thay đổi trước sự cố gần nhất?". AI chỉ đọc, chỉ thấy những gì bạn được xem, và cho biết đã dùng dữ liệu nào. Cần vai trò Vận hành và đã [kết nối AI](AI-ANALYSIS.md).

## Phát hiện

| Trang | Dùng để | Đọc thêm |
|---|---|---|
| Dịch vụ | Xem mọi dịch vụ theo trạng thái; tab **Kết nối** vẽ đường từ tên miền tới workload | [Dịch vụ](SERVICES-AND-LEARNING.md#dich-vu) |
| Tài nguyên | Node, namespace, ổ đĩa, hạn mức, job; thứ gì sẽ hết trước | [Trang Tài nguyên](RELIABILITY.md#trang-tai-nguyen) |
| CPU và RAM | Biểu đồ từng pod trong 1 đến 48 giờ, so với limit và request | [Biểu đồ CPU và RAM](RELIABILITY.md#bieu-o-cpu-va-ram-theo-pod) |
| Log lỗi | Lỗi đã gom nhóm, số lần, lần đầu, lần cuối; tắt báo mẫu đã biết | [Log lỗi được lưu thế nào](AI-ANALYSIS.md#log-loi-uoc-luu-the-nao) |
| Cảnh báo sớm | Chứng chỉ, ổ đĩa, bộ nhớ, bản mới tốn hơn hoặc nhiều lỗi hơn | [Cảnh báo sớm](RELIABILITY.md#canh-bao-som) |
| SLO | Mức ổn định cam kết và hạn mức lỗi còn lại | [SLO](RELIABILITY.md#slo-va-han-muc-loi) |
| AWS | EC2, RDS, load balancer, chứng chỉ, cảnh báo CloudWatch | [Theo dõi AWS](AWS.md) |
| Độ phủ dữ liệu | AIOps đọc được gì, chưa đọc được gì, thiếu quyền nào | [Độ phủ dữ liệu](RELIABILITY.md#o-phu-du-lieu) |

![Trang Tài nguyên](images/resources.png)

## Phân tích

| Trang | Dùng để |
|---|---|
| Dòng thời gian thay đổi | Phiên bản mới, đổi số pod, đổi cấu hình, đặt cạnh sự cố cùng lúc |
| Pod và log | Đọc 200 dòng log cuối của một container, cả lần chạy trước khi khởi động lại. **Kiểm tra lỗi ngay** quét namespace ngay lập tức. Có thể tự gửi yêu cầu khởi động lại, đổi số bản sao hoặc quay về bản cũ |
| Workload | Cấu hình CPU và RAM, các pod thuộc workload, những phiên bản trước |
| Bài học | Các nguyên nhân đã xác nhận, độ đúng của từng nguồn. Xem [Học từ sự cố cũ](LEARNING.md) |

## Xử lý

| Trang | Dùng để |
|---|---|
| Trực | Lịch trực, thứ tự gọi, cách liên hệ. Xem [Trực và kênh cảnh báo](ON-CALL.md) |
| Runbook | Lưu một thay đổi đã hiệu quả để đề xuất lại. Xem [GitOps và Runbook](GITOPS.md#runbook) |
| PR GitOps | Gửi thay đổi thành pull request. Xem [GitOps và Runbook](GITOPS.md) |
| Tạo hạ tầng | Sinh Terraform từ mô tả, rồi [tạo luôn trên AWS](PROVISIONING.md) sau khi có người duyệt. Xem [Tạo Terraform](IAC-GENERATOR.md) |

## Cải thiện

| Trang | Dùng để |
|---|---|
| Báo cáo | Số sự cố, thời gian nhận và xử lý, dịch vụ hay lỗi. Có bài đo chất lượng chẩn đoán |
| Tối ưu tài nguyên | So request, limit với mức dùng thật; gửi yêu cầu thay đổi |
| Kiểm tra cấu hình | Tìm limit, probe bị thiếu và quyền rủi ro trong một namespace |
| Chi phí | Phân tích tệp CSV hoặc AWS Billing. Xem [Phân tích chi phí](FINOPS.md) |
| Nhật ký audit | Ai làm gì, lúc nào. **Kiểm tra có bị sửa không** xác minh toàn bộ chuỗi. Cần vai trò Người duyệt |

## Cài đặt

| Trang | Dùng để | Ai sửa được |
|---|---|---|
| Kết nối | Thêm, thử và sửa kênh cảnh báo, Prometheus, log, trace, AI, AWS. Xem [Kết nối](CONNECTIONS.md) | Quản trị |
| Cảnh báo & kênh gửi | Xem kênh thiếu gì, gửi thử, sửa nội dung tin, lịch gửi báo cáo | Quản trị |
| Cảnh báo lặp | Tắt cảnh báo lúc bảo trì, giới hạn tin lặp, đánh dấu cảnh báo rác | Vận hành; thiết lập chung là Quản trị |
| Phát hiện lỗi | Chế độ học, chạy thử hoặc báo thật; độ nhạy | Quản trị |
| Nhà cung cấp AI | Mô hình đang dùng, chi phí hôm nay, hỏi thử | Đổi ở trang Kết nối |
| Tài khoản & nhóm | Mời, chấp nhận, khóa, đổi vai trò, chia nhóm theo namespace. Xem [Tài khoản và nhóm](ACCOUNTS.md) | Quản trị |
| Che bí mật | Dán một đoạn văn bản để xem AIOps che những gì | Mọi người |
