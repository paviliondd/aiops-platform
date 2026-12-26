"""Render sample designs so real tools can check the Terraform that the generator writes.

    python scripts/render_iac_samples.py OUTPUT_DIR [prefix]

Each folder gets a `plan.tftest.hcl`: `terraform test` then plans it against a simulated provider, which
catches mistakes that `terraform validate` cannot see. No cloud account is needed.
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("apps/api", "packages/actions-schema", "packages/scrubber"):
    sys.path.insert(0, str(ROOT / folder))

from app.iac_architect import Architecture, Compute as C, Database, LoadBalancer, parse  # noqa: E402
from app.iac_bundle import build  # noqa: E402

out = Path(sys.argv[1])
cases = {
 "aws-prompt": parse("tạo 2 EC2 trên 2 AZ có ALB chuẩn least privilege"),
 "aws-all-vm": Architecture(name="shop", environment="production", zones=3, compute=C(count=3, max_count=9, size="large"), load_balancer=LoadBalancer(domain="shop.example.com"), database=Database(), cache=True, storage=True, queue=True),
 "aws-nat-vm": Architecture(name="nat", compute=C(count=1), outbound_internet=True, database=Database(engine="mysql"), storage=True),
 "aws-ecs": Architecture(name="ecs", compute=C(kind="container", count=2, max_count=6), load_balancer=LoadBalancer(scheme="internal"), database=Database(), queue=True, cache=True, storage=True),
 "aws-ecs-nat": Architecture(name="ecsnat", compute=C(kind="container"), outbound_internet=True),
 "aws-eks": Architecture(name="eks", environment="staging", compute=C(kind="kubernetes", count=2, max_count=4), database=Database(), storage=True, cache=True, queue=True),
 "aws-data": Architecture(name="data", zones=1, database=Database(), cache=True, storage=True, queue=True),
}
for P in ("azure", "gcp"):
    dom = LoadBalancer(domain="shop.example.com")
    cases |= {f"{P}-vm": parse("tạo 2 máy ảo trên 2 AZ có load balancer", P),
     f"{P}-all": Architecture(provider=P, name="shop", environment="production", zones=3, compute=C(count=3, max_count=9, size="large"), load_balancer=dom, database=Database(), cache=True, storage=True, queue=True, outbound_internet=True),
     f"{P}-box": Architecture(provider=P, name="box", compute=C(kind="container", max_count=5), load_balancer=dom, database=Database(), storage=True, queue=True, cache=True),
     f"{P}-k8s": Architecture(provider=P, name="kube", compute=C(kind="kubernetes"), outbound_internet=True, database=Database(engine="mysql" if P=="gcp" else "postgres"), storage=True, cache=True, queue=True),
     f"{P}-data": Architecture(provider=P, name="data", database=Database(), cache=True, storage=True, queue=True)}
SAMPLE = {"certificate_arn": "arn:aws:acm:ap-southeast-1:123456789012:certificate/12345678-1234-1234-1234-123456789012", "image_tag": "1.0.0", "dns_zone": "example.com",
  "project": "demo-project-1", "domain": "app.example.com", "admin_ssh_public_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f", "key_vault_id": "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/a/providers/Microsoft.KeyVault/vaults/b",
 "certificate_secret_id": "https://demo.vault.azure.net/secrets/web", "database_admin_object_id": "00000000-0000-0000-0000-000000000000", "database_admin_name": "dba"}
only = sys.argv[2] if len(sys.argv) > 2 else ""
for name, plan in cases.items():
    if not name.startswith(only): continue
    r = build(plan, "vi" if "vm" in name else "en", SAMPLE)
    files, plan = r["files"], Architecture(**r["plan"])
    if not r["scan"]["passed"]: sys.exit(f"{name}: {r['scan']['findings']}")
    d = out / name; d.mkdir(parents=True, exist_ok=True)
    for f, text in files.items():
        if f == "backend.tf": continue
        p = d / f; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
    b = out / (plan.provider + "-boot-" + name); b.mkdir(exist_ok=True)
    (b / "main.tf").write_text(files["bootstrap/main.tf"]); (b / "t.auto.tfvars.json").write_text(json.dumps({**json.loads(files["bootstrap/terraform.tfvars.json"]), "github_repository": "acme/infra"}))
    shutil.rmtree(d / "bootstrap")
    print(name, len(files), r["cost"]["monthly_usd"], [u["en"] for u in r["cost"]["unpriced"]], r["missing_inputs"], r["not_covered"])
    mocks = {"aws": 'mock_data "aws_availability_zones" { defaults = { names = ["a", "b", "c"] } }|mock_data "aws_iam_policy_document" { defaults = { json = "{}" } }|mock_data "aws_partition" { defaults = { partition = "aws" } }|mock_data "aws_caller_identity" { defaults = { account_id = "123456789012" } }',
             "gcp": 'mock_data "google_compute_zones" { defaults = { names = ["a", "b", "c"] } }',
             "azure": 'mock_data "azurerm_client_config" { defaults = { tenant_id = "00000000-0000-0000-0000-000000000001" } }|mock_data "azurerm_subscription" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001" } }'}[plan.provider]
    prov = {"aws": "aws", "gcp": "google", "azure": "azurerm"}[plan.provider]
    body = "".join("  " + m + "\n" for m in mocks.split("|"))
    for x in (d, b): (x / "plan.tftest.hcl").write_text(f'mock_provider "{prov}" {{\n{body}}}\n\nrun "plan" {{\n  command = plan\n}}\n')
