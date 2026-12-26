"""Schema cac hanh dong K8s ma AI duoc phep DE XUAT (nguyen tac P3).

- Moi hanh dong la du lieu co cau truc, KHONG co truong nao chua lenh shell tu do.
- Moi chuoi trong hanh dong deu bi rang buoc bang enum hoac regex (ten K8s hop le, khong the bat dau bang "-").
- `extra="forbid"`: truong la (vi du "command") bi tu choi.
- Backend (khong phai AI) moi dung argv tu hanh dong da kiem tra: xem build_argv().
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

# Ten doi tuong K8s (DNS-1123 subdomain) va nhan (label): bat dau/ket thuc bang chu-so, khong the la "-flag"
_NAME = r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$"
_LABEL = r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$"
# Luong tai nguyen K8s: 500m, 1.5, 256Mi, 2Gi ...
_QUANTITY = r"^[0-9]+(\.[0-9]+)?(m|k|M|G|T|Ki|Mi|Gi|Ti)?$"

WorkloadKind = Literal["Deployment", "StatefulSet", "DaemonSet"]
ScalableKind = Literal["Deployment", "StatefulSet"]


class _Strict(BaseModel):
    # strict: khong tu ep kieu ("3" khong thanh 3); forbid: truong la bi tu choi
    model_config = ConfigDict(extra="forbid", strict=True)


class _Target(_Strict):
    namespace: str = Field(pattern=_LABEL)
    name: str = Field(pattern=_NAME)


# ------------------------------------------------------------------ patch_resource
class Quantities(_Strict):
    cpu: str | None = Field(default=None, pattern=_QUANTITY)
    memory: str | None = Field(default=None, pattern=_QUANTITY)


class ContainerResources(_Strict):
    limits: Quantities | None = None
    requests: Quantities | None = None


class ContainerPatch(_Strict):
    name: str = Field(pattern=_LABEL)
    resources: ContainerResources


class PodSpecPatch(_Strict):
    containers: list[ContainerPatch] = Field(min_length=1, max_length=10)


class TemplatePatch(_Strict):
    spec: PodSpecPatch


class SpecPatch(_Strict):
    template: TemplatePatch


class ResourcePatch(_Strict):
    """Chi cho phep vá resources.limits/requests cua container (khong cho image, command, env...)."""

    spec: SpecPatch


class PatchResource(_Target):
    type: Literal["patch_resource"]
    kind: WorkloadKind
    patch: ResourcePatch


# ------------------------------------------------------------------ cac hanh dong khac
class RolloutRestart(_Target):
    type: Literal["rollout_restart"]
    kind: WorkloadKind


class Scale(_Target):
    type: Literal["scale"]
    kind: ScalableKind
    replicas: int = Field(ge=0, le=100)


class RolloutUndo(_Target):
    type: Literal["rollout_undo"]
    kind: WorkloadKind
    to_revision: int | None = Field(default=None, ge=1, le=100000)


Action = Annotated[
    Union[PatchResource, RolloutRestart, Scale, RolloutUndo],
    Field(discriminator="type"),
]

ACTION_TYPES = ("patch_resource", "rollout_restart", "scale", "rollout_undo")


class EvidenceQuote(_Strict):
    """An exact excerpt. The backend checks it against stored evidence and records whether it matched."""

    source: Literal["pod", "events", "logs", "metrics", "owner", "gitops", "recent_changes", "error_patterns", "alert", "resource_usage"]
    quote: str = Field(min_length=4, max_length=400)


class RemediationStep(_Strict):
    """Guidance for a person. Never executed; executable changes only exist as typed actions."""

    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(max_length=1000)
    risk: Literal["low", "medium", "high"]
    verify: str = Field(default="", max_length=500)
    rollback: str = Field(default="", max_length=500)


CATEGORIES = Literal["application", "configuration", "resources", "image", "scheduling", "network",
                     "dependency", "storage", "rollout", "unknown"]


class Plan(_Strict):
    """Dau ra cua AI RCA Agent: giai thich (van ban tu do, KHONG duoc thuc thi) + danh sach hanh dong co cau truc."""

    root_cause: str = Field(max_length=2000)
    explanation: str = Field(max_length=4000)
    confidence: float = Field(ge=0.0, le=1.0)
    actions: list[Action] = Field(default_factory=list, max_length=5)
    category: CATEGORIES = "unknown"
    evidence: list[EvidenceQuote] = Field(default_factory=list, max_length=8)
    remediation: list[RemediationStep] = Field(default_factory=list, max_length=8)
    prevention: list[Annotated[str, Field(max_length=400)]] = Field(default_factory=list, max_length=6)
    missing_data: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=6)


_action_adapter: TypeAdapter[Any] = TypeAdapter(Action)


def parse_action(data: Any) -> Union[PatchResource, RolloutRestart, Scale, RolloutUndo]:
    """Kiem tra mot hanh dong; nem pydantic.ValidationError neu khong hop le."""
    return _action_adapter.validate_python(data)


# ------------------------------------------------------------------ bam noi dung (cho phe duyet)
def canonical_json(obj: Any) -> str:
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json", exclude_none=True)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ dung lenh (argv, khong qua shell)
def build_argv(action: Union[PatchResource, RolloutRestart, Scale, RolloutUndo]) -> list[str]:
    """Dung argv cho kubectl tu hanh dong DA KIEM TRA. Khong bao gio dung shell=True voi ket qua nay."""
    ref = f"{action.kind.lower()}/{action.name}"
    base = ["kubectl", "-n", action.namespace]
    if isinstance(action, RolloutRestart):
        return base + ["rollout", "restart", ref]
    if isinstance(action, Scale):
        return base + ["scale", ref, f"--replicas={action.replicas}"]
    if isinstance(action, RolloutUndo):
        argv = base + ["rollout", "undo", ref]
        if action.to_revision is not None:
            argv.append(f"--to-revision={action.to_revision}")
        return argv
    if isinstance(action, PatchResource):
        patch = canonical_json(action.patch)
        return base + ["patch", ref, "--type=strategic", "-p", patch]
    raise TypeError(f"Hanh dong khong ho tro: {type(action).__name__}")  # pragma: no cover


def json_schema() -> dict[str, Any]:
    return Plan.model_json_schema()
