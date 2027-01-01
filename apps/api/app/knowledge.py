"""Built-in diagnosis rules. Deterministic, offline, and always available without an AI provider.

Each rule reads collected evidence and returns facts it can point to. Text is fixed and bilingual;
values taken from evidence appear only in `facts`, never as instructions. Suggested read-only checks
are assembled here from validated names, so nothing from a log line can reach a command.
"""
from __future__ import annotations

import json
import re

NAME = re.compile(r"[a-z0-9](?:[-a-z0-9.]{0,251}[a-z0-9])?")
KIND = re.compile(r"[A-Z][A-Za-z]{2,40}")


def _t(vi: str, en: str) -> dict:
    return {"vi": vi, "en": en}


def _step(vi, en, risk="low"):
    return {"title": _t(vi, en), "risk": risk}


def _excerpt(text: str, match: re.Match) -> str:
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.end())
    return text[start: end if end != -1 else len(text)].strip()[:300]


class Context:
    def __init__(self, incident):
        self.signals = set(incident.get("signals", []))
        evidence = incident.get("evidence") or {}
        self.evidence = evidence
        logs = evidence.get("logs") or {}
        samples = [str(p.get("sample", "")) for p in evidence.get("error_patterns") or []]
        self.logs = "\n".join([*samples, *(str(v) for v in logs.values())])
        self.events = "\n".join(f"{e.get('reason')}: {e.get('message', '')}" for e in evidence.get("events") or [])
        status = (evidence.get("pod") or {}).get("status") or {}
        self.containers = (status.get("containerStatuses") or []) + (status.get("initContainerStatuses") or [])
        self.changes = evidence.get("recent_changes") or []

    def exit_codes(self):
        codes = {}
        for container in self.containers:
            for state in (container.get("state") or {}, container.get("lastState") or {}):
                code = (state.get("terminated") or {}).get("exitCode")
                if isinstance(code, int):
                    codes[container.get("name", "?")] = code
        return codes

    def find(self, pattern, where):
        return re.search(pattern, where, re.IGNORECASE)


# Each entry: (rule id, category, weight, matcher, title, cause, steps). Matcher returns a facts dict or None.
PASSING = re.compile(r"^(?!.*\b(?:ERROR|FATAL)\b).*(?:\b(?:WARN|WARNING|INFO|DEBUG)\b|\b(?:will retry|retrying|sẽ thử lại)\b)", re.IGNORECASE)


def _log(pattern):
    def match(ctx):
        found = [_excerpt(ctx.logs, m) for m in re.finditer(pattern, ctx.logs, re.IGNORECASE)]
        if not found: return None
        serious = next((line for line in found if not PASSING.search(line)), None)
        # The application went on after a warning, so it is a weaker lead than the line it died with.
        return {"log_line": serious} if serious else {"log_line": found[0], "only_a_warning": True}
    return match


def _event(pattern, signal=None):
    def match(ctx):
        if signal and signal not in ctx.signals:
            return None
        found = ctx.find(pattern, ctx.events)
        return {"event": _excerpt(ctx.events, found)} if found else None
    return match


def _oom(ctx):
    if "OOMKilled" not in ctx.signals:
        return None
    limits = {c["name"]: (c.get("resources") or {}).get("limits", {}).get("memory")
              for c in ((ctx.evidence.get("pod") or {}).get("spec") or {}).get("containers", []) if c.get("name")}
    return {"memory_limits": {k: v or "not set" for k, v in limits.items()}}


def _exit(code):
    def match(ctx):
        names = sorted(name for name, value in ctx.exit_codes().items() if value == code)
        return {"exit_code": code, "containers": names} if names else None
    return match


def _finished(ctx):
    if "CrashLoopBackOff" not in ctx.signals: return None
    status = (ctx.evidence.get("pod") or {}).get("status") or {}
    names = sorted(c.get("name", "?") for c in status.get("containerStatuses") or [] if c.get("restartCount") and
                   any(((c.get(s) or {}).get("terminated") or {}).get("exitCode") == 0 for s in ("state", "lastState")))
    return {"exit_code": 0, "containers": names} if names else None


def _rollout(ctx):
    recent = next((c for c in ctx.changes if c["minutes_ago"] <= 60 and c.get("previous_revision")), None)
    if recent is None:
        return None
    return {"revision": recent["revision"], "previous_revision": recent["previous_revision"],
            "minutes_before_detection": recent["minutes_ago"], "image_changes": recent["image_changes"]}


def _alert(signal):
    def match(ctx):
        if signal not in ctx.signals:
            return None
        sent = ctx.evidence.get("alert") or {}
        text = ": ".join(str(sent[k]) for k in ("name", "summary") if sent.get(k))
        return {"event": text[:300]} if text else {"signal": signal}
    return match


def _early(*checks):
    """An early warning about one of these checks, with the measured figures."""
    def match(ctx):
        sent = ctx.evidence.get("alert") or {}
        return {"event": str(sent.get("summary") or "")[:300]} if "EarlyWarning" in ctx.signals and sent.get("name") in checks else None
    return match


def _signal(name):
    return lambda ctx: {"signal": name} if name in ctx.signals else None


RULES = (
    ("oom-killed", "resources", 90, _oom,
     _t("Container bị dừng vì vượt giới hạn bộ nhớ", "Container was killed for exceeding its memory limit"),
     _t("Tiến trình dùng nhiều RAM hơn limit nên kernel dừng nó. Có thể do limit đặt thấp, tải tăng, hoặc rò rỉ bộ nhớ.",
        "The process used more RAM than its limit, so the kernel stopped it. The limit may be too low, load may have grown, or memory may be leaking."),
     (_step("Xem biểu đồ RAM trước lúc bị dừng: tăng đều là rò rỉ, tăng đột ngột là do tải hoặc dữ liệu lớn",
            "Check memory before the kill: a steady climb suggests a leak, a sudden jump suggests load or a large input"),
      _step("Tăng memory limit theo mức sử dụng đo được, giữ request sát mức dùng thường ngày",
            "Raise the memory limit based on measured usage and keep the request near normal use", "medium"),
      _step("Với JVM, Node.js hoặc Go, đặt giới hạn heap thấp hơn memory limit của container",
            "For JVM, Node.js or Go, set the heap limit below the container memory limit", "medium"))),
    ("image-auth", "image", 95, _event(r"(unauthorized|authentication required|pull access denied|denied: |403 Forbidden)", "ImagePullBackOff"),
     _t("Không tải được image: sai tên hoặc thiếu quyền", "The image could not be pulled: wrong name or no access"),
     _t("Registry từ chối đăng nhập. Thường do thiếu imagePullSecrets, thông tin đăng nhập hết hạn hoặc sai tên repository.",
        "The registry rejected the login. Usually imagePullSecrets is missing, the credentials expired, or the repository name is wrong."),
     (_step("Kiểm tra ServiceAccount hoặc pod có imagePullSecrets đúng namespace", "Check that the pod or its ServiceAccount references imagePullSecrets in the same namespace"),
      _step("Tạo lại registry secret nếu thông tin đăng nhập đã hết hạn", "Recreate the registry secret if its credentials expired", "medium"))),
    ("image-missing", "image", 94, _event(r"(manifest unknown|not found|manifest for .* not found|InvalidImageName|couldn't parse image)", "ImagePullBackOff"),
     _t("Image hoặc tag không tồn tại", "The image or tag does not exist"),
     _t("Registry không có tag này. Thường do CI chưa push, gõ sai tag, hoặc tag đã bị xóa.",
        "The registry has no such tag. Usually CI has not pushed it yet, the tag is mistyped, or it was deleted."),
     (_step("Đối chiếu tag trong manifest với danh sách tag trên registry", "Compare the tag in the manifest with the registry's tag list"),
      _step("Quay lại revision trước nếu bản mới dùng sai tag", "Roll back if the new revision introduced the wrong tag", "medium"))),
    ("image-rate-limit", "image", 96, _event(r"(toomanyrequests|rate limit)", "ImagePullBackOff"),
     _t("Registry giới hạn số lần tải", "The registry is rate-limiting pulls"),
     _t("Node đã vượt hạn mức tải image ẩn danh.", "The node exceeded the anonymous pull quota."),
     (_step("Đăng nhập registry bằng imagePullSecrets hoặc dùng registry mirror", "Authenticate with imagePullSecrets or use a registry mirror"),)),
    ("image-pull", "image", 60, _signal("ImagePullBackOff"),
     _t("Không tải được image", "The image could not be pulled"),
     _t("Node không tải được image. Sự kiện hiện có chưa đủ để biết do quyền, tag hay mạng.",
        "The node could not pull the image. The recorded events do not show whether permissions, the tag or the network is at fault."),
     (_step("Đọc sự kiện của pod để biết lỗi cụ thể từ registry", "Read the pod events for the exact registry error"),)),
    ("config-missing", "configuration", 95, _event(r"((secret|configmap) \"?[\w.-]+\"? not found|couldn't find key)", None),
     _t("Thiếu ConfigMap, Secret hoặc khóa bên trong", "A ConfigMap, Secret or key is missing"),
     _t("Pod tham chiếu cấu hình chưa có trong namespace, hoặc tên khóa không khớp.",
        "The pod references configuration that is not in the namespace, or a key name does not match."),
     (_step("Tạo đối tượng còn thiếu hoặc sửa tên tham chiếu trong manifest", "Create the missing object or fix the reference in the manifest", "medium"),
      _step("Thêm bước kiểm tra cấu hình vào pipeline trước khi deploy", "Validate configuration references in the pipeline before deploying"))),
    ("config-error", "configuration", 60, _signal("CreateContainerConfigError"),
     _t("Cấu hình container không hợp lệ", "The container configuration is invalid"),
     _t("Kubelet không tạo được container từ cấu hình hiện tại.", "The kubelet could not create the container from its current configuration."),
     (_step("Đọc sự kiện của pod để biết trường nào sai", "Read the pod events to see which field is wrong"),)),
    ("sched-resources", "scheduling", 90, _event(r"Insufficient (cpu|memory|ephemeral-storage|pods|nvidia\S*)", "FailedScheduling"),
     _t("Cụm không đủ tài nguyên để xếp lịch pod", "The cluster has no room for the pod"),
     _t("Không node nào còn đủ CPU, RAM hoặc số pod theo request.", "No node has enough free CPU, memory or pod slots for the request."),
     (_step("So sánh request với mức dùng thực tế, giảm nếu đặt dư", "Compare requests with real usage and lower them if oversized", "medium"),
      _step("Thêm node hoặc bật cluster autoscaler", "Add nodes or enable a cluster autoscaler", "medium"))),
    ("sched-storage", "storage", 92, _event(r"(unbound immediate PersistentVolumeClaims|persistentvolumeclaim \"?[\w.-]+\"? not found|volume node affinity conflict)", "FailedScheduling"),
     _t("Pod chờ volume chưa sẵn sàng", "The pod is waiting for a volume"),
     _t("PVC chưa được gắn, hoặc volume nằm ở zone khác với node.", "The PVC is not bound, or its volume lives in a different zone from the available nodes."),
     (_step("Kiểm tra trạng thái PVC và StorageClass mặc định", "Check the PVC status and the default StorageClass"),
      _step("Dùng volumeBindingMode WaitForFirstConsumer cho cụm nhiều zone", "Use volumeBindingMode WaitForFirstConsumer in multi-zone clusters", "medium"))),
    ("sched-constraints", "scheduling", 88, _event(r"(untolerated taint|didn't match Pod's node affinity|node\(s\) didn't match|anti-affinity)", "FailedScheduling"),
     _t("Ràng buộc xếp lịch loại hết các node", "Scheduling constraints exclude every node"),
     _t("Taint, nodeSelector hoặc affinity khiến không node nào phù hợp.", "Taints, nodeSelector or affinity rules leave no eligible node."),
     (_step("Đối chiếu nhãn và taint của node với toleration, nodeSelector, affinity của pod", "Compare node labels and taints with the pod's tolerations, nodeSelector and affinity"),)),
    ("sched-generic", "scheduling", 55, _signal("FailedScheduling"),
     _t("Pod chưa được xếp lịch", "The pod has not been scheduled"),
     _t("Scheduler chưa tìm được node phù hợp.", "The scheduler has not found a suitable node."),
     (_step("Đọc sự kiện FailedScheduling để biết điều kiện nào không thỏa", "Read the FailedScheduling event to see which condition failed"),)),
    ("evicted", "resources", 80, _signal("Evicted"),
     _t("Pod bị đẩy khỏi node", "The pod was evicted from its node"),
     _t("Node thiếu RAM hoặc ổ đĩa nên kubelet đẩy pod ra.", "The node ran short of memory or disk, so the kubelet evicted the pod."),
     (_step("Kiểm tra áp lực RAM và ổ đĩa của node vào thời điểm đó", "Check memory and disk pressure on the node at that time"),
      _step("Đặt request sát thực tế và giới hạn ephemeral-storage", "Set realistic requests and an ephemeral-storage limit", "medium"))),
    ("dns", "network", 86, _log(r"(no such host|could not resolve host|Name or service not known|Temporary failure in name resolution|getaddrinfo (ENOTFOUND|EAI_AGAIN)|UnknownHostException|không phân giải được)"),
     _t("Không phân giải được tên miền", "A hostname could not be resolved"),
     _t("Ứng dụng gọi một tên không tồn tại, hoặc DNS trong cụm gặp sự cố.", "The application uses a name that does not exist, or cluster DNS is failing."),
     (_step("Kiểm tra tên Service và namespace trong cấu hình kết nối", "Check the Service name and namespace in the connection settings"),
      _step("Kiểm tra CoreDNS và NetworkPolicy cho cổng 53", "Check CoreDNS and any NetworkPolicy affecting port 53"))),
    ("db-auth", "dependency", 89, _log(r"(password authentication failed|Access denied for user|authentication failed|WRONGPASS|NOAUTH|SASL authentication|sai mật khẩu|đăng nhập (thất bại|không thành công))"),
     _t("Sai thông tin đăng nhập tới dịch vụ phụ thuộc", "Login to a dependency failed"),
     _t("Database, cache hoặc queue từ chối đăng nhập. Hay gặp sau khi đổi mật khẩu mà chưa khởi động lại ứng dụng.",
        "A database, cache or queue rejected the login. This is common after a password rotation without an application restart."),
     (_step("Đối chiếu thời điểm đổi mật khẩu với lần khởi động gần nhất của ứng dụng", "Compare the last password change with the application's last restart"),
      _step("Cập nhật Secret rồi khởi động lại cuốn chiếu", "Update the Secret, then do a rolling restart", "medium"))),
    ("connection", "dependency", 84, _log(r"(connection refused|ECONNREFUSED|connection timed out|ETIMEDOUT|i/o timeout|No route to host|Connection reset by peer|dial tcp|không (thể )?kết nối|mất kết nối|kết nối (bị từ chối|thất bại)|từ chối kết nối)"),
     _t("Không kết nối được tới dịch vụ phụ thuộc", "A dependency could not be reached"),
     _t("Dịch vụ đích chưa chạy, sai cổng, hoặc bị NetworkPolicy hay firewall chặn.",
        "The target service is down, the port is wrong, or a NetworkPolicy or firewall blocks it."),
     (_step("Kiểm tra Service đích có endpoint sẵn sàng", "Check that the target Service has ready endpoints"),
      _step("Kiểm tra cổng, NetworkPolicy và firewall giữa hai bên", "Check the port, NetworkPolicy and firewall between both sides"),
      _step("Thêm retry có giãn cách để ứng dụng chịu được lúc dịch vụ phụ thuộc khởi động lại", "Add retries with backoff so the application survives dependency restarts"))),
    ("tls", "network", 85, _log(r"(x509:|certificate (has expired|verify failed|signed by unknown)|SSL: CERTIFICATE|tls: |CERT_HAS_EXPIRED)"),
     _t("Lỗi chứng chỉ TLS", "TLS certificate problem"),
     _t("Chứng chỉ hết hạn, sai tên miền hoặc CA chưa được tin cậy.", "The certificate expired, does not match the hostname, or its CA is not trusted."),
     (_step("Kiểm tra ngày hết hạn, tên miền và chuỗi CA của chứng chỉ", "Check the certificate's expiry date, hostname and CA chain"),
      _step("Gia hạn tự động bằng cert-manager", "Automate renewal with cert-manager"))),
    ("disk-full", "storage", 91, _log(r"(No space left on device|ENOSPC|disk quota exceeded)"),
     _t("Hết dung lượng ổ đĩa", "The disk is full"),
     _t("Volume hoặc ổ của node đã đầy.", "The volume or the node's disk has no free space."),
     (_step("Xem thư mục nào chiếm nhiều nhất, thường là log hoặc file tạm", "Find what uses the space; logs and temporary files are common"),
      _step("Mở rộng PVC nếu StorageClass cho phép", "Expand the PVC if its StorageClass allows it", "medium"))),
    ("permission", "configuration", 83, _log(r"(permission denied|EACCES|operation not permitted|read-only file system|EROFS)"),
     _t("Thiếu quyền ghi file hoặc chạy lệnh", "File or execution permission denied"),
     _t("Người dùng trong container không có quyền trên đường dẫn, hoặc filesystem chỉ đọc.",
        "The container user lacks rights on the path, or the filesystem is read-only."),
     (_step("Đặt fsGroup hoặc runAsUser phù hợp với chủ sở hữu volume", "Set fsGroup or runAsUser to match the volume's owner", "medium"),
      _step("Mount emptyDir cho các thư mục cần ghi khi dùng readOnlyRootFilesystem", "Mount an emptyDir for writable paths when readOnlyRootFilesystem is on", "medium"))),
    ("port-in-use", "configuration", 87, _log(r"(address already in use|EADDRINUSE)"),
     _t("Cổng đã bị chiếm", "The port is already in use"),
     _t("Hai tiến trình trong cùng pod dùng chung cổng, hoặc hostNetwork bị trùng cổng.", "Two processes in the pod share a port, or hostNetwork causes a conflict."),
     (_step("Đổi cổng của một container hoặc bỏ hostNetwork", "Change one container's port or stop using hostNetwork", "medium"),)),
    ("missing-env", "configuration", 82, _log(r"((environment variable|env var|config(uration)?)[^\n]{0,60}(not set|missing|required|undefined)|(?-i:KeyError: '[A-Z][A-Z0-9_]{2,}'))"),
     _t("Thiếu biến môi trường hoặc cấu hình bắt buộc", "A required setting is missing"),
     _t("Ứng dụng dừng vì không tìm thấy cấu hình bắt buộc.", "The application stopped because a required setting was not found."),
     (_step("Bổ sung biến vào ConfigMap hoặc Secret, kiểm tra đúng tên khóa", "Add the setting to the ConfigMap or Secret and check the key name", "medium"),)),
    ("code-error", "application", 70, _log(r"(Traceback \(most recent call last\)|Exception in thread|panic: |Unhandled(PromiseRejection| exception)|SyntaxError|ModuleNotFoundError|Cannot find module|ClassNotFoundException|NullPointerException|segmentation fault)"),
     _t("Ứng dụng dừng vì lỗi trong mã nguồn", "The application crashed on an unhandled error"),
     _t("Log có ngoại lệ không được xử lý hoặc thiếu module.", "The log shows an unhandled exception or a missing module."),
     (_step("Đọc dòng đầu và dòng cuối của stack trace để tìm vị trí lỗi", "Read the first and last lines of the stack trace to locate the fault"),
      _step("Quay lại bản trước nếu lỗi xuất hiện sau lần deploy", "Roll back if the error started with a deployment", "medium"))),
    ("file-missing", "configuration", 76, _log(r"(FileNotFoundError|FileNotFoundException|ENOENT|no such file or directory|không tìm thấy (tệp|file))"),
     _t("Ứng dụng không tìm thấy một tệp cần dùng", "The application did not find a file it needs"),
     _t("Tệp không có trong image, hoặc ConfigMap, Secret hay ổ đĩa chứa nó chưa được mount đúng đường dẫn.",
        "The file is not in the image, or the ConfigMap, Secret or volume that holds it is not mounted at that path."),
     (_step("So đường dẫn trong log với volumeMounts của container", "Compare the path in the log with the container's volumeMounts"),
      _step("Kiểm tra tệp có trong image và biến cấu hình trỏ đúng đường dẫn", "Check that the image has the file and the setting points to the right path"))),
    ("exit-127", "configuration", 78, _exit(127),
     _t("Không tìm thấy lệnh khởi động", "The start command was not found"),
     _t("Mã thoát 127: command hoặc args trỏ tới file không có trong image.", "Exit code 127: command or args points to a file missing from the image."),
     (_step("Kiểm tra command, args và ENTRYPOINT của image", "Check command, args and the image's ENTRYPOINT"),)),
    ("exit-126", "configuration", 78, _exit(126),
     _t("Lệnh khởi động không có quyền chạy", "The start command is not executable"),
     _t("Mã thoát 126: file tồn tại nhưng thiếu quyền thực thi hoặc sai kiến trúc CPU.", "Exit code 126: the file exists but is not executable or targets another CPU architecture."),
     (_step("Đặt quyền thực thi khi build image, kiểm tra amd64/arm64", "Set the executable bit at build time and check amd64/arm64"),)),
    ("probe", "configuration", 65, _signal("ProbeFailure"),
     _t("Probe kiểm tra sức khỏe thất bại", "A health probe is failing"),
     _t("Ứng dụng khởi động chậm hơn thời gian cho phép, sai đường dẫn hoặc cổng, hoặc đang quá tải.",
        "The application starts slower than allowed, the path or port is wrong, or it is overloaded."),
     (_step("Gọi thử đường dẫn của probe từ trong pod và đo thời gian phản hồi", "Call the probe path from inside the pod and measure its response time"),
      _step("Dùng startupProbe cho ứng dụng khởi động chậm thay vì nới livenessProbe", "Use a startupProbe for slow starts instead of loosening the livenessProbe", "medium"))),
    ("log-spike", "application", 50, _signal("LogErrorSpike"),
     _t("Số lỗi trong log tăng đột biến", "Error logs spiked"),
     _t("Workload vẫn chạy nhưng ghi nhiều lỗi giống nhau trong thời gian ngắn.", "The workload is running but wrote many similar errors in a short time."),
     (_step("Mở nhóm lỗi trong trang Log lỗi để xem mẫu và thời điểm bắt đầu", "Open the error group on the Error logs page to see a sample and when it started"),)),
    ("new-error", "application", 52, _signal("NewErrorPattern"),
     _t("Xuất hiện loại lỗi chưa từng thấy", "An error that was never seen before"),
     _t("Workload ghi một loại lỗi mới, khác với các lỗi thường ngày đã học.", "The workload logged a kind of error that is not part of what was learned as normal."),
     (_step("So thời điểm lỗi xuất hiện với các thay đổi trong trang Dịch vụ", "Compare when the error appeared with the changes on the Services page"),
      _step("Nếu lỗi vô hại, đánh dấu Đã biết để hệ thống không báo lại", "If the error is harmless, mark it as known so it is not reported again"))),
    ("slo-burn", "application", 72, _signal("SLOBurn"),
     _t("Dịch vụ đang tiêu hao error budget quá nhanh", "The service is using its error budget too fast"),
     _t("Tỉ lệ lỗi vượt mức mục tiêu SLO cho phép trong cả khung ngắn và khung dài.", "The failure rate is above what the SLO allows in both the short and the long window."),
     (_step("Mở trang SLO để xem tốc độ tiêu hao và thời điểm bắt đầu", "Open the SLO page to see the burn rate and when it started"),
      _step("Tạm dừng triển khai mới cho dịch vụ này đến khi ổn định", "Pause new releases of this service until it is stable"))),
    ("node-down", "resources", 88, _early("node_down"),
     _t("Node mất kết nối với Kubernetes", "A node lost contact with Kubernetes"),
     _t("Kubelet trên node không báo về: máy đã tắt, mất mạng, hết RAM hoặc hết ổ đĩa. Pod trên node này ngừng phục vụ.",
        "The kubelet on the node stopped reporting: the machine is off, has no network, or ran out of memory or disk. Its pods no longer serve."),
     (_step("Kiểm tra máy còn chạy và còn mạng không, trong trang quản lý của nhà cung cấp hoặc qua SSH", "Check that the machine is running and has network, in the provider's console or over SSH"),
      _step("Trên node, xem log của kubelet và dung lượng ổ đĩa còn trống", "On the node, read the kubelet's log and the free disk space"),
      _step("Nếu node không trở lại, thêm node mới rồi gỡ node hỏng", "If the node does not come back, add a new one and remove the broken one", "high"))),
    ("node-disk-full", "resources", 86, _early("node_disk", "node_image_disk", "node_inodes"),
     _t("Ổ đĩa của node sắp đầy", "The disk of a node is almost full"),
     _t("Khi ổ đĩa hoặc inode của node gần hết, Kubernetes đuổi pod và không tải được image mới. Thường do log, image cũ hoặc dữ liệu tạm.",
        "When a node runs out of disk or inodes, Kubernetes evicts pods and cannot pull images. Logs, old images or temporary data are the usual reason."),
     (_step("Trên trang Tài nguyên, xem ổ đĩa tăng đều hay tăng đột ngột", "On the Resources page, see whether the disk grew steadily or suddenly"),
      _step("Trên node, tìm thư mục lớn nhất trong /var/lib và /var/log", "On the node, find the largest folders in /var/lib and /var/log"),
      _step("Dọn image không dùng (crictl rmi --prune) hoặc tăng dung lượng ổ đĩa", "Remove unused images (crictl rmi --prune) or enlarge the disk", "medium"))),
    ("node-exhausted", "resources", 84, _early("node_memory", "node_pids", "node_pressure"),
     _t("Node sắp cạn tài nguyên", "A node is running out of resources"),
     _t("Pod trên node dùng gần hết RAM hoặc số tiến trình. Kubernetes sẽ dừng bớt pod để giữ node sống.",
        "The pods on the node use almost all of its memory or process slots. Kubernetes will stop pods to keep the node alive."),
     (_step("Trên trang CPU và RAM, tìm pod dùng nhiều nhất và pod chưa đặt limit", "On the CPU & memory page, find the largest pods and those without a limit"),
      _step("Đặt request và limit sát mức dùng thật, hoặc thêm node", "Set requests and limits close to real use, or add a node", "medium"))),
    ("volume-full", "storage", 85, _early("volume"),
     _t("Ổ đĩa của ứng dụng sắp đầy", "A volume of an application is almost full"),
     _t("Khi ổ đĩa đầy, cơ sở dữ liệu và ứng dụng không ghi được nữa và thường dừng hẳn.", "When the volume is full, databases and applications can no longer write and usually stop."),
     (_step("Xem dữ liệu nào chiếm chỗ: bản sao lưu cũ, log, tệp tạm", "See what takes the space: old backups, logs, temporary files"),
      _step("Tăng dung lượng PVC nếu StorageClass cho phép mở rộng", "Enlarge the volume claim if its StorageClass allows it", "medium"))),
    ("volume-unbound", "storage", 85, _early("volume_unbound"),
     _t("Ổ đĩa chưa được cấp", "A volume was not provided"),
     _t("Pod chờ ổ đĩa nên không khởi động. Thường do thiếu StorageClass, hết chỗ, hoặc ổ đĩa nằm ở vùng khác.", "The pod waits for its volume and does not start. The StorageClass may be missing, storage may be full, or the disk is in another zone."),
     (_step("Đọc event của PVC để biết lý do", "Read the events of the volume claim for the reason"),
      _step("Kiểm tra cụm có StorageClass mà PVC yêu cầu", "Check that the cluster has the StorageClass the claim asks for"))),
    ("pods-not-created", "configuration", 87, _early("pods_blocked"),
     _t("Kubernetes từ chối tạo pod", "Kubernetes refuses to create the pods"),
     _t("Deployment có mặt nhưng pod không được tạo, nên không có log nào. Thường do hết hạn mức (quota), thiếu ServiceAccount hoặc chính sách của cụm chặn.",
        "The Deployment exists but its pods are not created, so there are no logs. A used-up quota, a missing ServiceAccount or a cluster policy is the usual reason."),
     (_step("Đọc lý do trong phần bằng chứng", "Read the reason in the evidence"),
      _step("Tạo ServiceAccount còn thiếu, tăng hạn mức, hoặc sửa pod cho đúng chính sách", "Create the missing ServiceAccount, raise the quota, or change the pod to satisfy the policy", "medium"))),
    ("early-warning", "configuration", 71, _signal("EarlyWarning"),
     _t("Sắp có sự cố nếu không xử lý", "This will cause an incident if nothing is done"),
     _t("Kiểm tra định kỳ phát hiện một giới hạn sắp tới: chứng chỉ hết hạn hoặc ổ đĩa đầy.", "A periodic check found a limit that is about to be reached: an expiring certificate or a full volume."),
     (_step("Xem hạn và đối tượng cụ thể trong phần bằng chứng", "See the deadline and the exact object in the evidence"),)),
    ("alert", "unknown", 45, _alert("PrometheusAlert"),
     _t("Hệ thống giám sát gửi cảnh báo", "A monitoring system sent an alert"),
     _t("Cảnh báo do hệ thống khác gửi vào, chưa rõ nguyên nhân từ dữ liệu của cụm.", "Another system sent this alert. The cluster data does not show a cause yet."),
     (_step("Mở biểu đồ của cảnh báo và so với các thay đổi gần đây", "Open the alert's graph and compare it with recent changes"),)),
    ("exit-0", "configuration", 62, _finished,
     _t("Chương trình chạy xong rồi thoát, không phải bị lỗi", "The program finishes normally instead of staying up"),
     _t("Mã thoát 0: tiến trình làm xong việc và kết thúc. Deployment luôn khởi động lại nó, nên trông giống bị lỗi liên tục.",
        "Exit code 0: the process did its work and ended. A Deployment always starts it again, which looks like a crash loop."),
     (_step("Nếu đây là việc chạy một lần, chuyển sang Job hoặc CronJob", "If this is one-time work, use a Job or CronJob", "medium"),
      _step("Nếu là dịch vụ, kiểm tra lệnh khởi động có chạy ở nền (daemon) rồi thoát không", "If it is a service, check whether the start command goes to the background and exits"))),
    ("job-failed", "application", 45, _signal("JobFailed"),
     _t("Job chạy thất bại", "A job failed"),
     _t("Lần chạy gần nhất của Job kết thúc với lỗi. Log đã thu chưa cho thấy nguyên nhân cụ thể.", "The last run of the job ended with an error. The collected logs do not show a specific cause."),
     (_step("Xem log và mã thoát của pod trong phần bằng chứng", "Read the pod's log and exit code in the evidence"),
      _step("Sửa nguyên nhân rồi chạy lại Job", "Fix the cause, then run the job again", "medium"))),
    ("crash-generic", "unknown", 40, _signal("CrashLoopBackOff"),
     _t("Container khởi động rồi dừng liên tục", "The container keeps starting and exiting"),
     _t("Chưa thấy nguyên nhân cụ thể trong log đã thu.", "The collected logs do not show a specific cause."),
     (_step("Xem log của lần chạy trước, đó là nơi ghi lý do dừng", "Read the previous run's log, where the exit reason is recorded"),
      _step("Kiểm tra command, biến môi trường và dịch vụ phụ thuộc", "Check the command, environment variables and dependencies"))),
)

ROLLOUT_TITLE = _t("Sự cố xuất hiện ngay sau một lần deploy", "The incident started right after a deployment")
ROLLOUT_CAUSE = _t("Có phiên bản mới trong vòng 60 phút trước khi phát hiện lỗi. Đây là manh mối, chưa phải kết luận.",
                   "A new revision rolled out within 60 minutes before detection. This is a lead, not a conclusion.")


def _checks(incident, evidence):
    """Read-only commands for a person to copy. Every name is validated before it is inserted."""
    ns, pod = incident.get("namespace", ""), incident.get("pod", "")
    workload = incident.get("workload") or {}
    if not NAME.fullmatch(pod): return []
    if workload.get("kind") == "Node":
        return [{"label": _t("Trạng thái và sự kiện của node", "Node conditions and events"), "command": f"kubectl describe node {pod}"},
                {"label": _t("Pod đang chạy trên node", "Pods on the node"), "command": f"kubectl get pods -A -o wide --field-selector spec.nodeName={pod}"}]
    if not NAME.fullmatch(ns): return []
    if workload.get("kind") == "PersistentVolumeClaim":
        return [{"label": _t("Trạng thái và sự kiện của ổ đĩa", "Volume state and events"), "command": f"kubectl -n {ns} describe pvc {pod}"}]
    checks = [{"label": _t("Chi tiết và sự kiện của pod", "Pod details and events"), "command": f"kubectl -n {ns} describe pod {pod}"},
              {"label": _t("Log của lần chạy trước", "Logs from the previous run"), "command": f"kubectl -n {ns} logs {pod} --all-containers --previous --tail=200"}]
    kind, name = workload.get("kind", ""), workload.get("name", "")
    if kind in ("Deployment", "StatefulSet", "DaemonSet") and NAME.fullmatch(name):
        checks.append({"label": _t("Lịch sử phiên bản", "Rollout history"), "command": f"kubectl -n {ns} rollout history {kind.lower()}/{name}"})
        checks.append({"label": _t("Mức dùng CPU và RAM", "CPU and memory use"), "command": f"kubectl -n {ns} top pod --containers"})
    return checks


def diagnose(incident: dict) -> dict:
    """Return ranked findings. Safe on partial evidence: a missing field only means fewer findings."""
    ctx = Context(incident)
    findings = []
    for rule, category, weight, matcher, title, cause, steps in RULES:
        facts = matcher(ctx)
        if facts is not None:
            if facts.pop("only_a_warning", False): weight -= 30
            named = str((ctx.evidence.get("alert") or {}).get("name") or "")[:120] if rule == "alert" else ""
            if named: title = _t(named, named)  # the sender knows better what this is about
            findings.append({"rule": rule, "category": category, "weight": weight, "title": title, "cause": cause,
                             "facts": facts, "steps": list(steps)})
    findings.sort(key=lambda item: -item["weight"])
    # Generic rules only matter when nothing specific matched.
    if any(f["weight"] >= 70 for f in findings):
        findings = [f for f in findings if f["weight"] >= 70 or f["rule"] == "log-spike"]
    actions = []
    change = _rollout(ctx)
    owner = (ctx.evidence.get("owner") or {}).get("workload") or {}
    if change is not None:
        undo = _step(f"Quay lại revision {change['previous_revision']} rồi điều tra tiếp",
                     f"Roll back to revision {change['previous_revision']}, then keep investigating", "medium")
        # A specific cause in the evidence outranks timing; timing outranks a generic symptom.
        findings.insert(1 if findings and findings[0]["weight"] >= 70 else 0, {"rule": "recent-rollout", "category": "rollout", "weight": 85, "title": ROLLOUT_TITLE,
                                                 "cause": ROLLOUT_CAUSE, "facts": change, "steps": [undo]})
        broken = ctx.signals & {"CrashLoopBackOff", "ImagePullBackOff", "CreateContainerConfigError"}
        if broken and owner.get("kind") == "Deployment" and not ctx.evidence.get("gitops") and "OOMKilled" not in ctx.signals:
            actions.append({"type": "rollout_undo", "kind": "Deployment", "namespace": incident["namespace"],
                            "name": owner["name"], "to_revision": change["previous_revision"]})
    return {"engine": "rules", "version": 1, "findings": findings[:4], "actions": actions, "checks": _checks(incident, ctx.evidence)}


def known_rule_ids() -> set[str]:
    return {rule[0] for rule in RULES} | {"recent-rollout"}


def summarize(diagnosis: dict, language: str = "vi") -> str:
    findings = (diagnosis or {}).get("findings") or []
    return findings[0]["title"][language] if findings else ""


if __name__ == "__main__":
    print(json.dumps(sorted(known_rule_ids()), indent=2))
