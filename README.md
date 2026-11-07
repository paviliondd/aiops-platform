> **Hướng dùng cá nhân:** đã thêm Kubernetes Explorer chỉ đọc tại `/explorer` và lệnh `make personal-up` để chỉ bật các service nền cần thiết cho đọc/phân tích. Xem [review Versus và roadmap cá nhân](docs/VERSUS-REVIEW-PERSONAL.md). Nếu đang chạy API/web trên host, tránh khởi động container khác cùng port.

> **Cập nhật 07/11/2026:** đã kiểm chứng GĐ1 trên Docker/Keycloak/sandbox thật và có GĐ2 MVP kết nối kind, đọc log/incident, preview, approval và scale/patch qua Temporal. **GĐ2 chưa nghiệm thu đầy đủ, chưa production-ready.** Xem [report mới](docs/REPORT-GIAI-DOAN-1-2.md), [hướng dẫn cluster](docs/CLUSTER-OPERATIONS.md) và [checklist](docs/CHECKLIST.md). Trang live: `/clusters`; `/workspace` là preview. Các phần bên dưới mô tả nền GĐ1 ban đầu; endpoint legacy execute vẫn chỉ xác thực argv.

# AIOps Kubernetes Troubleshooting & Multi-Cloud ChatOps Platform

Nền tảng điều khiển hợp nhất: AI phân tích sự cố Kubernetes và dựng hạ tầng multi-cloud qua chat, **mọi thao tác ghi đều phải được quản trị viên duyệt**.

> **Trạng thái: Giai đoạn 1 (Nền tảng & rào chắn cốt lõi) đã code xong 9/9 mục, kèm giao diện web.**
> Các tính năng AI (RCA, Runbook Memory, ChatOps IaC) thuộc Giai đoạn 2+ và **chưa làm**.
> Báo cáo chi tiết: [`docs/REPORT-GIAI-DOAN-1.md`](docs/REPORT-GIAI-DOAN-1.md) · Checklist: [`docs/CHECKLIST.md`](docs/CHECKLIST.md)

## 1. Chạy thử trong 3 phút

Cần: Docker Desktop (hoặc Docker Engine + Compose v2), ~6 GB RAM trống.

```bash
cp .env.example .env
docker compose up --build        # hoặc: make up
```

Đợi Keycloak khởi động (30–60 giây lần đầu), rồi mở:

| Dịch vụ | Địa chỉ | Ghi chú |
|---|---|---|
| Giao diện web | http://localhost:3000 | Bấm "Đăng nhập" |
| API (Swagger) | http://localhost:8000/docs | |
| Keycloak | http://localhost:8080 | admin / `admin_dev_only` |
| OPA | http://localhost:8181 | |
| Temporal UI | http://localhost:8081 | chưa dùng ở GĐ1 |
| Vault (dev) | http://localhost:8200 | chưa dùng ở GĐ1 |

### Tài khoản demo (chỉ dùng DEV)

| Người dùng | Vai trò | Mật khẩu |
|---|---|---|
| `viewer1` | viewer (chỉ xem) | `viewer123` |
| `operator1` | operator (tạo yêu cầu) | `operator123` |
| `approver1`, `approver2` | approver (duyệt) | `approver123` |
| `admin1` | admin (toàn quyền) | `admin123` |

Vai trò xếp hạng: viewer < operator < approver < admin.

### Kịch bản demo

1. Đăng nhập `operator1` → **Phê duyệt** → tạo yêu cầu `restart_deployment` (namespace `shop`, deployment `web`).
2. Đăng xuất, đăng nhập `approver1` → **Approve**. Người tạo **không** được tự duyệt.
3. Bấm **Execute** (vai approver) → API trả về `argv` đã kiểm tra (`kubectl -n shop rollout restart deployment/web`). Chạy lần 2 bị từ chối (dùng một lần).
4. Thử namespace `production`: cần **2 người duyệt khác nhau**.
5. Thử xóa Namespace → OPA chặn ngay khi tạo yêu cầu.
6. Trang **Audit**: xem chuỗi hash và bấm xác minh toàn vẹn.
7. Trang **Công cụ**: dán chuỗi có khóa AWS/token để xem bộ lọc bí mật che.

## 2. Kiến trúc

```
Trình duyệt ──OIDC PKCE──► Keycloak
    │ Bearer JWT
    ▼
 Next.js (web:3000) ──► FastAPI (api:8000) ──► OPA (policy, fail-closed)
                           │   │   │
                           │   │   └─► LLM Gateway ──► Anthropic / OpenAI (tùy chọn)
                           │   └─► Redis
                           ▼
                     Postgres 16 (audit_log hash-chain, approvals, llm_usage)

 Sandbox Runner (docker run, không mạng / qua egress-proxy allowlist)  ◄── dựng argv từ action đã duyệt
```

## 3. Cấu trúc thư mục

```
apps/api/                FastAPI: auth, audit, approvals, policy, llm, routes
apps/web/                Next.js 15: /, /approvals, /audit, /tools, /llm
packages/scrubber/       Bộ lọc bí mật (regex + entropy + k8s Secret)
packages/actions-schema/ Schema hành động (pydantic strict, build_argv, hash)
packages/policies/       OPA rego + test
workers/sandbox-runner/  Image sandbox, runner dựng lệnh docker, egress-proxy
deploy/keycloak/         Realm demo
docs/                    Checklist, báo cáo, ảnh chụp giao diện
```

## 4. Biến môi trường chính (`.env`)

| Biến | Ý nghĩa |
|---|---|
| `POSTGRES_USER/PASSWORD/DB` | Mặc định `aiops` / `aiops_dev_only` / `aiops` |
| `KEYCLOAK_ADMIN(_PASSWORD)` | Tài khoản admin Keycloak (dev) |
| `VAULT_DEV_TOKEN` | Token Vault dev |
| `LLM_PROVIDERS` | JSON mảng nhà cung cấp; `[]` = tắt LLM |
| `LLM_DAILY_BUDGET_USD` | Trần chi phí LLM mỗi ngày (mặc định 5) |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | Khóa API, chỉ đọc từ môi trường |

### Bật LLM Gateway

Tên model đặt trong cấu hình, không viết cứng trong code. Ví dụ một nhà cung cấp (`provider` là `anthropic` hoặc `openai`; thêm nhiều phần tử để làm dự phòng):

```
LLM_PROVIDERS='[{"provider":"anthropic","model":"<tên-model-bạn-chọn>","api_key_env":"ANTHROPIC_API_KEY","input_usd_per_mtok":3,"output_usd_per_mtok":15}]'
```

Sau đó vào trang **LLM** để thử. Prompt và kết quả đều được lọc bí mật; log chỉ lưu token/chi phí, không lưu nội dung.

## 5. Sandbox Runner

```bash
make sandbox-image        # build image (lần đầu lâu, tải nhiều công cụ)
make sandbox-proxy        # bật egress-proxy (tùy chọn)
make sandbox-selftest     # kiểm tra trên Docker thật
```

Container chạy với `--rm --read-only --cap-drop ALL --no-new-privileges`, user 10001, giới hạn tài nguyên, chỉ cho phép: kubectl, terraform, aws, az, gcloud, checkov, infracost. Biến môi trường truyền theo tên, không chứa giá trị bí mật trong argv.

## 6. API chính

| Phương thức | Đường dẫn | Quyền tối thiểu |
|---|---|---|
| GET | `/health`, `/ready` | công khai |
| GET | `/api/me` | đăng nhập |
| POST/GET | `/api/approvals` | operator tạo / viewer xem |
| POST | `/api/approvals/{id}/approve` | approver |
| POST | `/api/approvals/{id}/reject` | operator (người tạo có thể hủy) — quy tắc chi tiết trong engine |
| POST | `/api/approvals/{id}/execute` | approver (phải đã được duyệt đủ) |
| GET | `/api/audit`, `/api/audit/verify` | approver |
| POST | `/api/tools/scrub` | viewer |
| GET | `/api/llm/status` | viewer |
| GET | `/api/llm/usage` | approver |
| POST | `/api/llm/complete` | operator |

Chi tiết đầy đủ ở Swagger `/docs`.

## 7. Chạy test

```bash
make test         # nhanh, kho lưu trữ trong RAM
make test-db      # đầy đủ trên Postgres thật (dùng container compose)
make opa-test     # test chính sách OPA
```

Hoặc thủ công: `pip install -r apps/api/requirements.txt && pytest -q` (đặt `TEST_DATABASE_URL` để chạy thêm bản Postgres).

## 8. Thiết kế bảo mật ↔ nguyên tắc P1–P10

| Nguyên tắc | Hiện thực ở GĐ1 |
|---|---|
| P1 Mọi ghi đều cần Approve | Engine phê duyệt, TTL 10 phút, người tạo ≠ người duyệt, production cần 2 người |
| P2 Duyệt gắn nội dung | Approval lưu sha256 của action chuẩn hóa; execute dùng một lần |
| P3 AI không xuất shell | Chỉ nhận JSON theo schema strict; `build_argv` trả list, không qua shell |
| P4 Log là dữ liệu không tin cậy | Scrubber áp dụng cho đầu vào/ra LLM |
| P5 Sandbox tạm thời | Sandbox Runner (xem mục 5) |
| P6 Least privilege | Vai trò OIDC + OPA mặc định từ chối |
| P7 Không lộ bí mật | Scrubber; khóa chỉ qua biến môi trường |
| P8 Audit mọi thứ | Bảng append-only, hash chain, trigger chặn UPDATE/DELETE/TRUNCATE |
| P9 Tên model trong config | `LLM_PROVIDERS` |
| P10 Test cho guardrail | Xem báo cáo (số test) |

## 9. Hạn chế đã biết

- **Chưa kiểm chứng trên môi trường thật:** build image Docker (API, sandbox), đăng nhập Keycloak thật (import realm, PKCE, logout), `sandbox-selftest`. Môi trường phát triển không có Docker daemon; đã kiểm tra bằng stub JWKS + Postgres + OPA thật + trình duyệt thật. Chi tiết trong báo cáo.
- Cắt cụt cuối audit log không phát hiện được chỉ bằng hash chain; cần neo ngoài (ví dụ S3 Object Lock).
- Token lưu `sessionStorage`; Keycloak/Vault chạy dev mode, mật khẩu demo.
- Kiểm tra ngân sách LLM chưa nguyên tử khi nhiều request đồng thời.
- Scrubber có thể bỏ sót bí mật toàn hex hoặc bí mật viết trong câu văn.
- `execute` hiện chỉ kiểm tra và trả argv; chạy thật là mục 2.8.
- Schema DB tạo bằng `CREATE IF NOT EXISTS`, chưa có migration.
- Image sandbox chưa có `tofu`/`trivy`.

## 10. Xử lý sự cố

- **`docker-credential-desktop: executable file not found`**: xóa dòng `"credsStore"` trong `~/.docker/config.json`, hoặc thêm `/Applications/Docker.app/Contents/Resources/bin` vào PATH.
- **Web báo "API không phản hồi"**: đợi API khởi động; kiểm tra `docker compose logs api`.
- **Đăng nhập lỗi / 401**: Keycloak cần 30–60 giây; kiểm tra http://localhost:8080/realms/aiops.
- **Apple Silicon**: nếu image nào thiếu bản arm64, thêm `platform: linux/amd64` cho service đó.
- **Xóa sạch dữ liệu**: `docker compose down -v`.

## 11. Bước tiếp theo — Giai đoạn 2

Kết nối cluster K8s (chỉ đọc), phát hiện sự cố, RCA bằng LLM với đầu ra JSON, Runbook Memory, chạy thật action đã duyệt qua Sandbox. Xem `docs/CHECKLIST.md`.
