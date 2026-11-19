# AIOps Community — Linux, macOS và Docker

Bắt đầu với [Quickstart tiếng Việt](docs/QUICKSTART.md). Từ thư mục đã giải nén, chạy `make community-demo-up` và mở `http://localhost:3000`. Xem [ma trận hỗ trợ](docs/COMMUNITY-COMPATIBILITY.md) trước khi kết nối hạ tầng.

Kiểm tra SHA-256 của gói từ thư mục chứa file đã tải.

```bash
shasum -a 256 -c aiops-community-v0.1.0-rc.1.tar.gz.sha256
```

Dùng tên file có đúng phiên bản bạn tải. File JSON đi kèm ghi Git commit, phiên bản, checksum và trạng thái giấy phép. Gói candidate được dựng để nghiệm thu. Theo dõi giấy phép và phạm vi hỗ trợ ở bản phát hành chính thức.

Tài liệu Markdown bắt đầu từ [trang giới thiệu](docs/README.md). Để dựng site có tìm kiếm, cài phụ thuộc từ `docs-requirements.txt` vào một Python virtual environment và chạy `python -m mkdocs build --strict`.
