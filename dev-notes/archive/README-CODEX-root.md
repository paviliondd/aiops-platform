> **Trạng thái mới nhất 07/11/2026:** xem [REPORT-GIAI-DOAN-1-2.md](docs/REPORT-GIAI-DOAN-1-2.md) và [hướng dẫn tiếp tục](docs/README-CODEX.md). Nội dung bên dưới là bàn giao GĐ1 cũ, không dùng làm trạng thái hiện tại.

# Mô tả toàn bộ dự án — dùng để triển khai tiếp trên Codex

Tài liệu này giúp bạn (hoặc Codex) nắm toàn bộ dự án mà không cần đọc lại hội thoại cũ. Quy tắc ngắn cho agent nằm ở `AGENTS.md` (Codex tự đọc file này ở thư mục gốc).

## 1. Dự án là gì

Nền tảng điều khiển hợp nhất gồm hai phân hệ:
1. **K8s AIOps**: phát hiện sự cố Pod, AI phân tích nguyên nhân gốc (RCA), đề xuất khắc phục, quản trị viên duyệt rồi mới thực thi; AI ghi nhớ phương án (Runbook Memory) cho sự cố tương tự.
2. **ChatOps IaC**: chat ngôn ngữ tự nhiên, chọn template theo cloud provider (AWS/Azure/GCP) xây theo least privilege, quét an toàn/chi phí, duyệt rồi mới `apply`.

Nguyên tắc cốt lõi: **mọi thao tác ghi phải được người có quyền duyệt**, AI chỉ đề xuất dưới dạng JSON có cấu trúc.

## 2. Hiện trạng

| Giai đoạn | Trạng thái |
|---|---|
| 1. Nền tảng & rào chắn (1.1–1.9) | Đã code và test (400 test đạt trên Postgres thật, 31/31 OPA). Chưa kiểm chứng trên Docker thật |
| 2. Kết nối K8s, RCA, chạy thật qua Sandbox | Chưa làm |
| 3+. Runbook Memory, ChatOps IaC, template cloud… | Chưa làm (xem `docs/CHECKLIST.md`) |

Báo cáo: `docs/REPORT-GIAI-DOAN-1.md`. Hướng dẫn chạy: `README.md`.

## 3. Kiến trúc

```
Trình duyệt ──OIDC PKCE──► Keycloak
    │ Bearer JWT
    ▼
 Next.js (3000) ──► FastAPI (8000) ──► OPA (8181, fail-closed)
                       │  │  └─► LLM Gateway ─► Anthropic / OpenAI (tùy chọn)
                       │  └─► Redis
                       ▼
                 Postgres 16 (audit_log, approvals, approval_votes, llm_usage)
 Sandbox Runner: docker run (không mạng / qua egress-proxy allowlist)
```

Dịch vụ docker-compose: postgres (pgvector), redis, temporal (+ui), vault (dev), keycloak 26, opa 1.0.0, api, web; egress-proxy (squid) ở profile `sandbox`.

## 4. Bản đồ mã nguồn

| Đường dẫn | Vai trò |
|---|---|
| `apps/api/app/main.py` | FastAPI, `/health`, `/ready` (Postgres, Redis, OPA), CORS, khởi tạo schema |
| `auth.py` | Xác thực JWT RS256 qua JWKS, kiểm iss/azp, `require_role` (ghi `authz.denied` vào audit) |
| `audit.py`, `db.py` | Audit hash chain SHA256 (trigger chặn UPDATE/DELETE/TRUNCATE), `SCHEMA_SQL` |
| `approvals.py` | Engine phê duyệt, gọi OPA lúc tạo và lúc execute |
| `policy.py` | Client OPA (`/v1/data/aiops/authz/decision`), lỗi = từ chối |
| `llm.py` | LLM Gateway: provider anthropic/openai, dự phòng, ngân sách ngày, lọc bí mật, log usage không kèm prompt |
| `routes_*.py`, `deps.py` | Các router (`secure`, `audit`, `approvals`, `tools`, `llm`) và dependency |
| `apps/web/` | Next.js 15: `/`, `/approvals`, `/audit`, `/tools`, `/llm`, `/callback`; `lib/auth.ts` (PKCE, `apiFetch`) |
| `packages/scrubber/` | Lọc bí mật (regex + entropy + k8s Secret) |
| `packages/actions-schema/` | Schema hành động, `build_argv`, hash chuẩn hóa, `actions.schema.json` |
| `packages/policies/` | `aiops.rego` + `aiops_test.rego` |
| `workers/sandbox-runner/` | Image, `aiops_sandbox/runner.py` (dựng lệnh docker an toàn), egress-proxy, `selftest.sh` |
| `deploy/keycloak/` | Realm demo (vai trò viewer/operator/approver/admin) |
| `docs/` | Checklist, báo cáo, ảnh giao diện |

## 5. Mô hình phân quyền

viewer < operator < approver < admin. Tạo yêu cầu: operator; duyệt và execute: approver; xem audit và `/api/llm/usage`: approver. Chi tiết endpoint ở `README.md` mục 6 và Swagger `/docs`.

## 6. Thiết lập môi trường để Codex làm việc

Codex chạy trong sandbox riêng, thường không có Docker. Cấu hình khuyến nghị:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r apps/api/requirements.txt
(cd apps/web && npm ci)
pytest -q                 # 353 đạt, các test Postgres tự bỏ qua
opa test packages/policies   # nếu có opa
```
Muốn chạy test Postgres: cài Postgres 16, tạo DB rỗng và `export TEST_DATABASE_URL=postgresql://user@localhost:5432/aiops_test`.

Việc cần Docker (build image, Keycloak thật, selftest sandbox) hãy tự chạy trên máy bạn.

## 7. Cách giao việc cho Codex

Mỗi lần một mục nhỏ trong `docs/CHECKLIST.md`. Mẫu prompt:

```
Đọc AGENTS.md và docs/README-CODEX.md. Làm mục <số mục> trong docs/CHECKLIST.md.
Ràng buộc: giữ nguyên các nguyên tắc P1–P10; không sửa test hiện có để cho qua.
Yêu cầu: viết test (dương và âm) trước hoặc cùng lúc, chạy pytest -q, cập nhật checklist.
Cuối cùng liệt kê những gì CHƯA kiểm chứng.
```

Thứ tự gợi ý cho Giai đoạn 2:
1. Xác nhận GĐ1 trên Docker thật (mục 8).
2. Kết nối cluster K8s chỉ đọc (kubeconfig/ServiceAccount quyền tối thiểu), thu thập sự kiện Pod.
3. Phát hiện sự cố → RCA qua LLM Gateway: dữ liệu đưa vào đã lọc bí mật và bọc là không tin cậy; đầu ra là JSON theo schema hành động.
4. Nối engine phê duyệt với Sandbox Runner để chạy thật hành động đã duyệt (mục 2.8), ghi audit.
5. Runbook Memory (pgvector): lưu sự cố + phương án đã duyệt, gợi ý khi gặp tình huống tương tự, vẫn phải qua duyệt.
6. ChatOps IaC: template Terraform least-privilege theo provider, quét checkov/infracost, plan → duyệt → apply.

## 8. Việc cần xác nhận trên máy có Docker

1. `cp .env.example .env && docker compose up --build`.
2. Đăng nhập thử từng tài khoản demo (`viewer1/viewer123`, `operator1/operator123`, `approver1|2/approver123`, `admin1/admin123`).
3. `make sandbox-image && make sandbox-selftest` (một số URL tải công cụ có thể cần chỉnh phiên bản).

## 9. Hạn chế đã biết

Audit không phát hiện cắt cụt cuối nếu thiếu neo ngoài; token ở `sessionStorage`; Keycloak/Vault dev mode; ngân sách LLM chưa nguyên tử; scrubber bỏ sót bí mật toàn hex hoặc viết trong câu; chưa có migration DB; image sandbox chưa có `tofu`/`trivy`.
