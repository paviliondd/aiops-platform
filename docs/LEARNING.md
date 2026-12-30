# Học từ sự cố cũ

AIOps nhớ nguyên nhân và cách sửa mà **con người đã xác nhận**, rồi đưa ra khi gặp sự cố tương tự. Phần này chạy được cả khi chưa có nhà cung cấp AI.

![Trang Bài học](images/memory.png)

## Vòng lặp học

1. Sự cố xảy ra, được sửa xong.
2. Bấm **Xác nhận nguyên nhân** trong sự cố, ghi nguyên nhân thật và cách đã sửa. Nếu AI đã phân tích, cho biết AI có đúng không.
3. Lần sau gặp lỗi giống vậy, mục **Đã từng gặp** hiện bài học đó và nói rõ vì sao được chọn.
4. AI nhận tối đa 3 bài học gần nhất làm gợi ý khi phân tích.
5. Người xử lý bấm **Có** hoặc **Không** ở câu "Có giúp được không?". Bài học không giúp được sẽ tụt hạng.

Hệ thống không tự học từ câu trả lời của AI. Nếu làm vậy, một lần AI trả lời sai sẽ dạy sai cho những lần sau.

## Tiết kiệm chi phí AI

Khi cùng workload gặp lại đúng lỗi đã có bài học, hệ thống bỏ qua lần phân tích AI **tự động**. Bạn vẫn bấm **Phân tích bằng AI** được. Việc bỏ qua chỉ xảy ra khi đủ các điều kiện:

- độ giống từ 80% trở lên, cùng cụm, namespace, workload và cùng dấu hiệu từ Kubernetes;
- bài học chưa bị đánh giá là không có ích quá nhiều;
- lỗi chưa từng quay lại sau cách sửa đó.

Tắt hoặc bật ở trang **Bài học**, mục **Cách dùng bài học** (cần vai trò Quản trị).

## So khớp thế nào

Điểm giống nhau tính từ từ khóa trong dòng lỗi (số, mã và địa chỉ đã bị che), quy tắc chẩn đoán, dấu hiệu Kubernetes và workload. Từ hiếm có trọng số cao hơn từ phổ biến. Bài học chỉ lưu từ khóa đã che, không lưu log gốc.

Giới hạn: đây là so khớp theo từ, nên hai lỗi cùng ý nhưng viết hoàn toàn khác nhau có thể không khớp.

## Đo chất lượng

Trang **Bài học** cho biết mỗi nguồn đúng bao nhiêu lần so với nguyên nhân đã xác nhận: quy tắc có sẵn, AI và bài học. Phần bài học được tính bằng cách chạy lại 120 sự cố gần nhất, mỗi sự cố chỉ được dùng bài học có trước nó. Dưới 10 trường hợp, trang hiện số đếm thay vì phần trăm vì còn quá ít để kết luận.

## Ai làm được gì

| Việc | Vai trò |
|---|---|
| Xem bài học trong namespace của mình và bài được chia sẻ | Người xem |
| Xác nhận nguyên nhân, đánh giá bài học | Vận hành |
| Bật, tắt, chia sẻ cho mọi namespace | Người duyệt |
| Xóa, đổi cách dùng, xuất tệp huấn luyện | Quản trị |

Bài học chia sẻ không cho người ngoài biết nó đến từ namespace, workload hay người nào. **Nội dung bạn viết thì ai cũng đọc được**, nên đừng nhắc tên hệ thống nhạy cảm trong bài học sắp chia sẻ. Mọi thao tác được ghi vào audit.

Khi bật gợi ý cho AI, nội dung bài học liên quan được gửi tới nhà cung cấp AI cùng bằng chứng đã che. Bài học chỉ là gợi ý; nó không cho AI thêm quyền và mọi thay đổi lên cụm vẫn cần duyệt.

## Huấn luyện mô hình riêng

Bước này không bắt buộc. Nên bắt đầu khi có vài trăm bài học; ít hơn thì phần gợi ý ở trên thường đã đủ.

1. Ở trang **Bài học**, bấm **Xuất tệp huấn luyện**. Tệp JSONL có cùng dạng câu hỏi và câu trả lời mà bước phân tích sử dụng, xếp từ cũ đến mới. Bài học chép nguyên văn từ AI bị loại, vì điều khoản của nhiều nhà cung cấp hạn chế dùng câu trả lời của họ để huấn luyện mô hình khác.
2. Đọc lại tệp. Log đã được che bí mật nhưng vẫn mô tả hệ thống của bạn, nên chỉ lưu ở nơi an toàn.
3. Giữ lại 20% cuối tệp để kiểm tra, dùng 80% đầu để tinh chỉnh (LoRA) một mô hình mở nhỏ trên máy có GPU.
4. Chạy mô hình bằng Ollama hoặc vLLM, rồi kết nối bằng `./install.sh ai --provider openai_compatible --url ĐỊA_CHỈ`. Xem [AI phân tích](AI-ANALYSIS.md#ket-noi-nha-cung-cap).
5. So sánh trên phần giữ lại trước khi thay mô hình đang dùng. Chỉ thay khi mô hình mới đúng ít nhất bằng mô hình cũ.

AIOps chuẩn bị dữ liệu và dùng được mô hình đã huấn luyện. Việc huấn luyện cần GPU và chạy bên ngoài AIOps.
