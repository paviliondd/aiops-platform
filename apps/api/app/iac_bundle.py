"""Everything that surrounds the generated Terraform: pipeline, deploy identity, price, checks and guide."""
from __future__ import annotations

import json
import re

from aiops_actions import content_hash

from .iac_architect import BLOCKS, Architecture, compose, limits, normalize, _t

HOURS = 730
SKIP_COMMENT = re.compile(r"checkov\s*:\s*skip|tfsec\s*:\s*ignore|trivy\s*:\s*ignore|terrascan\s*:\s*skip|#\s*nosec|CKV_SKIP_CHECK|suppress_checks", re.I)

# Exact shapes of real credentials. The general scrubber also hides words such as "secret" that Terraform needs.
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[opsu]_[A-Za-z0-9]{30,}|\bgithub_pat_\w{30,}|\bAIza[\w-]{35}|\bxox[abprs]-[\w-]{10,}|\bsk-[A-Za-z0-9_-]{20,}|\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.|AccountKey=[A-Za-z0-9+/=]{20,}|(?i:aws_secret_access_key|client_secret|api[_-]?key)\s*[:=]\s*[\"'][^\"'${]{8,}[\"']")

# On-demand list prices in USD, read in 2026 for us-east-1, East US and us-central1. A reference, not a quote.
PRICE_BASIS = {"aws": "us-east-1", "azure": "East US", "gcp": "us-central1"}
HOURLY = {
    "t3.micro": .0104, "t3.small": .0208, "t3.medium": .0416, "t3.large": .0832, "t4g.small": .0168, "t4g.medium": .0336, "m6i.large": .096, "m7i.large": .1008, "m7i.xlarge": .2016, "m7g.large": .0816, "c7i.large": .08925,
    "Standard_B2s": .0416, "Standard_B2ms": .0832, "Standard_D2s_v5": .096, "Standard_D4s_v5": .192, "Standard_D8s_v5": .384,
    "e2-small": .01675, "e2-medium": .0335, "e2-standard-2": .067, "n2-standard-2": .0971, "n2-standard-4": .1942,
    "db.t4g.small": .032, "db.t4g.medium": .065, "db.m7g.large": .168, "db.m7g.xlarge": .337,
    "B_Standard_B2s": .068, "GP_Standard_D2ds_v5": .178, "GP_Standard_D4ds_v5": .356, "GP_Standard_D8ds_v5": .712,
    "db-custom-1-3840": .0676, "db-custom-2-7680": .1351, "db-custom-4-15360": .2702, "db-custom-8-30720": .5404,
    "cache.t4g.small": .0256, "cache.t4g.medium": .052, "cache.m7g.large": .1264, "cache.m7g.xlarge": .2528,
}


def price(plan: Architecture, values: dict) -> dict:
    """Monthly reference price of what always runs. Unknown machine types are listed, never guessed."""
    lines, unknown, p, c, prod = [], [], plan.provider, plan.compute, plan.environment == "production"

    def add(label: dict, quantity: float, monthly: float | None):
        if monthly is None: unknown.append(label)
        else: lines.append({"label": label, "quantity": quantity, "monthly_usd": round(quantity * monthly, 2)})

    def hourly(kind: str) -> float | None:
        return HOURLY[kind] * HOURS if kind in HOURLY else None

    if c and c.kind in ("vm", "kubernetes"):
        machine = values.get("instance_type") or values.get("machine_type") or values.get("node_type")
        add(_t(f"Máy chủ {machine}", f"Server {machine}"), c.count, hourly(machine))
        disk = 50 if c.kind == "kubernetes" else 30
        add(_t(f"Ổ đĩa {disk} GB", f"{disk} GB disk"), c.count, disk * {"aws": .08, "azure": .15, "gcp": .10}[p])
        if c.kind == "kubernetes" and not (p == "azure" and not prod): add(_t("Quản lý cụm Kubernetes", "Kubernetes control plane"), 1, 73)
    if c and c.kind == "container":
        cpu, memory = {"aws": (values.get("task_cpu", 0) / 1024, values.get("task_memory", 0) / 1024) if p == "aws" else 0, "azure": None, "gcp": None}[p] or (float(values["task_cpu"]), float(re.sub(r"\D", "", values["task_memory"])) / (1024 if "Mi" in values["task_memory"] else 1))
        rate = {"aws": (.04048, .004445), "azure": (.0864, .0108), "gcp": (.0648, .0072)}[p]
        add(_t(f"Container {cpu:g} CPU / {memory:g} GB", f"Container {cpu:g} CPU / {memory:g} GB"), c.count, (cpu * rate[0] + memory * rate[1]) * HOURS)
    if plan.load_balancer and not (p == "azure" and c and c.kind == "container"):
        add(_t("Bộ cân bằng tải", "Load balancer"), 1, {"aws": 16.43, "azure": 323.39, "gcp": 18.25}[p])
        if p == "aws" and plan.load_balancer.waf: add(_t("Tường lửa ứng dụng web (WAF)", "Web application firewall"), 1, 9)
        if p == "gcp": add(_t("Tường lửa ứng dụng web (Cloud Armor)", "Web application firewall (Cloud Armor)"), 1, 12)
    if plan.outbound_internet and c: add(_t("Cổng NAT ra internet", "NAT gateway"), plan.zones if prod and p == "aws" else 1, {"aws": 32.85, "azure": 32.85, "gcp": 1.02}[p])
    elif p == "aws" and c and c.kind != "kubernetes":
        services = (2 if c.kind == "vm" else 3) + bool(plan.database) + plan.queue
        add(_t("Đường riêng tới dịch vụ AWS", "Private endpoints to AWS services"), services * (plan.zones if prod else 1), 7.30)
    if plan.database:
        kind = values.get("db_instance_class") or values.get("db_sku") or values.get("db_tier")
        rate = hourly(kind)
        copies = 2 if plan.database.multi_zone else 1
        add(_t(f"Cơ sở dữ liệu {kind}", f"Database {kind}") if copies == 1 else _t(f"Cơ sở dữ liệu {kind}, có bản dự phòng", f"Database {kind} with standby"), copies, rate)
        add(_t(f"Dung lượng database {plan.database.storage_gb} GB", f"{plan.database.storage_gb} GB database storage"), copies, plan.database.storage_gb * {"aws": .115, "azure": .115, "gcp": .17}[p])
    if plan.cache:
        if p == "aws": add(_t(f"Cache {values['cache_node_type']}", f"Cache {values['cache_node_type']}"), 2 if prod else 1, hourly(values["cache_node_type"]))
        elif p == "gcp": add(_t(f"Cache {values['cache_gb']} GB", f"{values['cache_gb']} GB cache"), values["cache_gb"], 46.7 if prod else 35.8)
        else: add(_t("Azure Managed Redis", "Azure Managed Redis"), 1, None)
    if plan.storage: add(_t("Lưu trữ đối tượng, tính theo 100 GB", "Object storage, assuming 100 GB"), 1, {"aws": 2.3, "azure": 2.3, "gcp": 2.0}[p])
    if plan.queue and p == "azure": add(_t("Hàng đợi tin nhắn", "Message queue"), 1, 9.81)
    if p == "aws": add(_t("Khóa mã hóa KMS", "KMS encryption key"), 1, 1)
    return {"currency": "USD", "monthly_usd": round(sum(line["monthly_usd"] for line in lines), 2), "lines": lines, "unpriced": unknown, "basis": PRICE_BASIS[p],
            "note": _t(f"Giá niêm yết tham khảo tại {PRICE_BASIS[p]}, chưa gồm lưu lượng, log và thuế. Pipeline có sẵn bước Infracost để lấy giá theo vùng của bạn.",
                       f"Reference list prices for {PRICE_BASIS[p]}, without traffic, logs and tax. The pipeline includes an Infracost step for prices in your region.")}


def controls(plan: Architecture) -> list[dict]:
    p, c, lb, db, out = plan.provider, plan.compute, plan.load_balancer, plan.database, []
    if c and c.kind == "vm":
        out += [_t("Máy chủ không có địa chỉ công khai và không mở cổng SSH ra internet.", "Servers have no public address and SSH is not open to the internet."),
                {"aws": _t("Đăng nhập máy qua Session Manager, có kiểm soát bằng IAM.", "Shell access goes through Session Manager and is controlled by IAM."),
                 "azure": _t("Tường lửa mạng chặn mọi kết nối vào, trừ gateway tới cổng ứng dụng.", "The network firewall blocks every inbound flow except the gateway to the application port."),
                 "gcp": _t("SSH chỉ đi qua Identity-Aware Proxy, Google kiểm tra danh tính trước.", "SSH goes only through Identity-Aware Proxy, after Google checks the identity.")}[p],
                _t("Ổ đĩa được mã hóa.", "Disks are encrypted.")]
        if p == "aws": out.append(_t("Bắt buộc IMDSv2 để chống đánh cắp thông tin xác thực của máy.", "IMDSv2 is required, which stops theft of server credentials."))
    if c and c.kind == "container":
        out += [_t("Image chỉ lấy từ kho riêng, không dùng thẻ latest.", "Images come only from a private registry and never from the latest tag.")]
        if p == "aws": out.append(_t("Container chạy không có quyền root, hệ thống tệp chỉ đọc.", "Containers run without root and with a read-only file system."))
    if c and c.kind == "kubernetes":
        out += [_t("API của cụm không mở ra internet." if p != "gcp" else "API của cụm không có địa chỉ IP công khai, chỉ vào được bằng tên DNS có kiểm tra IAM.", "The cluster API is not open to the internet." if p != "gcp" else "The cluster API has no public IP; its DNS name accepts only IAM-authorized callers."),
                _t("Pod dùng danh tính riêng, không dùng chung quyền của node.", "Pods have their own identity and do not share node permissions.")]
    if lb and not (p == "azure" and c.kind == "container"):
        out += [_t("Chỉ phục vụ HTTPS (TLS 1.2 trở lên); HTTP chỉ để chuyển hướng." if lb.scheme == "public" else "Chỉ phục vụ HTTPS, TLS 1.2 trở lên.", "Serves HTTPS only (TLS 1.2 or newer); HTTP only redirects." if lb.scheme == "public" else "Serves HTTPS only, TLS 1.2 or newer."),
                _t("Ứng dụng chỉ nhận kết nối từ bộ cân bằng tải, đúng một cổng.", "The application accepts connections only from the load balancer, on one port.")]
        if lb.waf or p != "aws": out.append(_t("Tường lửa ứng dụng web chặn SQL injection, Log4j; có giới hạn tần suất." if p != "azure" else "Tường lửa ứng dụng web ở chế độ chặn, theo bộ luật OWASP.", "A web application firewall blocks SQL injection and Log4j, with a rate limit." if p != "azure" else "The web application firewall runs in blocking mode with the OWASP rules."))
    if db:
        out += [_t("Database nằm trong mạng riêng, chỉ ứng dụng kết nối được, bắt buộc TLS." if c else "Database nằm trong mạng riêng, bắt buộc TLS.", "The database is private, reachable only by the application, and requires TLS." if c else "The database is private and requires TLS."),
                _t("AWS tự tạo và xoay mật khẩu database; mật khẩu không nằm trong Terraform." if p == "aws" else "Đăng nhập database bằng danh tính, không có mật khẩu.", "AWS creates and rotates the database password; it never appears in Terraform." if p == "aws" else "Database sign-in uses identities, so there is no password."),
                _t("Tự sao lưu hằng ngày và chặn xóa nhầm.", "Daily backups are on and accidental deletion is blocked.")]
    if plan.cache: out.append(_t("Cache mã hóa khi truyền và khi lưu, không có địa chỉ công khai.", "The cache is encrypted in transit and at rest and has no public address."))
    if plan.storage: out.append(_t("Kho lưu trữ chặn truy cập công khai, có lịch sử phiên bản và nhật ký truy cập.", "Object storage blocks public access and keeps versions and access logs."))
    if plan.queue: out.append(_t("Hàng đợi được mã hóa; tin nhắn lỗi được giữ riêng để xem lại.", "The queue is encrypted, and failed messages are kept aside for review."))
    if c: out.append(_t("Danh tính của ứng dụng chỉ có quyền trên đúng tài nguyên của stack này.", "The application identity can use only the resources of this stack."))
    if p == "aws": out += [_t("Khóa KMS riêng, tự xoay hằng năm, mã hóa ổ đĩa, database và log.", "A dedicated KMS key, rotated yearly, encrypts disks, database and logs."),
                           _t("Mọi kết nối mạng được ghi vào VPC Flow Logs.", "All network connections are recorded in VPC Flow Logs.")]
    if p == "gcp": out.append(_t("Tường lửa chặn cả hai chiều theo mặc định và ghi log kết nối bị chặn.", "The firewall denies both directions by default and logs refused connections."))
    out.append(_t("Pipeline dùng token ngắn hạn, không có khóa truy cập lâu dài. Lần chạy pull request chỉ có quyền đọc.", "The pipeline uses short-lived tokens, no long-lived keys. Pull request runs are read-only."))
    return out


# Findings a strict scanner still raises, each with the reason it is accepted. Written to .checkov.yaml.
ACCEPTED = {
    "aws": {
        "CKV_AWS_109": "Key policy: AWS requires the account itself as administrator of its key",
        "CKV_AWS_111": "Same key policy, and Session Manager actions that have no resource to scope to",
        "CKV_AWS_356": "Same key policy, and Session Manager actions that have no resource to scope to",
        "CKV_AWS_283": "S3 endpoint: public Amazon package buckets are read-only; everything else is limited to this account",
        "CKV_AWS_145": "Load balancer logs can only be delivered to a bucket with S3-managed encryption",
        "CKV_AWS_18": "The log and state buckets do not log themselves",
        "CKV_AWS_144": "Copies in a second region are a business decision with a cost",
        "CKV2_AWS_62": "Nothing consumes bucket events yet",
        "CKV_AWS_157": "Standby database outside production doubles the price",
        "CKV_AWS_394": "Zones are read from the account; the first ones in the list are used",
        "CKV2_AWS_5": "Group is attached to the application, or offered as an output",
        "CKV2_AWS_76": "Log4j protection is on; the anonymous-address list would also block people on a VPN",
        "CKV2_AWS_64": "State key uses the default policy: only this account",
        "CKV2_AWS_61": "State versions are kept on purpose",
        "CKV_AWS_358": "The claim names one repository plus a branch or environment; the scanner cannot read the variable",
    },
    "azure": {
        "CKV2_AZURE_1": "Microsoft-managed keys; add a Key Vault key if your policy needs your own",
        "CKV2_AZURE_21": "Read logging is on through diagnostic settings",
        "CKV_AZURE_33": "The queue service of this account is not used",
        "CKV2_AZURE_57": "The database sits inside the network through a delegated subnet instead",
        "CKV_AZURE_117": "Microsoft-managed keys with encryption at host",
        "CKV_AZURE_139": "Private registry access needs the Premium tier; sign-in is still required",
        "CKV_AZURE_164": "Image signing needs the Premium tier",
        "CKV_AZURE_165": "Copies in a second region are a business decision with a cost",
        "CKV_AZURE_166": "Quarantine needs the Premium tier",
        "CKV_AZURE_167": "Retention needs the Premium tier",
        "CKV_AZURE_233": "Zone redundancy needs the Premium tier",
        "CKV_AZURE_237": "Dedicated endpoints need the Premium tier",
        "CKV_AZURE_199": "Double encryption needs the Premium tier",
        "CKV_AZURE_201": "Your own key needs the Premium tier",
        "CKV_AZURE_204": "Private queue access needs the Premium tier; keys are off and sign-in uses identities",
        "CKV_AZURE_217": "The HTTP listener only redirects to HTTPS",
        "CKV_AZURE_226": "Not every node size supports ephemeral disks",
        "CKV_AZURE_232": "One node pool keeps small clusters affordable",
        "CKV_AZURE_206": "State is stored in three zones",
        "CKV_AZURE_59": "State must be reachable by the pipeline; keys are off and sign-in uses identities",
        "CKV2_AZURE_33": "State must be reachable by the pipeline",
    },
    "gcp": {
        "CKV2_GCP_13": "Statements slower than one second are logged; logging every duration is noisy",
        "CKV_GCP_57": "Statements slower than one second are logged",
        "CKV2_GCP_20": "Binary logs provide point-in-time recovery for MySQL",
        "CKV_GCP_6": "ssl_mode ENCRYPTED_ONLY replaces require_ssl",
        "CKV_GCP_79": "PostgreSQL 16 and MySQL 8.4 are supported releases",
        "CKV_GCP_12": "Dataplane V2 enforces network policies",
        "CKV_GCP_20": "The IP endpoint is off; IAM protects the DNS endpoint",
        "CKV_GCP_21": "Default labels are set on the provider",
        "CKV_GCP_65": "Needs a Google Workspace group",
        "CKV_GCP_69": "Set on the node pool; the default pool is removed",
        "CKV_GCP_72": "Set on the node pool; the default pool is removed",
        "CKV_GCP_62": "The log and state buckets do not log themselves",
        "CKV_GCP_83": "Google-managed keys; add a KMS key if your policy needs your own",
        "CKV_GCP_84": "Google-managed keys; add a KMS key if your policy needs your own",
        "CKV_GCP_125": "Trust is limited to one repository, branch and environment",
        "CKV_GCP_49": "Pipeline may grant only the listed application roles",
        "CKV_GCP_117": "The plan identity can only read",
        "CKV_GCP_41": "The pipeline must attach the application identity to servers and containers",
    },
}
MANAGED = {"database": ["service-role/AmazonRDSEnhancedMonitoringRole"], "kubernetes": ["AmazonEKSClusterPolicy", "AmazonEKSWorkerNodePolicy", "AmazonEC2ContainerRegistryPullOnly", "AmazonEKS_CNI_Policy"]}


def _bootstrap(plan: Architecture) -> str:
    text, c = (BLOCKS / "bootstrap" / f"{plan.provider}.tf").read_text(encoding="utf-8"), plan.compute
    kind = c.kind if c else None
    if plan.provider == "aws":
        services = {"ec2", "kms", "logs"} | ({"elasticloadbalancing", "s3"} if plan.load_balancer else set()) | ({"acm", "route53"} if plan.load_balancer and plan.load_balancer.domain else set())
        services |= ({"wafv2"} if plan.load_balancer and plan.load_balancer.waf else set()) | ({"rds", "secretsmanager"} if plan.database else set()) | ({"elasticache"} if plan.cache else set()) | ({"s3"} if plan.storage else set()) | ({"sqs"} if plan.queue else set())
        services |= {"container": {"ecr", "ecs", "application-autoscaling"}, "kubernetes": {"eks"}, "vm": {"autoscaling"} if c and c.max_count else set()}.get(kind, set())
        runtime = {"logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams", "kms:Decrypt", "kms:GenerateDataKey"}
        if kind == "vm": runtime |= {"ssm:UpdateInstanceInformation", "ssmmessages:*"}
        if kind == "container": runtime |= {"ecr:GetAuthorizationToken", "ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"}
        if kind == "kubernetes": runtime |= {"ec2:*", "ecr:*", "eks:*", "eks-auth:*", "elasticloadbalancing:*", "autoscaling:Describe*", "autoscaling:UpdateAutoScalingGroup", "kms:*"}
        if plan.database: runtime |= {"secretsmanager:GetSecretValue", "logs:*"}
        if plan.cache: runtime.add("elasticache:Connect")
        if plan.storage: runtime |= {"s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"}
        if plan.queue: runtime |= {"sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"}
        managed = (MANAGED["database"] if plan.database else []) + (MANAGED["kubernetes"] if kind == "kubernetes" else [])
        # An empty condition list would be rejected by AWS, so name a policy that grants nothing useful.
        return text.replace("__SERVICES__", f"toset({json.dumps(sorted(services))})").replace("__RUNTIME__", json.dumps(sorted(runtime))).replace("__MANAGED__", json.dumps(managed or ["AWSDenyAll"]))
    if plan.provider == "gcp":
        roles = {"roles/compute.networkAdmin", "roles/compute.securityAdmin", "roles/serviceusage.serviceUsageAdmin", "roles/iam.serviceAccountAdmin", "roles/iam.serviceAccountUser"}
        grant = {"roles/logging.logWriter", "roles/monitoring.metricWriter"}
        roles |= {"vm": {"roles/compute.instanceAdmin.v1", "roles/compute.loadBalancerAdmin"}, "container": {"roles/run.admin", "roles/artifactregistry.admin", "roles/compute.loadBalancerAdmin"}, "kubernetes": {"roles/container.admin", "roles/compute.instanceAdmin.v1"}}.get(kind, set())
        if kind == "kubernetes": grant |= {"roles/container.defaultNodeServiceAccount", "roles/artifactregistry.reader"}
        if plan.database: roles |= {"roles/cloudsql.admin", "roles/servicenetworking.networksAdmin"}; grant |= {"roles/cloudsql.client", "roles/cloudsql.instanceUser"}
        if plan.cache: roles |= {"roles/redis.admin", "roles/servicenetworking.networksAdmin"}
        if plan.storage: roles.add("roles/storage.admin")
        if plan.queue: roles.add("roles/pubsub.admin")
        return text.replace("__ROLES__", json.dumps(sorted(roles))).replace("__GRANTABLE__", json.dumps(sorted(grant)))
    return text


def _pipeline(plan: Architecture) -> str:
    text = (BLOCKS / "pipeline" / "github.yml").read_text(encoding="utf-8")
    env, login, backend = {
        "aws": ("  TF_VAR_permissions_boundary: ${{ vars.AWS_PERMISSIONS_BOUNDARY }}",
                "      - uses: aws-actions/configure-aws-credentials@v5\n        with:\n          role-to-assume: ${{ vars.AWS_%s_ROLE }}\n          aws-region: ${{ vars.AWS_REGION }}",
                '-backend-config="bucket=${{ vars.STATE_BUCKET }}" -backend-config="region=${{ vars.AWS_REGION }}"'),
        "azure": ("  ARM_USE_OIDC: \"true\"\n  ARM_USE_AZUREAD: \"true\"\n  ARM_TENANT_ID: ${{ vars.AZURE_TENANT_ID }}\n  ARM_SUBSCRIPTION_ID: ${{ vars.AZURE_SUBSCRIPTION_ID }}",
                  "      - run: echo \"ARM_CLIENT_ID=${{ vars.AZURE_%s_CLIENT_ID }}\" >> \"$GITHUB_ENV\"", '-backend-config="storage_account_name=${{ vars.STATE_ACCOUNT }}"'),
        "gcp": ("  CLOUDSDK_CORE_DISABLE_PROMPTS: \"1\"", "      - uses: google-github-actions/auth@v3\n        with:\n          workload_identity_provider: ${{ vars.GCP_PROVIDER }}\n          service_account: ${{ vars.GCP_%s_ACCOUNT }}",
                '-backend-config="bucket=${{ vars.STATE_BUCKET }}"')}[plan.provider]
    return text.replace("__ENV__", env).replace("__LOGIN_PLAN__", login % "PLAN").replace("__LOGIN_APPLY__", login % "APPLY").replace("__BACKEND__", backend)


def _backend(plan: Architecture) -> str:
    body = {"aws": f'  backend "s3" {{\n    key          = "{plan.name}/terraform.tfstate"\n    encrypt      = true\n    use_lockfile = true\n  }}\n',
            "azure": f'  backend "azurerm" {{\n    container_name   = "tfstate"\n    key              = "{plan.name}.tfstate"\n    use_azuread_auth = true\n  }}\n',
            "gcp": f'  backend "gcs" {{\n    prefix = "{plan.name}"\n  }}\n'}[plan.provider]
    return "# State is kept in the storage that bootstrap creates, encrypted and locked during changes.\nterraform {\n" + body + "}\n"


def _readme(plan: Architecture, language: str, notes: list, missing: list, uncovered: list, required: list, cost: dict) -> str:
    vi = language == "vi"
    say = lambda a, b: a if vi else b
    pick = lambda items: "\n".join(f"- {item['vi' if vi else 'en']}" for item in items)
    accepted = "\n".join(f"- `{code}`: {reason}" for code, reason in ACCEPTED[plan.provider].items())
    parts = [f"# {plan.name}", say("Terraform do AIOps sinh từ yêu cầu của bạn. Hãy đọc kế hoạch (`plan`) trước khi áp dụng.", "Terraform generated by AIOps from your request. Read the plan before you apply it.")]
    if missing: parts += [say("## Bạn cần điền", "## You need to fill in"), "\n".join(f"- `{r['name']}`: {r['help']['vi' if vi else 'en']}" for r in missing), say("Thêm các giá trị này vào `terraform.tfvars.json`.", "Add these values to `terraform.tfvars.json`.")]
    if uncovered: parts += [say("## Chưa có trong bản này", "## Not included"), pick(uncovered)]
    if notes: parts += [say("## Hệ thống đã tự chọn", "## Choices made for you"), pick(notes)]
    parts += [say("## Bảo mật đã áp dụng", "## Security that is in place"), pick(controls(plan)),
              say("## Triển khai", "## Deploy"),
              say("""1. Người quản trị tài khoản chạy một lần:

   ```bash
   cd bootstrap && terraform init && terraform apply
   ```

2. Đưa thư mục này lên GitHub, lưu các giá trị `github_variables` vừa in ra thành repository variables.
3. Trong Settings → Environments, tạo `production` và bật *Required reviewers*. Thiếu bước này thì không ai phải duyệt.
4. Mở pull request để xem kế hoạch. Sau khi gộp vào `main`, bước `apply` chờ người duyệt.""",
                  """1. An account administrator runs once:

   ```bash
   cd bootstrap && terraform init && terraform apply
   ```

2. Push this folder to GitHub and save the printed `github_variables` as repository variables.
3. Under Settings → Environments, create `production` and turn on *Required reviewers*. Without this, nobody has to approve.
4. Open a pull request to see the plan. After it is merged to `main`, `apply` waits for approval.""")]
    if plan.compute and plan.compute.kind == "container":
        parts.append(say("Lần đầu, dịch vụ chỉ chạy được sau khi bạn đẩy image vào kho ở output `image_repository`. Ứng dụng phải trả 200 ở `/health`.", "The service starts only after you push an image to the repository in the `image_repository` output. The application must answer 200 on `/health`."))
    if plan.compute and plan.compute.kind == "vm":
        parts.append(say("Máy đang chạy một trang mẫu ở `/health`. Hãy thay đoạn khởi động trong `application.tf` bằng ứng dụng của bạn.", "The servers run a sample page on `/health`. Replace the start-up script in `application.tf` with your application."))
    parts += [say("## Giá tham khảo", "## Reference price"), f"~ {cost['monthly_usd']:.2f} USD/{say('tháng', 'month')}. {cost['note']['vi' if vi else 'en']}",
              say("## Cảnh báo Checkov được chấp nhận", "## Accepted Checkov findings"), say("Các mục này nằm trong `.checkov.yaml`. Hãy xóa mục nào mà chính sách của bạn không cho phép.", "These are listed in `.checkov.yaml`. Remove any that your policy does not allow."), accepted]
    return "\n\n".join(parts) + "\n"


def build(plan: Architecture, language: str = "vi", inputs: dict[str, str] | None = None) -> dict:
    plan = plan.model_copy(deep=True)
    uncovered = limits(plan)
    plan, notes = normalize(plan)
    files, required = compose(plan)
    values, given = json.loads(files["terraform.tfvars.json"]), inputs or {}
    missing = []
    for item in required:
        if given.get(item["name"]): values[item["name"]] = given[item["name"]]
        else: missing.append(item)
    files["terraform.tfvars.json"] = json.dumps(values, indent=2, ensure_ascii=False) + "\n"
    cost = price(plan, values)
    files["backend.tf"] = _backend(plan)
    files["bootstrap/main.tf"] = _bootstrap(plan)
    files["bootstrap/terraform.tfvars.json"] = json.dumps({key: values[key] for key in ("name", "region", "project") if key in values}, indent=2) + "\n"
    files[".github/workflows/terraform.yml"] = _pipeline(plan)
    files[".checkov.yaml"] = "# Accepted findings. The reason for each one is in README.md.\nframework: [terraform]\ncompact: true\nskip-check:\n" + "".join(f"  - {code}\n" for code in ACCEPTED[plan.provider])
    files[".gitignore"] = ".terraform/\n*.tfstate*\n*.tfplan\n"
    files["README.md"] = _readme(plan, language, notes, missing, uncovered, required, cost)
    resources = sorted({kind for name, text in files.items() if name.endswith(".tf") and "/" not in name for kind in re.findall(r'^resource "([a-z0-9_]+)"', text, re.M)})
    return {"provider": plan.provider, "engine": "terraform", "slug": plan.name, "plan": plan.model_dump(), "files": files, "notes": notes, "not_covered": uncovered, "controls": controls(plan), "required_inputs": required,
            "missing_inputs": [item["name"] for item in missing], "cost": cost, "resource_types": resources, "digest": content_hash(files), "scan": inspect(files)}


# ---------------------------------------------------------------- built-in check of generated or edited files
def _blocks(text: str):
    """(type, name, body) of every resource, with nested braces kept inside the body."""
    for match in re.finditer(r'^resource\s+"([a-z0-9_]+)"\s+"([\w-]+)"\s*\{', text, re.M):
        depth, i = 1, match.end()
        while depth and i < len(text):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        yield match[1], match[2], text[match.end():i - 1]


ANYWHERE = r'"(?:0\.0\.0\.0/0|::/0|\*|Internet|Any)"'


def inspect(files: dict[str, str]) -> dict:
    """Fast rules that need no cloud and no scanner binary. Checkov and `terraform plan` run in the pipeline."""
    findings: list[dict] = []

    def report(code: str, file: str, vi: str, en: str):
        findings.append({"code": code, "file": file, "message": _t(vi, en)})

    code_files = {name: text for name, text in files.items() if name.endswith(".tf")}
    if not code_files: report("no_terraform", "", "Không có tệp Terraform nào.", "There is no Terraform file.")
    for name, text in files.items():
        if SECRET.search(text): report("secret_in_file", name, "Tệp có vẻ chứa mật khẩu, token hoặc khóa.", "The file seems to contain a password, token or key.")
        if SKIP_COMMENT.search(text): report("scanner_disabled", name, "Tệp có lệnh tắt công cụ quét. Hãy ghi lý do vào .checkov.yaml.", "The file switches a scanner off. Explain it in .checkov.yaml instead.")
    for name, raw in code_files.items():
        text = re.sub(r"^\s*(?:#|//).*$", "", raw, flags=re.M)
        if re.search(r'\bprovisioner\s+"|"(?:local|remote)-exec"|\bdata\s+"external"|\bresource\s+"(?:null_resource|terraform_data)"', text): report("runs_commands", name, "Terraform không được chạy lệnh trên máy triển khai.", "Terraform must not run commands on the deploying machine.")
        if re.search(r"\b(?:associate_public_ip_address|publicly_accessible|map_public_ip_on_launch|assign_public_ip|allow_nested_items_to_be_public|admin_enabled)\s*=\s*true|\bipv4_enabled\s*=\s*true", text): report("public_exposure", name, "Tài nguyên được mở ra internet.", "A resource is exposed to the internet.")
        if re.search(r"\b(?:storage_encrypted|encrypted|at_rest_encryption_enabled|transit_encryption_enabled|enable_key_rotation|https_traffic_only_enabled|block_public_(?:acls|policy)|restrict_public_buckets|uniform_bucket_level_access)\s*=\s*false", text): report("protection_disabled", name, "Một lớp mã hóa hoặc bảo vệ bị tắt.", "Encryption or another protection is switched off.")
        if re.search(r'http_tokens\s*=\s*"optional"', text): report("imds_v1", name, "IMDSv1 cho phép đánh cắp thông tin xác thực của máy.", "IMDSv1 allows theft of server credentials.")
        if re.search(r'\bpassword\s*=\s*"[^"$]+"', text): report("secret_in_file", name, "Mật khẩu viết thẳng trong mã.", "A password is written in the code.")
        if name.startswith("bootstrap/"): continue
        for kind, label, body in _blocks(text):
            ports = set(re.findall(r'(?:from_port|to_port|destination_port_range)\s*=\s*"?(-?\d+)', body))
            if kind == "aws_vpc_security_group_ingress_rule" and (re.search(ANYWHERE, body) or "allowed_cidrs" in body) and not (ports and ports <= {"80", "443"}): report("open_port", name, f"{label}: chỉ cổng 80 và 443 được mở ra internet.", f"{label}: only ports 80 and 443 may be open to the internet.")
            if kind in ("aws_security_group", "aws_default_security_group") and re.search(r"\bingress\b[^}]*" + ANYWHERE, body, re.S): report("open_port", name, f"{label}: cổng mở ra internet.", f"{label}: a port is open to the internet.")
            if kind == "aws_security_group_rule" and '"ingress"' in body and re.search(ANYWHERE, body) and not (ports and ports <= {"80", "443"}): report("open_port", name, f"{label}: cổng mở ra internet.", f"{label}: a port is open to the internet.")
            if kind == "google_compute_firewall" and not re.search(r'direction\s*=\s*"EGRESS"', body) and re.search(r"source_ranges\s*=\s*\[[^\]]*" + ANYWHERE, body) and re.search(r"\ballow\s*\{", body): report("open_port", name, f"{label}: tường lửa mở ra internet.", f"{label}: the firewall is open to the internet.")
            if kind == "google_compute_region_instance_template" and "access_config" in body: report("public_exposure", name, "Máy chủ có địa chỉ công khai.", "Servers have a public address.")
            if kind.startswith("azurerm_network_security"):
                for rule in ([body] if kind.endswith("rule") else re.findall(r"security_rule\s*\{(.*?)\n  \}", body, re.S)):
                    if '"Inbound"' in rule and '"Allow"' in rule and re.search(r"source_address_prefix(?:es)?\s*=\s*\[?" + ANYWHERE, rule): report("open_port", name, f"{label}: quy tắc mạng mở ra internet.", f"{label}: a network rule is open to the internet.")
            if kind in ("aws_iam_policy", "aws_iam_role_policy") and re.search(r'"?Action"?\s*[:=]\s*\[?"\*"', body): report("wildcard_access", name, f"{label}: quyền dấu sao.", f"{label}: wildcard permission.")
            if kind.endswith(("iam_member", "iam_binding")) and re.search(r'"(?:allUsers|allAuthenticatedUsers)"|"roles/(?:owner|editor)"', body): report("wildcard_access", name, f"{label}: quyền quá rộng.", f"{label}: access is too broad.")
        for statement in re.findall(r"\bstatement\s*\{(.*?)\n  \}", text, re.S):
            if re.search(r'actions\s*=\s*\[\s*"\*"\s*\]', statement) and '"Deny"' not in statement: report("wildcard_access", name, "Chính sách cho phép mọi hành động.", "A policy allows every action.")
    return {"passed": not findings, "findings": findings, "files_checked": len(files)}
