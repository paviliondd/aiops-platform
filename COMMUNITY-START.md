# Bắt đầu với gói mã nguồn AIOps

1. Kiểm tra SHA-256 từ thư mục chứa file đã tải. Thay tên theo phiên bản của bạn:

    ```bash
    shasum -a 256 -c aiops-community-v0.8.0.tar.gz.sha256
    ```

2. Giải nén, rồi chọn cách chạy:
    - [Cài vào cụm Kubernetes](docs/INSTALL.md) bằng `./install.sh` ([English](docs/INSTALL-EN.md)).
    - [Chạy thử bằng Docker](docs/QUICKSTART.md) bằng `make community-demo-up`, rồi mở `http://localhost:3000`.

File JSON đi kèm ghi commit, phiên bản và checksum của gói. Xem [phạm vi hỗ trợ](docs/COMPATIBILITY.md) trước khi dùng cho hệ thống thật.

Tài liệu bắt đầu từ [trang giới thiệu](docs/README.md). Để dựng thành trang web có tìm kiếm, cài `docs-requirements.txt` vào một môi trường ảo Python rồi chạy `python -m mkdocs build --strict`.
