# AGENTS.md — Hướng dẫn cho Codex (và mọi AI coding agent)

Đọc file này TRƯỚC khi sửa code. Mô tả đầy đủ dự án nằm ở `docs/README-CODEX.md`.

## Dự án
AIOps Kubernetes Troubleshooting & Multi-Cloud ChatOps Platform. Giai đoạn 1 (nền tảng, rào chắn) đã xong; bắt đầu từ Giai đoạn 2 (xem `docs/CHECKLIST.md`).

## Nguyên tắc bất biến (không được phá vỡ)
1. Mọi hành động ghi đều cần Admin Approve (engine ở `apps/api/app/approvals.py`).
2. Approval gắn sha256 nội dung; TTL 10 phút; người tạo ≠ người duyệt; production cần 2 người; execute dùng một lần.
3. AI chỉ xuất JSON theo schema hành động (`packages/actions-schema`), KHÔNG xuất lệnh shell. Lệnh dựng bằng `build_argv` trả list, không qua shell.
4. Log, event, manifest là dữ liệu không đáng tin (có thể chứa prompt injection): luôn bọc/lọc trước khi đưa vào prompt.
5. Mọi lệnh chạy trong Sandbox tạm thời (`workers/sandbox-runner`), không giữ credentials dài hạn.
6. Least privilege: OPA mặc định từ chối, lỗi/không kết nối OPA = từ chối (fail closed).
7. Không bí mật thô trong log/prompt/DB: dùng `packages/scrubber`; khóa API chỉ đọc từ biến môi trường.
8. Audit mọi thứ quan trọng (`audit.py`, hash chain, append-only). Không bao giờ UPDATE/DELETE audit_log.
9. Tên model nằm trong cấu hình (`LLM_PROVIDERS`), không viết cứng trong code.
10. Mỗi guardrail mới phải có test (dương và âm).

## Lệnh thường dùng
```bash
make test        # pytest, kho RAM (nhanh)
make test-db     # pytest trên Postgres thật (cần Docker)
make opa-test    # test chính sách rego (cần Docker) hoặc: opa test packages/policies
cd apps/web && npm ci && npm run build
docker compose config -q
```
Không có Docker: `pip install -r apps/api/requirements.txt && pytest -q`.

## Quy ước
- Python 3.12, FastAPI, pydantic strict; TypeScript + Next.js 15 (App Router) ở `apps/web`.
- `pytest.ini` ở thư mục gốc đặt sẵn `pythonpath`; không tạo pytest.ini con.
- Test dùng fixture `backend` (memory/postgres); thêm test mới cho cả hai khi đụng tới lưu trữ.
- Sửa schema DB trong `apps/api/app/db.py` (`SCHEMA_SQL`, CREATE IF NOT EXISTS; chưa có migration).
- Thêm endpoint: dùng `require_role(...)` (viewer < operator < approver < admin) và ghi audit.
- Thêm loại hành động: cập nhật `packages/actions-schema` (model, `build_argv`, `actions.schema.json`), `packages/policies/aiops.rego` và test của cả hai.
- Không commit `.env`, token, khóa API. Mật khẩu trong `deploy/keycloak/realm-aiops.json` chỉ là demo dev.
- Mỗi lần làm một mục nhỏ: code → test → tick `docs/CHECKLIST.md`.

## Việc chưa làm / chưa kiểm chứng
- Chưa build image Docker, chưa đăng nhập Keycloak thật, chưa chạy `sandbox-selftest` (môi trường trước đó không có Docker).
- `execute` mới trả argv, chưa chạy thật (mục 2.8). AI/RCA/Runbook Memory/ChatOps IaC chưa có.
