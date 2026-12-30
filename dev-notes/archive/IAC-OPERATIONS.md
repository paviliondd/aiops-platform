# Terraform, Audit và nghiệm thu Giai đoạn 4–7

AIOps có catalog mạng riêng cho AWS, Azure và Google Cloud. Phiên bản hiện tại xuất mã nguồn để người vận hành kiểm tra. Luồng cloud apply, phát hành template và ngân sách chưa sẵn sàng để vận hành.

Endpoint tương thích `POST /api/iac/cloud/plans/{approval_id}/apply` ghi kết quả kiểm tra metadata plan sau phê duyệt. Kết quả có `status: validated`, `execution_mode: validated_plan_ledger`, `cloud_applied: false` và `applied_at: null`. `approval_status: executed` ghi trạng thái approval đã dùng một lần. Trường `plan_binary_sha256` trong luồng legacy nhận diện metadata đã ràng buộc, còn xác minh file plan nhị phân dùng công cụ riêng ở dưới. Yêu cầu `require_real_runner: true` bị từ chối trước khi tiêu thụ approval.

## 1. Chọn template và tải cấu hình

1. Đăng nhập AIOps và mở **Cloud → Terraform**.
2. Chọn AWS, Azure hoặc Google Cloud. Chọn mẫu **Private Network** và kiểm tra phiên bản cùng SHA-256.
3. Xem `main.tf`, `variables.tf`, `outputs.tf` và `manifest.yaml` qua các tab trong Monaco. Operator có thể sửa bản nháp trong trang và bấm **Khôi phục tệp gốc**. Để tải ZIP, khôi phục mọi tệp đã sửa. Manifest dùng cú pháp JSON tương thích YAML 1.2. Phần quyền liệt kê các thao tác cần đối chiếu khi chuẩn bị role dành riêng cho template.
4. Viewer xem catalog và mã nguồn. Operator trở lên có thể sửa tham số rồi chọn **Tải Terraform ZIP**. Tên mạng dùng chữ thường, số và dấu gạch ngang. AWS và Azure chấp nhận IPv4 RFC 1918 từ /16 đến /28. Azure cần Resource Group có sẵn. GCP cần Project ID và sử dụng chế độ subnet tùy chỉnh.
5. ZIP gồm bốn file của phiên bản đã chọn và `terraform.tfvars.json`. Backend ghi audit loại `iac.template_exported` với hash nguồn và hash gói.
6. Nếu thấy `iac_template_changed`, tải lại màn hình và xem diff phiên bản trước khi xuất lại. Nếu thấy `iac_parameters_invalid`, kiểm tra tên, CIDR và vùng theo trường hiển thị.

Operator cũng có thể nhập mô tả tại **Gợi ý cấu hình**, ví dụ mạng AWS tên `lab-net` với CIDR `10.40.0.0/16`. Xem đề xuất rồi chọn **Điền vào mẫu**. Gợi ý chỉ gồm định danh template, phiên bản và tham số đã kiểm tra. Khi AI Gateway chưa cấu hình, chọn template thủ công. Xem [cấu hình LLM Gateway](CONFIGURE-INTEGRATIONS.md).

Mẫu mạng chưa cấp VM, database, public IP hay tài khoản cloud. Giá trị mặc định chỉ dùng để thử form và kiểm tra schema. Chỉ dùng ZIP làm đầu vào cho quy trình Terraform đã được quản trị viên phê duyệt.

## 2. Kiểm tra template trên VPS

Dùng Terraform 1.11.4 trong môi trường tạm. Tạo thư mục riêng cho từng provider và sao chép bốn file template vào đó. Tạo thư mục `tests/` rồi sao chép file `tests/iac/<provider>.tftest.hcl` tương ứng. Các test dùng `mock_provider` và `command = plan`.

```bash
terraform init -backend=false -input=false
terraform validate
terraform test
```

Cho phép truy cập registry ở bước init để tải đúng phiên bản provider ghi trong `main.tf`. Chạy validate và test trong sandbox tắt mạng, không cấp credentials cloud và chỉ cho ghi vào vùng tạm. Terraform mock kiểm tra cấu hình và schema provider. [Tài liệu HashiCorp về mock provider](https://developer.hashicorp.com/terraform/language/tests/mocking).

Quét source trong sandbox bằng Checkov 3.4.0, tắt mạng. Kết quả kiểm tra của bản hiện hành được ghi ở [báo cáo VPS](REPORT-VPS-DEPLOYMENT.md).

```bash
checkov -d /workspace --framework terraform --skip-download --output json
```

Rà soát các phát hiện trước khi đề nghị phát hành. Mẫu AWS thiếu flow logging và quản lý security group mặc định. Mẫu GCP thiếu firewall riêng. Chạy lại kiểm thử sau khi bổ sung các thành phần đó. [Tài liệu Checkov CLI](https://www.checkov.io/2.Basics/CLI%20Command%20Reference.html).

Chạy `opa test packages/policies` để kiểm tra policy. `aiops.iac_plan` mặc định từ chối. Policy bước đầu chỉ chấp nhận các loại mạng trong catalog, đúng provider registry và các thay đổi create/update/no-op. Policy cũng kiểm cấu hình trong plan và từ chối provisioner, child module, plan lỗi, plan không đầy đủ, xóa/thay thế hoặc CIDR công khai. [Định dạng Terraform plan JSON](https://developer.hashicorp.com/terraform/internals/json-format).

## 3. Kiểm tra plan và chuẩn bị cloud sandbox

Khi có plan thử nghiệm, có thể kiểm tra file nhị phân bằng công cụ sau trong sandbox đã init provider. `EXPECTED_SHA256` là hash đã đối chiếu độc lập của artifact cần xem xét. Dùng cùng phiên bản Terraform đã tạo plan.

```bash
python scripts/verify_iac_plan.py /workspace/plan.tfplan "$EXPECTED_SHA256" \
  --workspace /workspace --policy packages/policies/iac_plan.rego
```

Verifier xác minh bytes trước, tạo bản sao riêng, yêu cầu OPA trả `true` và Checkov quét plan thành công. Checkov đọc cấu hình riêng và chạy với môi trường giới hạn để các thiết lập bỏ qua kiểm tra trong workspace hoặc biến môi trường không tác động đến kết quả. Báo cáo phải thuộc `terraform_plan` và có ít nhất một check đã chạy. Verifier từ chối findings, skipped checks, lỗi phân tích plan, báo cáo sai cấu trúc và lỗi scanner. Nếu digest sai, Terraform chưa được gọi. Sandbox cần workspace chỉ đọc, plugin Terraform đã xác minh, giới hạn tài nguyên và thư mục tạm riêng. Plan và JSON có thể chứa giá trị nhạy cảm. Chỉ giữ trong kho artifact phù hợp và không đính kèm vào log, ticket hay chat. [Tham chiếu CLI Checkov](https://www.checkov.io/2.Basics/CLI%20Command%20Reference.html), [tài liệu HashiCorp về JSON của plan](https://developer.hashicorp.com/terraform/cli/commands/show).

#### Kiểm thử verifier ngày 09/11/2026

Terraform 1.11.4 và AWS provider 5.100.0 tạo plan VPC nhị phân với local backend, credentials giả lập và IP networking bị chặn sau bước init. OPA 1.0.0 chấp nhận VPC. Checkov 3.4.0 trả 1 passed, 2 failed, 0 skipped và 0 lỗi phân tích. Hai finding là `CKV2_AWS_11` (flow logs) và `CKV2_AWS_12` (default security group). Verifier trả mã 1. Một plan thứ hai có `local-exec` bị OPA chặn và một lần gửi sai SHA-256 bị chặn trước Terraform. Các artifact tạm đã được dọn. Đây là lượt kiểm thử cô lập với plan tổng hợp. CloudShell plan, state backend S3 và cloud apply có điều kiện nghiệm thu riêng.

#### Kiểm ngân sách theo tháng

Trong sandbox có Infracost 0.10.39, cấp `INFRACOST_API_KEY` qua môi trường và cấu hình `HTTPS_PROXY` trỏ đến egress proxy của sandbox. Chỉ cho truy cập `pricing.api.infracost.io` ở bước định giá. Truyền ngân sách USD của project đã được duyệt bằng `--max-monthly-usd` khi gọi verifier. Ví dụ `--max-monthly-usd 20.00`.

Verifier chạy Infracost CLI trên JSON của đúng bản sao plan đã kiểm hash và qua OPA/Checkov. Nó kiểm địa chỉ từng tài nguyên, đối soát tổng tiền với thành phần chi phí, rồi làm tròn dự toán lên cent trước khi đưa vào OPA. Report thiếu giá hoặc có tài nguyên dựa trên mức sử dụng bị từ chối. Chế độ không truyền ngân sách chỉ dùng để quét plan. Tích hợp Web và nghiệm thu với Pricing API thật còn mở. [Infracost CLI và dữ liệu gửi đi](https://www.infracost.io/docs/faq/).

Việc nối công cụ này với approval và executor của AIOps vẫn thuộc Giai đoạn 5. Cần hoàn tất các bước dưới đây trước khi bật apply.

1. Chuẩn bị tài khoản cloud sandbox dành riêng và định danh workload ngắn hạn. Cấp role tách theo template, môi trường và tenant. Đối chiếu từng action và resource scope với provider thật.
2. Chuẩn bị backend state riêng. Bật mã hóa, versioning và khóa state. Kiểm thử quyền đọc/ghi state, xung đột lock và khôi phục version.
3. Tạo plan trên đúng identity sandbox. Lưu bản nhị phân và hash. Quét cấu hình, plan và chi phí. Từ chối nếu thiếu kết quả hoặc không đối soát được scope.
4. Yêu cầu phê duyệt gắn exact hash, target và policy revision. Người duyệt khác người đề xuất. Production cần hai lượt duyệt. Executor phải kiểm tra lại và dùng duy nhất bản đã được duyệt.
5. Chạy thử kịch bản sai hash, sai identity, hết TTL, replay và lỗi giữa chừng trước khi cho phép apply. Đánh giá quy trình cleanup riêng.

### Ví dụ cấu hình state cho AWS sandbox

Nếu chưa có role hoặc bucket, dùng [hướng dẫn thiết lập AWS sandbox và kiểm tra OIDC](CONNECT-AWS-SANDBOX.md) trước.

Tạo bucket và KMS key theo quy trình của tổ chức. Bucket bật versioning và chặn public access. Mỗi tenant, môi trường và dự án dùng một đường dẫn state riêng. Dưới đây là phần backend cho workspace sandbox, cần thay các giá trị minh họa bằng ARN và account đã đối chiếu. Credentials được cấp qua workload identity, ngoài file cấu hình. [Tài liệu HashiCorp về S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3).

```hcl
terraform {
  backend "s3" {
    bucket              = "replace-with-approved-sandbox-state-bucket"
    key                 = "tenant-lab/dev/network/terraform.tfstate"
    region              = "ap-southeast-1"
    encrypt             = true
    kms_key_id          = "arn:aws:kms:ap-southeast-1:111122223333:key/00000000-0000-0000-0000-000000000000"
    use_lockfile        = true
    allowed_account_ids = ["111122223333"]
  }
}
```

Role của workspace cần quyền trên đúng file state và file lock. Chỉ file lock cần quyền xóa. Giới hạn `s3:ListBucket` theo prefix được duyệt và KMS theo đúng key. Trước khi thử plan, xác minh hai phiên tranh chấp lock, đọc lại version state trong quy trình khôi phục và thử từ chối identity ngoài account allowlist.

## 4. Lọc và xuất báo cáo Audit

1. Đăng nhập vai trò Approver hoặc Admin và mở **Audit**.
2. Nhập chính xác người thực hiện hoặc tên hành động như `deployment.rollout`. Hai mốc giờ được nhập theo múi giờ trình duyệt. Từ giờ bao gồm mốc đã chọn. Đến trước giờ loại trừ mốc cuối.
3. Chọn **Lọc**. Danh sách sắp theo sequence giảm dần. **Tải thêm** tiếp tục trong cùng phạm vi lọc.
4. Chọn **Tải JSON** để xuất tối đa 200 bản ghi mới nhất khớp bộ lọc. Khi cần trang tiếp theo, dùng `next_before` làm `before` tại `GET /api/audit/export` và giữ nguyên các bộ lọc. Lượt xuất được ghi audit.
5. Chọn **Kiểm tra chuỗi hash** để xác minh toàn bộ chuỗi. Báo cáo đã lọc dùng để tra cứu, còn phép kiểm toàn vẹn chạy trên toàn bộ dữ liệu audit.

## 5. Thử khôi phục trong môi trường cô lập

Backup PostgreSQL AIOps trước rollout dùng định dạng custom của `pg_dump`. Khôi phục vào database mới trong container pgvector trên mạng riêng. Kiểm tra `pg_restore --exit-on-error`, rồi xác minh toàn bộ chuỗi audit với API trỏ đến database phục hồi. Xóa database thử khi đã lưu kết quả. Đường dẫn backup và bằng chứng ở [báo cáo VPS](REPORT-VPS-DEPLOYMENT.md).

Để lặp lại Vault drill, chạy `python3 scripts/verify_vault_restore_lab.py` trên VPS có Docker. Script tạo hai container không có mạng, ghi một marker ngẫu nhiên vào Vault Raft nguồn, lưu snapshot, khôi phục sang Vault mới và mở seal bằng key của Vault nguồn. Kết quả chỉ hiển thị trạng thái xác minh. Script xóa container và file tạm sau khi kết thúc. Tùy chọn restore `-force` chỉ dùng trên Vault thử nghiệm mới khởi tạo trong quy trình này. [Tài liệu khôi phục snapshot của Vault](https://developer.hashicorp.com/vault/docs/sysadmin/snapshots/restore).

## 6. Điều kiện nghiệm thu còn mở

| Giai đoạn | Phần đã có | Nghiệm thu tiếp theo |
| --- | --- | --- |
| 4 | Catalog mạng, trợ lý tham số, Monaco với bản nháp, ZIP, kiểm tra Terraform với mock và quét source | Role theo template, LLM thật, xử lý phát hiện Checkov và vòng sửa, Infracost |
| 5 | Công cụ đối chiếu hash và chạy OPA/Checkov trên bản plan riêng | Identity cloud sandbox, state backend, approval gắn exact plan, runner apply và ký template |
| 6 | Audit filter/export, registry cluster và hướng dẫn onboarding đã có | Onboard cụm thứ hai thật, drift và TTL, AI eval, OpenTelemetry, đa tenant, Helm HA |
| 7 | Kiểm thử policy, guard hash, khôi phục PostgreSQL AIOps và Vault Raft riêng | Đo MTTR, VPC/EC2/RDS và tương đương trên cloud sandbox, bảo mật end-to-end và restore SSO |

Xem [checklist dự án](CHECKLIST.md), [kết nối cụm Kubernetes mới](CONNECT-NEW-K8S-CLUSTER.md) và [báo cáo VPS](REPORT-VPS-DEPLOYMENT.md).
