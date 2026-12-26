# Runbook vận hành

Dành cho người trực. Mỗi mục đi theo thứ tự: nhận biết, kiểm tra, xử lý, xác nhận.

## Xử lý một sự cố trong AIOps

1. Mở **Sự cố**. Danh sách xếp theo mức nghiêm trọng. Bấm **Tôi nhận xử lý** để đồng đội biết bạn đang làm; việc này cũng dừng nhắc lại.
2. Đọc **Nguyên nhân** và bằng chứng. Mở **Log lỗi** và **Diễn biến** nếu chưa chắc.
3. Kiểm tra mục thay đổi gần đây. Sự cố xuất hiện ngay sau một lần triển khai thì quay về bản trước thường là cách nhanh nhất.
4. Chọn cách xử lý. Khi có mục **Thay đổi được đề xuất**, bấm **Xem trước và gửi duyệt**; người khác duyệt trong vòng 10 phút.
5. AIOps chạy đúng nội dung đã duyệt, theo dõi tiếp và báo kết quả.
6. Sự cố tự đóng khi workload ổn định 10 phút. Bấm **Xuất báo cáo** để họp rút kinh nghiệm.

Sự cố nghiêm trọng chưa ai nhận sau 15 phút sẽ được gửi lại qua kênh thông báo.

## Lỗi thường gặp

### CrashLoopBackOff

Container khởi động rồi thoát. Xem log của lần chạy trước:

```bash
kubectl -n NAMESPACE logs POD --previous --tail=100
```

| Dấu hiệu | Xử lý |
|---|---|
| Thiếu biến môi trường, sai cấu hình | Sửa ConfigMap hoặc Secret, rồi khởi động lại |
| Không kết nối được phụ thuộc | Kiểm tra DNS, Service và endpoint của phụ thuộc |
| Mới xảy ra sau khi triển khai | Quay về bản trước |
| Mã thoát 137 và `OOMKilled` | Xem mục dưới |

### OOMKilled

Kiểm tra mức dùng thật trước khi tăng giới hạn. Bộ nhớ tăng đều theo thời gian là rò rỉ, tăng giới hạn chỉ trì hoãn. Tăng đột ngột theo tải thì nâng giới hạn hoặc thêm bản sao.

### ImagePullBackOff

Đọc event của pod. `not found` là sai tên hoặc tag. `unauthorized` là thiếu `imagePullSecrets`. `toomanyrequests` là registry giới hạn lượt tải.

### Pending, FailedScheduling

Event ghi rõ lý do: thiếu CPU hoặc bộ nhớ, taint, node selector, hoặc PVC chưa gắn. Giảm request nếu đang đặt quá cao so với mức dùng, hoặc thêm node.

### CreateContainerConfigError

ConfigMap hoặc Secret được tham chiếu không tồn tại hoặc thiếu key. Tạo đúng tên và key, pod sẽ tự chạy tiếp.

### Node NotReady

```bash
kubectl describe node NODE
```

Kiểm tra dung lượng đĩa, bộ nhớ và kubelet. `cordon` để ngừng xếp pod mới, rồi `drain` khi các bản sao khác đã sẵn sàng.

## AIOps có vấn đề

### Kiểm tra chung

```bash
./install.sh status
```

```bash
./install.sh doctor
```

### Không thấy sự cố mới

Trang **Tổng quan** cho biết lần thu thập gần nhất. Quá 5 phút thì xem log bộ thu thập:

```bash
kubectl -n aiops logs deploy/aiops-collector --tail=100
```

Lỗi 403 nghĩa là thiếu quyền ở namespace đó. Lỗi kết nối nghĩa là API server của cụm không trả lời. Bộ thu thập treo hơn 10 phút sẽ tự khởi động lại.

### Không gửi được thông báo

Trang **Thông báo** hiện các kênh đang lỗi. Thông báo chưa gửi được giữ lại và thử lại sau. Kiểm tra khóa bằng cách chạy lại `./install.sh notify`.

### Yêu cầu đã duyệt nhưng không chạy

- Quá 10 phút thì yêu cầu hết hạn: tạo lại.
- Workload đã đổi sau khi duyệt thì hệ thống từ chối: xem lại nội dung mới rồi tạo lại.
- Chưa bật thực thi: `./install.sh fixes on`.

### Mất quyền quản trị

Xem mật khẩu quản trị ban đầu:

```bash
./install.sh password
```

Nếu mật khẩu đã đổi và không còn quản trị viên nào vào được, đặt lại trong pod API. Mật khẩu mới chỉ hiện một lần và phải đổi khi đăng nhập:

```bash
kubectl -n aiops exec deploy/aiops-api -- python -m app.local_auth reset admin
```

Bản cài dùng Keycloak hoặc OIDC khác thì đặt lại mật khẩu ở hệ thống đó.

## Sao lưu và khôi phục

Bản cài bằng script sao lưu mỗi ngày vào ổ riêng `aiops-backup` và giữ 14 bản. Ổ này vẫn nằm trong cụm, nên hãy sao chép ra ngoài định kỳ.

Sao lưu ngay:

```bash
./install.sh backup
```

Khôi phục **ghi đè toàn bộ dữ liệu hiện tại**. Dừng ứng dụng trước:

```bash
kubectl -n aiops scale deploy/aiops-api deploy/aiops-collector --replicas=0
```

Nạp bản sao lưu từ máy của bạn:

```bash
kubectl -n aiops exec -i aiops-postgres-0 -- pg_restore -U aiops -d aiops --clean --if-exists --single-transaction < aiops.dump
```

Chạy lại ứng dụng:

```bash
kubectl -n aiops scale deploy/aiops-api deploy/aiops-collector --replicas=1
```

Kiểm tra: đăng nhập được, danh sách sự cố đúng ngày sao lưu, và trang **Nhật ký audit** báo chuỗi nguyên vẹn. Hãy tập khôi phục mỗi quý một lần trên cụm thử.

## Mẫu báo cáo sau sự cố

AIOps điền sẵn phần dữ liệu; nhóm bổ sung phần đánh giá.

1. Ảnh hưởng: ai, bao lâu, mức nào.
2. Dòng thời gian: bắt đầu, phát hiện, nhận xử lý, phục hồi.
3. Nguyên nhân gốc và bằng chứng.
4. Điều làm tốt, điều chưa tốt. Không nêu lỗi cá nhân.
5. Việc cần làm, người phụ trách, hạn.
