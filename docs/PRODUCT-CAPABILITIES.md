# Phát triển tính năng theo dashboard tham chiếu

Cập nhật 08/11/2026 theo yêu cầu chủ dự án: phát triển chức năng tương tự ảnh dashboard được cung cấp, không cần sao chép giao diện. Đây là mở rộng phạm vi sản phẩm từ Kubernetes cá nhân sang cloud operations/FinOps tùy chọn; không thay điều kiện nghiệm thu GĐ2–3 đang còn thiếu. Không nhập source, logo hoặc số liệu của sản phẩm tham chiếu vào AIOps.

## 1. Những gì có thể biết từ ảnh

Ảnh thể hiện các nhóm Respond (Now/Incidents/Chat), Kubernetes, AWS (Overview/Map/Resources/Applications/Issues/Changes/Security/FinOps/Settings), Agent Learning (Overview/Services), AI (Decisions/Analyses) và Enterprise. Trang FinOps có bộ lọc period/compare/account/region/team, Summary/Details, Export, Ask AI; total cost/delta/forecast/budget; waterfall chi phí, service/owner/reason/status; spend breakdown và savings guides.

Ảnh không chứng minh các nhóm phía sidebar đã có backend, dữ liệu realtime, khả năng tự sửa, chất lượng AI hay cơ chế phân quyền nào. Các chức năng suy ra ở dưới là thiết kế đề xuất cho AIOps, không phải khẳng định về sản phẩm trong ảnh.

## 2. Ma trận chức năng

| Nhóm | Chức năng đích | Nền AIOps hiện có / phần cần phát triển |
|---|---|---|
| Now | Tổng quan theo cluster/namespace, workload cần chú ý, incident và đường điều tra | **Lát cắt đầu đã code** `/now`, đọc API thật, partial/unknown rõ ràng, export snapshot metadata; không giả metrics hoặc dùng preview data |
| Incidents | Search/timeline/evidence/RCA, owner/revision, acknowledge/resolved | History/evidence/RCA/post-mortem đã có; lifecycle ghi tay và SLO/MTTR đầy đủ còn thiếu |
| Chat / Ask AI | Điều tra chỉ đọc, dẫn evidence, theo scope hiện chọn | Chưa có chat investigation; cần allowlist tools, budget/call caps và provider key/eval |
| Kubernetes | Inventory, ownership map, logs, revisions, requests/limits, thay đổi có duyệt | Explorer/typed hot-fix/GitOps/rollback đã có giới hạn; chưa traffic topology hoặc full audit changes |
| AWS Overview/Resources | Inventory nhiều account/region, trạng thái nguồn, search/tags | Chưa có connector AWS runtime; bắt đầu read-only, identity ngắn hạn và account ACL |
| Map/Applications | Quan hệ cloud resource và ánh xạ app/team | Cần resource IDs, quan hệ có nguồn bằng chứng, tag ownership; không suy luận quan hệ chỉ từ tên |
| Issues/Changes | Issues từ detector, lịch sử thay đổi, liên kết incident | Cần ingest/index có bounds/retention; correlation không tự chứng minh nguyên nhân |
| Security | Findings có severity/source/last observed và hướng xử lý | Chưa có nguồn cloud findings; không hiển thị security score giả hoặc tự cấp quyền sửa |
| FinOps | Chi phí, delta, breakdown, forecast, budget, cost drivers, savings guides | Chưa có nguồn chi phí/usage AWS; thiết kế dữ liệu và các gate bên dưới |
| Agent Learning | Pattern catalog, training/shadow/detect, feedback theo service | Runbook Memory đã có approval/feedback; chưa phải model tự huấn luyện hoặc novelty detector |
| Decisions/Analyses | Lịch sử đề xuất, evidence/model/config/version, kết quả sau duyệt | Approval/audit/execution/RCA là nền; cần projection hợp nhất và dashboard chất lượng |
| Settings | Connector coverage/credential expiry/source errors/model budgets/notification status | Registry và status có phần hiện hữu; secrets chỉ phía server, không trả browser |
| Enterprise | RBAC, team/account scope, audit/export/policies | OIDC/RBAC/namespace ACL hiện có; không tự thêm billing/multi-tenant nếu chưa chốt nhu cầu |

## 3. FinOps: chức năng và dữ liệu bắt buộc

1. **Phạm vi và độ mới:** account/region/team, kỳ hiện tại/kỳ so sánh, currency, cost basis, collected_at và source window. Không gộp tiền tệ/basis khác nhau thành một tổng. Thiếu quyền hoặc nguồn lỗi là unknown, không phải 0 USD.
2. **Summary/Details:** tổng chi phí thật, delta tuyệt đối/phần trăm (kỳ trước bằng 0 thì tỷ lệ không xác định), bảng theo ngày/service/account/team. Export chỉ dữ liệu đã được account ACL cho phép, ghi rõ scope và độ đầy đủ.
3. **Cost drivers/waterfall:** các nhóm thay đổi phải cộng khớp delta tổng. Phần chưa phân bổ tách riêng, không gán owner hoặc lý do giả. Link từ driver tới resource/change evidence. “Có thay đổi gần đó” không đủ kết luận là nguyên nhân tăng chi phí.
4. **Forecast/budget:** phân biệt forecast với hóa đơn thật; nêu cách tính, cửa sổ mẫu, độ bất định và điều kiện không đủ dữ liệu. Lưu/sửa budget là hành động ghi cần approval có schema riêng, không giấu vào endpoint đọc.
5. **Savings guides:** mỗi đề xuất có resource/account, usage baseline, giả định đơn giá/thời điểm, estimated monthly savings, confidence, rủi ro, điều kiện kiểm tra và rollback. Không dùng nhãn “no risk” chỉ vì giảm được tiền. Không tự terminate/resize/mua commitment.
6. **Ask AI:** chỉ giải thích từ dataset đã lọc quyền, dẫn evidence và assumptions; khi chưa có source thì trả thiếu dữ liệu. Không tự bịa cost driver hoặc coi estimate là khoản tiết kiệm đã đạt.

Connector cloud chỉ bật sau khi có account/role/source do chủ tài khoản cấp. Không lấy credential từ VPS root hoặc browser session làm cloud identity. Thiết kế IAM cụ thể phải review theo nguồn/API thật trước khi cấu hình; không dùng wildcard vì tiện.

## 4. Lộ trình triển khai

### R1 — Bàn điều hành thật

`/now`: chọn scope, đọc workload inventory + incident history/counts từ API hiện tại, phân biệt partial/unknown với dữ liệu rỗng; link investigation/GitOps/runbook/approval/alerts; Export snapshot metadata, không evidence/log/credentials. Filter đổi phải xóa snapshot cũ và không cho response đến chậm gắn sang scope mới. Tiêu chí: build, browser desktop/mobile, không thực thi mutation hoặc gọi LLM.

### R2 — AWS read-only và FinOps cơ bản

Xây registry cloud account/role/region + ACL; reader identity ngắn hạn, nguồn inventory/chi phí có giới hạn truy vấn; normalized cost store có lineage/retention. Làm Overview/Resources/FinOps summary + details + export trước. Cần account/role thật để kiểm chứng; thiếu credential vẫn phải test adapters/negative cases nhưng không ghi live acceptance.

### R3 — Giải thích thay đổi, ownership và savings

Tag-to-team/app mapping có approval, history/change evidence, waterfall reconcile, findings và cost anomalies. Savings ban đầu chỉ là guide được con người xem xét. Mọi cloud write bổ sung phải có typed schema, OPA, approval hash/TTL/maker-checker/production votes, drift check, sandbox và audit.

### R4 — Investigation chat và learning

Read-only chat dùng evidence refs và tool/call/token budgets; Decisions/Analyses phản ánh kết quả thật. Sau baseline/eval mới bật pattern shadow/detect. Runbook suggestions vẫn cần preview/approval mới, không đổi thành tự chạy từ việc “đã học”.

### R5 — Vận hành mở rộng

On-call acknowledgement/escalation và voice theo provider/đích nhận/consent được chọn, coverage/SLO, retention/backup, access review và optional team/account administration. Không biến một kênh Telegram sent thành chứng cứ paging/ack đã đạt.

Các nhánh này không được che các thiếu sót GĐ2/GĐ3 hiện ghi trong REPORT-PHASE2-3.md. Không tuyên bố đã có AWS/FinOps/chat chỉ vì sidebar hoặc mockup xuất hiện.

## 5. Cầu nối FinOps chưa cần cloud credentials

`/finops` có chế độ CSV **cục bộ**: file do người dùng chủ động chọn được đọc trong browser memory, không POST file lên API/LLM, không lưu DB/localStorage. Header cố định `date,account,region,service,team,amount,currency`, UTF-8, một record mỗi dòng; tối đa 2 MB và 10.000 record. Chấp nhận quoted comma/escaped quotes, không hỗ trợ multiline fields; cần normalize trước nếu export nguồn có schema khác. Không tự nhận đây là AWS connector.

Chức năng có thật: chọn tháng/kỳ so sánh/currency/account/region/team; totals/delta/percentage, waterfall theo service (10 driver + phần còn lại, cộng khớp delta), service spend, phân bổ account/team và export aggregate JSON. Amount dùng integer millionths, có credits/refunds âm và kiểm safe-integer overflow; không cộng bằng floating point money. Currency/basis không được gộp; basis/completeness và dòng trùng vẫn cần người cung cấp file xác minh. Kỳ thiếu record → unknown, baseline bằng 0/âm → percentage không xác định, không giả tăng chi phí từ 0.

Forecast/savings hiển thị chưa đủ dữ liệu, không bịa estimate/risk. Export chỉ aggregate được chọn, không đính kèm raw CSV. Các nhu cầu account ACL phía server/role ngắn hạn/usage/change evidence vẫn thuộc connector AWS ở R2–R3. Không có mutate resource, lưu budget hoặc tự approve từ module CSV.

Validation dùng fixture ghi rõ QA-* (không phải hóa đơn AWS). Fixture không auto-load trong sản phẩm; kiểm thử qua file picker, các filter và JSON download. Test monetary arithmetic/reconciliation, malformed input/bounds, currency isolation, missing data và auth regression; browser/live bằng chứng ghi riêng sau rollout.

## Checkpoint VPS và AWS — 09/11/2026

Web `d827447` đã rollout riêng trên VPS, API/collector tiếp tục `5036269`. Now: browser đăng nhập, đọc một workload/một incident trong namespace demo, export không chứa evidence và đổi scope xóa snapshot cũ. FinOps: fixture QA sáu dòng, USD 145 so với 120, waterfall +25; lọc QA-A ra 140/+20; VND thiếu kỳ trước trả unknown; team breakdown và export aggregate đạt. CSV kiểm thử không phải bill AWS. 21 frontend tests và Web build 17 routes đạt. Desktop đã kiểm; lần đo viewport hẹp không xác nhận 390px nên chưa nghiệm thu mobile ở kích thước đó.

Lát cắt R2 trong source: registry AWS Billing View và hợp đồng truy vấn/chuẩn hóa Cost Explorer, 27 ca kiểm thử mục tiêu. Chưa triển khai transport hoặc rollout backend AWS. Xem [chuẩn bị AWS FinOps](CONNECT-AWS-FINOPS.md).

## R2 AWS FinOps — 09/11/2026

Source đã có STS workload identity và Cost Explorer read transport, snapshot Postgres, quota theo ngày UTC, API Viewer/Admin và giao diện AWS Billing View. Flag mặc định tắt. Kiểm thử dùng mock STS/CE và Postgres thật, nghiệm thu AWS account và inventory vẫn mở. Xem [hướng dẫn sử dụng](USER-GUIDE.md) và [cấu hình AWS](CONNECT-AWS-FINOPS.md).
