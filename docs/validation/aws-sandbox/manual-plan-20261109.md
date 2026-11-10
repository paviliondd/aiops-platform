# AWS sandbox manual preflight and plan

**When:** 2026-11-09 15:22 ICT  
**AWS account/region:** `318767730158` / `ap-southeast-2`  
**Execution:** AWS CloudShell using the active federated `AccountFullAccessRole` session. No static credentials were created or copied.

## Existing bucket checks

| Setting | `aiops-state` | `aiops-flow` |
| --- | --- | --- |
| Region | `ap-southeast-2` | `ap-southeast-2` |
| S3 Block Public Access | All four flags enabled | All four flags enabled |
| Object ownership | `BucketOwnerEnforced` | `BucketOwnerEnforced` |
| Default encryption | SSE-KMS | SSE-S3 / AES256 |
| Versioning | Enabled | Not required for the state backend |

The state key is `arn:aws:kms:ap-southeast-2:318767730158:key/784cae87-2e41-4cb1-a13e-669014bd3235`. Automatic rotation is enabled with a 365-day period; the reported next rotation is 2027-11-09.

## Terraform plan

- Terraform `1.11.4`, archive SHA-256 checked against HashiCorp's official release checksum manifest.
- AWS provider `5.100.0`, initialized with the template's pinned version.
- Source structure matches the retained IaC template in Git commit `c5629da` (`templates/aws/private-network`); this workspace currently does not contain the Terraform template files.
- Inputs: name `aiops-sandbox-vpc`, CIDR `10.24.0.0/16`, region `ap-southeast-2`.
- Existing VPC inventory contained the default `172.31.0.0/16` VPC; the proposed CIDR does not overlap it.
- `terraform init -backend=false`, `terraform validate`, and `terraform plan` succeeded.
- Plan summary: **1 to add, 0 to change, 0 to destroy** (`aws_vpc.private`; DNS support and DNS hostnames enabled; Name tag `aiops-sandbox-vpc`).
- Plan SHA-256: `b1086a363166286f5e506f5020ca56b56f27f8383c073371ce197db76b8fa90a`.
- Plan binary is at `/tmp/aiops-sandbox-plan/plan.tfplan` inside the current CloudShell session. It uses a temporary local backend; no state object or AWS infrastructure was written.

## Gates still open

This is not an approved apply artifact. OPA and Checkov were not run on it, the project's exact-plan approval/executor path is not connected, the remote S3 backend and lock behavior have not been tested, and no `terraform apply` was run. The GitHub OIDC provider/role remain blocked by Organizations SCP `p-xj60wscm`. Keep this plan for review only; regenerate it after the state backend and approved identity are configured because plans are environment-specific and short-lived.
