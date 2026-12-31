# Theo dõi tài khoản AWS

Cụm Kubernetes thường hỏng vì thứ nằm ngoài cụm: database đầy ổ đĩa, load balancer không còn máy nào khỏe, chứng chỉ sắp hết hạn. Trang **AWS** đọc những thứ đó mỗi 10 phút, chỉ đọc, và đặt cạnh sự cố của cụm.

Trang này khác với [chi phí AWS](FINOPS.md). Hai phần dùng role riêng và bật tắt độc lập.

## Bật trong ba bước

**Cách nhanh nhất:** mở **Cài đặt → Kết nối**, bấm **AWS, chỉ xem**, rồi **Xem các bước trên AWS**. AIOps soạn sẵn mọi đoạn JSON với số tài khoản của bạn, chỉ rõ dán vào đâu, rồi cho nhập khóa ngay trên trang. Phần dưới dành cho người muốn tự làm hoặc khai báo bằng tệp.

### 1. Tạo role trong tài khoản AWS cần theo dõi

Một role có **hai tài liệu khác nhau**. Dán nhầm chỗ là lỗi hay gặp nhất.

| | Permissions policy | Trust policy |
|---|---|---|
| Nói điều gì | Role **được làm gì** | **Ai** được dùng role |
| Luôn có | `Resource` | `Principal` |
| Không bao giờ có | `Principal` | `Resource` |
| Dán vào | IAM, Policies, Create policy, JSON | IAM, Roles, Create role, **Custom trust policy** |

Nếu ô **Custom trust policy** báo *Missing Principal* hoặc *Unsupported Resource*, bạn đang dán permissions policy vào đó.

Tạo policy tên `aiops-reader` với đúng nội dung sau. Đây là **permissions policy**:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ec2:DescribeInstanceStatus",
        "ec2:DescribeSecurityGroups",
        "ec2:DescribeVolumes",
        "eks:ListClusters",
        "eks:DescribeCluster",
        "eks:ListNodegroups",
        "eks:DescribeNodegroup",
        "rds:DescribeDBInstances",
        "elasticloadbalancing:DescribeLoadBalancers",
        "elasticloadbalancing:DescribeTargetGroups",
        "elasticloadbalancing:DescribeTargetHealth",
        "cloudwatch:DescribeAlarms",
        "acm:ListCertificates",
        "cloudtrail:LookupEvents"
      ],
      "Resource": "*"
    }
  ]
}
```

Bỏ bớt quyền nào thì phần đó hiện là **chưa đọc được**; các phần khác vẫn chạy.

### 2. Cho AIOps dùng role đó

AIOps cần một danh tính để bắt đầu. Chọn một trong ba cách.

| Cách | Hợp với | Khóa dài hạn |
|---|---|---|
| A. Token của ServiceAccount | EKS, hoặc cụm có OIDC issuer mà AWS truy cập được | Không |
| B. IRSA hoặc EKS Pod Identity | EKS đã dùng sẵn cơ chế này, hoặc nhiều tài khoản | Không |
| C. Access key chỉ được đổi lấy role | Cụm ở nơi khác, ví dụ kubeadm trên VPS | Có |

**Cách A.** Khai báo OIDC issuer của cụm trong IAM, rồi dùng trust policy sau cho role. Đổi mã tài khoản, issuer, và namespace nếu bạn không cài vào `aiops`.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::111122223333:oidc-provider/ISSUER"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {"StringEquals": {
      "ISSUER:aud": "sts.amazonaws.com",
      "ISSUER:sub": "system:serviceaccount:aiops:aiops-reader"
    }}
  }]
}
```

Cài với thêm `--aws-web-identity`, hoặc `aws.webIdentity: true` khi dùng Helm.

**Cách B.** Gắn một role gốc vào ServiceAccount `aiops-reader`, cho role gốc quyền `sts:AssumeRole` trên role ở bước 1, và cho role ở bước 1 tin role gốc. Với IRSA, đặt `readerServiceAccountAnnotations` trong `values.yaml`. Pod Identity không cần sửa chart.

**Cách C.** Tạo một IAM user tên `aiops` chỉ có quyền `sts:AssumeRole` trên role ở bước 1. Khi tạo role `aiops-reader`, chọn **Custom trust policy** và dán đoạn sau, rồi gắn policy ở bước 1. Đổi mã tài khoản và thay `MA_RIENG` bằng một chuỗi ngẫu nhiên (external ID):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"AWS": "arn:aws:iam::111122223333:user/aiops"},
    "Action": "sts:AssumeRole",
    "Condition": {"StringEquals": {"sts:ExternalId": "MA_RIENG"}}
  }]
}
```

Nhập khóa ở trang **Kết nối**, hoặc đưa vào Secret của cụm:

```bash
read -rp "Access key ID: " ID && read -rsp "Secret: " KEY && read -rsp "External ID: " EXT && kubectl -n aiops patch secret aiops-integrations -p "{\"stringData\":{\"AWS_ACCESS_KEY_ID\":\"$ID\",\"AWS_SECRET_ACCESS_KEY\":\"$KEY\",\"AWS_EXTERNAL_ID\":\"$EXT\"}}"; unset ID KEY EXT
```

AIOps không bao giờ dùng role của node. Nếu thiếu cả ba cách, trang báo "chưa có danh tính AWS" và không gọi gì.

### 3. Khai báo tài khoản

Tệp `aws.json`:

```json
[
  {"id": "production", "account_id": "111122223333", "regions": ["ap-southeast-1"],
   "role_arn": "arn:aws:iam::111122223333:role/aiops-reader", "external_id_env": "AWS_EXTERNAL_ID"}
]
```

```bash
./install.sh install --aws aws.json
```

`external_id_env` là **tên biến**, không phải mã. Bỏ trường này nếu dùng cách A. Tối đa 20 tài khoản, mỗi tài khoản 10 vùng.

## AIOps báo những gì

| Phát hiện | Mức | Mở sự cố |
|---|---|---|
| Database không phục vụ được, ví dụ hết ổ đĩa | Cao | Có |
| Mọi đích sau load balancer đều hỏng, load balancer hỏng | Cao | Có |
| Máy EC2 không qua kiểm tra trạng thái | Cao | Có |
| Cụm EKS hoặc nhóm node có vấn đề | Cao | Có |
| Cảnh báo CloudWatch đang bật | Cao | Có |
| Chứng chỉ ACM đang dùng còn dưới 30 ngày | Cao nếu dưới 7 ngày | Khi đã hết hạn |
| Cổng nhạy cảm (SSH, database, kubelet…) mở ra toàn internet | Cao | Không |
| Bảo trì EC2 đã lên lịch | Cao nếu trong 3 ngày | Không |
| Một phần đích hỏng, nhóm đích trống | Trung bình | Không |
| RDS tắt sao lưu, chứng chỉ RDS sắp hết hạn, API của EKS mở công khai, phiên bản EKS sắp hết hỗ trợ | Trung bình | Không |
| Ổ đĩa EBS không gắn vào đâu quá 7 ngày | Thấp | Không |

Sự cố mở ngay khi thấy, và tự đóng khoảng 45 phút sau lần cuối còn thấy lỗi. Tắt việc mở sự cố bằng `aws.openIncidents: false`.

**Nối với sự cố của cụm.** AIOps biết node nào chạy trên máy EC2 nào. Khi pod trên node đó hỏng, thay đổi trên đúng máy EC2 ấy được đưa vào danh sách nghi vấn.

## Những gì không bao giờ được đọc

- User data, Secrets Manager, Parameter Store, nội dung log, dữ liệu trong S3 hay database.
- Nội dung lệnh gọi trong CloudTrail. Chỉ lưu tên lệnh, tên tài nguyên, người gọi và thời điểm.
- Mỗi phiên sống 15 phút và mang theo chính sách ở bước 1. Role có rộng hơn thì phiên vẫn chỉ gọi được các lệnh đó.

## Giới hạn

- Phần không đọc được **không** được coi là khỏe. Kết quả cũ của phần đó giữ thêm tối đa một ngày, ghi rõ lần cuối nhìn thấy.
- CloudTrail giao sự kiện chậm khoảng 15 phút, nên thay đổi vừa xảy ra có thể chưa hiện.
- Mỗi lượt gọi tối đa 400 lệnh và lưu tối đa 2.000 tài nguyên một tài khoản.
- Chưa đọc ECS, Lambda, ElastiCache, SQS.
- Chỉ người xem được mọi cụm mới thấy trang AWS.
- Phần này đã kiểm thử bằng AWS giả lập, **chưa chạy với tài khoản AWS thật**.
