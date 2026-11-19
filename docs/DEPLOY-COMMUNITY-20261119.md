# Triển khai Community lên VPS ngày 19/11/2026

Source ứng dụng là commit `472e348488e5947828d2d5b0a4526818c2c7a3f1` trên nhánh main, đã push lên GitHub. API, collector và Web dùng image tag `472e348`, build trên VPS amd64. Source được lưu ở `/opt/aiops/releases/472e348`; `/opt/aiops/current` trỏ tới release này.

## Khôi phục hệ thống

Khi bắt đầu, control plane Minikube Kubernetes v1.37.0 hoạt động nhưng cụm chỉ có workload hệ thống. Namespace, PVC và workload AIOps trước đó không tồn tại. HTTPS trả 502. Kubeconfig vận hành cũ dùng CA không khớp cụm hiện tại.

Dùng cấu hình và credentials còn lưu trên VPS để khôi phục dịch vụ. Database AIOps được restore từ `/opt/aiops/backups/aiops-pre-phase15.dump`, gồm 81 bản ghi audit với hash chain hợp lệ. Keycloak được restore từ `/var/backups/aiops/5036269/keycloak.dump`. Dữ liệu phát sinh sau các backup này cần nguồn phục hồi bổ sung. Không có bằng chứng các dữ liệu đó còn trong cụm hiện tại.

Thông tin đăng nhập của hai tài khoản hiện hữu được khôi phục theo file tài khoản đã lưu trên VPS. Tài khoản recovery tạm và Job khôi phục đã xóa sau khi hoàn thành. Kubeconfig của tài khoản vận hành được cập nhật cho cụm hiện tại. Cấu hình trước đợt triển khai lưu dưới `/root/aiops-deploy`.

## Nghiệm thu

- API readiness kiểm tra PostgreSQL, Redis và OPA thành công.
- Web, Overview và cổng tài liệu `/docs/` trả HTTPS 200.
- Cấu hình runtime Web trỏ tới API và Keycloak public của VPS.
- OIDC Authorization Code + PKCE xác nhận tài khoản ứng dụng đăng nhập được, vai trò Admin đúng, API ẩn danh trả 401 và namespace hệ thống bị từ chối.
- Chuỗi audit được xác minh sau restore và sau ghi sự kiện triển khai.
- Backup mới của AIOps và Keycloak được lưu hạn chế quyền tại `/var/backups/aiops/community-472e348`.
- Các container demo local được dừng và xóa sau nghiệm thu. Volume và image local giữ lại để sử dụng khi cần.

Cổng tài liệu được phục vụ bởi Caddy từ `/var/www/aiops-docs`. Đợt này triển khai ứng dụng Community và khôi phục VPS. Nghiệm thu AWS/EKS thật và các tiêu chí phát hành còn mở vẫn nằm trong CHECKLIST.
