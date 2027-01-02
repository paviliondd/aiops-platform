# Bàn giao để phát triển tiếp

Dành cho người hoặc AI tiếp nhận dự án. Đọc theo thứ tự: `AGENTS.md` (luật bắt buộc), trang này (đang ở đâu, vì sao làm vậy), rồi mới tới mã nguồn. Khi làm xong một phần, sửa lại trang này; đừng viết thêm trang bàn giao khác.

**Hai nơi viết khác nhau.** `docs/` là tài liệu chính thức cho người dùng: chỉ nói về AIOps, đầy đủ và cùng một giọng, không so sánh với sản phẩm khác, không nhắc công cụ phát triển hay lịch sử nội bộ. Mọi ghi chú phát triển nằm ở `dev-notes/`. Test `test_docs_hold_the_published_pages_only` giữ ranh giới này.

Cập nhật: 01/01/2027.

## Hiện trạng

| | Trạng thái ngày 01/01/2027 |
|---|---|
| Bản phát hành mới nhất | 0.11.1 |
| Đã gộp, chưa phát hành | Các lỗi tìm được khi dùng thử toàn bộ như người mới và năm khoảng trống lấp sau đó (mục 01/01 và 02/01/2027 trong `PROGRESS-LOG.md`). Nên phát hành 0.11.2 vì `--dry-run` của bản 0.11.1 gỡ cài đặt và đổi mật khẩu thật |
| Kiểm tra | `api pg web build docs chart` đạt tại máy. Trên GitHub có thêm cài thử trên máy trống, nâng cấp từ bản cũ và gói Community |
| Cụm kubeadm ba node của chủ dự án | Chạy 0.11.1. Chưa có Argo CD, chưa bật phần Terraform. Hỏi trước khi đụng vào |
| Trang giới thiệu công khai | Chủ dự án tự quản lý ở nơi khác, không nằm trong kho này. Tài liệu mới cần được đăng lại ở đó |
| AI | Đã cấu hình nhưng nhà cung cấp báo hết số dư, nên chưa phân tích được |

Bảng này cũ đi nhanh. Trước khi tin, hãy xem những gì đã gộp mà chưa phát hành:

```bash
git fetch origin --tags && git log --oneline "$(git tag --sort=-v:refname | head -1)"..origin/main
```

**Các bước kế tiếp, theo thứ tự.** Hỏi chủ dự án trước khi phát hành hay đụng vào cụm.

1. Xem các pull request nâng thư viện của Dependabot. TypeScript 7 và Next.js 16 là bản lớn, phải thử giao diện kỹ.
2. Đo chất lượng trên cụm ba node: mục 1 trong [Điểm yếu và việc cần nâng cấp](WEAKNESSES.md).
3. Các mục còn lại trong trang đó.

Nếu một việc macOS trên GitHub báo "not acquired by Runner" thì đó là GitHub thiếu máy, chỉ cần chạy lại. Không có quyền bấm chạy lại thì đẩy đúng commit đó lên một nhánh `fix/...` tạm.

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

## Đợt kết nối, tài khoản, hạ tầng

| Phần | Mã | Test | Trang |
|---|---|---|---|
| Kết nối nhập trên giao diện, mã hóa | `apps/api/app/connections.py`, `secretbox.py`, `runtime_env.py`, `routes_connections.py` | `apps/api/tests/test_connections.py` | Kết nối |
| Đăng ký, lời mời, nhóm theo namespace | `apps/api/app/teams.py`, `routes_people.py`, `local_auth.py`, `clusters.py` | `apps/api/tests/test_people.py` | Tài khoản & nhóm |
| Soạn policy AWS đúng chỗ | `apps/api/app/aws_setup.py`, `apps/web/app/AwsGuide.tsx` | `apps/api/tests/test_aws_setup.py` | Kết nối, AWS |
| Terraform đã duyệt | `apps/api/app/infra.py`, `infra_check.py`, `provisioner.py`, `routes_infra.py`, `apps/web/app/iac/Stacks.tsx` | `apps/api/tests/test_infra.py`, `scripts/dev/try-terraform.sh` | Tạo hạ tầng |
| Argo CD | `deploy/argocd/` | `scripts/dev/check_chart.sh`, `scripts/dev/try-argocd.sh` | |
| Hai nền màu, menu bốn chặng, tìm trang | `apps/web/app/globals.css` (đầu và cuối tệp), `Nav.tsx`, `Jump.tsx`, `apps/web/lib/theme.ts` | `apps/web/tests/i18n.test.cjs` | Mọi trang |

Những điều dễ làm hỏng:

- `connections.py` đè thiết lập lúc cài bằng `Live.apply`. Mỗi tiến trình tự nạp lại mỗi 10 giây; đừng đọc `settings` một lần rồi giữ lại.
- Thêm loại kết nối: một dòng trong `KINDS`, phần `probe`, và chữ `kind:`, `kind-help:`, `field:` ở hai ngôn ngữ (test sẽ nhắc).
- Người bị giới hạn theo nhóm: mọi API gộp nhiều namespace phải dùng `require_everything`; danh sách cụm phải đi qua `seen_by`.
- `infra_check.py` là danh sách **cho phép**. Thêm khối Terraform mới trong `apps/api/app/iac_blocks` thì loại tài nguyên được nhận theo; provider mới thì không.
- Đổi quyền của `aiops-deployer` thì xem lại cả `aiops-boundary`: thiếu nó là một role do Terraform tạo có thể vượt quyền.
- `provisioner.py`: lưu tiến độ thất bại không được làm dừng Terraform, và kết quả cuối phải thử lại tới khi lưu được (`insist`). Mất state là mất dấu tài nguyên đang tính tiền.
- Môi trường của stack quyết định số người duyệt, nên không đổi được khi stack đã có tài nguyên.
- `CONNECTIONS_KEY` thêm sau khi đã có kết nối sẽ làm khóa cũ không đọc được.
- Màu chỉ khai báo ở `:root` bằng `light-dark(...)`. Đừng viết mã màu trong trang.

## Đợt sửa điểm yếu

| Phần | Mã | Test |
|---|---|---|
| Sao lưu chờ mạng sẵn sàng; `backup --to`, `restore` | `install.sh`, `deploy/helm/aiops/templates/data.yaml` | Bước cài thử trong `.github/workflows/ci.yml` |
| API báo khi phần nào ngừng hoặc sao lưu quá cũ | `apps/api/app/selfwatch.py` | `apps/api/tests/test_selfwatch.py` |
| Dùng lại kết nối, đếm bằng SQL, đọc các namespace song song | `apps/api/app/db.py`, `apps/api/app/watcher.py` | `apps/api/tests/test_connections.py`, `apps/api/tests/test_platform_health.py` |
| Content-Security-Policy | `apps/web/panel.cjs` | `apps/web/tests/panel.test.cjs` |
| Image sạch, ghim theo digest, quét hằng tuần, Dependabot | `apps/web/Dockerfile`, `.github/workflows/vulnerabilities.yml` | `apps/api/tests/test_installer.py` |
| Giấy phép MIT, bộ tài liệu chính thức | `docs/`, `mkdocs.yml` | `apps/api/tests/test_package_community.py` |

Bài học: sao lưu hằng đêm từng hỏng trên cụm có áp dụng NetworkPolicy, vì pod vừa khởi động thì mạng chưa mở. Việc chạy một lần phải chờ được nơi nó cần tới.

## Đợt lấp khoảng trống

| Phần | Mã | Test | Trang |
|---|---|---|---|
| Bớt ghi cơ sở dữ liệu, xóa sự cố cũ | `apps/api/app/incidents.py`, `apps/api/app/db.py` (migration 8) | `apps/api/tests/test_incident_writes.py` | |
| Xếp hạng thay đổi đáng nghi | `apps/api/app/suspects.py` | `apps/api/tests/test_suspects.py` | Sự cố |
| So sánh pod cùng loại, bản mới với bản cũ | `apps/api/app/compare.py` | `apps/api/tests/test_compare.py` | Cảnh báo sớm |
| Độ phủ dữ liệu | `apps/api/app/coverage.py`, `apps/api/app/routes_coverage.py` | `apps/api/tests/test_coverage.py` | Độ phủ dữ liệu |
| Theo dõi AWS | `apps/api/app/aws_watch.py` | `apps/api/tests/test_aws_watch.py` | AWS |
| Trace | `apps/api/app/traces.py` | `apps/api/tests/test_traces.py` | Sự cố |
| Hai công cụ hỏi đáp `data_coverage`, `aws_problems` | `apps/api/app/chat.py` | `apps/api/tests/test_chat.py` | Hỏi AIOps |

Ba phần đầu tự chạy sau khi nâng cấp. AWS và trace tắt cho tới khi được khai báo: [AWS](../docs/AWS.md), [trace](../docs/TRACES.md).

## Đợt lấp năm khoảng trống sau khi dùng thử

| Phần | Mã | Test | Trang |
|---|---|---|---|
| Cảnh báo khác sau khi xử lý xong thành sự cố mới | `apps/api/app/lifecycle.py` (`supersede`, `note_alerts`), `apps/api/app/incidents.py` (`record` của cả hai kho) | `apps/api/tests/test_intake_sources.py`, `apps/api/tests/test_lifecycle.py` | Sự cố |
| Nhật ký audit đọc được | `apps/api/app/audit_names.py`, `apps/web/lib/audit.ts` | `apps/api/tests/test_audit_names.py`, `apps/web/tests/audit.test.cjs` | Nhật ký audit |
| Vì sao kết nối không tới được | `apps/api/app/reach.py` | `apps/api/tests/test_reach.py` | Kết nối |
| Đọc tệp chi phí bất kỳ, tự chọn cột | `apps/web/lib/cost-file.ts`, `apps/web/app/finops/Columns.tsx` | `apps/web/tests/finops.test.cjs` | Chi phí |
| Menu ẩn trang người bị giới hạn không mở được | `apps/web/app/Nav.tsx`, `everywhere` trong `/api/me` | `apps/api/tests/test_people.py` | |

Thêm một loại việc mới vào audit thì thêm luôn `audit:<mã>` trong `vi.ts` và `en.ts`, nếu không `test_error_texts.py` sẽ báo lỗi.

## Quyết định đã chốt, và lý do

Đừng đảo lại nếu chưa đọc lý do.

1. **Không đọc được khác với không có lỗi.** Mọi nguồn trả về một mã trạng thái, chỉ `available` mới là đã đọc. Quy tắc nào thiếu dữ liệu thì không kết luận. Lỗi cũ từng gặp: HPA không đọc được, nên việc autoscaler tự đổi số pod bị ghi thành do người làm.
2. **Chỉ ghi khi có gì đổi.** Bộ thu thập từng ghi lại mọi sự cố, kể cả đã đóng, ở mỗi lượt quét. Giờ trạng thái mới được ghi ngay, trạng thái cũ chỉ làm mới mỗi phút. Điều kiện `WATCHED` trong `incidents.py` phải giống từng chữ với index `incidents_watched_idx` trong `db.py`, nếu không Postgres bỏ qua index.
3. **Sự cố đã có bài học thì không bị xóa.** Sự cố khác bị xóa sau 365 ngày kể từ lúc đóng (`collector.incidentRetentionDays`, 0 là giữ mãi). Nhật ký kiểm toán không bao giờ bị xóa.
4. **Người dùng thấy chữ, không thấy điểm số.** `suspects.py` chấm điểm chỉ để sắp xếp. Hai thay đổi ngang điểm thì không thay đổi nào được gọi là "nhiều khả năng là nguyên nhân".
5. **So sánh bằng thống kê đơn giản, không huấn luyện.** Mỗi cảnh báo kèm hai con số tạo ra nó. StatefulSet và DaemonSet không bị so từng pod vì các pod của chúng làm việc khác nhau. Bản mới phải hơn cả lúc trước đó, hôm qua và tuần trước: so thứ Hai với riêng Chủ nhật thì lúc nào cũng thấy nặng hơn. Tuần trước đọc từ `usage_samples` vì `pod_usage` chỉ giữ 48 giờ. Đổi ngưỡng thì chạy `scripts/dev/compare_sim.py` trước và sau.
6. **AWS bị khóa ba lớp:** danh sách lệnh `ACTIONS` trong mã, chính sách gắn vào từng phiên, và quyền của role. Không bao giờ dùng role của node. Không lưu nội dung lệnh gọi CloudTrail vì có thể chứa mật khẩu.
7. **Mỗi phần AWS hỏng riêng.** Kết quả cũ của phần đó được giữ tối đa một ngày với `stale_since`, để sự cố không tự đóng chỉ vì AWS không trả lời.
8. **Người chỉ xem được một phần cụm không thấy AWS, trace nguồn, log ngoài** trong trang độ phủ. Quyền này đi qua `EXTERNAL` trong `visible_scopes`.
9. **Dữ liệu gửi cho AI ít hơn dữ liệu hiện cho người.** Các hàm `for_model` chỉ giữ tên, loại và thời điểm.
10. **Một fingerprint chỉ thuộc về một sự cố đang dùng.** Khi sự cố mới thay sự cố đã xử lý, fingerprint của sự cố cũ được thêm `#id`, nên ràng buộc duy nhất trong database vẫn đúng và không cần migration. Sự cố cũ không mở lại được, vì sẽ có hai sự cố cho một workload.
11. **Khoảng chờ 10 phút sau khi người dùng đóng sự cố chỉ dành cho lượt quét.** Cảnh báo từ hệ thống khác mà lúc đóng chưa kêu thì tính ngay là vấn đề mới, vì nơi gửi không gửi lại lần nữa.
12. **Một dòng sai làm dừng cả tệp chi phí.** Bỏ qua lặng lẽ thì tổng bị thiếu mà người xem không biết. Chỉ dòng không có ngày được bỏ, và trang ghi số dòng đó.

## Thêm thứ mới thì sửa ở đâu

| Muốn thêm | Làm |
|---|---|
| Quy tắc AWS trên dữ liệu đã đọc | Gọi `_finding(...)` trong hàm đọc tương ứng, `breaks=True` nếu hỏng thật. Thêm chữ `aws-rule:<mã>` ở cả hai ngôn ngữ |
| Loại tài nguyên AWS mới | Thêm vào `ACTIONS`, `PARTS`, `READERS`, `TYPES`; cập nhật chính sách trong `docs/AWS.md` (test sẽ nhắc) |
| Cảnh báo sớm mới | `apps/api/app/foresight.py` hoặc `apps/api/app/compare.py`; chữ `check:<mã>`, `check-fix:<mã>`, câu mô tả trong `apps/web/app/warnings/page.tsx` |
| Nguồn dữ liệu mới | Trả mã trạng thái, thêm một dòng trong `apps/api/app/coverage.py`; chữ `data:`, `lose:`, `why:` |
| Hệ thống trace khác | Thêm loại trong `TraceSource` và hàm đổi về danh sách span chung trong `apps/api/app/traces.py` |
| Công cụ hỏi đáp | `Toolbox.TOOLS` và hàm `_tên` trong `apps/api/app/chat.py`; chữ `tool:<tên>`. Phải lọc theo `self.scopes` |

**Quyết định về định danh cụm.** Yêu cầu phê duyệt gắn với `binding_hash` trong `clusters.py`: máy chủ, chứng chỉ, quyền, namespace và ngưỡng; không gồm tên hiển thị và địa chỉ Prometheus, vì hai thứ này đổi được ở trang Kết nối trong lúc đang kiểm định. `same_cluster` vẫn nhận hash kiểu cũ.

Mã không có chữ dịch sẽ hiện thô trên giao diện. Test chỉ bắt được một phần, nên hãy chụp màn hình bằng `scripts/dev/preview.sh`.

## Chưa kiểm chứng

Đừng ghi những mục này là đã chạy thật.

- Tài khoản AWS thật: cả ba cách đăng nhập để xem, và việc tạo tài nguyên. Test dùng AWS giả lập (moto), không kiểm quyền của `aiops-deployer`.
- Argo CD trên cụm nhiều node. Mới thử trên k3s một node.
- Thử kết nối với Slack, Teams, Splunk… thật. Test dùng máy chủ giả lập.
- Tempo và Jaeger thật. Test dùng máy chủ giả lập.
- Chất lượng phân tích của AI trên sự cố thật: khóa API hiện có báo hết số dư.
- Tỷ lệ báo nhầm của phần so sánh trên cụm thật. Mới đo bằng tải mô phỏng: bản không đổi gì bị báo ở khoảng 1% số lần; bản tốn CPU gấp 1,6 chỉ được phát hiện khoảng một nửa số lần, gấp 2 thì gần 90%.
- Độ đúng của xếp hạng thay đổi trên cụm thật.

## Nên làm tiếp

Điểm yếu hiện có, kèm bằng chứng và cách sửa: [WEAKNESSES.md](WEAKNESSES.md). Dưới đây là phần đo đạc và tính năng mới.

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
3. `scripts/dev/check.sh` khi đang làm, `scripts/dev/check.sh api pg web build docs chart` trước khi đưa vào `main`. Đổi giao diện thì thêm `scripts/dev/preview.sh up --built && scripts/dev/preview.sh test && scripts/dev/preview.sh down`: mở mọi trang và làm năm việc chính bằng trình duyệt thật.
4. Sửa giao diện thì chụp màn hình cả hai ngôn ngữ, cả điện thoại.
5. Cập nhật trang liên quan trong `docs/`. Ghi một mục vào cuối `dev-notes/PROGRESS-LOG.md`. Sửa bảng Hiện trạng ở đầu trang này, và phần quyết định hoặc việc tồn đọng nếu có đổi.
6. Phát hành và triển khai chỉ khi chủ dự án đồng ý.
