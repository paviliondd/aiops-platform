# AGENTS.md: hướng dẫn cho AI coding agent

File này được nạp vào mọi yêu cầu nên phải ngắn (tối đa 6.000 ký tự, có test). Quy trình dài nằm trong `.claude/skills`, chỉ nạp khi cần.

## Dự án
Nền tảng AIOps cho Kubernetes: phát hiện sự cố, phân tích nguyên nhân có bằng chứng, đề xuất hành động chờ người duyệt, sinh Terraform từ mô tả. FastAPI (Python 3.12), Next.js 15, Postgres 16 + pgvector, OPA, Helm. Giao diện có tiếng Việt và tiếng Anh.

## Nguyên tắc không được phá vỡ
1. Mọi hành động ghi cần Admin duyệt (`apps/api/app/approvals.py`).
2. Lượt duyệt gắn sha256 nội dung, hết hạn sau 10 phút, người tạo khác người duyệt, production cần 2 người, chỉ thực thi một lần.
3. AI chỉ xuất JSON theo `packages/actions-schema`, không xuất lệnh shell. `build_argv` trả về danh sách tham số, không qua shell.
4. Log, event, manifest là dữ liệu không tin cậy: lọc và bọc trước khi đưa vào prompt.
5. Lệnh chạy trong sandbox tạm thời (`workers/sandbox-runner`), không giữ thông tin đăng nhập dài hạn.
6. Quyền tối thiểu. OPA lỗi hoặc không kết nối được nghĩa là từ chối.
7. Không để bí mật thô trong log, prompt, DB: dùng `packages/scrubber`. Khóa đọc từ biến môi trường, hoặc nhập ở trang Kết nối: mã hóa bằng `secretbox.py`, API không bao giờ trả lại.
8. Ghi audit mọi việc quan trọng. Không bao giờ UPDATE hay DELETE `audit_log`.
9. Tên model nằm trong `LLM_PROVIDERS`, không viết cứng.
10. Mỗi rào chắn mới có test chiều đúng và chiều sai.

## Kiểm tra
```bash
scripts/dev/check.sh            # chỉ phần liên quan tới thay đổi
scripts/dev/check.sh all        # tất cả, trước khi đưa vào main
scripts/dev/check.sh api -- -k lesson
scripts/dev/preview.sh up && scripts/dev/preview.sh test   # khi đổi giao diện: trình duyệt thật, xong thì preview.sh down
```
Các phần `api pg web build docs chart` chạy song song trong container và chỉ in lỗi. Log đầy đủ ở `.local/check`; tìm trong đó bằng `grep`, đừng in cả file. Máy này không có pytest hay Node, đừng cài thêm.

## Tìm ở đâu
| Việc | Nơi |
|---|---|
| API theo chủ đề | `apps/api/app/routes_*.py`, quyền ở `deps.py` |
| Bảng và migration | `apps/api/app/db.py` (chỉ thêm migration mới, không sửa cái cũ) |
| Phát hiện, phân tích, học | `watcher.py`, `incidents.py`, `experience.py` cùng thư mục |
| Gọi AI và ngân sách | `llm.py`, `prompting.py` cùng thư mục |
| Trang web | `apps/web/app/<trang>/page.tsx`, dùng chung ở `apps/web/app/shared.tsx` |
| Chữ giao diện | `apps/web/lib/vi.ts` và `apps/web/lib/en.ts`, luôn sửa cả hai |
| Phần mới nhất, quyết định đã chốt, việc nên làm tiếp | `dev-notes/HANDOVER-AI.md` (đọc trước khi thêm tính năng) |
| Đọc được gì, chưa đọc được gì | `coverage.py`; AWS ở `aws_watch.py`, trace ở `traces.py` cùng thư mục |
| Triển khai | `deploy/helm/aiops`, VPS ở `scripts/render_minikube.py` |

## Tiết kiệm token
- `grep -n` trước, rồi đọc đúng đoạn bằng `sed -n`. Không in cả file trên 300 dòng.
- Không đọc trọn: `dev-notes/PROGRESS-LOG.md`, `dev-notes/CHECKLIST.md`, `apps/web/lib/vi.ts`, `apps/web/package-lock.json`, `apps/api/app/iac_blocks`, `dev-notes/archive`.
- Lệnh in nhiều: ghi ra file trong `.local`, chỉ in phần cần.
- Gộp các lần đọc độc lập vào một lượt. Không đọc lại file vừa sửa.
- Đổi sang việc không liên quan thì mở phiên mới. Xem token đã dùng: `scripts/dev/tokens.py`.

## Quy ước
- Commit theo Conventional Commits. release-please tự tăng phiên bản, không tự gắn tag.
- Endpoint mới: `require_role(...)`, ghi audit khi thay đổi dữ liệu, test cả hai kho qua fixture `backend`.
- `docs/` là tài liệu chính thức cho người dùng: chỉ viết về AIOps, không so sánh sản phẩm khác, không ghi chú nội bộ. Ghi chú phát triển để ở `dev-notes/`.
- Repo này công khai: không commit `.env`, token, mật khẩu, địa chỉ email.
- Không tắt đăng nhập SSH bằng mật khẩu trên VPS. Lệnh `kubectl` luôn có `--context`.

## Compact instructions
Khi tóm tắt phiên, giữ: yêu cầu nguyên văn của người dùng, quyết định đã chốt, file đã sửa, trạng thái git và VPS, lỗi còn lại, việc chưa kiểm tra. Bỏ nội dung file, log và kết quả lệnh đã xử lý xong.
