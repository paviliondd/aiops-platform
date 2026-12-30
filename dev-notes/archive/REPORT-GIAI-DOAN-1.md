# Báo cáo Giai đoạn 1 — Nền tảng & rào chắn cốt lõi

Ngày: 2026-10-31 · Phạm vi: mục 1.1–1.9 của `docs/CHECKLIST.md`, kèm giao diện web.

## 1. Kết luận

Cả 9 mục đã được code và kiểm thử. Phần lõi bảo mật (audit, scrubber, schema hành động, OPA, phê duyệt, LLM Gateway, dựng lệnh sandbox) được kiểm chứng bằng test tự động và chạy thật với API + Postgres + OPA. **Ba thứ chưa được kiểm chứng trên môi trường thật** vì máy phát triển không có Docker daemon: build image, đăng nhập Keycloak thật, và selftest sandbox. Bạn cần chạy các bước ở mục 5 trước khi coi GĐ1 là "xong hẳn".

## 2. Kết quả từng mục

| Mục | Nội dung | Kết quả | Mức kiểm chứng |
|---|---|---|---|
| 1.1 | Monorepo + docker-compose (Postgres/pgvector, Redis, Temporal, Vault, Keycloak, OPA, API, Web) | Xong | `docker compose config` hợp lệ; chưa `up` thật |
| 1.2 | SSO OIDC (Authorization Code + PKCE) + 4 vai trò, từ chối được ghi audit | Xong | Test với JWT ký bằng khóa giả + trình duyệt thật qua JWKS stub; **chưa thử với Keycloak thật** |
| 1.3 | Audit log append-only, hash chain SHA256, trigger chặn UPDATE/DELETE/TRUNCATE, `verify` | Xong | Test trên RAM và Postgres thật |
| 1.4 | Scrubber (regex + entropy + k8s Secret) | Xong | 101 test (37 mẫu dương, 17 mẫu âm) |
| 1.5 | Schema hành động (pydantic strict, `build_argv`, hash chuẩn hóa) | Xong | 49 test |
| 1.6 | OPA policy (mặc định từ chối, chặn xóa Namespace/PV…, fail-closed) | Xong | 31 test `opa test` |
| 1.7 | Engine phê duyệt (hash nội dung, TTL 10 phút, người tạo ≠ người duyệt, production cần 2 người, execute một lần, OPA lúc tạo và lúc execute) | Xong | Test hai backend + e2e |
| 1.8 | Sandbox Runner (Dockerfile, runner, egress-proxy, selftest) | Code xong | 72 test cho phần dựng lệnh; **image chưa build, selftest chưa chạy** |
| 1.9 | LLM Gateway (Anthropic/OpenAI, dự phòng, ngân sách ngày, lọc bí mật, ghi usage không kèm prompt) | Xong | Test bằng `httpx.MockTransport`; **chưa gọi LLM thật** |

Giao diện web: `/` (trạng thái, đăng nhập), `/approvals`, `/audit`, `/tools`, `/llm`. Ảnh chụp từ trình duyệt thật nằm ở `docs/images/` (`ui_approvals.png`, `ui_audit.png`, `ui_tools.png`, `ui_llm.png`).

![Approvals](images/ui_approvals.png)
![Audit](images/ui_audit.png)

## 3. Bằng chứng kiểm thử (lần chạy cuối)

| Lệnh | Kết quả |
|---|---|
| `pytest` với Postgres 16 thật | 400 passed, 14 skipped |
| `pytest` chỉ kho RAM | 353 passed, 61 skipped (phần Postgres tự bỏ qua) |
| `opa test packages/policies` | 31/31 PASS |
| `npm run build` (web) | Compile thành công; các route /, /approvals, /audit, /callback, /llm, /tools |
| E2E (API + Postgres + OPA thật, JWKS stub) | 34/34 bước đạt |
| Playwright (trình duyệt thật) | Kịch bản tạo → duyệt → execute đạt |

Các test "skipped" gồm bản Postgres khi không có `TEST_DATABASE_URL` và 1 test tích hợp sandbox cần `AIOPS_SANDBOX_INTEGRATION=1`.

## 4. Lỗi đã phát hiện và sửa trong quá trình làm

- Web báo "API không phản hồi": server component dùng `localhost:8000` trong container → thêm `API_INTERNAL_URL=http://api:8000`.
- Dockerfile API không copy `packages/` nên image sẽ lỗi import → đổi sang build context ở thư mục gốc.
- `__init__.py` của scrubber từng bị ghi đè bằng bản trùng lặp → khôi phục, test vẫn đạt.
- Test proxy dùng so khớp tiền tố làm `allow allowed_domains` khớp nhầm `allow all` → đổi sang so khớp chính xác.
- Giao diện: thông báo "đã execute" biến mất sau khi làm mới danh sách → giữ trạng thái riêng.
- Một tiến trình uvicorn cũ làm UI test nhận 401, khiến kết quả e2e trước đó đáng ngờ → dừng sạch, chạy lại toàn bộ bằng script khởi động chuẩn; e2e 34/34 sau khi chạy lại.
- Lần nén đầu tiên vô tình gồm cả thư mục chứa token của môi trường → đã xóa trước khi gửi và nén lại chỉ gồm thư mục dự án.

## 5. Việc bạn cần chạy trên máy có Docker

1. `cp .env.example .env && docker compose up --build` — xác nhận API và web build được.
2. Đăng nhập bằng từng tài khoản demo qua Keycloak thật; thử đăng xuất.
3. `make sandbox-image && make sandbox-selftest` — một số URL tải công cụ (kubectl, terraform, aws, gcloud, squid tag) **chưa kiểm tra được** từ môi trường phát triển; nếu build lỗi, thường chỉ cần chỉnh phiên bản. `checkov` và `azure-cli` trên Python 3.12 cũng chưa xác nhận.
4. (Tùy chọn) đặt `LLM_PROVIDERS` và thử trang LLM với khóa thật.

Redis, Temporal và Vault được khởi động trong compose nhưng GĐ1 chưa dùng (Redis chỉ có trong kiểm tra `/ready`).

## 6. Rủi ro và hạn chế

- **Audit:** hash chain không phát hiện việc cắt cụt phần cuối; cần neo ngoài (S3 Object Lock hoặc dịch vụ ký thời gian).
- **Token** lưu trong `sessionStorage` (dễ bị XSS); production nên dùng BFF với cookie HttpOnly.
- Keycloak và Vault chạy dev mode, mật khẩu demo công khai — **không dùng ngoài môi trường local**.
- Ngân sách LLM kiểm tra không nguyên tử khi nhiều request song song; có thể vượt trần nhẹ.
- Scrubber bỏ sót bí mật toàn hex và bí mật nằm trong câu văn thường.
- `execute` chỉ kiểm tra và trả `argv`, chưa chạy thật (mục 2.8).
- Schema DB tạo bằng `CREATE IF NOT EXISTS`, chưa có migration.
- Image sandbox chưa có `tofu`, `trivy`.
- Chưa có: RCA bằng AI, Runbook Memory, ChatOps IaC, template theo cloud provider — thuộc Giai đoạn 2+.

## 7. Bước tiếp theo (Giai đoạn 2)

Kết nối cluster K8s chỉ đọc, phát hiện sự cố Pod, RCA bằng LLM với đầu ra JSON theo schema, nối engine phê duyệt với Sandbox Runner để chạy thật, rồi Runbook Memory (pgvector). Trước đó nên hoàn tất mục 5 để nền tảng được xác nhận trên Docker thật.
