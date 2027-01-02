# Bảo mật

Trang này nêu AIOps được phép làm gì, giữ những bí mật nào và chặn rủi ro ra sao. Báo lỗ hổng bảo mật một cách riêng tư qua tab [Security của kho mã](https://github.com/paviliondd/aiops-platform/security).

## Mười nguyên tắc

1. Mọi thay đổi lên cụm đều cần người có quyền duyệt.
2. Lượt duyệt gắn với đúng nội dung đã xem (SHA-256), hết hạn sau 10 phút, chỉ chạy một lần. Người gửi không được tự duyệt; `production` cần hai người.
3. AI chỉ chọn trong danh mục hành động có sẵn, không viết lệnh.
4. Log, event và cảnh báo là dữ liệu không tin cậy. Nội dung bên trong không bao giờ được coi là chỉ thị.
5. Phần đọc và phần ghi dùng tài khoản riêng. Phần ghi tắt sẵn.
6. Quyền tối thiểu. Bộ kiểm tra chính sách không trả lời thì coi là từ chối.
7. Bí mật được che trước khi lưu, trước khi gửi cho AI và trước khi hiển thị.
8. Mọi việc quan trọng được ghi vào nhật ký chỉ thêm, có chuỗi băm.
9. AI bị giới hạn chi phí mỗi ngày.
10. Mỗi rào chắn có bài kiểm thử cho cả trường hợp được phép và bị từ chối.

## Quyền trên cụm Kubernetes

| Tài khoản | Quyền | Khi nào có |
|---|---|---|
| `aiops-reader` | Đọc pod, log, event, workload, Service, Ingress, PVC, hạn mức, job, autoscaler, chứng chỉ cert-manager, số đo và danh sách node | Luôn có |
| `aiops-node-stats` | Chỉ `nodes/stats`: đọc số liệu của kubelet ở cổng 10250, không chạy được lệnh. Token sống 10 phút | Mặc định; tắt bằng `collector.readNodes: false` |
| `aiops-executor` | Đọc và sửa Deployment, StatefulSet, DaemonSet | Chỉ sau `./install.sh fixes on` |
| `aiops-provisioner` | Không có quyền nào trên cụm. Dùng khóa AWS bạn nhập để [tạo tài nguyên đã duyệt](PROVISIONING.md) | Chỉ sau `./install.sh terraform on` |

- **Không bao giờ đọc Secret.** Đọc ConfigMap là lựa chọn riêng, `--watch-configmaps`.
- `--watch shop,api` giới hạn việc đọc và ghi trong những namespace đó, dùng Role thay cho ClusterRole.
- Không ai, kể cả khi đã được duyệt, thay đổi được `kube-system`, Secret, Node, RBAC, Namespace hay ổ đĩa.
- `./install.sh fixes off` thu lại quyền ghi ngay.

## Người dùng truy cập

- **Địa chỉ** có phần đuôi bí mật ngẫu nhiên. Không có nó thì mọi trang trả về 404.
- **Mật khẩu** từ 12 ký tự, lưu dạng băm scrypt. Sai 5 lần thì khóa 5 phút. Đổi mật khẩu hoặc khóa tài khoản làm mọi phiên cũ hết hiệu lực.
- **Phiên** dài 8 giờ, nằm trong tab trình duyệt và mất khi đóng tab.
- **Vai trò và nhóm** được kiểm tra ở máy chủ cho từng yêu cầu. Người thuộc nhóm không thấy cả tên namespace nằm ngoài nhóm. Xem [Tài khoản và nhóm](ACCOUNTS.md).
- **Tự gửi yêu cầu tài khoản** tắt sẵn. Khi bật, không ai đăng nhập được trước khi quản trị viên chấp nhận.
- **Lời mời** dùng một lần, có hạn. Database chỉ giữ mã băm của nó, và mã nằm sau dấu `#` nên không lọt vào nhật ký máy chủ.
- **Trang web** chỉ nạp mã, kiểu chữ và dữ liệu từ chính AIOps (Content-Security-Policy), và không cho trang khác nhúng vào.
- **HTTPS** luôn bật ở cổng công khai; gõ `http://` thì được chuyển sang HTTPS. AIOps không gửi HSTS, vì tiêu đề này áp dụng cho cả tên miền và có thể làm hỏng dịch vụ HTTP khác trên cùng địa chỉ. Khi dùng tên miền riêng, bạn có thể bật HSTS ở Ingress.

Tài khoản nội bộ chưa hỗ trợ xác thực hai lớp. Nếu tổ chức bắt buộc, hãy dùng [chart rời với OIDC](HELM.md#chart-roi-dung-oidc-va-database-co-san) và bật ở hệ thống đăng nhập đó, hoặc đặt AIOps sau VPN.

## Bí mật

- Mật khẩu database, khóa ký phiên và mật khẩu quản trị được sinh ngẫu nhiên lúc cài, nằm trong Secret `aiops-secrets`.
- Khóa đặt lúc cài nằm trong Secret `aiops-integrations`. Khóa nhập ở trang Kết nối được [mã hóa bằng AES-256-GCM](CONNECTIONS.md#khoa-uoc-giu-the-nao) trong database, khóa giải mã nằm ở Secret `aiops-secrets`. Giao diện chỉ cho biết khóa có hay thiếu, không bao giờ hiện giá trị.
- Bộ che bí mật nhận dạng mật khẩu, token, khóa riêng, chuỗi kết nối và chuỗi ngẫu nhiên. Thử ở **Cài đặt → Che bí mật**. Không bộ lọc nào bắt được mọi trường hợp, nên ứng dụng của bạn vẫn không nên ghi bí mật ra log.
- Giá trị biến môi trường của workload không được lưu; AIOps chỉ biết cấu hình đã đổi.

## Dữ liệu gửi cho AI

Chỉ khi bạn kết nối nhà cung cấp. Nội dung gửi gồm bằng chứng của sự cố đã che bí mật: dòng log, event, trạng thái pod, số đo, tên workload, thay đổi gần đây và bài học liên quan. Muốn dữ liệu không rời mạng của bạn, hãy dùng [mô hình tự chạy](AI-ANALYSIS.md#ket-noi-nha-cung-cap).

## Mạng

NetworkPolicy của chart chỉ mở những đường cần thiết: vào giao diện, từ giao diện vào API, từ các phần của AIOps vào database và OPA. Chính sách này có hiệu lực khi mạng của cụm hỗ trợ NetworkPolicy.

Container chạy bằng tài khoản thường, hệ thống tệp chỉ đọc, bỏ mọi quyền đặc biệt của nhân Linux.

## Nhật ký audit

Đăng nhập, phê duyệt, thay đổi, đổi thiết lập, gọi AI và xem dữ liệu đều được ghi. Database chặn sửa và xóa bảng này. Mỗi dòng chứa mã băm của dòng trước, nên một dòng bị sửa sẽ lộ ra khi bấm **Kiểm tra có bị sửa không**.

Trang hiện tên việc, tên người và tên yêu cầu hay sự cố cho dễ đọc. Mã gốc nằm trong **Chi tiết** của mỗi dòng, và bản xuất giữ nguyên dữ liệu gốc.

## Image và phụ thuộc

- Image nền được ghim theo mã băm. Image giao diện không có trình quản lý gói.
- Lỗ hổng được quét mỗi tuần và khi image thay đổi; lỗi mức cao đã có bản vá làm việc kiểm tra thất bại.
- Image API dựa trên Debian còn những lỗ hổng mức cao mà Debian chưa phát hành bản vá. Chúng được vá khi có bản mới.
- Chỉ phiên bản mới nhất nhận bản vá.

## Danh sách kiểm tra trước khi dùng cho production

- [ ] Cài với `--env production` và có ít nhất ba tài khoản.
- [ ] Dùng tên miền với chứng chỉ thật, hoặc giới hạn cổng trong tường lửa.
- [ ] Đổi mật khẩu quản trị ban đầu.
- [ ] Chia nhóm cho người chỉ cần một phần cụm.
- [ ] Cất một bản của Secret `aiops-secrets` ở ngoài cụm.
- [ ] Giới hạn `--watch` nếu không cần theo dõi cả cụm.
- [ ] Có kênh cảnh báo và đã gửi thử.
- [ ] Đã chép một bản sao lưu ra ngoài cụm và khôi phục thử.
