"""Turn a plain request into a reviewed Terraform stack.

The request becomes a typed `Architecture` (by the AI provider, or by the offline parser below). The files
are then composed from Terraform blocks in `iac_blocks/`. The model never writes Terraform, so encryption,
private networking and per-flow access rules cannot be forgotten or talked away.
"""
from __future__ import annotations

import ipaddress
import json
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

BLOCKS = Path(__file__).resolve().parent / "iac_blocks"
PRIVATE = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
Provider = Literal["aws", "azure", "gcp"]
Size = Literal["small", "medium", "large", "xlarge"]
REGION = {"aws": r"[a-z]{2}(?:-[a-z]+){1,3}-[1-9][0-9]?", "azure": r"[a-z][a-z0-9]{3,30}", "gcp": r"[a-z]+-[a-z]+[1-9][0-9]?"}
DEFAULT_REGION = {"aws": "ap-southeast-1", "azure": "southeastasia", "gcp": "asia-southeast1"}
HOST = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}"
MACHINE = {"aws": r"[a-z][a-z0-9]{1,6}(?:-[a-z0-9]{1,6})?\.(?:nano|micro|small|medium|large|[0-9]{0,2}xlarge)", "azure": r"Standard_[A-Z][A-Za-z0-9]{1,12}(?:_v[1-9])?",
           "gcp": r"[a-z][0-9][a-z]?-(?:micro|small|medium|(?:standard|highmem|highcpu)-[0-9]{1,3})"}


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Compute(Strict):
    kind: Literal["vm", "container", "kubernetes"] = "vm"
    count: int = Field(default=2, ge=1, le=20, description="servers, containers or nodes that always run")
    max_count: int | None = Field(default=None, ge=1, le=50, description="set only when autoscaling is wanted")
    size: Size = "small"
    machine_type: str | None = Field(default=None, max_length=40, description="only when the request names an exact type")
    port: int = Field(default=8080, ge=1, le=65535)


class LoadBalancer(Strict):
    scheme: Literal["public", "internal"] = "public"
    domain: str | None = Field(default=None, max_length=200)
    waf: bool | None = Field(default=None, description="null lets the platform decide")


class Database(Strict):
    engine: Literal["postgres", "mysql"] = "postgres"
    size: Size = "small"
    storage_gb: int = Field(default=20, ge=20, le=4000)
    multi_zone: bool | None = Field(default=None, description="null lets the platform decide")


class Architecture(Strict):
    provider: Provider = "aws"
    name: str = Field(default="app", pattern=r"^[a-z][a-z0-9-]{1,22}[a-z0-9]$")
    environment: Literal["dev", "staging", "production"] = "dev"
    region: str | None = Field(default=None, max_length=32)
    project: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$", description="GCP project id")
    cidr: str = Field(default="10.40.0.0/16", max_length=18)
    zones: int = Field(default=2, ge=1, le=3)
    compute: Compute | None = None
    load_balancer: LoadBalancer | None = None
    database: Database | None = None
    cache: bool = False
    storage: bool = False
    queue: bool = False
    outbound_internet: bool = Field(default=False, description="servers must open connections to the internet")
    unsupported: list[Annotated[str, StringConstraints(min_length=1, max_length=160)]] = Field(default_factory=list, max_length=12,
        description="every requested item that no field above can express")


class ArchitectError(ValueError):
    def __init__(self, code: str): self.code = code; super().__init__(code)


def _t(vi: str, en: str) -> dict:
    return {"vi": vi, "en": en}


# ---------------------------------------------------------------- offline parser (Vietnamese and English)
WORDS = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
NUMBER = r"(\d{1,2}|" + "|".join(WORDS) + r")"
UNIT = r"(?:\s+(?:con|cai|chiec|may|private|small|linux|\w{1,4}\.\w+))*\s*[x×]?\s*"
MACHINES = r"(?:ec2|instances?|vms?|may ao|may chu|servers?|virtual machines?|compute engine|gce)"
UNSUPPORTED = {  # a request for these is reported, never silently dropped
    "lambda|cloud functions?|azure functions?|serverless functions?": "Functions (Lambda)", "dynamodb|cosmos ?db|firestore|mongo\\w*": "NoSQL database",
    "cloudfront|cdn|front door": "CDN", "kinesis|kafka|msk|event ?hubs?|pub/?sub": "Event streaming", "opensearch|elasticsearch": "OpenSearch",
    "vpn|direct ?connect|expressroute": "VPN / dedicated line", "efs|nfs|filestore": "Shared file system", "cognito": "Cognito",
    "api gateway": "API Gateway", "redshift|bigquery|synapse": "Data warehouse", "windows": "Windows servers", "oracle|sql ?server|mssql": "Oracle / SQL Server",
    "gpus?": "GPU servers", "multi.?region|da vung|disaster recovery": "Multi-region failover"}
CITIES = {"singapore": ("ap-southeast-1", "southeastasia", "asia-southeast1"), "tokyo": ("ap-northeast-1", "japaneast", "asia-northeast1"),
          "sydney": ("ap-southeast-2", "australiaeast", "australia-southeast1"), "virginia": ("us-east-1", "eastus", "us-east4"),
          "frankfurt": ("eu-central-1", "germanywestcentral", "europe-west3"), "hong ?kong": ("ap-east-1", "eastasia", "asia-east2"),
          "jakarta": ("ap-southeast-3", "indonesiacentral", "asia-southeast2"), "oregon": ("us-west-2", "westus2", "us-west1")}


def plain(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def _number(raw: str) -> int:
    return WORDS.get(raw) or int(raw)


def _wanted(pattern: str, text: str) -> re.Match | None:
    """First mention that is not refused, as in "không cần database" or "without a load balancer"."""
    for match in re.finditer(rf"(?<![\w-])(?:{pattern})(?![\w])", text):
        if not re.search(r"(?:\bkhong(?: can| dung| co| can den)?|\bbo|\bwithout|\bno|\bremove|\bxoa)\s+(?:\w+\s+){0,2}$", text[:match.start()]):
            return match
    return None


def _refused(pattern: str, text: str) -> bool:
    return bool(re.search(rf"(?<![\w-])(?:{pattern})(?![\w])", text)) and _wanted(pattern, text) is None


def facts(request: str) -> dict:
    """What the text states outright. Used offline, and to check that the model did not lose anything."""
    text = plain(request)
    out: dict = {}
    if _wanted(r"azure|aks|vnet|container apps?|application gateway", text): out["provider"] = "azure"
    elif _wanted(r"gcp|google cloud|gke|cloud run|cloud sql|compute engine|gce|gcs", text): out["provider"] = "gcp"
    elif _wanted(r"aws|ec2|alb|rds|s3|eks|ecs|fargate|elasticache|sqs", text): out["provider"] = "aws"
    if match := re.search(rf"\b{NUMBER}{UNIT}{MACHINES}\b", text): out["count"], out["kind"] = _number(match[1]), "vm"
    elif match := re.search(rf"\b{NUMBER}\s*(?:containers?|tasks?|replicas?|ban sao|nodes?|worker)\b", text): out["count"] = _number(match[1])
    if _wanted(r"eks|aks|gke|kubernetes|k8s", text): out["kind"] = "kubernetes"
    elif _wanted(r"ecs|fargate|containers?|cloud run|container apps?|docker", text): out["kind"] = "container"
    elif "kind" not in out and _wanted(MACHINES, text): out["kind"] = "vm"
    if match := re.search(rf"\b{NUMBER}\s*(?:azs?|availability zones?|zones?|vung(?: san sang)?)\b", text): out["zones"] = min(3, _number(match[1]))
    if match := re.search(rf"(?:tu\s+)?{NUMBER}\s*(?:-|den|to|toi)\s*{NUMBER}\s*{UNIT}(?:{MACHINES}|containers?|tasks?|nodes?)", text):
        out["count"], out["max_count"] = sorted((_number(match[1]), _number(match[2])))
    if match := re.search(rf"(?:toi da|max(?:imum)?|len den|up to)\s*{NUMBER}\b", text): out["max_count"] = _number(match[1])
    if _wanted(r"auto.?scal\w*|asg|tu dong (?:mo rong|scale|co gian)|co gian", text): out["autoscale"] = True
    if match := _wanted(r"albs?|(?:application |internal |public )?load.?balancers?|application gateway|can bang tai|lb", text):
        around = text[max(0, match.start() - 14):match.end() + 14]
        out["load_balancer"] = "internal" if re.search(r"internal|noi bo|private", around) else "public"
    if match := _wanted(r"postgres(?:ql)?|mysql|mariadb|rds|databases?|co so du lieu|cloud sql|db", text):
        out["database"] = "mysql" if _wanted("mysql|mariadb", text) else "postgres"
    if re.search(r"multi.?az|(?:db|database|rds) (?:du phong|standby|ha)|standby", text):
        if out.get("database"): out["db_multi_zone"] = True
        out.setdefault("zones", 2)
    for key, pattern in (("cache", "redis|valkey|cache|elasticache|memorystore|memcached?"), ("storage", "s3|buckets?|blob|object storage|gcs|cloud storage"),
                         ("queue", "sqs|queues?|hang doi|message queue|service bus"), ("outbound_internet", "nat|ra internet|internet access|goi ra ngoai|outbound(?: internet)?"), ("waf", "waf")):
        if _wanted(pattern, text): out[key] = True
    if _wanted(r"prod(?:uction)?|chay that|san pham that", text): out["environment"] = "production"
    elif _wanted(r"staging|uat", text): out["environment"] = "staging"
    elif _wanted(r"dev(?:elopment)?|thu nghiem|test", text): out["environment"] = "dev"
    if match := re.search(r"(?:\bten(?: la)?|\bnamed?|\bcalled|\bstack)\s+[\"'`]?([a-z][a-z0-9-]{1,22}[a-z0-9])\b", text):
        if match[1] not in ("mien", "la", "ten", "gom", "voi", "with"): out["name"] = match[1]
    if match := re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})\b", text): out["cidr"] = match[1]
    if match := re.search(r"(?:port|cong)\s*:?\s*(\d{2,5})\b", text): out["port"] = int(match[1])
    if match := re.search(rf"(?:domain|ten mien|https?://|host(?:name)?)\s*:?\s*({HOST})", text): out["domain"] = match[1]
    if match := re.search(r"(?:project(?: id)?|du an)\s*:?\s*([a-z][a-z0-9-]{4,28}[a-z0-9])\b", text): out["project"] = match[1]
    provider = out.get("provider", "aws")
    for pattern, regions in CITIES.items():
        if re.search(pattern, text): out["region"] = regions[("aws", "azure", "gcp").index(provider)]
    pattern = {"aws": r"\b((?:us|eu|ap|sa|ca|me|af|il|mx)-(?:[a-z]+-){1,2}[1-9])\b", "gcp": r"\b((?:us|europe|asia|australia|southamerica|northamerica|me|africa)-[a-z]+[1-9][0-9]?)\b",
               "azure": r"\b(southeastasia|eastasia|japaneast|japanwest|koreacentral|australiaeast|eastus2?|westus[23]?|centralus|northeurope|westeurope|uksouth|germanywestcentral|francecentral|swedencentral|centralindia)\b"}[provider]
    if match := re.search(pattern, text): out["region"] = match[1]
    if match := re.search(rf"\b({MACHINE[provider]})\b", request if provider == "azure" else text):
        if not re.search(r"(?:db|cache)\.$", (request if provider == "azure" else text)[:match.start()]): out["machine_type"] = match[1]
    for size in ("small", "medium", "large", "xlarge"):
        if re.search(rf"\b(?:size|co|loai|cau hinh)\s+{size}\b", text): out["size"] = size
    out["unsupported"] = [label for pattern, label in UNSUPPORTED.items() if _wanted(pattern, text)]
    out["removed"] = [key for key, pattern in (("load_balancer", r"albs?|load.?balancers?|can bang tai"), ("database", r"postgres(?:ql)?|mysql|rds|databases?|co so du lieu|db"),
                                                ("cache", "redis|cache|valkey"), ("storage", "s3|buckets?"), ("queue", "sqs|queues?|hang doi"), ("outbound_internet", "nat")) if _refused(pattern, text)]
    return out


def parse(request: str, provider: str | None = None, base: Architecture | None = None) -> Architecture:
    """Build an architecture without a model. With `base`, only what the text mentions changes."""
    found = facts(request)
    data = (base or Architecture()).model_dump()
    if provider and base is None: data["provider"] = provider
    if "provider" in found: data["provider"] = found["provider"]
    if base and data["provider"] != base.provider: data["region"] = None; data["compute"] and data["compute"].update(machine_type=None)
    for key in ("name", "environment", "region", "project", "cidr", "zones", "cache", "storage", "queue", "outbound_internet"):
        if key in found: data[key] = found[key]
    wants_compute = found.keys() & {"kind", "count", "max_count", "autoscale", "machine_type", "load_balancer"}
    if wants_compute:
        compute = data["compute"] or Compute().model_dump()
        for source, target in (("kind", "kind"), ("count", "count"), ("max_count", "max_count"), ("port", "port"), ("size", "size"), ("machine_type", "machine_type")):
            if source in found: compute[target] = found[source]
        if found.get("autoscale") and not compute["max_count"]: compute["max_count"] = min(50, compute["count"] * 3)
        data["compute"] = compute
    if "load_balancer" in found or (data["load_balancer"] and found.keys() & {"domain", "waf"}):
        balancer = data["load_balancer"] or LoadBalancer().model_dump()
        if "load_balancer" in found: balancer["scheme"] = found["load_balancer"]
        for key in ("domain", "waf"):
            if key in found: balancer[key] = found[key]
        data["load_balancer"] = balancer
    if "database" in found:
        database = data["database"] or Database().model_dump()
        database["engine"] = found["database"]
        if "db_multi_zone" in found: database["multi_zone"] = True
        data["database"] = database
    for key in found["removed"]: data[key] = False if key in ("cache", "storage", "queue", "outbound_internet") else None
    data["unsupported"] = found["unsupported"]
    if base is None and not (data["compute"] or data["database"] or data["cache"] or data["storage"] or data["queue"]) and not re.search(r"\b(vpc|vnet|network|mang)\b", plain(request)):
        raise ArchitectError("iac_request_not_understood")
    return Architecture.model_validate(data)


def lost_facts(request: str, plan: Architecture) -> list[str]:
    """Explicit statements in the request that the model's answer contradicts."""
    found, lost = facts(request), []
    compute = plan.compute
    for key, actual in (("count", compute and compute.count), ("kind", compute and compute.kind), ("max_count", compute and compute.max_count), ("zones", plan.zones), ("cidr", plan.cidr),
                        ("name", plan.name), ("environment", plan.environment), ("region", plan.region), ("machine_type", compute and compute.machine_type),
                        ("load_balancer", plan.load_balancer and plan.load_balancer.scheme), ("database", plan.database and plan.database.engine), ("cache", plan.cache or None),
                        ("storage", plan.storage or None), ("queue", plan.queue or None)):
        if key in found and found[key] != actual: lost.append(f"{key}: the request says {found[key]}, the answer says {actual}")
    if found["unsupported"] and not plan.unsupported: lost.append(f"unsupported: must mention {', '.join(found['unsupported'])}")
    return lost


# ---------------------------------------------------------------- sizing
VM = {"aws": ("t3.small", "t3.medium", "m7i.large", "m7i.xlarge"), "azure": ("Standard_B2s", "Standard_B2ms", "Standard_D2s_v5", "Standard_D4s_v5"), "gcp": ("e2-small", "e2-medium", "n2-standard-2", "n2-standard-4")}
NODE = {"aws": ("t3.medium", "t3.large", "m7i.large", "m7i.xlarge"), "azure": ("Standard_D2s_v5", "Standard_D2s_v5", "Standard_D4s_v5", "Standard_D8s_v5"), "gcp": ("e2-medium", "e2-standard-2", "n2-standard-2", "n2-standard-4")}
DB = {"aws": ("db.t4g.small", "db.t4g.medium", "db.m7g.large", "db.m7g.xlarge"), "azure": ("B_Standard_B2s", "GP_Standard_D2ds_v5", "GP_Standard_D4ds_v5", "GP_Standard_D8ds_v5"),
      "gcp": ("db-custom-1-3840", "db-custom-2-7680", "db-custom-4-15360", "db-custom-8-30720")}
SIZES = ("small", "medium", "large", "xlarge")


def limits(plan: Architecture) -> list[dict]:
    """Remove what this generator cannot build for the chosen cloud, and say so."""
    out = [_t(f"{item}: chưa sinh được, bạn cần bổ sung thủ công.", f"{item}: not generated, add it yourself.") for item in plan.unsupported]
    if plan.provider != "aws" and plan.load_balancer and plan.load_balancer.scheme == "internal" and not (plan.provider == "azure" and plan.compute and plan.compute.kind == "container"):
        plan.load_balancer = None
        out.append(_t("Bộ cân bằng tải nội bộ hiện chỉ sinh được cho AWS.", "Internal load balancers are generated for AWS only."))
    if plan.provider == "azure" and plan.database and plan.database.engine == "mysql":
        plan.database = None
        out.append(_t("MySQL trên Azure chưa sinh được. Hãy dùng PostgreSQL, loại này đăng nhập không cần mật khẩu.", "MySQL is not generated for Azure. Use PostgreSQL, which signs in without a password."))
    return out


def normalize(plan: Architecture) -> tuple[Architecture, list[dict]]:
    """Fill gaps and correct what the cloud cannot do. Every change is reported, none is silent."""
    plan, notes = plan.model_copy(deep=True), []
    try:
        network = ipaddress.IPv4Network(plan.cidr)
    except ValueError:
        raise ArchitectError("iac_cidr_invalid") from None
    if not 16 <= network.prefixlen <= 20 or not any(network.subnet_of(p) for p in PRIVATE): raise ArchitectError("iac_cidr_invalid")
    if plan.region and not re.fullmatch(REGION[plan.provider], plan.region): raise ArchitectError("iac_region_invalid")
    if not plan.region:
        plan.region = DEFAULT_REGION[plan.provider]
        notes.append(_t(f"Chưa nêu vùng nên dùng {plan.region}.", f"No region was given, so {plan.region} is used."))
    compute, balancer = plan.compute, plan.load_balancer
    if compute and compute.machine_type and not re.fullmatch(MACHINE[plan.provider], compute.machine_type): raise ArchitectError("iac_machine_type_invalid")
    if balancer and not compute: raise ArchitectError("iac_load_balancer_needs_compute")
    if balancer and balancer.domain:
        balancer.domain = balancer.domain.lower()
        if not re.fullmatch(HOST, balancer.domain): raise ArchitectError("iac_domain_invalid")
    if compute:
        if compute.max_count is not None and compute.max_count <= compute.count: compute.max_count = None
        if compute.port < 1024:
            notes.append(_t(f"Cổng {compute.port} cần quyền root nên ứng dụng chạy ở cổng 8080. Người dùng vẫn truy cập qua HTTPS 443.",
                            f"Port {compute.port} needs root, so the application uses 8080. People still connect over HTTPS on 443."))
            compute.port = 8080
        if compute.kind == "vm" and compute.count < plan.zones and compute.max_count is None and plan.zones > 1:
            notes.append(_t(f"Chỉ có {compute.count} máy cho {plan.zones} vùng sẵn sàng, nên một số vùng chưa có máy.", f"{compute.count} server(s) cannot cover {plan.zones} zones, so some zones stay empty."))
        if compute.kind == "kubernetes" and balancer:
            notes.append(_t("Với Kubernetes, bộ cân bằng tải do Ingress trong cụm tạo ra, nên không có tệp riêng.", "With Kubernetes, an Ingress inside the cluster creates the load balancer, so there is no separate file for it."))
            plan.load_balancer = balancer = None
    if plan.zones < 2 and (balancer or (compute and compute.kind == "kubernetes")):
        plan.zones = 2
        notes.append(_t("Bộ cân bằng tải và Kubernetes cần ít nhất hai vùng sẵn sàng, nên đã đổi thành 2.", "Load balancers and Kubernetes need at least two zones, so this was changed to 2."))
    if balancer and balancer.waf is None: balancer.waf = balancer.scheme == "public"
    if balancer and balancer.scheme == "internal" and balancer.waf:
        balancer.waf = False
        notes.append(_t("WAF chỉ gắn cho bộ cân bằng tải công khai.", "The web application firewall is attached to public load balancers only."))
    if plan.database and plan.database.multi_zone is None: plan.database.multi_zone = plan.environment == "production"
    if compute and compute.kind == "kubernetes" and not plan.outbound_internet:
        plan.outbound_internet = True
        notes.append(_t("Node Kubernetes cần tải image nên đã bật đường ra internet qua NAT.", "Kubernetes nodes must download images, so outbound access through NAT is on."))
    if balancer is None and compute and compute.kind != "kubernetes" and not plan.unsupported:
        notes.append(_t("Không có bộ cân bằng tải nên chưa ai truy cập được ứng dụng từ bên ngoài. Hãy thêm nếu cần.", "Without a load balancer nobody can reach the application from outside. Add one if you need it."))
    return plan, notes


# ---------------------------------------------------------------- composition
def _preprocess(text: str, flags: set[str]) -> str:
    """Keep or drop whole lines between `#if flag`, `#else` and `#endif`."""
    lines, keep = [], [True]
    for line in text.splitlines():
        word = line.strip()
        if word.startswith("#if "): keep.append(keep[-1] and word[4:].strip() in flags)
        elif word == "#else": keep[-1] = keep[-2] and not keep[-1]
        elif word == "#endif": keep.pop()
        elif keep[-1]: lines.append(line)
    if len(keep) != 1: raise RuntimeError("unbalanced #if in Terraform block")
    return "\n".join(lines) + "\n"


def _wiring(values: dict[str, str]) -> str:
    width = max(map(len, values))
    return "# How the parts of this design connect.\nlocals {\n" + "".join(f"  {k.ljust(width)} = {v}\n" for k, v in values.items()) + "}\n"


def _aws(plan: Architecture):
    c, lb, db = plan.compute, plan.load_balancer, plan.database
    vm, box, k8s = (c is not None and c.kind == kind for kind in ("vm", "container", "kubernetes"))
    nat, scaled = plan.outbound_internet and c is not None, vm and c.max_count is not None
    endpoints = (vm or box) and not nat
    files = {"main.tf": ["main"], "encryption.tf": ["encryption"], "network.tf": ["network"]}
    public = nat or (lb and lb.scheme == "public")
    if public: files["network.tf"].append("public_network")
    if nat: files["network.tf"].append("nat")
    if vm or box: files["network.tf"].append("s3_endpoint")
    if endpoints: files["network.tf"].append("endpoints")
    if db or plan.cache: files["network.tf"].append("data_network")
    # Data services need a caller to grant access to, even when no compute was requested.
    if not k8s and (c or db or plan.cache): files["application.tf"] = ["app_access"]
    if vm: files["application.tf"] += ["vm_role", "vm_autoscale" if scaled else "vm_fixed"]
    if box: files["application.tf"] += ["container"]
    if k8s: files["kubernetes.tf"] = ["kubernetes"]
    if lb:
        files["load_balancer.tf"] = ["load_balancer", "lb_public" if lb.scheme == "public" else "lb_internal", "certificate_domain" if lb.domain else "certificate_existing"]
        if vm and not scaled: files["load_balancer.tf"].append("vm_fixed_lb")
        if lb.waf: files["firewall.tf"] = ["waf"]
    if db: files["database.tf"] = ["database"] + (["app_database_access"] if c else [])
    if plan.cache: files["cache.tf"] = ["cache"] + (["app_cache_access"] if c else [])
    if plan.storage: files["storage.tf"] = ["storage"] + (["app_storage_access"] if c else [])
    if plan.queue: files["queue.tf"] = ["queue"] + (["app_queue_access"] if c else [])
    if lb or plan.storage: files["logs.tf"] = ["log_bucket"]

    size = SIZES.index(c.size) if c else 0
    values: dict = {"name": plan.name, "environment": plan.environment, "region": plan.region, "cidr": plan.cidr, "zones": plan.zones}
    required: list[dict] = []
    wiring: dict[str, str] = {}
    if "application.tf" in files: values["app_port"] = c.port if c else 8080
    if vm: values |= {"instance_type": c.machine_type or VM["aws"][size], "app_count": c.count}
    if scaled: values["app_max"] = c.max_count
    if box:
        cpu, memory = ((256, 512), (512, 1024), (1024, 2048), (2048, 4096))[size]
        values |= {"app_count": c.count, "app_max": c.max_count or c.count, "task_cpu": cpu, "task_memory": memory}
        required.append({"name": "image_tag", "help": _t("Phiên bản image cần chạy, ví dụ 1.0.0 hoặc mã commit.", "Image version to run, such as 1.0.0 or a commit id.")})
    if k8s: values |= {"node_type": c.machine_type or NODE["aws"][size], "node_count": c.count, "node_max": c.max_count or c.count}
    if lb:
        values["allowed_cidrs"] = ["0.0.0.0/0"] if lb.scheme == "public" else [plan.cidr]
        wiring["lb_target_type"] = json.dumps("instance" if vm else "ip")
        if lb.domain:
            values |= {"domain": lb.domain}
            required.append({"name": "dns_zone", "help": _t(f"Hosted zone Route 53 chứa {lb.domain}, ví dụ {'.'.join(lb.domain.split('.')[-2:])}.", f"Route 53 hosted zone that contains {lb.domain}, such as {'.'.join(lb.domain.split('.')[-2:])}.")})
        else:
            required.append({"name": "certificate_arn", "help": _t("ARN chứng chỉ ACM cùng vùng. Hệ thống không phục vụ HTTP không mã hóa. Hoặc nêu tên miền trong yêu cầu để tự tạo chứng chỉ.",
                                                                    "ARN of an ACM certificate in the same region. Plain HTTP is never served. Or name a domain in the request to have a certificate created.")})
    if scaled: wiring["app_health_check"] = json.dumps("ELB" if lb else "EC2")
    if scaled or box: wiring["app_target_groups"] = "[aws_lb_listener.https.default_action[0].target_group_arn]" if lb else "[]"
    if endpoints:
        services = (["ssm", "ssmmessages"] if vm else ["ecr.api", "ecr.dkr", "logs"]) + (["secretsmanager"] if db else []) + (["sqs"] if plan.queue else [])
        wiring["endpoint_services"] = f"toset({json.dumps(services)})"
    if db: values |= {"db_engine": db.engine, "db_instance_class": DB["aws"][SIZES.index(db.size)], "db_storage_gb": db.storage_gb, "db_multi_az": db.multi_zone}
    if plan.cache: values["cache_node_type"] = ("cache.t4g.small", "cache.t4g.medium", "cache.m7g.large", "cache.m7g.xlarge")[size]
    if wiring: files["wiring.tf"] = [_wiring(wiring)]
    return files, values, required, {name for name, on in (("endpoints", endpoints), ("kubernetes", k8s)) if on}


def _azure(plan: Architecture):
    c, lb, db = plan.compute, plan.load_balancer, plan.database
    vm, box, k8s = (c is not None and c.kind == kind for kind in ("vm", "container", "kubernetes"))
    size, values = SIZES.index(c.size) if c else 0, {"name": plan.name, "environment": plan.environment, "region": plan.region, "cidr": plan.cidr, "zones": plan.zones}
    required: list[dict] = []
    wiring: dict[str, str] = {}
    files = {"main.tf": ["main"], "network.tf": ["network"]}
    if plan.outbound_internet and c: files["network.tf"].append("nat")
    if plan.storage or plan.cache:
        files["network.tf"].append("endpoints")
        services = []
        if plan.storage: services.append('storage = { id = azurerm_storage_account.data.id, part = "blob", zone = "privatelink.blob.core.windows.net" }')
        if plan.cache: services.append('cache = { id = azurerm_managed_redis.main.id, part = "redisEnterprise", zone = "privatelink.redis.azure.net" }')
        wiring["private_services"] = "{ " + ", ".join(services) + " }"
    if c: files["application.tf"] = ["identity"]
    if vm:
        files["application.tf"] += ["vm"] + (["vm_autoscale"] if c.max_count else [])
        values |= {"app_port": c.port, "app_count": c.count, "machine_type": c.machine_type or VM["azure"][size]}
        if c.max_count: values["app_max"] = c.max_count
        required.append({"name": "admin_ssh_public_key", "help": _t("Khóa SSH công khai. Azure bắt buộc khi tạo máy; cổng SSH vẫn đóng.", "SSH public key. Azure requires one at creation; the SSH port stays closed.")})
    if box:
        files["application.tf"] += ["container"]
        cpu, memory = ((0.5, "1Gi"), (1, "2Gi"), (2, "4Gi"), (4, "8Gi"))[size]
        values |= {"app_port": c.port, "app_count": c.count, "app_max": c.max_count or c.count, "task_cpu": cpu, "task_memory": memory}
        wiring |= {"public_app": json.dumps(bool(lb and lb.scheme == "public")), "app_reachable": json.dumps(bool(lb))}
        required.append({"name": "image_tag", "help": _t("Phiên bản image cần chạy, ví dụ 1.0.0 hoặc mã commit.", "Image version to run, such as 1.0.0 or a commit id.")})
    if k8s:
        files["kubernetes.tf"] = ["kubernetes"]
        values |= {"node_type": c.machine_type or NODE["azure"][size], "node_count": c.count, "node_max": c.max_count or c.count}
    if vm and lb:
        files["load_balancer.tf"] = ["load_balancer"]
        values["allowed_cidrs"] = ["0.0.0.0/0"]
        required += [{"name": "key_vault_id", "help": _t("Resource ID của Key Vault chứa chứng chỉ HTTPS.", "Resource ID of the Key Vault that holds the HTTPS certificate.")},
                     {"name": "certificate_secret_id", "help": _t("Secret identifier của chứng chỉ, bỏ phần phiên bản.", "Secret identifier of the certificate, without the version.")}]
    if db:
        files["database.tf"] = ["database"]
        steps = [g for g in (32, 64, 128, 256, 512, 1024, 2048, 4096) if g >= db.storage_gb]
        values |= {"db_sku": DB["azure"][max(SIZES.index(db.size), 1 if db.multi_zone else 0)], "db_storage_mb": steps[0] * 1024, "db_multi_zone": db.multi_zone}
        required += [{"name": "database_admin_object_id", "help": _t("Object ID của nhóm Entra ID quản trị database.", "Object ID of the Entra ID group that administers the database.")},
                     {"name": "database_admin_name", "help": _t("Tên hiển thị của nhóm đó.", "Display name of that group.")}]
    if plan.cache:
        files["cache.tf"] = ["cache"] + (["app_cache_access"] if c else [])
        values["cache_sku"] = ("Balanced_B0", "Balanced_B1", "Balanced_B5", "Balanced_B10")[size]
    if plan.storage: files["storage.tf"] = ["storage"] + (["app_storage_access"] if c else [])
    if plan.queue: files["queue.tf"] = ["queue"] + (["app_queue_access"] if c else [])
    if wiring: files["wiring.tf"] = [_wiring(wiring)]
    return files, values, required, {n for n, on in (("vm", vm), ("container", box), ("lb", vm and lb)) if on}


def _gcp(plan: Architecture):
    c, lb, db = plan.compute, plan.load_balancer, plan.database
    vm, box, k8s = (c is not None and c.kind == kind for kind in ("vm", "container", "kubernetes"))
    size, values = SIZES.index(c.size) if c else 0, {"name": plan.name, "environment": plan.environment, "region": plan.region, "cidr": plan.cidr, "zones": plan.zones}
    required: list[dict] = []
    if plan.project: values["project"] = plan.project
    else: required.append({"name": "project", "help": _t("Project ID của Google Cloud.", "Google Cloud project ID.")})
    files = {"main.tf": ["main"], "network.tf": ["network"]}
    if plan.outbound_internet and c: files["network.tf"].append("nat")
    if db or plan.cache: files["network.tf"].append("private_services")
    apis = {"compute", "iam", "logging", "monitoring"} | ({"servicenetworking"} if db or plan.cache else set()) | ({"sqladmin"} if db else set()) | ({"redis"} if plan.cache else set())
    apis |= ({"run", "artifactregistry"} if box else set()) | ({"container"} if k8s else set()) | ({"pubsub"} if plan.queue else set()) | ({"iap", "oslogin"} if vm else set()) | ({"storage"} if plan.storage else set())
    wiring = {"apis": f"toset({json.dumps(sorted(apis))})"}
    if c: files["application.tf"] = ["identity"]
    if vm:
        files["application.tf"] += ["vm"] + (["vm_autoscale"] if c.max_count else [])
        values |= {"app_port": c.port, "app_count": c.count, "machine_type": c.machine_type or VM["gcp"][size]}
        if c.max_count: values["app_max"] = c.max_count
    if box:
        files["application.tf"] += ["container"] + (["container_lb"] if lb else [])
        cpu, memory = (("1", "512Mi"), ("1", "1Gi"), ("2", "2Gi"), ("4", "8Gi"))[size]
        values |= {"app_port": c.port, "app_count": c.count, "app_max": max(c.max_count or 0, c.count), "task_cpu": cpu, "task_memory": memory}
        wiring |= {"app_public": json.dumps(bool(lb)), "app_ingress": json.dumps("INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER" if lb else "INGRESS_TRAFFIC_INTERNAL_ONLY")}
        required.append({"name": "image_tag", "help": _t("Phiên bản image cần chạy, ví dụ 1.0.0 hoặc mã commit.", "Image version to run, such as 1.0.0 or a commit id.")})
    if k8s:
        files["kubernetes.tf"] = ["kubernetes"]
        values |= {"node_type": c.machine_type or NODE["gcp"][size], "node_count": c.count, "node_max": c.max_count or c.count}
    if lb:
        files["load_balancer.tf"] = ["load_balancer"]
        values["allowed_cidrs"] = ["0.0.0.0/0"]
        if lb.domain: values["domain"] = lb.domain
        else: required.append({"name": "domain", "help": _t("Tên miền của ứng dụng, để Google cấp chứng chỉ HTTPS.", "Host name of the application, so Google can issue the HTTPS certificate.")})
    if db:
        files["database.tf"] = ["database"] + (["app_database_access"] if c else [])
        values |= {"db_engine": db.engine, "db_tier": DB["gcp"][SIZES.index(db.size)], "db_storage_gb": db.storage_gb, "db_multi_zone": db.multi_zone}
    if plan.cache: files["cache.tf"], values["cache_gb"] = ["cache"], (1, 2, 6, 13)[size]
    if plan.storage: files["storage.tf"] = ["storage"] + (["app_storage_access"] if c else [])
    if plan.queue: files["queue.tf"] = ["queue"] + (["app_queue_access"] if c else [])
    files["wiring.tf"] = [_wiring(wiring)]
    return files, values, required, {n for n, on in (("vm", vm), ("kubernetes", k8s), ("scaled", vm and c.max_count), ("postgres", db and db.engine == "postgres")) if on}


def compose(plan: Architecture) -> tuple[dict[str, str], list[dict]]:
    """Terraform files for a normalized plan, plus the inputs only the owner can provide."""
    layout, values, required, flags = {"aws": _aws, "azure": _azure, "gcp": _gcp}[plan.provider](plan)
    files = {}
    for name, blocks in layout.items():
        parts = [b if "\n" in b else (BLOCKS / plan.provider / f"{b}.tf").read_text(encoding="utf-8") for b in blocks]
        files[name] = "\n".join(_preprocess(p, flags).strip() + "\n" for p in parts)
    files["terraform.tfvars.json"] = json.dumps(values, indent=2) + "\n"
    return files, required
