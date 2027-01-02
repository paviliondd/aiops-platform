# Điểm yếu và việc cần nâng cấp

Rà soát ngày 30/12/2026, cập nhật cùng ngày sau đợt sửa có trong bản 0.10.0. Mỗi mục có bằng chứng, hậu quả, cách sửa và điều kiện để coi là xong. Sửa xong mục nào thì xóa mục đó và ghi vào `dev-notes/PROGRESS-LOG.md`.

Mức công sức: **S** dưới nửa ngày, **M** một tới hai ngày, **L** nhiều hơn. Đây là ước lượng cho một người.

## Tóm tắt

Không thấy lỗi nào làm mất dữ liệu hay cho người lạ vào hệ thống. Đáng làm nhất là mục 1: chất lượng của AI, xếp hạng thay đổi, AWS và trace chưa từng được đo ngoài đời.

| # | Việc | Loại | Ích lợi | Công sức |
|---|---|---|---|---|
| 1 | Đo xếp hạng, so sánh, AI trên cụm thật | Chất lượng | Rất cao | M |
| 2 | Kiểm thử trình duyệt: thêm việc chạy thay đổi thật | Chất lượng | Vừa | S |
| 3 | Tự đẩy bản sao lưu ra ngoài cụm | Độ tin cậy | Vừa | M |
| 4 | Đăng nhập hai lớp | Bảo mật | Vừa | M |
| 5 | Chạy được khi mất một node | Độ tin cậy | Vừa | L |
| 6 | Tách hàm quá phức tạp | Dễ bảo trì | Vừa | M |
| 7 | Lỗ hổng Debian chưa có bản vá trong image API | Bảo mật | Thấp | Chờ Debian |
| 8 | Chart cũ, tài liệu tiếng Anh | Dễ tiếp cận | Vừa | M |

### 1. Chất lượng chưa đo ngoài đời

Đây là phần quyết định AIOps có thông minh thật không, và không thể thay bằng viết thêm mã.

| Phần | Đã đo | Chưa đo |
|---|---|---|
| Phát hiện sự cố | 56 lỗi cố ý trên cụm ba node, xem [báo cáo](FAULT-LAB.md) | Cụm có người dùng thật |
| So sánh bản mới với bản cũ | Mô phỏng, `scripts/dev/compare_sim.py` | Cụm thật |
| Xếp hạng thay đổi đáng nghi | Chỉ có test từng quy tắc | Tỷ lệ thay đổi gây lỗi đứng đầu |
| AI phân tích | Máy chủ AI giả lập | Đúng nguyên nhân bao nhiêu phần trăm, giá mỗi sự cố. Cần khóa API còn số dư |
| AWS, Tempo, Jaeger | Máy chủ giả lập | Toàn bộ |

**Cách làm:** thêm vào `scripts/dev/fault_lab.py` các lỗi do một thay đổi biết trước gây ra, kèm hai tới ba thay đổi vô can trong cùng khoảng thời gian. Đo tỷ lệ đứng đầu, đứng trong ba, và số lần không dám kết luận. Chạy trên cụm thử, cần chủ dự án đồng ý.

Điểm yếu đã biết của phần so sánh: bản chỉ tốn CPU gấp 1,6 được phát hiện khoảng một nửa số lần; phát hành vào thứ Bảy còn ít hơn, vì tải thấp che mất chênh lệch.

### 2. Kiểm thử giao diện bằng trình duyệt (đã có, còn hẹp)

Từ 02/01/2027, mỗi lần kiểm tra trên GitHub mở trình duyệt thật:

- Việc `browser`: mọi trang trong menu quản trị, hai ngôn ngữ, máy tính và điện thoại, rồi năm việc chính (đổi mật khẩu tạm và duyệt thay đổi, đóng sự cố và nhận cảnh báo khác, thử kết nối sai, đọc tệp chi phí, xem nhật ký). Dùng dữ liệu mẫu.
- Việc `install-on-a-cluster`: mở mọi trang của bản vừa cài thật trên kind.

Trang bị coi là hỏng khi có lỗi JavaScript, yêu cầu trả về 4xx hay 5xx, tràn ngang, hoặc mã chưa dịch. Đã thử bằng cách cố ý làm hỏng từng thứ, gồm cả hai lỗi từng lọt qua lần dùng thử.

- **Chưa có:** đề nghị và chạy một thay đổi thật từ sự cố, trang chi tiết nằm ngoài menu, giao diện tối.
- **Bộ thử đã chỉ ra, chưa sửa:** xóa một namespace thì mọi sự cố cũ của nó biến khỏi danh sách và báo cáo, kể cả với quản trị viên, vì danh sách chỉ lấy các namespace đang có (`visible_scopes`). Dữ liệu vẫn nằm trong database. Người không bị giới hạn nên vẫn xem được; người bị giới hạn thì giữ như hiện nay.

### 3. Bản sao lưu vẫn cần người chép ra ngoài

- **Đang có:** sao lưu hằng đêm, `backup --to TỆP`, `restore`, báo khi bản mới nhất cũ hơn 30 giờ. CI chạy trọn vòng sao lưu rồi khôi phục.
- **Còn thiếu:** tự đẩy lên nơi lưu trữ kiểu S3. Mất cả cụm mà chưa ai chép ra thì mất dữ liệu.
- **Xong khi:** CI đẩy lên một MinIO, xóa dữ liệu, rồi khôi phục được từ đó.

### 4. Đăng nhập

- **Còn thiếu:** xác thực hai lớp cho tài khoản nội bộ. Nên là TOTP tùy chọn, bắt buộc được cho người duyệt.
- **Cố ý không làm:** không gửi HSTS. Tiêu đề này áp dụng cho cả tên miền nên có thể làm hỏng dịch vụ HTTP khác trên cùng máy.

### 5. Mọi thành phần chỉ có một bản

- **Bằng chứng:** API, bộ thu thập, web, OPA, Postgres đều `replicas: 1`; API và bộ thu thập dùng `Recreate` nên mỗi lần nâng cấp có một khoảng ngừng.
- **Đánh giá:** hợp lý với cụm nhỏ. Làm theo thứ tự: API hai bản trước, sau đó mới bầu bản chính cho bộ thu thập. Postgres nhiều bản nên để người dùng mang cơ sở dữ liệu của họ tới, đừng tự xây.

### 6. Hàm quá phức tạp

- **Bằng chứng:** theo thang của `radon`, các hàm sau ở mức F: `_aws` (69), `facts`, `normalize`, `_gcp` trong `apps/api/app/iac_architect.py`; `judge` (59) và `node_row` trong `apps/api/app/resources.py`; `build_postmortem` trong `apps/api/app/postmortem.py`. Có 135 dòng Python dài hơn 200 ký tự và 674 dòng giao diện dài hơn 160.
- **Hậu quả:** khó đọc, dễ sửa nhầm, và AI tốn nhiều token hơn để hiểu.
- **Cách sửa:** tách khi có việc phải sửa vào đúng hàm đó, giữ nguyên test. Đừng làm một đợt định dạng lại toàn bộ: nó che mất lịch sử thay đổi.

### 7. Image API còn lỗ hổng mức cao chưa có bản vá

- **Bằng chứng:** Trivy báo 53 lỗ hổng mức cao trong gói Debian mà Debian chưa phát hành bản vá. Lỗ hổng đã có bản vá: 0. Workflow quét hằng tuần chỉ báo lỗi khi đã có bản vá.
- **Cách sửa:** để Dependabot nâng image nền. Đổi sang Alpine hoặc distroless chỉ khi có người yêu cầu, vì psycopg và kubectl phải kiểm lại trên cả hai kiến trúc máy.

### 8. Chart cũ và tiếng Anh

- `deploy/helm/aiops-platform` là chart cũ, không được nhắc tới trong tài liệu. Hỏi chủ dự án trước khi xóa.
- Giao diện có tiếng Anh đầy đủ nhưng tài liệu chỉ có trang cài đặt bằng tiếng Anh.
- Pull request số 1 và nhánh `codex/phase2-3-20261108` (24 commit ngoài `main`) chưa ai quyết định giữ hay bỏ.

## Đã xem và thấy ổn

Để người sau khỏi kiểm lại:

- **SQL:** 16 chỗ công cụ cảnh báo ghép chuỗi. Những chỗ đã đọc chỉ ghép tên cột, tên bảng và điều kiện cố định trong mã; giá trị đi qua tham số.
- **Biến vòng lặp trong hàm con** (21 cảnh báo của Ruff): những chỗ đã đọc trong `aws_watch.py`, `oncall.py` và `incidents.py` đều chạy ngay trong vòng lặp nên không sai. Chưa đọc hết.
- **Thư viện** của API và web: không có lỗ hổng đã biết.
- **Container:** Trivy chỉ báo tên biến trông giống bí mật và image ngoài danh sách tin cậy của nó, không phải lỗi thật.
- **Người tạo không được tự duyệt:** là chủ ý, không phải lỗi. Cài cho một người thì cần tài khoản thứ hai để duyệt.
- **Đọc nhiều namespace:** pod và log được đọc song song có giới hạn (`apps/api/app/watcher.py`). Chưa đo trên cụm hàng trăm namespace.
- **`compare.scan`** mất 4,4 giây với 200 workload và 50 bản phát hành trong ngày. Chấp nhận được vì chỉ chạy mỗi 10 phút.

## Bài học của lần rà soát này

Phần so bản mới với cùng giờ tuần trước lúc đầu đọc số liệu từng pod. Mô phỏng và test đều đạt, nhưng số liệu đó chỉ được giữ 48 giờ, nên ngoài đời nó sẽ không bao giờ chạy. Đã sửa sang số liệu theo giờ, giữ 35 ngày.

**Rút ra:** quy tắc nào nhìn về quá khứ thì test phải chạy `watcher.prune` trước khi kiểm tra. Xem `test_a_monday_is_compared_with_the_monday_before` trong `apps/api/tests/test_compare.py`.

| Dữ liệu | Bảng | Giữ mặc định |
|---|---|---|
| CPU, RAM từng pod, 5 phút | `pod_usage`, `resource_usage` | 48 giờ |
| CPU, RAM từng container của workload, theo giờ, lấy pod bận nhất | `usage_samples` | 35 ngày |
| Thay đổi trên cụm, SLO | `cluster_changes`, `sli_samples` | 35 ngày |
| Số dòng lỗi mỗi 5 phút | `error_pattern_buckets` | 30 ngày |
| Sự cố đã đóng | `incidents` | 365 ngày, trừ khi đã có bài học |

## Đo lại

```bash
docker run --rm aquasec/trivy:latest image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed ghcr.io/paviliondd/aiops-platform/aiops-web:0.8.0
```

```bash
docker run --rm -v "$PWD/apps/api:/s:ro" python:3.12-slim sh -c 'pip -q install pip-audit && pip-audit -r /s/requirements.txt'
```

```bash
docker run --rm -v "$PWD:/s:ro" python:3.12-slim sh -c 'pip -q install radon && radon cc -n E -s /s/apps/api/app'
```

Kết nối nay được dùng lại (`apps/api/app/db.py`). Trước đó số kết nối mỗi trang được đếm bằng cách thay `psycopg.connect` bằng một hàm có đếm, rồi gọi lần lượt mọi địa chỉ GET trên một Postgres trống.
