#!/usr/bin/env python3
"""Breaks sample applications on purpose in a test cluster, then measures how well AIOps explains them.

  scripts/dev/fault_lab.py --yes [--context NAME] [--namespace aiops] [--out result.json] [--no-learn] [--keep]

Every fault exists twice, in two services with their own names and log lines. A person's answer is saved as a lesson
only for the first service; the second one shows what the lessons add. Three faults of the second service have no lesson,
to see whether AIOps wrongly claims to know them. Run it where kubectl works. It uses only the namespaces aiops-lab-a
and aiops-lab-b and deletes them afterwards; the lessons and the incidents stay. The faults are real (a real out-of-memory
kill, a real refused login), except the "house" ones, whose log lines are made up.
"""
import argparse, json, subprocess, sys, time

A, B = "aiops-lab-a", "aiops-lab-b"
RAISE = "import socket, ssl, os, sys, time\ntime.sleep(1)\n"


def fault(rules, category, cause, fix, a, b): return {"rules": set(rules.split()), "category": category, "cause": cause, "fix": fix, A: a, B: b}
def app(name, code=None, *, command=None, image=None, extra=(), objects=(), pod=None, **container):
    box = {"name": "app", "command": command or (["python", "-u", "-c", RAISE + code] if code else None), **container}
    if image: box["image"] = image; box.pop("command")
    return {"name": name, "containers": [box, *extra], "pod": pod or {}, "objects": list(objects)}
def house(name, line): return app(name, f"print('starting {name}'); print({line!r}, file=sys.stderr); sys.exit(1)")
def claim(name, storage): return {"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": name}, "spec": {"accessModes": ["ReadWriteOnce"], "storageClassName": storage, "resources": {"requests": {"storage": "1Gi"}}}}
def volume(name, path, source): return {"volumeMounts": [{"name": name, "mountPath": path}], "pod": {"volumes": [{"name": name, **source}]}}
def login(user, database): return f"import psycopg\npsycopg.connect(host='lab-db', user='{user}', password='old-value', dbname='{database}', connect_timeout=5)"
def probe(path, port): return {"livenessProbe": {"httpGet": {"path": path, "port": port}, "periodSeconds": 5, "failureThreshold": 2}}
SERVE = "import http.server\nhttp.server.HTTPServer(('', 8080), http.server.SimpleHTTPRequestHandler).serve_forever()"
SMALL = {"emptyDir": {"medium": "Memory", "sizeLimit": "4Mi"}}
NOWHERE = {"apiVersion": "v1", "kind": "Service", "metadata": {"name": "stock-api"}, "spec": {"selector": {"app": "nobody"}, "ports": [{"port": 8443}]}}
BIND = "s = socket.socket(); s.bind(('0.0.0.0', 9000)); s.listen(); time.sleep(9999)"

FAULTS = {
    "oom": fault("oom-killed", "resources", "Tiến trình nạp toàn bộ dữ liệu vào RAM nên vượt memory limit và bị dừng.", "Đọc dữ liệu theo từng phần; tăng memory limit theo mức dùng đo được.",
        app("report-worker", "print('loading the monthly report'); x = [bytearray(4_000_000) for _ in range(200)]"), app("image-resizer", "print('decoding the upload'); x = b''\nwhile True: x += os.urandom(3_000_000)")),
    "image-tag": fault("image-missing", "image", "Tag trong manifest chưa từng được đẩy lên registry.", "Sửa tag về phiên bản có thật; cho pipeline kiểm tra image trước khi deploy.",
        app("storefront", image="ghcr.io/paviliondd/aiops-platform/aiops-web:9.9.9-lab"), app("edge-proxy", image="docker.io/library/nginx:1.27-no-such-tag")),
    "image-access": fault("image-auth", "image", "Registry từ chối tải image: tên repository sai hoặc thiếu quyền truy cập.", "Sửa tên repository, hoặc thêm imagePullSecrets có quyền đọc vào ServiceAccount.",
        app("loyalty", image="docker.io/library/aiops-lab-private-a:1"), app("invoicing", image="ghcr.io/paviliondd/aiops-lab-private-b:1")),
    "config": fault("config-missing", "configuration", "Manifest tham chiếu ConfigMap hoặc Secret chưa được tạo trong namespace này.", "Tạo đối tượng còn thiếu, đưa nó vào cùng gói deploy với ứng dụng.",
        app("cart", "time.sleep(999)", envFrom=[{"configMapRef": {"name": "cart-settings"}}]), app("payments", "time.sleep(999)", env=[{"name": "KEY", "valueFrom": {"secretKeyRef": {"name": "payment-keys", "key": "live"}}}])),
    "too-big": fault("sched-resources", "scheduling", "Pod xin nhiều tài nguyên hơn bất kỳ node nào còn trống.", "Đặt request sát mức dùng thật; thêm node nếu thật sự cần.",
        app("analytics", "time.sleep(999)", resources={"requests": {"memory": "900Gi"}}), app("transcoder", "time.sleep(999)", resources={"requests": {"cpu": "500"}})),
    "node-label": fault("sched-constraints", "scheduling", "nodeSelector đòi một nhãn mà không node nào có.", "Gắn nhãn cho node phù hợp hoặc bỏ nodeSelector.",
        app("search-index", "time.sleep(999)", pod={"nodeSelector": {"disk": "nvme"}}), app("ml-scoring", "time.sleep(999)", pod={"nodeSelector": {"accelerator": "gpu"}})),
    "storage-class": fault("sched-storage volume-unbound", "storage", "PVC dùng StorageClass không tồn tại trong cụm nên ổ đĩa không được cấp.", "Đổi sang StorageClass có thật (kubectl get sc) rồi tạo lại PVC.",
        app("ledger", "time.sleep(999)", objects=[claim("ledger-data", "fast-ssd")], **volume("data", "/data", {"persistentVolumeClaim": {"claimName": "ledger-data"}})),
        app("archive", "time.sleep(999)", objects=[claim("archive-files", "premium-rwo")], **volume("files", "/files", {"persistentVolumeClaim": {"claimName": "archive-files"}}))),
    "dns": fault("dns", "network", "Tên máy chủ trong cấu hình trỏ tới Service hoặc namespace không tồn tại.", "Sửa tên Service và namespace trong cấu hình kết nối.",
        app("order-history", "socket.getaddrinfo('orders-db.prod-data.svc', 5432)"), app("session-store", "try: socket.getaddrinfo('redis-master.cache.svc.cluster.local', 6379)\nexcept OSError as e: sys.exit('ERROR redis lookup failed: %s' % e)")),
    "refused": fault("connection", "dependency", "Dịch vụ phụ thuộc không có tiến trình nào nghe ở cổng đó.", "Khởi động lại dịch vụ đích, kiểm tra Service có endpoint; thêm retry.",
        app("mail-queue", "socket.create_connection(('127.0.0.1', 5672), 5)"), app("stock-sync", "try: socket.create_connection(('stock-api', 8443), 5)\nexcept OSError as e: sys.exit('ERROR stock-api unreachable: %s' % e)", objects=[NOWHERE])),
    "db-login": fault("db-auth", "dependency", "Mật khẩu cơ sở dữ liệu đã đổi nhưng ứng dụng còn dùng giá trị cũ.", "Cập nhật Secret theo mật khẩu mới rồi khởi động lại cuốn chiếu.",
        app("customer-api", login("postgres", "postgres")), app("billing-api", login("billing", "billing"))),
    "certificate": fault("tls", "network", "Ứng dụng không tin chứng chỉ của máy chủ: thiếu CA nội bộ hoặc tên miền không khớp.", "Mount CA nội bộ vào pod và gọi đúng tên có trong chứng chỉ.",
        app("partner-sync", "ssl.create_default_context().wrap_socket(socket.create_connection(('kubernetes.default.svc', 443), 5), server_hostname='kubernetes.default.svc')"),
        app("webhook-relay", "ssl.create_default_context(cafile='/ca/ca.crt').wrap_socket(socket.create_connection(('kubernetes.default.svc', 443), 5), server_hostname='hooks.example.com')", **volume("ca", "/ca", {"configMap": {"name": "kube-root-ca.crt"}}))),
    "disk-full": fault("disk-full", "storage", "Ổ đĩa gắn vào pod đã đầy nên ứng dụng không ghi được.", "Dọn tệp tạm, đặt xoay vòng log, tăng dung lượng volume.",
        app("exporter", "open('/data/export.csv', 'wb').write(b'x' * 9_000_000)", **volume("data", "/data", SMALL)), app("thumbnailer", "try:\n f = open('/spool/a', 'wb', 0)\n while True:\n  if f.write(b'x' * 1_000_000) < 1_000_000: f.write(b'x')\nexcept OSError as e: sys.exit('ERROR cannot store thumbnail: %s' % e)", **volume("spool", "/spool", SMALL))),
    "permission": fault("permission", "configuration", "Tiến trình không chạy bằng root nên không ghi được vào thư mục của hệ thống.", "Mount emptyDir cho thư mục cần ghi, hoặc đặt fsGroup đúng.",
        app("pdf-maker", "open('/usr/local/fonts.cache', 'w')"), app("audit-writer", "try: os.mkdir('/var/lib/audit')\nexcept OSError as e: sys.exit('ERROR audit folder: %s' % e)")),
    "port": fault("port-in-use", "configuration", "Hai tiến trình trong cùng pod cùng dùng một cổng.", "Đổi cổng của một tiến trình.",
        app("gateway", BIND, extra=[{"name": "sidecar", "command": ["python", "-u", "-c", RAISE + "time.sleep(2)\n" + BIND]}]), app("metrics-agent", "a = socket.socket(); a.bind(('', 9102)); a.listen()\ntry: socket.socket().bind(('', 9102))\nexcept OSError as e: sys.exit('ERROR listen :9102: %s' % e)")),
    "missing-env": fault("missing-env", "configuration", "Bản deploy thiếu một biến môi trường bắt buộc.", "Thêm biến vào ConfigMap hoặc Secret đúng tên khóa rồi deploy lại.",
        app("refunds", "key = os.environ['REFUND_API_KEY']"), app("identity", "os.getenv('JWT_ISSUER') or sys.exit('FATAL required environment variable JWT_ISSUER is not set')")),
    "bug": fault("code-error", "application", "Lỗi lập trình: mã không xử lý dữ liệu rỗng.", "Sửa mã theo dòng cuối của stack trace, thêm test; quay lại bản trước nếu cần gấp.",
        app("discounts", "orders = []\nprint(sum(orders) / len(orders))"), app("recommender", "profile = None\nprint(profile.interests)")),
    "probe": fault("probe", "configuration", "livenessProbe gọi sai đường dẫn hoặc sai cổng nên Kubernetes dừng một ứng dụng đang khỏe.", "Sửa đường dẫn và cổng của probe theo ứng dụng.",
        app("catalog", SERVE, **probe("/no-such-health", 8080)), app("reviews", SERVE, **probe("/", 9999))),
    "no-command": fault("exit-127", "configuration", "Lệnh khởi động trỏ tới một chương trình không có trong image.", "Sửa command cho khớp image, hoặc dùng ENTRYPOINT có sẵn.",
        app("scheduler", command=["sh", "-c", "sleep 1; /srv/start-server"]), app("chat-bot", command=["sh", "-c", "sleep 1; node server.js"])),
    # Errors only this company knows. The rules can see that the application stops, never why.
    "house-licence": fault("", "configuration", "License của bộ máy tính giá đã hết hạn (mã E4417).", "Gia hạn license, cập nhật Secret pricing-licence rồi khởi động lại.",
        house("pricing", "FATAL E4417 engine stopped: entitlement window closed for tenant 8831"), house("quotes", "FATAL E4417 engine stopped: entitlement window closed for tenant 1207")),
    "house-migration": fault("", "rollout", "Bản mới cần cấu trúc cơ sở dữ liệu mới nhưng bước migration chưa chạy.", "Chạy job migrate trước khi deploy, đưa nó vào pipeline.",
        house("warehouse", "ERROR schema revision 41 is behind, build expects revision 43, refusing to start"), house("shipping", "ERROR database schema at revision 12 but this build expects 14, refusing to start")),
    "house-clock": fault("", "configuration", "Đồng hồ của node chạy lệch nên token bị coi là phát hành trong tương lai.", "Bật lại đồng bộ giờ (chrony) trên node.",
        house("sso-bridge", "ERROR token rejected: issued 312 seconds in the future"), house("partner-login", "ERROR token rejected by verifier, issued 95 seconds in the future")),
    "house-lock": fault("", "application", "Lần chạy trước bị dừng đột ngột và để lại khóa trong cơ sở dữ liệu.", "Xóa khóa cũ trong bảng job_locks, đặt thời hạn cho khóa.",
        house("order-sync", "ERROR leader lock orders-sync still held by instance 9f2c, giving up"), house("price-sync", "ERROR could not become leader: lock prices-sync still held by instance 77ab")),
    # Chosen to be difficult: misleading or foreign log lines, and faults that leave no broken pod behind. No lesson is saved.
    "hard-vietnamese": fault("connection", "dependency", "", "", house("kho-hang", "LỖI: không kết nối được tới máy chủ cơ sở dữ liệu 10.0.0.9:5432, hết thời gian chờ"), None),
    "hard-misleading": fault("code-error config-missing file-missing", "configuration", "", "", app("tax-rules", "print('WARN metrics push failed: connection refused, will retry', file=sys.stderr)\nopen('/config/rules.yaml')"), None),
    "hard-init": fault("dns", "network", "", "", app("reporting", "time.sleep(999)", pod={"initContainers": [{"name": "wait-db", "command": ["python", "-u", "-c", RAISE + "socket.getaddrinfo('reports-db.data.svc', 5432)"]}]}), None),
    "hard-finished": fault("exit-0", "configuration", "", "", app("cleanup", "print('nothing left to clean')"), None),
    "hard-hanging": fault("probe", "configuration", "", "", app("translator", "time.sleep(9999)", readinessProbe={"exec": {"command": ["test", "-f", "/tmp/ready"]}, "periodSeconds": 5}), None),
    "hard-secret-key": fault("config-missing", "configuration", "", "", app("coupons", "time.sleep(999)", objects=[{"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "coupon-settings"}, "data": {"region": "vn"}}], env=[{"name": "RATE", "valueFrom": {"configMapKeyRef": {"name": "coupon-settings", "key": "rate"}}}]), None),
    "hard-no-pod": fault("pods-not-created", "configuration", "", "", app("vouchers", "time.sleep(999)", pod={"serviceAccountName": "vouchers"}), None),
    "hard-job": fault("code-error", "application", "", "", {"name": "nightly-export", "job": True, "containers": app("x", "rows = {}\nprint(rows['total'])")["containers"], "pod": {}, "objects": []}, None),
    "hard-selector": fault("no-endpoints", "configuration", "", "", app("wishlist", SERVE, objects=[{"apiVersion": "v1", "kind": "Service", "metadata": {"name": "wishlist"}, "spec": {"selector": {"app": "wish-list"}, "ports": [{"port": 80, "targetPort": 8080}]}}]), None),
    # Only in the second service: nobody taught these, so the right answer is "not known".
    "new-allowance": fault("", "dependency", "", "", None, house("sms-sender", "ERROR carrier answered 402: monthly allowance used up")),
    "new-plugin": fault("", "configuration", "", "", None, house("theme-builder", "FATAL layout needs plugin rounding which is absent from this bundle")),
    "new-heartbeat": fault("", "application", "", "", None, house("batch-runner", "ERROR coordinator missed 3 heartbeats, abandoning shard 7")),
}

CALLS = r'''
import base64, json, os, sys, urllib.error, urllib.request as u
def call(path, body=None, token=None):
    head = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    try: return json.load(u.urlopen(u.Request("http://127.0.0.1:8000" + path, json.dumps(body).encode() if body is not None else None, head), timeout=30))
    except urllib.error.HTTPError as e: return {"error": e.code, "detail": e.read().decode()[:300]}
password, calls = base64.b64decode(sys.stdin.readline()).decode(), json.loads(sys.stdin.readline())
token = call("/api/auth/login", {"username": os.environ.get("LOCAL_ADMIN_USERNAME", "admin"), "password": password})["access_token"]
print(json.dumps([call(path, body, token) for path, body in calls]))
'''


class Lab:
    def __init__(self, args): self.args = args
    def kubectl(self, *args, given=None, check=True):
        done = subprocess.run(["kubectl", *(["--context", self.args.context] if self.args.context else []), *args], input=given, capture_output=True, text=True)
        if check and done.returncode: sys.exit(f"kubectl {args[0]} failed: {done.stderr.strip()[:600]}")
        return done.stdout
    def api(self, *calls):
        password = self.kubectl("-n", self.args.namespace, "get", "secret", "aiops-secrets", "-o", "jsonpath={.data.LOCAL_ADMIN_PASSWORD}")
        return json.loads(self.kubectl("-n", self.args.namespace, "exec", "-i", "deploy/aiops-api", "--", "python", "-c", CALLS, given=password + "\n" + json.dumps(calls) + "\n"))

    def manifests(self, namespace):
        yield {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": namespace, "labels": {"aiops-sample": "lab"}}}
        ours = json.loads(self.kubectl("-n", self.args.namespace, "get", "deploy/aiops-api", "statefulset/aiops-postgres", "-o", "json"))["items"]
        python, database = ([c["image"] for c in o["spec"]["template"]["spec"]["containers"]][0] for o in ours)  # already on the node

        def workload(name, containers, pod, job=False):
            for c in [*containers, *pod.get("initContainers", ())]:
                c.setdefault("image", python); c.setdefault("imagePullPolicy", "IfNotPresent")
                c["resources"] = c.get("resources") or {"requests": {"cpu": "5m", "memory": "16Mi"}, "limits": {"memory": "64Mi"}}
            if job: return {"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": name, "namespace": namespace}, "spec": {"backoffLimit": 1, "template": {"spec": {"restartPolicy": "Never", "automountServiceAccountToken": False, "containers": containers, **pod}}}}
            return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": namespace}, "spec": {"replicas": 1, "selector": {"matchLabels": {"app": name}}, "template": {
                "metadata": {"labels": {"app": name}}, "spec": {"automountServiceAccountToken": False, "terminationGracePeriodSeconds": 1, "containers": containers, **pod}}}}
        db = workload("lab-db", [{"name": "db", "image": database, "env": [{"name": "POSTGRES_PASSWORD", "value": "current-value"}], "resources": {"requests": {"cpu": "10m", "memory": "64Mi"}, "limits": {"memory": "256Mi"}}}], {})
        yield db
        yield {"apiVersion": "v1", "kind": "Service", "metadata": {"name": "lab-db", "namespace": namespace}, "spec": {"selector": {"app": "lab-db"}, "ports": [{"port": 5432}]}}
        for f in FAULTS.values():
            if not (one := f[namespace]): continue
            for item in one["objects"]: yield {**item, "metadata": {**item["metadata"], "namespace": namespace}}
            yield workload(one["name"], one["containers"], {"securityContext": {"runAsNonRoot": True, "runAsUser": 10001}, **one["pod"]}, one.get("job", False))

    def incidents(self):
        found = {}
        for page in self.api(*((f"/api/incidents?namespace={n}&limit=100", None) for n in (A, B))):
            for row in page["items"]:
                name = row["workload"]["name"]
                fault = next((k for k, f in FAULTS.items() if f[row["namespace"]] and (name == f[row["namespace"]]["name"] or any(name == o["metadata"]["name"] for o in f[row["namespace"]]["objects"]))), None)
                if fault: found.setdefault((row["namespace"], fault), []).append(row)
        return found

    def run(self):
        for n in (A, B):
            label = self.kubectl("get", "namespace", n, "-o", "jsonpath={.metadata.labels.aiops-sample}", "--ignore-not-found")
            if self.kubectl("get", "namespace", n, "--ignore-not-found") and label != "lab": sys.exit(f"Namespace {n} exists and was not made by this script.")
        begun, expected, seen = time.time(), [(n, k) for n in (A, B) for k, f in FAULTS.items() if f[n]], {}
        self.kubectl("apply", "-f", "-", given=json.dumps({"apiVersion": "v1", "kind": "List", "items": [i for n in (A, B) for i in self.manifests(n)]}))
        print(f"{len(expected)} faults started", flush=True)
        while time.time() - begun < self.args.wait:
            time.sleep(8); found = self.incidents()
            for key in expected:
                if key in found and key not in seen: seen[key] = round(time.time() - begun)
            print(f"{round(time.time() - begun)}s: {len(seen)} of {len(expected)} found", flush=True)
            if len(seen) == len(expected): break
        time.sleep(25); found = self.incidents()  # the first restarts still add log lines
        rows = {key: self.api(*((f"/api/incidents/{r['id']}", None) for r in found[key])) for key in expected if key in found}

        def grade(key):
            best = [r["diagnosis"]["findings"] for r in rows.get(key, ()) if (r.get("diagnosis") or {}).get("findings")]
            return max((f[0] for f in best), key=lambda f: f["weight"], default=None)
        if not self.args.no_learn:  # lessons of an earlier run; AIOps shows whose they are only while the namespace exists
            old = [i["id"] for i in self.api(("/api/lessons?limit=200", None))[0]["items"] if i["namespace"] == A]
            if old: self.api(*((f"/api/lessons/{i}/delete", {}) for i in old))
        before = self.similar(rows, B); taught = {}
        if not self.args.no_learn:
            asked = [(k, r) for (n, k), rs in rows.items() if n == A and FAULTS[k]["cause"] for r in rs]
            saved = self.api(*((f"/api/incidents/{r['id']}/lesson", {"root_cause": FAULTS[k]["cause"], "fix": FAULTS[k]["fix"], "category": FAULTS[k]["category"], "language": "vi", "shared": True}) for k, r in asked))
            taught = {s["id"]: k for (k, _), s in zip(asked, saved) if "id" in s}
            for (k, _), s in zip(asked, saved):
                if "id" not in s: print("lesson not saved:", k, s, flush=True)
        after, result = self.similar(rows, B), []
        for n, k in expected:
            top, hit = grade((n, k)), after.get(k) if n == B else None
            result.append({"service": n[-1], "fault": k, "workload": FAULTS[k][n]["name"], "found_after": seen.get((n, k)), "rule": top and top["rule"], "rule_right": bool(top and top["rule"] in FAULTS[k]["rules"]),
                           "category_right": bool(top and top["category"] == FAULTS[k]["category"]), "facts": top and top["facts"], "signals": sorted({s for r in rows.get((n, k), ()) for s in r["signals"]}),
                           **({"lesson_before": before.get(k) and before[k]["score"], "lesson": hit and taught.get(hit["lesson"]["id"], "older"), "score": hit and hit["score"], "strong": bool(hit and hit["strong"]),
                               "lesson_right": bool(hit and taught.get(hit["lesson"]["id"]) == k)} if n == B else {})})
        return result

    def similar(self, rows, namespace):
        asked = [(k, r) for (n, k), rs in rows.items() if n == namespace for r in rs]
        best = {}
        for (k, _), answer in zip(asked, self.api(*((f"/api/incidents/{r['id']}/similar", None) for _, r in asked)) if asked else ()):
            for item in answer.get("items", ()):
                if k not in best or item["score"] > best[k]["score"]: best[k] = item
        return best


def summary(result):
    b = [r for r in result if r["service"] == "b"]; common = [r for r in result if FAULTS[r["fault"]]["rules"] and not r["fault"].startswith("hard-")]; hard = [r for r in result if r["fault"].startswith("hard-")]
    house_, new = [r for r in b if r["fault"].startswith("house-")], [r for r in b if r["fault"].startswith("new-")]
    known = [r for r in b if FAULTS[r["fault"]]["rules"]]; times = sorted(r["found_after"] for r in result if r["found_after"])
    return {"found": f"{len(times)}/{len(result)}", "median_seconds": times[len(times) // 2] if times else None, "slowest_seconds": times[-1] if times else None,
            "common faults, right rule": f"{sum(r['rule_right'] for r in common)}/{len(common)}", "common faults, right lesson": f"{sum(r['lesson_right'] for r in known)}/{len(known)}",
            "hard faults, found": f"{sum(bool(r['found_after']) for r in hard)}/{len(hard)}", "hard faults, right rule": f"{sum(r['rule_right'] for r in hard)}/{len(hard)}",
            "house faults, right lesson": f"{sum(r['lesson_right'] for r in house_)}/{len(house_)}",
            "unknown faults, wrongly claimed": f"{sum(bool(r['lesson']) for r in new)}/{len(new)}"}


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--context"); p.add_argument("--only", default="", help="only faults whose name starts with this"); p.add_argument("--namespace", default="aiops"); p.add_argument("--out"); p.add_argument("--wait", type=int, default=240)
    p.add_argument("--yes", action="store_true"); p.add_argument("--no-learn", action="store_true"); p.add_argument("--keep", action="store_true"); args = p.parse_args()
    if not args.yes: sys.exit("This breaks sample applications on purpose in the namespaces aiops-lab-a and aiops-lab-b. Add --yes to go on.")
    FAULTS = {k: f for k, f in FAULTS.items() if k.startswith(args.only)}
    lab = Lab(args)
    try: result = lab.run()
    finally:
        if not args.keep: lab.kubectl("delete", "namespace", "-l", "aiops-sample=lab", "--wait=false", check=False)
    for r in result: print("  ".join(str(r.get(k)) for k in ("service", "fault", "found_after", "rule", "rule_right", "lesson", "score")))
    print(json.dumps(summary(result), indent=1))
    if args.out: open(args.out, "w").write(json.dumps({"summary": summary(result), "faults": result}, ensure_ascii=False, indent=1))
