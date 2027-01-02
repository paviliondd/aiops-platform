# Một sự cố đi qua bốn chặng

![Bốn chặng trên trang chi tiết sự cố](images/incident.png)

Mọi sự cố trong AIOps nằm trên cùng một đường: **Phát hiện → Phân tích → Xử lý → Kiểm định**. Trang Tổng quan, danh sách sự cố và trang chi tiết đều vẽ đường này, nên nhìn là biết việc đang kẹt ở đâu.

## 1. Phát hiện: nhiều cảnh báo, một vấn đề

Khi database dừng, mọi service gọi đến nó cùng lỗi. AIOps xếp các sự cố đó dưới sự cố gốc và chỉ gửi **một** tin nhắn.

Hai sự cố chỉ được nối khi có bằng chứng về quan hệ:

| Bằng chứng | Ví dụ |
|---|---|
| Dòng lỗi nhắc tên hoặc địa chỉ của service đang hỏng | `could not connect to orders-db:5432` |
| Cấu hình của workload trỏ tới service đó | biến môi trường `DATABASE_URL` |
| Pod chạy trên node đang có sự cố | node mất kết nối |

- Xảy ra cùng lúc **không** đủ để nối.
- Lỗi do chính workload (hết bộ nhớ, sai image, sai cấu hình) không bao giờ bị đổ cho nơi khác.
- Từ biến môi trường, AIOps chỉ lưu tên service. Giá trị, mật khẩu và chuỗi kết nối không được lưu.
- Nếu gốc đã xử lý xong 5 phút mà service kia vẫn lỗi, nó tự gửi tin nhắn riêng.

Tắt việc gom tin nhắn ở **Cài đặt → Cảnh báo lặp**.

Khi workload hỏng lại sau lúc sự cố đã xử lý xong:

| Lần này | AIOps làm gì |
|---|---|
| Đúng lỗi cũ | Mở lại sự cố cũ và tăng số lần tái phát |
| Lỗi khác | Tạo sự cố mới, có liên kết tới sự cố trước. Sự cố trước giữ nguyên kết luận và không mở lại được |

## 2. Phân tích: năm hướng kiểm tra, rồi mới tới AI

Mỗi sự cố được soi từ năm hướng: số đo, log, trạng thái pod, thay đổi gần đây và service phụ thuộc. Mỗi hướng trả lời một trong ba: *chỉ ra nguyên nhân*, *bình thường*, *không có dữ liệu*. Phần này đọc dữ liệu đã lưu, không cần AI và không tốn phí. Thay đổi ngay trước sự cố được [xếp theo mức liên quan](SERVICES-AND-LEARNING.md#dong-thoi-gian-thay-oi), và nếu có Tempo hoặc Jaeger thì trang sự cố chỉ ra [request hỏng ở service nào](TRACES.md).

AI nhận cùng dữ liệu đó và phải trích nguyên văn bằng chứng. **Nếu không câu trích nào có thật trong dữ liệu, kết luận bị loại**: trang sự cố ghi rõ là đã loại, chẩn đoán theo luật được dùng thay, và không thể tạo thay đổi từ kết luận đó.

## 3. Xử lý: AI đề xuất, người quyết định

- AI chỉ được chọn trong danh mục có sẵn: khởi động lại, quay về bản cũ, đổi số bản sao, đổi CPU hoặc bộ nhớ.
- Phần đọc và phần ghi dùng quyền riêng. Phần ghi tắt sẵn, bật bằng `./install.sh fixes on`.
- Người đề nghị không được tự duyệt; production cần hai người duyệt. Vì vậy bạn cần ít nhất hai tài khoản.
- Lượt duyệt gắn với đúng nội dung đã xem, hết hạn sau 10 phút và chỉ chạy một lần.

## 4. Kiểm định: theo dõi 10 phút, không ổn thì hoàn tác

Sau khi chạy, AIOps kiểm tra workload mỗi phút một lần trong 10 phút.

| Kết quả | Khi nào |
|---|---|
| Khỏe | Hết 10 phút và ba lần kiểm tra cuối đều khỏe |
| Chưa khỏe | Ba lần liên tiếp thấy lỗi thật (container chết lại, không kéo được image…) kể từ phút thứ 3, hoặc hết 10 phút mà vẫn chưa sẵn sàng |
| Không kết luận được | Không đọc được cụm |

Có Prometheus thì tỉ lệ lỗi và độ trễ cũng được tính. Không có thì kết luận dựa trên trạng thái pod và trang ghi rõ điều đó.

**Tự hoàn tác** là một ô chọn khi đề nghị thay đổi, bật sẵn. Bước hoàn tác chính xác nằm trong nội dung được duyệt, nên người duyệt đồng ý cả hai. Nó chỉ chạy khi:

1. kết luận là *chưa khỏe* và còn trong cửa sổ theo dõi;
2. workload vẫn đúng như lúc thay đổi vừa chạy xong. Nếu ai đó đã sửa tiếp, AIOps không đụng vào và để người quyết định;
3. chính sách vẫn cho phép, và workload không do GitOps quản lý.

Khởi động lại không đổi giá trị nào nên không có gì để hoàn tác.

Khi thay đổi giữ được, AIOps soạn sẵn bài học (nguyên nhân và cách sửa) để bạn kiểm tra rồi lưu. Lần sau gặp lỗi giống, bài học hiện ra ngay. Bản nháp báo cáo sau sự cố ghi đủ cả bốn chặng.

## Giới hạn cần biết

- Quan hệ giữa các service lấy từ dòng lỗi và cấu hình, không đo lưu lượng mạng. AIOps đọc trace từ [Tempo hoặc Jaeger](TRACES.md) bạn đã có, không tự thu thập.
- Tin nhắn dẫn tới trang duyệt. Duyệt ngay trong ứng dụng chat cần [bot trung gian](ON-CALL.md#duyet-tu-ung-dung-chat) của bạn.
- Workload do GitOps quản lý được sửa qua [pull request](GITOPS.md).
