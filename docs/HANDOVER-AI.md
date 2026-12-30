# Bàn giao để phát triển tiếp

Dành cho người hoặc AI tiếp nhận dự án. Đọc theo thứ tự: `AGENTS.md` (luật bắt buộc), trang này (đang ở đâu, vì sao làm vậy), rồi mới tới mã nguồn. Khi làm xong một phần, sửa lại trang này; đừng viết thêm trang bàn giao khác.

Cập nhật: 30/12/2026.

## Hiện trạng

| | Trạng thái ngày 30/12/2026 |
|---|---|
| Bản phát hành mới nhất | 0.8.0. `main` đúng bằng bản này |
| Đang chờ gộp | [pull request số 5](https://github.com/paviliondd/aiops-platform/pull/5), nhánh `feat/cover-the-gaps`: toàn bộ phần "Đợt vừa làm" bên dưới. Gộp xong, release-please sẽ đề xuất bản 0.9.0 |
| Kiểm tra tại máy | `api pg web build docs chart` đều đạt trên nhánh này |
| Kiểm tra trên GitHub | Chạy trên pull request số 5, gồm cả cài thử trên máy trống. Xem kết quả ở cuối trang pull request |
| Cụm kubeadm ba node của chủ dự án | Chạy 0.8.0, chưa có gì của nhánh này |
| AI | Đã cấu hình nhưng nhà cung cấp báo hết số dư, nên chưa phân tích được |

Bảng này cũ đi nhanh. Trước khi tin, hãy kiểm lại:

```bash
git fetch origin && git log --oneline origin/main..origin/feat/cover-the-gaps
```

Lệnh không in gì nghĩa là nhánh đã được gộp nguyên commit. Nếu gộp kiểu squash thì lệnh vẫn in, hãy xem `CHANGELOG.md`.

**Các bước kế tiếp, theo thứ tự.** Bước 3 và 4 chỉ làm khi chủ dự án đồng ý.

1. Đợi các kiểm tra của pull request số 5, sửa nếu lỗi. Nếu một việc macOS báo "not acquired by Runner" thì đó là GitHub thiếu máy, chỉ cần chạy lại.
2. Gộp vào `main`. release-please tự mở pull request phát hành.
3. Gộp pull request phát hành để có 0.9.0: [cách phát hành](RELEASING.md).
4. Sao lưu rồi nâng cấp cụm ba node. Sau đó làm mục 1 của "Nên làm tiếp" ngay trên cụm đó.

Còn sót từ trước, chưa ai xem lại: pull request số 1 (`codex/aws-sandbox-preflight`) và nhánh `codex/phase2-3-20261108` có 24 commit không nằm trong `main`. Hỏi chủ dự án trước khi gộp hay xóa.

## Hệ thống chạy thế nào

```text
Kubernetes ─┐                                   ┌─> trang web, hỏi đáp
log ngoài ──┤   bộ thu thập        Postgres     │
AWS ────────┼─> watcher.py ──────> documents ───┤
Tempo/Jaeger┘   (một bản duy nhất)  incidents   └─> AI phân tích ─> đề xuất ─> người duyệt ─> sandbox
                                    telemetry
```

- **Bộ thu thập** (`apps/api/app/watcher.py`) là nơi duy nhất đọc cụm và AWS theo lịch, rồi ghi kết quả. Trang web chỉ đọc kết quả đã ghi, trừ khi người dùng bấm xem trực tiếp. Trace là ngoại lệ: được hỏi khi mở sự cố.
- **`documents`** giữ ảnh chụp mới nhất theo cặp `(kind, key)`. **`telemetry`** giữ số đo và dòng thay đổi theo thời gian. **`incidents`** giữ sự cố.
- Mỗi kho có hai bản: bộ nhớ (test, demo) và Postgres. Sửa một bản thì phải sửa bản kia; fixture `backend` chạy test trên cả hai.

## Đợt vừa làm: lấp chỗ thua Versus Incident

| Phần | Mã | Test | Trang |
|---|---|---|---|
| Bớt ghi cơ sở dữ liệu, xóa sự cố cũ | `apps/api/app/incidents.py`, `apps/api/app/db.py` (migration 8) | `apps/api/tests/test_incident_writes.py` | |
| Xếp hạng thay đổi đáng nghi | `apps/api/app/suspects.py` | `apps/api/tests/test_suspects.py` | Sự cố |
| So sánh pod cùng loại, bản mới với bản cũ | `apps/api/app/compare.py` | `apps/api/tests/test_compare.py` | Cảnh báo sớm |
| Độ phủ dữ liệu | `apps/api/app/coverage.py`, `apps/api/app/routes_coverage.py` | `apps/api/tests/test_coverage.py` | Độ phủ dữ liệu |
| Theo dõi AWS | `apps/api/app/aws_watch.py` | `apps/api/tests/test_aws_watch.py` | AWS |
| Trace | `apps/api/app/traces.py` | `apps/api/tests/test_traces.py` | Sự cố |
| Hai công cụ hỏi đáp `data_coverage`, `aws_problems` | `apps/api/app/chat.py` | `apps/api/tests/test_chat.py` | Hỏi AIOps |

Ba phần đầu tự chạy sau khi nâng cấp. AWS và trace tắt cho tới khi được khai báo: [AWS](AWS.md), [trace](TRACES.md).

## Quyết định đã chốt, và lý do

Đừng đảo lại nếu chưa đọc lý do.

1. **Không đọc được khác với không có lỗi.** Mọi nguồn trả về một mã trạng thái, chỉ `available` mới là đã đọc. Quy tắc nào thiếu dữ liệu thì không kết luận. Lỗi cũ từng gặp: HPA không đọc được, nên việc autoscaler tự đổi số pod bị ghi thành do người làm.
2. **Chỉ ghi khi có gì đổi.** Bộ thu thập từng ghi lại mọi sự cố, kể cả đã đóng, ở mỗi lượt quét. Giờ trạng thái mới được ghi ngay, trạng thái cũ chỉ làm mới mỗi phút. Điều kiện `WATCHED` trong `incidents.py` phải giống từng chữ với index `incidents_watched_idx` trong `db.py`, nếu không Postgres bỏ qua index.
3. **Sự cố đã có bài học thì không bị xóa.** Sự cố khác bị xóa sau 365 ngày kể từ lúc đóng (`collector.incidentRetentionDays`, 0 là giữ mãi). Nhật ký kiểm toán không bao giờ bị xóa.
4. **Người dùng thấy chữ, không thấy điểm số.** `suspects.py` chấm điểm chỉ để sắp xếp. Hai thay đổi ngang điểm thì không thay đổi nào được gọi là "nhiều khả năng là nguyên nhân".
5. **So sánh bằng thống kê đơn giản, không huấn luyện.** Mỗi cảnh báo kèm hai con số tạo ra nó. StatefulSet và DaemonSet không bị so từng pod vì các pod của chúng làm việc khác nhau. Bản mới phải hơn cả lúc trước đó, hôm qua và tuần trước: so thứ Hai với riêng Chủ nhật thì lúc nào cũng thấy nặng hơn. Đổi ngưỡng thì chạy `scripts/dev/compare_sim.py` trước và sau.
6. **AWS bị khóa ba lớp:** danh sách lệnh `ACTIONS` trong mã, chính sách gắn vào từng phiên, và quyền của role. Không bao giờ dùng role của node. Không lưu nội dung lệnh gọi CloudTrail vì có thể chứa mật khẩu.
7. **Mỗi phần AWS hỏng riêng.** Kết quả cũ của phần đó được giữ tối đa một ngày với `stale_since`, để sự cố không tự đóng chỉ vì AWS không trả lời.
8. **Người chỉ xem được một phần cụm không thấy AWS, trace nguồn, log ngoài** trong trang độ phủ. Quyền này đi qua `EXTERNAL` trong `visible_scopes`.
9. **Dữ liệu gửi cho AI ít hơn dữ liệu hiện cho người.** Các hàm `for_model` chỉ giữ tên, loại và thời điểm.

## Thêm thứ mới thì sửa ở đâu

| Muốn thêm | Làm |
|---|---|
| Quy tắc AWS trên dữ liệu đã đọc | Gọi `_finding(...)` trong hàm đọc tương ứng, `breaks=True` nếu hỏng thật. Thêm chữ `aws-rule:<mã>` ở cả hai ngôn ngữ |
| Loại tài nguyên AWS mới | Thêm vào `ACTIONS`, `PARTS`, `READERS`, `TYPES`; cập nhật chính sách trong `docs/AWS.md` (test sẽ nhắc) |
| Cảnh báo sớm mới | `apps/api/app/foresight.py` hoặc `apps/api/app/compare.py`; chữ `check:<mã>`, `check-fix:<mã>`, câu mô tả trong `apps/web/app/warnings/page.tsx` |
| Nguồn dữ liệu mới | Trả mã trạng thái, thêm một dòng trong `apps/api/app/coverage.py`; chữ `data:`, `lose:`, `why:` |
| Hệ thống trace khác | Thêm loại trong `TraceSource` và hàm đổi về danh sách span chung trong `apps/api/app/traces.py` |
| Công cụ hỏi đáp | `Toolbox.TOOLS` và hàm `_tên` trong `apps/api/app/chat.py`; chữ `tool:<tên>`. Phải lọc theo `self.scopes` |

Mã không có chữ dịch sẽ hiện thô trên giao diện. Test chỉ bắt được một phần, nên hãy chụp màn hình bằng `scripts/dev/preview.sh`.

## Chưa kiểm chứng

Đừng ghi những mục này là đã chạy thật.

- Tài khoản AWS thật, cả ba cách đăng nhập. Test dùng AWS giả lập.
- Tempo và Jaeger thật. Test dùng máy chủ giả lập.
- Chất lượng phân tích của AI trên sự cố thật: khóa API hiện có báo hết số dư.
- Tỷ lệ báo nhầm của phần so sánh trên cụm thật. Mới đo bằng tải mô phỏng: bản không đổi gì bị báo ở khoảng 1% số lần; bản tốn CPU gấp 1,6 chỉ được phát hiện khoảng một nửa số lần, gấp 2 thì gần 90%.
- Độ đúng của xếp hạng thay đổi trên cụm thật.

## Nên làm tiếp

Xếp theo ích lợi so với công sức.

1. **Đo xếp hạng thay đổi và phần so sánh** bằng `scripts/dev/fault_lab.py`: gây lỗi bằng một thay đổi biết trước, đếm số lần đúng thay đổi đó đứng đầu, và đếm số cảnh báo khi không có lỗi.
2. **Chạy thử AWS và trace thật**, rồi bỏ dòng "chưa chạy thật" trong tài liệu.
3. **Đo AI** trên bộ sự cố của `fault_lab.py` khi khóa API có số dư: tỷ lệ đúng nguyên nhân, tỷ lệ trích dẫn sai, chi phí mỗi sự cố.
4. **Thêm ECS, Lambda, ElastiCache, SQS** cho phần AWS.
5. **Duyệt thay đổi ngay trong tin nhắn chat.** Phải giữ nguyên luật: gắn mã băm nội dung, hết hạn, người tạo khác người duyệt.
6. **Bộ thu thập nhiều bản** với cơ chế bầu một bản chính.

Biết nhưng cố ý để lại: ảnh chụp danh sách workload vẫn được ghi lại mỗi phút dù không đổi. Lượng ghi nhỏ, và trang độ phủ dùng thời điểm đó để biết dữ liệu còn mới.

## Quy trình cho một thay đổi

1. Tạo nhánh từ `main`. Đọc `.claude/skills/add-feature/SKILL.md`.
2. Viết test cho cả chiều đúng và chiều sai.
3. `scripts/dev/check.sh` khi đang làm, `scripts/dev/check.sh api pg web build docs chart` trước khi đưa vào `main`.
4. Sửa giao diện thì chụp màn hình cả hai ngôn ngữ, cả điện thoại.
5. Ghi một mục vào cuối `docs/PROGRESS-LOG.md`. Sửa bảng Hiện trạng ở đầu trang này, và phần quyết định hoặc việc tồn đọng nếu có đổi.
6. Phát hành và triển khai chỉ khi chủ dự án đồng ý.
