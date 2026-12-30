# SLO, cảnh báo sớm và tối ưu tài nguyên

Trang này nói về các mục **SLO**, **Cảnh báo sớm**, **Độ phủ dữ liệu**, **Tài nguyên**, **CPU và RAM** ở nhóm Phát hiện, và **Tối ưu tài nguyên** ở nhóm Cải thiện. Tất cả chỉ đọc dữ liệu; riêng việc đổi CPU và bộ nhớ phải qua phê duyệt.

## SLO và hạn mức lỗi

SLO là mức ổn định bạn cam kết, ví dụ 99,9% request thành công trong 30 ngày. Phần 0,1% còn lại là **hạn mức lỗi**: còn hạn mức thì cứ phát hành, hết thì nên dừng để sửa.

1. Mở **SLO**, bấm **Đề xuất SLO**. Dịch vụ có số liệu request thì mục tiêu dựa trên mức ổn định thật trong 24 giờ. Dịch vụ khác nhận mục tiêu khởi điểm 99% (nhiều pod) hoặc 98% (một pod), đo bằng pod sẵn sàng.
2. Bấm **Dùng SLO này** ở mục bạn đồng ý. Chưa bấm thì chưa lưu gì.
3. Muốn tự viết: bấm **SLO mới**.

| Cách đo | Cần gì | Hợp với |
|---|---|---|
| Tỷ lệ request lỗi | Prometheus có số liệu của ingress-nginx, Istio, Traefik hoặc ứng dụng | Dịch vụ HTTP |
| Pod sẵn sàng | Không cần gì thêm | Worker, dịch vụ chưa có số liệu request |

Truy vấn tự viết phải trả về tỷ lệ lỗi từ 0 đến 1, và viết `{window}` ở chỗ khoảng thời gian:

```text
sum(rate(http_requests_total{job="api",code=~"5.."}[{window}])) / sum(rate(http_requests_total{job="api"}[{window}]))
```

### Khi nào có cảnh báo

Hệ thống nhìn **tốc độ dùng hạn mức** ở hai khoảng cùng lúc. Khoảng dài cho biết chuyện có đáng kể không, khoảng ngắn cho biết nó còn đang diễn ra không.

| Khoảng dài + ngắn | Nhanh hơn mức cho phép | Mức độ |
|---|---|---|
| 1 giờ + 5 phút | 14,4 lần | Nghiêm trọng |
| 6 giờ + 30 phút | 6 lần | Nghiêm trọng |
| 3 ngày + 6 giờ | 1 lần | Cảnh báo |

Không có số liệu thì trạng thái là **Chưa rõ**, không phải "đạt".

## Cảnh báo sớm

Chạy mỗi 10 phút.

| Kiểm tra | Báo khi | Cần gì |
|---|---|---|
| Chứng chỉ TLS | Còn dưới 21 ngày (đổi được). Dưới 7 ngày là khẩn cấp | Tên miền trong Ingress được lấy tự động; thêm tên khác ở mục Cài đặt |
| Ổ đĩa | Đầy trên 80%, hoặc sẽ đầy trong 4 ngày theo tốc độ hiện tại | Quyền đọc node (có sẵn), hoặc Prometheus |
| Phiên bản Kubernetes | Còn dưới 60 ngày là ngừng nhận bản vá | Không |
| API cũ | Vẫn có nơi gọi API sẽ bị gỡ | Prometheus thu số liệu API server |
| Giới hạn bộ nhớ | Container đã dùng trên 90% giới hạn | metrics-server |
| Autoscaler | Đã chạm số pod tối đa | Không |
| Pod khác pod cùng loại | Một pod của Deployment dùng CPU gấp 3 hoặc bộ nhớ gấp 2 các pod còn lại, suốt 45 phút. Cần từ 3 pod | metrics-server |
| Bản mới tốn hơn | Mỗi pod dùng CPU gấp 1,5 hoặc bộ nhớ gấp 1,3 bản trước, và cũng hơn cùng giờ hôm qua lẫn cùng giờ tuần trước | metrics-server |
| Bản mới nhiều lỗi hơn | Số dòng lỗi mỗi giờ gấp 3 trở lên so với trước khi phát hành, hôm qua và tuần trước. Một đợt lỗi gọn trong 5 phút không tính | Không |

Ba dòng cuối so sánh số đo AIOps đã lưu, không huấn luyện gì. Chênh lệch nhỏ bị bỏ qua dù tỷ lệ lớn (dưới 0,1 nhân CPU, 100 MiB, 20 dòng lỗi). Bản mới được xét từ 45 phút tới 24 giờ sau khi phát hành. Trong tuần đầu sau khi cài, chưa có số liệu tuần trước nên bản phát hành ngày thứ Hai dễ bị báo nhầm hơn.

## Độ phủ dữ liệu

![Trang Độ phủ dữ liệu](images/coverage.png)

Trang **Độ phủ dữ liệu** liệt kê từng nguồn AIOps cần đọc: đã đọc, đọc được một phần, chưa đọc được, hay chưa bật. Mỗi dòng nói rõ thiếu nguồn đó thì mất gì. Khi Kubernetes từ chối, trang đưa đúng quyền nhỏ nhất cần thêm. Hãy xem trang này trước khi tin rằng cụm không có lỗi.

Các mục về node và ổ đĩa đo mỗi phút, xem [trang Tài nguyên](#trang-tai-nguyen).

Node, chứng chỉ và ổ đĩa ở mức khẩn cấp sẽ mở sự cố, nếu tùy chọn đó đang bật.

## Tối ưu tài nguyên

Hệ thống ghi mức dùng CPU và bộ nhớ thật theo từng container. Sau 24 giờ có dữ liệu, mỗi container được xếp vào một nhóm:

- **Thiếu tài nguyên**: bộ nhớ sát giới hạn, hoặc dùng CPU nhiều hơn mức yêu cầu.
- **Thừa tài nguyên**: yêu cầu nhiều hơn hẳn mức dùng.
- **Chưa khai báo**: thiếu request hoặc giới hạn bộ nhớ.
- **Vừa đủ**.

Quản trị viên nhập đơn giá một nhân CPU và một GiB bộ nhớ để thấy số tiền. Đây là **số tiền có thể tiết kiệm sau khi bớt node**; giảm request mà giữ nguyên số node thì hóa đơn không đổi.

Nút **Yêu cầu thay đổi** gửi một yêu cầu duyệt, kèm bản xem trước. Workload do GitOps quản lý thì phải sửa trong repository.

Hệ thống không đề xuất giới hạn CPU, vì giới hạn CPU làm chậm ứng dụng ngay cả khi node còn rảnh.

## Trang Tài nguyên

![Trang Tài nguyên](images/resources.png)

Cho biết cả cụm có gì, đã dùng bao nhiêu và thứ gì sẽ hết trước. Bấm tên node hoặc ổ đĩa để xem biểu đồ 6, 24 hoặc 48 giờ.

| Tab | Nội dung |
|---|---|
| Node | CPU, RAM, ổ đĩa, inode, mạng, số pod, số tiến trình, GPU, swap, thời gian phải chờ, phiên bản và loại máy |
| Namespace | Mức dùng thật so với phần đã giữ chỗ, mạng, đĩa tạm, pod đang chờ, pod lỗi, số lần khởi động lại |
| Ổ đĩa | Dung lượng đã dùng, workload đang dùng, ngày dự kiến đầy |
| Hạn mức | ResourceQuota đã dùng bao nhiêu |
| Job | Job và CronJob: lịch, lần chạy và lần thành công gần nhất, lý do lỗi |

| Cảnh báo | Báo khi |
|---|---|
| Ổ đĩa của node | 80%, khẩn cấp từ 88%, hoặc sẽ đầy trong 4 ngày |
| Inode, RAM, CPU của node | Inode 80%, khẩn cấp từ 90%. RAM 90%, khẩn cấp từ 96%. CPU 90% |
| Tiến trình, số pod trên node | Tiến trình 80%, khẩn cấp từ 90%. Số pod 90% |
| Node mất kết nối hoặc tự báo thiếu tài nguyên | Khẩn cấp ngay |
| Sức chứa của cụm | Pod đã giữ chỗ từ 90% CPU hoặc RAM |
| Dự phòng khi mất node | Các node còn lại không đủ chỗ nếu node lớn nhất dừng |
| Ổ đĩa của ứng dụng | 80%, khẩn cấp từ 90% hoặc còn dưới 1 ngày; ổ đĩa bị treo quá 10 phút |
| Hạn mức, job | Hạn mức dùng từ 90%; lần chạy gần nhất bị lỗi |

- Ai được xem cụm thì xem được node. Namespace, ổ đĩa, hạn mức và job chỉ hiện trong phạm vi namespace của người đó.
- Ngày dự kiến đầy cần ít nhất 3 giờ số liệu.
- Ổ đĩa kiểu thư mục (local-path, hostPath) không đo riêng được; hãy theo dõi ổ đĩa của node.
- Dữ liệu giữ cùng thời hạn với dữ liệu từng pod.

## Biểu đồ CPU và RAM theo pod

![Trang CPU và RAM](images/usage.png)

Trang **CPU và RAM** vẽ mức dùng của từng pod trong 1, 6, 24 hoặc 48 giờ, kèm đường limit và request. Pod gần chạm limit nhất nằm trên cùng. Bấm tên pod để xem biểu đồ lớn; rê chuột hoặc dùng phím mũi tên để đọc từng giá trị. Mỗi sự cố cũng có biểu đồ của workload quanh lúc bắt đầu.

- Trang cũng cho biết mạng vào, mạng ra và đĩa tạm của từng pod.
- Số liệu lấy thẳng từ kubelet của node, hoặc từ metrics-server khi không có quyền đọc node. Lấy mỗi 60 giây và lưu theo bước 5 phút.
- Khoảng không đo được để trống, không vẽ thành số 0.
- Pod chỉ có limit khi mọi container của nó đều đặt limit.
- Dữ liệu từng pod được giữ 48 giờ. Đổi bằng `collector.podUsageHours` trong Helm chart hoặc biến `POD_USAGE_HOURS`, tối đa 336 giờ. Trang hiện xem được tối đa 48 giờ gần nhất.
- metrics-server lấy mẫu thưa, nên một đỉnh RAM rất ngắn trước khi container bị dừng có thể không hiện trên biểu đồ.
