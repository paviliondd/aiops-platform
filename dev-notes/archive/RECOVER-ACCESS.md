# Khôi phục tài khoản AIOps self-hosted

Chủ VPS có thể yêu cầu reset riêng tài khoản AIOps khi quên mật khẩu. Không gửi mật khẩu mới vào chat/Git/audit, không sửa trực tiếp password hash trong database Keycloak, không bật password grant cho client Web để workaround SSO.

Nếu tài khoản quản trị Keycloak vẫn dùng được: dùng Admin REST API HTTPS, tìm chính xác username trong realm `aiops`, reset password với temporary=false nếu chủ tài khoản yêu cầu agent đăng nhập kiểm thử, logout các phiên cũ, rồi cập nhật file handoff riêng. Không thay role/MFA hoặc tài khoản quản trị khác để reset một user.

Nếu credential quản trị đã lưu không còn đúng, dùng [bootstrap-admin recovery chính thức của Keycloak](https://www.keycloak.org/server/bootstrap-admin-recovery):

1. Backup database Keycloak và manifest Deployment hiện có, mode 0600; kiểm đường rollback trước thao tác.
2. Dừng **mọi instance Keycloak**, chờ Pod cũ kết thúc. Giao diện SSO sẽ tạm không đăng nhập được trong bước này; API/data không bị xóa.
3. Chạy one-off Job cùng image/version và cùng cấu hình DB của server, command `kc.sh bootstrap-admin service`, client ID ngẫu nhiên, secret từ env Secret tạm; không đưa secret vào argv/log. Không dùng startup bootstrap flags vì master realm đã tồn tại.
4. Sau khi command hoàn tất, khởi động lại số replica ban đầu và kiểm OIDC discovery/readiness. Nếu bootstrap lỗi, vẫn khôi phục server và xử lý Job/secret tạm trước khi tiếp tục.
5. Dùng service account tạm lấy admin token trong memory; reset đúng user ở realm `aiops` qua Admin REST API. Không xóa required action/MFA không liên quan. Logout phiên cũ.
6. Cập nhật atomically `/root/aiops-access.txt` mode 0600, ghi rõ user/password **hiện tại**. Nếu credential quản trị cũ chưa xác minh, đánh dấu lịch sử, không báo là còn dùng được.
7. Xóa client/service account phục hồi, Job và Secret tạm; xác minh client không còn trong master realm. Xóa các file credential tạm sau kiểm thử. Không giữ tài khoản recovery như một backdoor.
8. Đăng nhập Web qua Authorization Code + PKCE, kiểm role/ACL và audit append-only; audit chỉ actor/target/trạng thái reset, không password/token/hash bí mật.

Mật khẩu SSH root, tài khoản Keycloak `platform-admin` và tài khoản ứng dụng `aiops-admin` là ba thông tin riêng. Không đồng bộ password giữa chúng. Email tự phục hồi chỉ có thể cấu hình sau khi có SMTP hợp lệ; hiện không giả định đã bật.
