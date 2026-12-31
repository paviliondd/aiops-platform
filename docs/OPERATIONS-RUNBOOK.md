# Runbook vận hành

Dành cho người trực. Mỗi mục đi theo thứ tự: nhận biết, kiểm tra, xử lý, xác nhận.

## Xử lý một sự cố

1. Mở **Sự cố**. Danh sách xếp theo mức nghiêm trọng, lỗi kéo theo nằm dưới lỗi gốc. Bấm **Tôi nhận xử lý** để đồng đội biết bạn đang làm; việc này cũng dừng nhắc lại.
2. Đọc **Chẩn đoán**. Nếu trang bảo xử lý một dịch vụ khác trước, hãy mở dịch vụ đó.
3. Xem **Thay đổi ngay trước sự cố**. Sự cố xuất hiện ngay sau một lần triển khai thì quay về bản trước thường là cách nhanh nhất.
4. Chưa chắc thì mở **Bằng chứng** và **Diễn biến và ghi chú**.
5. Gửi yêu cầu thay đổi, để nguyên ô tự hoàn tác. Người khác duyệt trong vòng 10 phút.
6. Theo dõi chặng **Kiểm định**. Sự cố tự đóng khi workload ổn định 10 phút.
7. Bấm **Xác nhận nguyên nhân** để lưu bài học, rồi **Xuất báo cáo** để họp rút kinh nghiệm.

Sự cố nghiêm trọng chưa ai nhận sau 15 phút sẽ được gửi lại qua kênh thông báo.

## Lỗi thường gặp của ứng dụng

### CrashLoopBackOff

Container khởi động rồi thoát. Xem log của lần chạy trước ở **Phân tích → Pod và log**, hoặc:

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

Kiểm tra mức dùng thật ở **CPU và RAM** trước khi tăng giới hạn. Bộ nhớ tăng đều theo thời gian là rò rỉ, tăng giới hạn chỉ trì hoãn. Tăng đột ngột theo tải thì nâng giới hạn hoặc thêm bản sao.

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

Hai lệnh đầu tiên. `status` cho biết phần nào đang chạy, `doctor` tìm lỗi thường gặp và chỉ cách sửa.

```bash
./install.sh status
```

```bash
./install.sh doctor
```

### Có phần ngừng chạy

Bạn nhận tin "AIOps: có phần ngừng chạy", hoặc trang **Tổng quan** ghi bộ thu thập không báo về. Trong lúc đó sự cố mới có thể không được phát hiện.

| Phần | Xem log |
|---|---|
| Bộ thu thập, quét log, tự phân tích | `kubectl -n aiops logs deploy/aiops-collector --tail=100` |
| API | `kubectl -n aiops logs deploy/aiops-api -c aiops-api --tail=100` |
| Bộ chạy thay đổi | `kubectl -n aiops logs deploy/aiops-executor --tail=100` |
| Sao lưu | [Khi bản sao lưu bị lỗi](BACKUP.md#khi-ban-sao-luu-bi-loi) |

Lỗi 403 nghĩa là thiếu quyền ở namespace đó. Lỗi kết nối nghĩa là API server của cụm không trả lời. Bộ thu thập treo hơn 10 phút sẽ tự khởi động lại.

### Không thấy sự cố mới

Mở **Độ phủ dữ liệu**. Nguồn nào ở mục **Không đọc được** thì AIOps không thấy lỗi ở đó; trang đưa sẵn quyền cần thêm.

### Không gửi được thông báo

Trang **Cảnh báo & kênh gửi** hiện các kênh đang lỗi và có nút gửi thử. Nhập lại khóa bằng `./install.sh notify`. Nếu chỉ một dịch vụ im lặng, xem **Cảnh báo lặp** có đang tắt nó không.

### Yêu cầu đã duyệt nhưng không chạy

- Quá 10 phút thì yêu cầu hết hạn: tạo lại.
- Workload đã đổi sau khi duyệt thì hệ thống từ chối: xem lại nội dung mới rồi tạo lại.
- Chưa bật quyền thay đổi: `./install.sh fixes on`.
- Workload do GitOps quản lý thì phải sửa trong repository. Xem [GitOps](GITOPS.md).

### Mất quyền quản trị

Xem mật khẩu quản trị ban đầu:

```bash
./install.sh password
```

Nếu mật khẩu đã đổi và không còn quản trị viên nào vào được, tạo mật khẩu ngẫu nhiên mới. Các phiên đăng nhập cũ hết hiệu lực:

```bash
./install.sh password --reset
```

Bản cài dùng hệ thống đăng nhập OIDC thì đặt lại mật khẩu ở hệ thống đó.

## Việc định kỳ

| Khi nào | Việc |
|---|---|
| Mỗi tuần | Xem **Độ phủ dữ liệu** và **Cảnh báo sớm** |
| Mỗi tuần | [Chép một bản sao lưu ra ngoài cụm](BACKUP.md#chep-mot-ban-ra-ngoai-cum) |
| Mỗi tháng | Rà lại **Tài khoản & nhóm**, khóa người đã nghỉ. Xem chi phí ở **Nhà cung cấp AI** |
| Mỗi tháng | Nâng cấp lên bản mới. Chỉ bản mới nhất nhận bản vá |
| Mỗi quý | Tập khôi phục trên cụm thử. Kiểm tra chuỗi **Nhật ký audit** |

## Theo dõi AIOps bằng Prometheus

API mở `/metrics` ở cổng 8000 của Service `aiops-api`, chỉ gồm số đếm tổng, không có tên hay namespace. NetworkPolicy của chart cho phép pod có nhãn `app.kubernetes.io/name: prometheus`.

| Chỉ số | Ý nghĩa |
|---|---|
| `aiops_incidents_active{severity,status}` | Sự cố chưa đóng |
| `aiops_approvals_pending` | Yêu cầu đang chờ duyệt |
| `aiops_worker_heartbeat_age_seconds{worker}` | Số giây từ lần chạy xong gần nhất của từng phần |

Quy tắc nên có, để biết cả khi toàn bộ AIOps dừng:

```yaml
groups:
  - name: aiops
    rules:
      - alert: AIOpsCollectorStopped
        expr: aiops_worker_heartbeat_age_seconds{worker="collector"} > 300 or absent(aiops_worker_heartbeat_age_seconds{worker="collector"})
        for: 5m
        labels: {severity: critical}
        annotations: {summary: "AIOps không còn phát hiện sự cố"}
```

## Mẫu báo cáo sau sự cố

AIOps điền sẵn phần dữ liệu; nhóm bổ sung phần đánh giá.

1. Ảnh hưởng: ai, bao lâu, mức nào.
2. Dòng thời gian: bắt đầu, phát hiện, nhận xử lý, phục hồi.
3. Nguyên nhân gốc và bằng chứng.
4. Điều làm tốt, điều chưa tốt. Không nêu lỗi cá nhân.
5. Việc cần làm, người phụ trách, hạn.
