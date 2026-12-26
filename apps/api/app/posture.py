"""Reliability and security checks over workload specs. Read-only, deterministic, no scores that hide the detail."""
from __future__ import annotations

from .clusters import KINDS, ClusterError

CHECKS = {
    "privileged": ("high", "Container chạy ở chế độ privileged", "Container runs privileged",
                   "Bỏ privileged, chỉ cấp đúng capability cần dùng", "Drop privileged mode and grant only the capabilities it needs"),
    "host_access": ("high", "Pod dùng hostPath, hostNetwork hoặc hostPID", "Pod uses hostPath, hostNetwork or hostPID",
                    "Dùng PVC hoặc emptyDir, và Service thay cho hostNetwork", "Use a PVC or emptyDir, and a Service instead of hostNetwork"),
    "run_as_root": ("medium", "Container có thể chạy bằng root", "Container may run as root",
                    "Đặt runAsNonRoot: true", "Set runAsNonRoot: true"),
    "no_memory_limit": ("high", "Thiếu memory limit", "No memory limit",
                        "Đặt memory limit theo mức dùng đo được để một pod không làm cạn RAM của node", "Set a memory limit from measured usage so one pod cannot exhaust the node"),
    "no_requests": ("medium", "Thiếu CPU hoặc memory request", "No CPU or memory request",
                    "Đặt request để scheduler xếp pod đúng chỗ", "Set requests so the scheduler can place the pod correctly"),
    "no_readiness": ("medium", "Thiếu readinessProbe", "No readinessProbe",
                     "Thêm readinessProbe để không nhận traffic khi chưa sẵn sàng", "Add a readinessProbe so traffic waits until the pod is ready"),
    "no_liveness": ("low", "Thiếu livenessProbe", "No livenessProbe",
                    "Thêm livenessProbe nếu ứng dụng có thể treo mà không thoát", "Add a livenessProbe if the application can hang without exiting"),
    "mutable_tag": ("medium", "Image dùng tag latest hoặc không có tag", "Image uses latest or has no tag",
                    "Ghim phiên bản hoặc digest để biết chính xác bản đang chạy", "Pin a version or digest so the running build is known"),
    "single_replica": ("medium", "Chỉ có một bản sao", "Only one replica",
                       "Chạy từ 2 bản sao và thêm PodDisruptionBudget nếu dịch vụ cần sẵn sàng liên tục", "Run at least two replicas with a PodDisruptionBudget if the service must stay available"),
}
ORDER = {"high": 0, "medium": 1, "low": 2}


def _mutable(image: str) -> bool:
    if "@sha256:" in image:
        return False
    tag = image.rsplit("/", 1)[-1].partition(":")[2]
    return tag in ("", "latest")


def inspect(kind: str, obj: dict) -> list[dict]:
    spec = obj.get("spec", {})
    pod = spec.get("template", {}).get("spec", {})
    found = []

    def add(check, container=None):
        found.append((check, container))
    if pod.get("hostNetwork") or pod.get("hostPID") or any("hostPath" in v for v in pod.get("volumes") or []):
        add("host_access")
    if kind == "Deployment" and spec.get("replicas", 1) == 1:
        add("single_replica")
    pod_context = pod.get("securityContext") or {}
    for c in pod.get("containers", []):
        name, context, resources = c.get("name"), c.get("securityContext") or {}, c.get("resources") or {}
        if context.get("privileged"): add("privileged", name)
        user = context.get("runAsUser", pod_context.get("runAsUser"))
        if not context.get("runAsNonRoot", pod_context.get("runAsNonRoot")) and not user: add("run_as_root", name)
        if not (resources.get("limits") or {}).get("memory"): add("no_memory_limit", name)
        requests = {**(resources.get("limits") or {}), **(resources.get("requests") or {})}  # a limit also sets the request
        if not requests.get("cpu") or not requests.get("memory"): add("no_requests", name)
        if not c.get("readinessProbe") and c.get("ports"): add("no_readiness", name)
        if not c.get("livenessProbe"): add("no_liveness", name)
        if _mutable(c.get("image", "")): add("mutable_tag", name)
    result = []
    for check, container in found:
        severity, vi, en, fix_vi, fix_en = CHECKS[check]
        result.append({"check": check, "severity": severity, "container": container, "title": {"vi": vi, "en": en}, "fix": {"vi": fix_vi, "en": fix_en}})
    return sorted(result, key=lambda f: ORDER[f["severity"]])


def scan(reader, namespace: str) -> dict:
    items, coverage = [], {}
    for kind in KINDS:
        try:
            workloads = reader.workloads(namespace, kind)
            coverage[kind] = "available"
        except ClusterError as error:
            coverage[kind] = error.code
            continue
        for obj in workloads:
            findings = inspect(kind, obj)
            items.append({"kind": kind, "name": obj["metadata"]["name"], "findings": findings})
    items.sort(key=lambda i: (min((ORDER[f["severity"]] for f in i["findings"]), default=3), -len(i["findings"]), i["name"]))
    counts = {level: sum(f["severity"] == level for i in items for f in i["findings"]) for level in ORDER}
    return {"namespace": namespace, "coverage": coverage, "workloads": len(items), "counts": counts, "items": items[:200],
            "omitted": max(0, len(items) - 200)}
