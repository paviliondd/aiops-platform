# Đánh phiên bản và phát hành

Dự án dùng **SemVer** cho số phiên bản, **Conventional Commits** cho nội dung commit, và **[release-please](https://github.com/googleapis/release-please)** để tự tăng số, viết CHANGELOG, tạo tag và GitHub Release. Cả ba đều miễn phí.

## Số phiên bản

`vMAJOR.MINOR.PATCH`, ví dụ `v0.5.0`.

| Commit bắt đầu bằng | Ví dụ | Từ 0.5.0 lên |
|---|---|---|
| `fix:` | `fix: Telegram retries after a timeout` | 0.5.1 |
| `feat:` | `feat: phone calls for on-call` | 0.6.0 |
| `feat!:` hoặc có dòng `BREAKING CHANGE:` | `feat!: remove the old webhook path` | 0.6.0 khi còn 0.x, từ 1.0 là tăng MAJOR |
| `docs:`, `chore:`, `ci:`, `test:`, `refactor:` | `docs: fix the install guide` | không phát hành |

Phiên bản `1.0.0` là quyết định của bạn, khi cam kết không đổi API và cấu hình đột ngột. Đặt bằng cách thêm dòng `Release-As: 1.0.0` vào cuối một commit.

## Quy trình

```text
nhánh tính năng → pull request → merge vào main
                                   ↓ tự động
                 PR "chore(main): release 0.6.0" (số mới + CHANGELOG), tự cập nhật sau mỗi lần merge
                                   ↓ bạn merge khi muốn phát hành
                 tag v0.6.0 + GitHub Release + image amd64/arm64 trên GHCR
```

Khi merge pull request bằng **Squash**, tiêu đề pull request trở thành commit, nên hãy viết tiêu đề theo bảng trên.

## Chuẩn bị một lần

1. GitHub → Settings → Actions → General → bật **Allow GitHub Actions to create and approve pull requests**.
2. Merge nhánh hiện tại vào `main`, rồi tạo tag đầu tiên để có mốc:

```bash
git switch main && git pull && git tag -a v0.5.0 -m "v0.5.0" && git push origin v0.5.0
```

Từ đó không cần tạo tag bằng tay.

PR phát hành do GitHub Actions mở nên CI không tự chạy trên nó. Nếu nhánh `main` bắt buộc CI, hãy đóng rồi mở lại PR đó để CI chạy.

## Khi image của một phiên bản bị thiếu

Nếu bước tạo image lỗi hoặc quá giờ, không cần tạo tag mới. Vào **Actions → Release → Run workflow**, nhập tag, ví dụ `v0.5.0`. Image được build lại từ đúng tag đó. Lần đầu tiên, kiểm tra cả hai package `aiops-api` và `aiops-web` đã để **Public** để cụm tải được mà không cần đăng nhập.

## Những chỗ ghi phiên bản

`install.sh`, `apps/api/app/version.py`, `deploy/helm/aiops/Chart.yaml`, `apps/web/package.json`, `apps/web/package-lock.json`. release-please sửa tất cả; test `test_versions.py` báo lỗi nếu có chỗ lệch. Phiên bản đang chạy hiện ở cuối menu và ở `GET /api/version`.

## Cài và quay lại một phiên bản

```bash
git fetch --tags && git checkout v0.5.0 && ./install.sh
```

Quay lại bản trước: checkout tag cũ rồi chạy lại. Trước đó hãy chạy `./install.sh backup`, vì các bảng mới trong database không tự gỡ; bản cũ bỏ qua chúng.

## Vì sao không chọn công cụ khác

| Công cụ | Khi nào hợp hơn |
|---|---|
| semantic-release | Muốn phát hành ngay sau mỗi lần merge, không cần người bấm |
| Changesets | Kho có nhiều package npm phát hành riêng |
| GoReleaser | Dự án Go phát hành tệp chạy |
| Tag bằng tay | Dự án nhỏ, rất ít phát hành |
