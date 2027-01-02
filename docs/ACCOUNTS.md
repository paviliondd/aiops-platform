# Tài khoản và nhóm

Mỗi người có một **vai trò** (được làm gì) và có thể thuộc một hay nhiều **nhóm** (ở đâu). Quản trị viên quản lý cả hai ở **Cài đặt → Tài khoản & nhóm**.

![Trang Tài khoản và nhóm](images/accounts.png)

## Vai trò cho biết được làm gì

Bốn vai trò, mỗi vai trò gồm quyền của vai trò trước: Người xem, Vận hành, Người duyệt, Quản trị. Chi tiết ở [bảng vai trò](USER-GUIDE.md#ang-nhap-va-vai-tro).

## Nhóm cho biết ở đâu

Nhóm là tên gọi cho một số namespace, ví dụ nhóm **Cửa hàng** gồm `shop` và `shop-staging`. Người thuộc nhóm chỉ thấy và chạm được các namespace đó: sự cố, pod, log, tài nguyên, đề xuất, yêu cầu duyệt, câu hỏi cho AI và cả tên namespace trong danh sách.

- Người thuộc nhiều nhóm có phạm vi của tất cả các nhóm cộng lại.
- **Cả cụm** gồm cả namespace tạo sau này và sự cố của node.
- Chọn **Mọi nơi** thì không bị giới hạn.
- Vai trò Quản trị không bao giờ bị giới hạn.

Người bị giới hạn không xem được những phần gộp dữ liệu của mọi namespace: **Nhật ký audit**, trang **AWS**, chi phí AI và việc tạo tài nguyên AWS. Menu không hiện các trang này với họ. Người duyệt trong nhóm chỉ duyệt được yêu cầu thuộc namespace của nhóm mình.

Ví dụ một công ty nhỏ:

| Người | Vai trò | Ở đâu |
|---|---|---|
| Trưởng nhóm hạ tầng | Quản trị | Mọi nơi |
| Người thứ hai được duyệt | Quản trị | Mọi nơi |
| Lập trình viên cửa hàng | Vận hành | Nhóm Cửa hàng |
| Trưởng nhóm cửa hàng | Người duyệt | Nhóm Cửa hàng |
| Kiểm toán, khách | Người xem | Nhóm được mời |

## Ba cách thêm người

| Cách | Hợp với | Các bước |
|---|---|---|
| Lời mời | Bạn biết cần mời ai | **Mời người khác**, chọn vai trò và nhóm, gửi đường dẫn. Dùng một lần, hết hạn sau 72 giờ. Người được mời tự đặt tên và mật khẩu |
| Tự gửi yêu cầu | Nhiều người cùng vào | Bật **Cho phép gửi yêu cầu tài khoản**. Trang đăng nhập có thêm đường dẫn. Yêu cầu nằm ở **Đang chờ bạn** cho tới khi quản trị viên chọn vai trò và nhóm |
| Tạo sẵn | Tài khoản cho máy, hoặc người không dùng được hai cách trên | **Thêm tài khoản**, đưa mật khẩu tạm. Người đó phải đổi ở lần đăng nhập đầu |

Tài khoản mới phải ở trong ít nhất một nhóm, hoặc được thấy **Mọi nơi**. Yêu cầu đang chờ hiện số lượng ở trang **Tổng quan** của quản trị viên.

Tự gửi yêu cầu tắt sẵn. Người chưa được chấp nhận không đăng nhập được. Trang gửi yêu cầu luôn trả lời như nhau, nên không ai dò được tên nào đã có. Tối đa 50 yêu cầu chờ cùng lúc.

## Thay đổi quyền

Đổi vai trò, đổi nhóm, đặt lại mật khẩu hay khóa tài khoản đều làm mọi phiên đang mở của người đó hết hiệu lực. Sửa danh sách namespace của một nhóm có hiệu lực ngay ở yêu cầu kế tiếp. Hệ thống luôn giữ lại ít nhất một quản trị viên đang hoạt động.

Người duyệt từ ứng dụng chat được kiểm theo đúng tài khoản này: tài khoản đã khóa hoặc nằm ngoài phạm vi thì không duyệt được.
