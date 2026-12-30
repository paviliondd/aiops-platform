# Dịch vụ, thay đổi, phát hiện lỗi và hỏi đáp

Trang này nói về bốn mục: **Dịch vụ**, **Dòng thời gian thay đổi**, **Phát hiện lỗi** và **Hỏi AIOps**.

## Dịch vụ

![Trang Dịch vụ](images/services.png)

Mỗi ô là một dịch vụ, xếp theo mức độ cần chú ý.

| Trạng thái | Nghĩa |
|---|---|
| Có sự cố | Đang có sự cố mở |
| Nghiêm trọng | Không còn pod sẵn sàng, hoặc có lỗi fatal trong 30 phút |
| Cảnh báo | Thiếu pod, có lỗi chưa từng gặp, hoặc lỗi tăng đột biến |
| Chưa rõ | Bộ thu thập chưa đọc được gần đây |
| Bình thường | Không có điều nào ở trên |

Tab **Kết nối** vẽ đường đi từ tên miền, qua Service, tới workload. Đường đứt màu đỏ là Ingress trỏ tới Service không tồn tại. Bản đồ này lấy từ khai báo trong Kubernetes, không đo lưu lượng thật giữa các dịch vụ.

## Dòng thời gian thay đổi

![Dòng thời gian thay đổi](images/changes.png)

Ghi lại phiên bản mới, đổi số pod, đổi tài nguyên, đổi cấu hình, tạo và xóa workload, đặt cạnh sự cố cùng thời gian. Trong mỗi sự cố, mục **Thay đổi ngay trước sự cố** xếp hạng các thay đổi trong hai giờ trước đó:

| Nhãn | Nghĩa là |
|---|---|
| Nhiều khả năng là nguyên nhân | Đụng đúng workload hỏng, ConfigMap nó đọc hoặc thứ nó phụ thuộc, ngay trước khi hỏng, và hơn hẳn các thay đổi khác |
| Có thể là nguyên nhân | Có liên quan, nhưng còn thay đổi khác giải thích được ngang vậy |
| Chưa thấy liên quan | Chỉ là xảy ra gần đó |

Việc autoscaler tự đổi số pod không bị nghi ngờ. AI nhận các thay đổi có liên quan khi phân tích, chỉ gồm tên, loại và thời điểm. Đây là manh mối, không phải bằng chứng.

Giá trị biến môi trường không được lưu; hệ thống chỉ biết cấu hình đã đổi. Theo dõi ConfigMap cần cấp thêm quyền: `./install.sh install --watch-configmaps`.

## Phát hiện lỗi

Hệ thống học mức bình thường của từng mẫu lỗi theo giờ trong ngày, rồi báo **lỗi mới** và **lỗi tăng đột biến**. Có ba chế độ:

| Chế độ | Hành động |
|---|---|
| Học | Chỉ học |
| Chạy thử (mặc định) | Liệt kê những gì *sẽ* báo, không mở sự cố |
| Báo thật | Mở sự cố |

Cách dùng: để **Chạy thử** vài ngày, xem danh sách. Lỗi nào chấp nhận được thì bấm **Lỗi này bình thường**. Khi danh sách đã đúng, quản trị viên chuyển sang **Báo thật**. Các quy tắc cũ, như lỗi fatal và lỗi tăng mạnh, vẫn hoạt động ở mọi chế độ.

## Hỏi AIOps

Hỏi bằng lời, ví dụ "có gì thay đổi trước sự cố gần nhất?". AI tự chọn dữ liệu cần đọc, tối đa sáu lượt cho một câu hỏi. Mở **Dữ liệu đã dùng** để xem đúng những gì AI đã đọc.

- Chỉ đọc. Không có công cụ nào thay đổi được cụm.
- AI xem được cả phần nào chưa đọc được, để không nói "mọi thứ ổn" khi thật ra chưa biết.
- AI chỉ thấy những gì người hỏi được xem.
- Câu trả lời không dẫn được dữ liệu nào sẽ có nhãn "chưa đủ dữ liệu".
- Cần quyền vận hành, và đã [kết nối AI](AI-ANALYSIS.md).
