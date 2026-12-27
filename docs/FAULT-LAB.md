# Báo cáo: 56 sự cố cố ý trên cụm Kubernetes thật

Ngày 27/12/2026, cụm kubeadm v1.37.3, 3 node, AIOps chưa kết nối AI. Chạy lại bằng `scripts/dev/fault_lab.py --yes` (chỉ dùng namespace `aiops-lab-a` và `aiops-lab-b`, xong thì xóa).

## Cách đo

- 22 loại sự cố, mỗi loại dựng ở **hai dịch vụ khác nhau**, với tên và dòng log khác nhau. Bài học chỉ lưu từ dịch vụ thứ nhất, rồi chấm trên dịch vụ thứ hai.
- 3 sự cố lạ không có bài học, để xem hệ thống có nhận bừa không.
- 9 sự cố khó: log tiếng Việt, cảnh báo gây hiểu lầm, pod không được tạo, job lỗi, ứng dụng treo, Service nối sai.

## Kết quả

| | Lượt đầu | Sau khi sửa |
|---|---|---|
| Lỗi thường gặp, quy tắc nêu đúng nguyên nhân | 36/36 | 36/36 |
| Lỗi thường gặp, tìm đúng bài học | 18/18 | 18/18 |
| Lỗi riêng của công ty, quy tắc nêu đúng nguyên nhân | 0/8 | 0/8 |
| Lỗi riêng của công ty, tìm đúng bài học | 4/4 | 4/4 |
| Sự cố lạ bị nhận nhầm là đã biết | 0/3 | 0/3 |
| Sự cố khó, có mở sự cố | 6/9 | 8/9 |
| Sự cố khó, nêu đúng nguyên nhân | 2/9 | 8/9 |

Service nối sai (tình huống khó thứ 9) được báo ở trang Cảnh báo sớm, không mở thành sự cố, vì cụm thật thường có Service cũ không ai dùng.

Phần lớn sự cố hiện ra sau 55 đến 70 giây. Trong đó tối đa 60 giây là chờ AIOps nhận ra namespace mới; với namespace đã có, thời gian ngắn hơn.

## Lỗi của AIOps tìm được và đã sửa

1. Pod bị Kubernetes từ chối tạo (hết quota, thiếu ServiceAccount) không được báo.
2. Job chạy lỗi không mở sự cố.
3. Service không trỏ vào pod nào không được cảnh báo.
4. Không đọc log của init container đang lỗi.
5. Không hiểu log tiếng Việt.
6. Đổ lỗi cho một dòng cảnh báo trong khi ứng dụng dừng vì lý do khác.
7. Chương trình chạy xong rồi thoát bị xem là lỗi không rõ nguyên nhân.
8. Sửa xong lỗi thứ nhất, ứng dụng hỏng vì lý do khác thì sự cố vẫn hiện nguyên nhân cũ.
9. Xóa ứng dụng hoặc namespace thì sự cố mở mãi.
10. Tường lửa chặn cổng 10250 mà trang Tài nguyên không nói lý do.
11. Nâng cấp từ 0.6.0 xong lại quay về cấu hình cũ nên không có địa chỉ truy cập.

## Đọc kết quả này thế nào

- Các sự cố do người viết AIOps soạn, nên tỉ lệ ngoài thực tế sẽ thấp hơn. Lỗi riêng của công ty, sự cố lạ và log tiếng Việt dùng dòng log dựng sẵn; các lỗi còn lại là lỗi thật.
- Số "sau khi sửa" đo trên chính các tình huống đã dùng để sửa, nên chỉ cho biết lỗi đã hết, không phải độ chính xác chung.
- **Chưa đo phần AI**, vì cụm chưa có khóa của nhà cung cấp AI.
- 22 bài học đủ để gợi ý ngay, chưa đủ để huấn luyện mô hình riêng (nên có vài trăm, từ sự cố thật).
