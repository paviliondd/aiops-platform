# Điểm yếu và việc cần nâng cấp

Rà soát ngày 30/12/2026 trên mã sẽ thành bản 0.9.0. Dành cho người hoặc AI làm tiếp. Mỗi mục có bằng chứng, hậu quả, cách sửa và điều kiện để coi là xong. Sửa xong mục nào thì xóa mục đó và ghi vào `docs/PROGRESS-LOG.md`.

Mức công sức: **S** dưới nửa ngày, **M** một tới hai ngày, **L** nhiều hơn. Đây là ước lượng cho một người.

## Tóm tắt

Không thấy lỗi nào làm mất dữ liệu hay cho người lạ vào hệ thống. Ba điểm đáng lo nhất:

1. **Nếu bộ thu thập chết hẳn, không ai được báo.** Đây là thứ duy nhất phát hiện sự cố và cũng là nơi gửi tin nhắn.
2. **Mỗi câu hỏi tới cơ sở dữ liệu lại mở một kết nối mới.** Trang chủ mở 14 kết nối cho một lần tải.
3. **Ba phần quan trọng chưa từng được đo ngoài đời:** AI, xếp hạng thay đổi, AWS và trace.

| # | Việc | Loại | Ích lợi | Công sức |
|---|---|---|---|---|
| 1 | Báo khi bộ thu thập ngừng | Độ tin cậy | Rất cao | S |
| 2 | Dùng lại kết nối cơ sở dữ liệu | Hiệu năng | Cao | S |
| 3 | Bỏ npm khỏi image web | Bảo mật | Cao | S |
| 4 | Nâng OPA, ghim image nền | Bảo mật | Cao | S |
| 5 | Tự quét lỗ hổng hằng tuần | Bảo mật | Cao | S |
| 6 | Chọn giấy phép | Pháp lý | Cao | Chủ dự án quyết định |
| 7 | Số đếm bị chặn trần | Đúng sai | Vừa | S |
| 8 | Báo khi sao lưu hỏng, lệnh khôi phục, bản sao ngoài cụm | Độ tin cậy | Cao | M |
| 9 | Đo xếp hạng, so sánh, AI trên cụm thật | Chất lượng | Rất cao | M |
| 10 | Quét nhiều namespace cùng lúc | Quy mô | Cao với cụm lớn | M |
| 11 | Kiểm thử giao diện bằng trình duyệt trong CI | Chất lượng | Vừa | M |
| 12 | Đăng nhập hai lớp, header bảo vệ trang | Bảo mật | Vừa | M |
| 13 | Chạy được khi mất một node | Độ tin cậy | Vừa | L |
| 14 | Tách hàm quá phức tạp | Dễ bảo trì | Vừa | M |
| 15 | Dọn tài liệu và chart cũ, thêm bản tiếng Anh | Dễ tiếp cận | Vừa | M |

## Nên làm trước

### 1. Bộ thu thập chết thì không ai được báo

- **Bằng chứng:** việc phát hiện và việc gửi tin nhắn cùng chạy trong `apps/api/app/watcher.py`. Khi tiến trình treo, Kubernetes khởi động lại nó sau khoảng 10 phút. Khi nó không chạy lại được (thiếu bộ nhớ, sai cấu hình, node hỏng), chỉ có dòng chữ trên trang chủ và số `aiops_worker_heartbeat_age_seconds` ở `/metrics`. Chart không có sẵn quy tắc cảnh báo Prometheus nào.
- **Hậu quả:** im lặng bị hiểu là hệ thống khỏe.
- **Cách sửa:** API đã đọc được nhịp tim trong `apps/api/app/collector_status.py`. Cho API tự gửi một tin qua kênh đang bật khi nhịp tim quá hạn, một tin khi có lại. Ghi trạng thái đã gửi vào `documents` để khởi động lại API không gửi trùng. Thêm lựa chọn gọi một địa chỉ bên ngoài theo nhịp, để bắt được cả trường hợp mất nguyên cụm.
- **Xong khi:** test đủ bốn chiều (còn sống, vừa chết, vẫn chết, sống lại), và trên cụm thử, đưa bộ thu thập về 0 bản thì nhận được đúng một tin.

### 2. Mở kết nối mới cho từng câu hỏi tới Postgres

- **Bằng chứng:** `connect` trong `apps/api/app/db.py` gọi thẳng `psycopg.connect`, không nơi nào dùng pool. Đo trên Postgres tạm cùng máy: mở kết nối rồi hỏi mất 23,5 ms, hỏi trên kết nối có sẵn mất 0,3 ms.

  | Địa chỉ | Kết nối mỗi lần gọi | Thời gian, dữ liệu trống |
  |---|---|---|
  | `/api/overview` (trang chủ) | 14 | 388 ms |
  | `/api/services` | 6 | 198 ms |
  | `/api/incident-board` | 4 | 102 ms |
  | `/api/incidents` | 3 | 85 ms |

- **Hậu quả:** gần như toàn bộ thời gian tải trang là chờ mở kết nối. Trang tự làm mới nên nhiều người xem cùng lúc sẽ chạm giới hạn 100 kết nối mặc định của Postgres.
- **Cách sửa:** `psycopg_pool.ConnectionPool` cho từng URL trong `apps/api/app/db.py`, giữ nguyên cách dùng `with ... as conn`. Chú ý ba chỗ: `apps/api/app/llm.py` giữ khóa cấp phiên (`pg_advisory_lock`) nên phải nhả khóa trước khi trả kết nối, hoặc dùng kết nối riêng; các test xóa bảng phải đóng pool; chỗ nào đổi mức cô lập giao dịch thì phải trả về mặc định.
- **Xong khi:** toàn bộ test `pg` đạt, trang chủ dưới 100 ms trong cùng phép đo.

### 3. Image web chứa cả npm mà không dùng

- **Bằng chứng:** Trivy trên image web 0.8.0 báo 36 lỗ hổng mức cao trở lên trong gói Node (1 nghiêm trọng) và 3 trong Alpine, tất cả đã có bản vá. Các gói bị nêu (`cross-spawn`, `tar`, `pacote`, `sigstore`) thuộc npm trong image nền, không có trong thư mục ứng dụng. `npm audit` trên ứng dụng: 0. Image API: 0.
- **Hậu quả:** ứng dụng không gọi tới npm nên khó bị khai thác, nhưng công ty nào quét image trước khi cài sẽ từ chối.
- **Cách sửa:** trong giai đoạn cuối của `apps/web/Dockerfile`, chạy `apk upgrade` rồi xóa `npm`, `npx`, `corepack`, `yarn` và thư mục `/usr/local/lib/node_modules`.
- **Xong khi:** Trivy báo 0 lỗi mức cao đã có bản vá, và bước cài thử trên GitHub vẫn đạt.

### 4. OPA cũ, image nền không ghim

- **Bằng chứng:** chart dùng `openpolicyagent/opa:1.0.0-static`; bản mới nhất lúc rà soát là 1.23.3. Trivy báo 56 lỗ hổng mức cao trở lên, 4 nghiêm trọng. Image `pgvector/pgvector:pg16` là nhãn di động: 38 lỗ hổng, 30 trong đó ở công cụ `gosu`.
- **Hậu quả:** OPA quyết định cho phép hay từ chối thay đổi. Chỉ API gọi được nó trong cụm nên rủi ro thực tế thấp, nhưng đây là thành phần cần sạch nhất.
- **Cách sửa:** nâng OPA ở mọi nơi có ghi phiên bản (`grep -rn "opa:1.0.0"`), chạy lại test chính sách và `scripts/dev/check.sh chart`. Ghim cả hai image theo digest và kiểm tra có bản arm64.
- **Xong khi:** test chính sách và cài thử trên ARM đạt.

### 5. Không có gì tự báo lỗ hổng mới

- **Bằng chứng:** không có Dependabot hay Renovate, không workflow nào quét image. Cả hai mục trên đã nằm đó mà không ai biết. `pytest` 8.4.2 cũng có lỗ hổng đã vá ở 9.0.3, và đang nằm trong `apps/api/requirements.txt` nên bị cài vào cả image chạy thật.
- **Cách sửa:** tệp `dependabot.yml` trong thư mục `.github` cho pip, npm, Docker và GitHub Actions; một workflow hằng tuần chạy Trivy trên image đã phát hành và `pip-audit`. Tách `pytest` ra tệp thư viện riêng cho phát triển.
- **Xong khi:** workflow chạy và báo lỗi với một image cũ cố ý chọn.

### 6. Chưa có giấy phép

- **Bằng chứng:** kho mã công khai nhưng không có tệp `LICENSE`, cũng không có `SECURITY.md` hay `CONTRIBUTING.md`.
- **Hậu quả:** về mặc định, người khác không có quyền dùng, sửa hay phân phối lại, dù trang giới thiệu mời họ cài.
- **Cách sửa:** chủ dự án chọn. MIT hoặc Apache-2.0 nếu muốn nhiều người dùng, AGPL-3.0 nếu không muốn người khác bán lại dạng dịch vụ mà giấu mã. **AI không tự chọn thay.** `scripts/package_community.py` tự đưa tệp vào gói khi có.

### 7. Vài số đếm bị chặn trần

- **Bằng chứng:** `/metrics` đếm yêu cầu chờ duyệt trong 200 yêu cầu mới nhất; `resolved_since` trong `apps/api/app/routes_ops.py` đếm sự cố vừa đóng trong tối đa 100 sự cố.
- **Hậu quả:** cụm bận sẽ thấy số nhỏ hơn thật mà không có dấu hiệu nào.
- **Cách sửa:** đếm bằng SQL, ở cả hai kho (bộ nhớ và Postgres).
- **Xong khi:** có test với 150 sự cố đóng trong ngày và một yêu cầu chờ duyệt nằm sau 200 yêu cầu khác.

## Nên làm tiếp theo

### 8. Sao lưu chưa trọn vòng

- **Đang có:** sao lưu hằng đêm, giữ 14 bản, mỗi bản được kiểm tra đọc lại được. Cách khôi phục bằng tay có trong [Runbook](OPERATIONS-RUNBOOK.md).
- **Còn thiếu:** bản sao nằm cùng cụm với dữ liệu gốc; `install.sh` không có lệnh khôi phục; không nơi nào trong API theo dõi lần sao lưu gần nhất, nên sao lưu hỏng nhiều đêm cũng không ai biết.
- **Cách sửa:** đưa trạng thái sao lưu vào trang Độ phủ và gửi tin khi quá 36 giờ chưa có bản mới; thêm lệnh khôi phục có hỏi xác nhận và tự sao lưu trước; tùy chọn đẩy lên nơi lưu trữ kiểu S3.
- **Xong khi:** GitHub chạy trọn: cài, tạo dữ liệu, sao lưu, xóa, khôi phục, so lại.

### 9. Chất lượng chưa đo ngoài đời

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

### 10. Quét lần lượt từng namespace

- **Bằng chứng:** `scan_pods` và `scan_logs` trong `apps/api/app/watcher.py` đi qua từng namespace một, mỗi lần gọi Kubernetes chờ tối đa 8 tới 10 giây.
- **Hậu quả:** cụm nhiều namespace hoặc một API chậm làm chậm việc phát hiện ở mọi nơi khác. **Chưa đo** trên cụm lớn. Phần cơ sở dữ liệu thì ổn: 1.000 pod mất khoảng 0,24 giây mỗi lượt ghi và 117 MB cho 48 giờ.
- **Cách sửa:** chạy song song có giới hạn (4 tới 8 luồng) cho phần đọc, giữ phần ghi tuần tự; hoặc đọc pod toàn cụm bằng một lời gọi khi quyền cho phép.
- **Xong khi:** đo với 100 namespace giả lập, một namespace treo không làm chậm các namespace còn lại.

### 11. Không có kiểm thử giao diện bằng trình duyệt

- **Bằng chứng:** 61 test web chỉ kiểm hàm và chữ dịch. GitHub chỉ kiểm trang trả về 200. Màn hình được xem bằng mắt qua `scripts/dev/preview.sh`.
- **Hậu quả:** nút hỏng hoặc mã chưa dịch hiện thô vẫn qua được CI.
- **Cách sửa:** dùng lại máy chủ dữ liệu mẫu của bản xem trước, chạy Playwright: đăng nhập, mở từng trang ở hai ngôn ngữ và cỡ điện thoại, báo lỗi nếu có lỗi console, tràn ngang, hoặc chữ dạng `check:`, `why:`, `tool:`.

### 12. Đăng nhập

- **Đang có:** khóa 5 phút khi sai nhiều lần, địa chỉ có phần đuôi bí mật, cookie và quyền kiểm ở API.
- **Còn thiếu:** xác thực hai lớp cho tài khoản nội bộ; `Content-Security-Policy` và `Strict-Transport-Security` trong `apps/web/panel.cjs`.
- **Cách sửa:** thêm TOTP tùy chọn, bắt buộc được cho người duyệt. CSP cần thử kỹ vì trình soạn mã Monaco dùng worker. HSTS chỉ bật khi dùng chứng chỉ thật, nếu không người dùng chứng chỉ tự ký sẽ bị khóa ngoài.

### 13. Mọi thành phần chỉ có một bản

- **Bằng chứng:** API, bộ thu thập, web, OPA, Postgres đều `replicas: 1`; API và bộ thu thập dùng `Recreate` nên mỗi lần nâng cấp có một khoảng ngừng.
- **Đánh giá:** hợp lý với cụm nhỏ. Làm theo thứ tự: mục 1 và 2 trước, rồi API hai bản, sau đó mới bầu bản chính cho bộ thu thập. Postgres nhiều bản nên để người dùng mang cơ sở dữ liệu của họ tới, đừng tự xây.

### 14. Hàm quá phức tạp

- **Bằng chứng:** theo thang của `radon`, các hàm sau ở mức F: `_aws` (69), `facts`, `normalize`, `_gcp` trong `apps/api/app/iac_architect.py`; `judge` (59) và `node_row` trong `apps/api/app/resources.py`; `build_postmortem` trong `apps/api/app/postmortem.py`. Có 135 dòng Python dài hơn 200 ký tự và 674 dòng giao diện dài hơn 160.
- **Hậu quả:** khó đọc, dễ sửa nhầm, và AI tốn nhiều token hơn để hiểu.
- **Cách sửa:** tách khi có việc phải sửa vào đúng hàm đó, giữ nguyên test. Đừng làm một đợt định dạng lại toàn bộ: nó che mất lịch sử thay đổi.

### 15. Tài liệu và phần cũ

- 54 tệp trong `docs`, nhiều tệp là báo cáo giai đoạn đầu hoặc hướng dẫn đã bị thay thế, như `docs/HANDOVER-AND-DEPLOYMENT-GUIDE.md` và `docs/DEPLOY-VPS-MINIKUBE.md`. Nên chuyển vào một thư mục lưu trữ, sau khi chủ dự án đồng ý.
- Ba Helm chart: `deploy/helm/aiops` là chart chính, còn `aiops-community` và `aiops-platform` là chart cũ. Người mới dễ chọn nhầm.
- Giao diện có tiếng Anh đầy đủ nhưng tài liệu chỉ có trang cài đặt bằng tiếng Anh.
- Pull request số 1 và nhánh `codex/phase2-3-20261108` (24 commit ngoài `main`) chưa ai quyết định giữ hay bỏ.

## Đã xem và thấy ổn

Để người sau khỏi kiểm lại:

- **SQL:** 16 chỗ công cụ cảnh báo ghép chuỗi. Những chỗ đã đọc chỉ ghép tên cột, tên bảng và điều kiện cố định trong mã; giá trị đi qua tham số.
- **Biến vòng lặp trong hàm con** (21 cảnh báo của Ruff): những chỗ đã đọc trong `aws_watch.py`, `oncall.py` và `incidents.py` đều chạy ngay trong vòng lặp nên không sai. Chưa đọc hết.
- **Thư viện** của API và web: ngoài `pytest` nói ở mục 5, không có lỗ hổng đã biết.
- **Container:** Trivy chỉ báo tên biến trông giống bí mật và image ngoài danh sách tin cậy của nó, không phải lỗi thật.
- **Người tạo không được tự duyệt:** là chủ ý, không phải lỗi. Cài cho một người thì cần tài khoản thứ hai để duyệt.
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

Số kết nối mỗi trang được đếm bằng cách thay `psycopg.connect` bằng một hàm có đếm, rồi gọi lần lượt mọi địa chỉ GET trên một Postgres trống.
