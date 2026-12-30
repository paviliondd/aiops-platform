# Báo cáo triển khai VPS — 07/11/2026

## Phạm vi và nguồn triển khai

Người dùng cấp quyền SSH và xác nhận **cài minikube mới trên VPS 103.110.85.93**. Kiểm tra thực tế không tìm thấy binary/profile/context minikube hoặc node Docker cũ; output 3 node trước đó không khớp VPS này. Không xóa cụm hiện hữu. Thư mục Git `/home/aiops-platform` giữ nguyên; chưa push GitHub.

Đã triển khai snapshot workspace, archive SHA256 prefix `7019841a9ac8`, tại `/opt/aiops/releases/7019841a9ac8`, symlink `/opt/aiops/current`. Đây là **SHA archive source, không phải Git commit**. Image API/Web mang tag này, build trực tiếp trên VPS; renderer được sửa riêng cho Redis UID và DB username từ Secret, không sửa image ứng dụng. Cần đưa toàn bộ thay đổi workspace vào Git trước chu kỳ triển khai theo commit SHA tiếp theo. Secrets/accounts/manifests hoạt động đã chuyển ra `/opt/aiops/shared/vps` (0700); `.local` của release là symlink tới shared, tránh sinh lại password khi đổi release.

## Cấu hình đang chạy

- Ubuntu 24.04.3 LTS, 12 CPU, RAM khoảng 9.7 GiB, disk 50 GiB.
- Minikube 1.39.0, Kubernetes 1.37.0, Docker driver/containerd 2.3.4; tài khoản quản lý `k8s`.
- Cụm mới **1 node** `minikube`, 8 CPU/7168 MB. Ba node trên cùng VPS không tạo HA; chọn một node để giảm overhead.
- Namespace nền tảng `aiops`, namespace đọc/test riêng `aiops-demo`; chưa tự cấp quyền cho namespace hệ thống hoặc ứng dụng khác.
- 8 Deployment một replica: API, collector polling, Web, Keycloak 26.8.2 production, OPA, Redis, Postgres AIOps và Postgres SSO.
- Hai PVC 5 GiB, storage `standard` hostpath, DB pin node `minikube`.
- Caddy 2.6.2 từ package Ubuntu trên host, HTTPS `aiops.linuxunity.com`; `/api` và `/auth` giữ prefix khi proxy vào NodePort private.
- Certificate Let’s Encrypt, hostname được xác minh từ bên ngoài; certificate lúc kiểm tra hết hạn 05/02/2027 UTC. Gia hạn do Caddy quản lý.
- `aiops-minikube.service`, Caddy và Docker enabled/active; systemd unit kiểm cú pháp và start đạt. **Chưa thử reboot VPS.**

## Sự cố xử lý trong rollout

### Cilium còn sót từ cụm trước

Node mới ban đầu NotReady, Kindnet báo TLS unknown authority. CA ConfigMap khớp minikubeCA, nhưng kết nối tới Service IP `10.96.0.1` lại nhận certificate issuer `kubernetes` của endpoint cũ. Truy cập trực tiếp node API nhận minikubeCA đúng.

Phát hiện 10 Cilium socket BPF link còn gắn root cgroup, trong khi host kubelet disabled/inactive, không còn containerd task/Cilium agent chạy. Đã pin chương trình để phục hồi, lưu metadata tại `/var/log/aiops/cilium-stale-cgroup.json` và `cilium-stale-links.json`, rồi detach **đúng 10 link socket**. Không flush iptables, không gỡ tc filter eth0, không tắt kiểm chứng TLS. Sau xử lý Service IP trả minikubeCA, Kindnet và node Ready. Các pin phục hồi tại `/sys/fs/bpf/aiops-cilium-recovery` là trạng thái kernel, không phải backup bền sau reboot.

### Redis entrypoint không thể đổi UID

Bỏ toàn capabilities khiến entrypoint Redis mới không gọi được `setpriv`. Sửa renderer chạy trực tiếp UID/GID 999, `runAsNonRoot: true`; vẫn drop ALL và không cho privilege escalation. Redis hoạt động sau rollout; 14 test renderer đạt lại.

## Kết quả xác minh

- Build API/Web thật trên VPS đạt; public URL API/SSO được bake đúng trong Web.
- Kubernetes **server dry-run** trên cụm mới đạt trước apply; cả 8 Deployment Available.
- HTTPS certificate/hostname xác minh từ máy ngoài; Web HTTP 200. Browser thấy API/Postgres/Redis/OPA ready và nút SSO chuyển tới form Keycloak đúng domain, PKCE S256.
- Authorization Code + PKCE qua HTTPS thật đạt cho admin và viewer; không bật password grant của public client.
- Anonymous API 401; viewer bị chặn admin và cluster không thuộc ACL; admin bị chặn namespace ngoài registry.
- 8 RBAC can-i checks đạt: đọc Pod/log/workload namespace thử được phép; Secret, patch, exec và namespace khác bị từ chối.
- API đọc Pod/log và Workload Explorer từ cluster thật; collector ghi một **incident kiểm thử có chủ đích**, audit hash chain hợp lệ.
- Pod lỗi kiểm thử đã xóa; Deployment `aiops-smoke` khỏe mạnh giữ lại làm mẫu đọc logs. Pod mất không được tự coi resolved.
- Kiểm từ bên ngoài: 80/443 kết nối được; 31300/31800/31808, 5432/6379/8181/8443 không kết nối được tại thời điểm kiểm tra. Đây là kiểm chứng các cổng cụ thể, không phải kiểm toán firewall toàn bộ.
- `npm audit --omit=dev` tại thời điểm kiểm tra: 0 advisory được báo. Chưa scan toàn bộ image/OS/Python dependency.
- Đã dump cả hai DB, restore vào DB kiểm thử riêng thành công: 6 bảng AIOps và 101 bảng Keycloak. DB restore kiểm thử được xóa, dữ liệu vận hành giữ nguyên. Backup mới nhất sau bàn giao dưới `/var/backups/aiops/20261107T092550Z`, chỉ tại VPS; **chưa có backup ngoài máy**.
- Token projected đã tự rotate trên cùng Pod (hash thay đổi, iat mới hơn); PKCE/logs/workload/incidents và audit vẫn đạt sau rotation. Sau đó kiểm lại toàn luồng sau đổi DB runtime role: audit 30 entries hợp lệ.
- DB runtime tách thành `aiops_runtime` và `keycloak_runtime`: NOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOREPLICATION; SQL đọc/tạo bảng tạm được phép, tạo role bị từ chối. Giữ bootstrap DB role chỉ trong Postgres deployment để bảo trì; không cấp credential này cho API/Keycloak. Chuyển ownership đúng đối tượng schema ứng dụng, không đổi system catalog; bootstrap role PostgreSQL không thể bị demote/reassign toàn cục. Runtime còn quyền DDL/owner do schema bootstrap hiện tại; chưa tách migration role hoặc tạo audit chống giả mạo bởi DB owner.
- Audit UPDATE thử trong transaction bị trigger append-only chặn; hash chain giữ nguyên hợp lệ.
- Viewer kiểm thử và bootstrap admin đã xóa; hai tài khoản bàn giao bắt buộc UPDATE_PASSWORD lần đăng nhập đầu. Rollout cuối: 8/8 Pod nền tảng Ready, 0 restart trên các Pod hiện tại; Pod demo khỏe mạnh.

## Bàn giao và vận hành

URL dùng: `https://aiops.linuxunity.com`. Tài khoản AIOps `aiops-admin`; tài khoản quản trị Keycloak `platform-admin`. Password ban đầu ngẫu nhiên (bắt buộc đổi lần đầu) và hướng dẫn lấy qua SSH nằm trong `/root/aiops-access.txt` quyền 0600, không đưa vào report/source/chat. Keycloak bootstrap admin đã được xóa sau khi xác nhận permanent admin hoạt động. Các password do ứng dụng tạo tách biệt mật khẩu root SSH.

Kubeconfig admin vẫn ở `/home/k8s/.kube/config`; API/collector chỉ nhận projected SA token 600 giây và CA, không có writer credential/Docker socket. `LLM_PROVIDERS=[]`, chưa gọi LLM thật. Tài khoản quản trị cá nhân cần đổi password ban đầu và bật OTP trong Keycloak; mật khẩu root đã được gửi qua chat nên cần đổi qua `passwd` sau bàn giao.

Các lệnh vận hành không in secret:

```bash
sudo -iu k8s kubectl --context minikube -n aiops get pods,pvc,svc
sudo -iu k8s kubectl --context minikube -n aiops logs deployment/aiops-collector --tail=50
systemctl status aiops-minikube caddy --no-pager
```

Không xóa `.local/vps/secrets.json`, PVC hoặc namespace để update. Quy trình chi tiết ở [deploy/minikube/README.md](../deploy/minikube/README.md); giữ secrets hiện có qua các release, không render release mới rồi sinh password khác với DB cũ.

## Việc tiếp theo

- Đưa snapshot hiện tại và sửa renderer vào GitHub; chuẩn hóa release theo commit SHA, nối `.local` của release mới tới `/opt/aiops/shared` trước render; giữ secrets/config bền hiện có.
- Bổ sung namespace ứng dụng thật và OIDC subjects có chủ đích; hiện chỉ theo dõi namespace demo.
- Backup mã hóa ngoài VPS, kiểm reboot, đo tải/alerting và quét image đầy đủ.
- Chưa bật Temporal/executor, chưa triển khai ghi workload; approval/OPA/sandbox vẫn giữ nguyên. Chưa hoàn tất toàn bộ GĐ2, GitOps/CD hoặc ChatOps IaC.

Bằng chứng không chứa credential: `docs/validation/vps-live/`. Log tiến độ: [PROGRESS-LOG.md](PROGRESS-LOG.md).

## Cập nhật Web — 08/11/2026

SSH được người dùng cấp quyền trực tiếp. Trước và sau rollout đều có 8/8 Deployment ready, 2 PVC Bound; API/collector/SSO/DB giữ nguyên Pod. Chỉ đổi image container `aiops-web` của Deployment Web.

- Source Web riêng: `/opt/aiops/ui-releases/20261108-ui/web`, archive SHA256 `a5aae881eb79f3bd99bcafa697d97683ec377e4a76090aa1eaa64dcbd85023bf`; đây không phải Git commit, `/opt/aiops/current` vẫn trỏ release gốc.
- Image `aiops-web:ui-a5aae881eb79`, Docker ID `sha256:b9e951e0e5ee92795744011f39775d4d27a4540ad8345d911e58fbff4651067e`. Build production trên VPS và minikube image load đạt.
- Cấu hình rollback lưu tại `web-before.yaml` cùng thư mục release UI. Quay lại image `aiops-web:7019841a9ac8` bằng `kubectl --context minikube -n aiops set image deployment/aiops-web aiops-web=aiops-web:7019841a9ac8`, rồi kiểm rollout. Không apply lại toàn bộ renderer chỉ để rollback UI.
- Backup mới cả 2 DB ở `/var/backups/aiops/20261108-ui`, file 0600, không tải về local; backup này chưa được restore thử hoặc đưa ra ngoài VPS.
- Xác minh HTTPS 200, UI mới có mặt; API readiness nội bộ ready với postgres/redis/opa true. Browser xác nhận SSO chuyển tới Keycloak cùng domain và PKCE S256; không đăng nhập hoặc đổi mật khẩu trong phiên này.
- Ảnh giao diện thật: `images/connection-ui-vps.png`. Các màn hình authenticated/mobile có dữ liệu thật chưa được kiểm tra lại sau deploy.

Không thay đổi API, cluster ACL, database schema hoặc execution guardrails. Chưa nghiệm thu thêm các DoD GĐ2. Host còn cảnh báo sudo không resolve hostname; chưa sửa cấu hình host vì không thuộc cập nhật Web.


## Cập nhật API/Web restart — 08/11/2026

Chi tiết [REPORT-RESTART.md](REPORT-RESTART.md). API `aiops-api:restart-7d1543af0205`, Web `aiops-web:restart-7d1543af0205`; source riêng `/opt/aiops/app-releases/20261108-restart`, archive SHA không phải commit. Collector vẫn dùng image nền `7019841a9ac8`; `/opt/aiops/current` không đổi.

Build/import smoke/load/rollout đạt, 8 Deployment ready, 2 PVC Bound, HTTPS/readiness/anonymous 401/OIDC đạt. Runtime reader đọc được Pod demo, audit 30 entries hợp lệ. Write credential và LLM provider vẫn không cấu hình; sandbox fail closed. Backup DB mới ở `/var/backups/aiops/20261108-restart`, rollback YAML cùng thư mục release ngoài source, chưa restore/offsite backup này. Chưa nghiệm thu restart VPS hoặc authenticated browser QA.


### Bổ sung QA sau đăng nhập — 08/11/2026

Phiên admin do chủ dự án đăng nhập: Explorer inventory/detail/relationships/revisions, incident Timeline/Evidence/RCA, Approvals và audit verify đạt. Restart UI ẩn replicas và fail closed với `execution_not_configured` khi thử preview; không có approval/mutation mới. Audit 35 entries hợp lệ. Incidents mobile 390px không tràn ngang; chưa QA mọi màn hình/mobile/role. Ghi chú handoff tại `/root/aiops-access.txt` đã cập nhật, giữ 0600 và không ghi mật khẩu mới. Xem REPORT-RESTART.md và validation/restart/summary.json.

## Release 0d0cb9b — Temporal/GitOps/Runbook

API, collector và Web đều image `0d0cb9b` (Git commit trên branch `codex/phase2-3-20261108`), `/opt/aiops/current` → `/opt/aiops/releases/0d0cb9b`; source archive SHA256 `4d15b20d793db18830f270c227b9e32df7c7c6c5f9b733014a4b5db1502d87da`. Build, import smoke, image load và rollout đạt; 8/8 Deployment Ready/2 PVC Bound. Readiness nội bộ kiểm postgres/redis/opa true; HTTPS Runbooks 200; anonymous GitOps/Runbooks 401; reader 1 Pod. Telegram vẫn bật, LLM/executor chưa cấu hình, GitOps targets rỗng và Runbooks flag false.

Cấu hình bổ sung PUBLIC_URL, GITOPS_TARGETS=[], RUNBOOKS_ENABLED=false. Không đổi Secret người dùng, mật khẩu SSO, DB image/PVC hoặc RBAC. PostgreSQL hiện có image pgvector nhưng database chưa cài vector extension; không suy ra đã bật Memory từ image.

Backup hai database `/var/backups/aiops/0d0cb9b/{aiops,keycloak}.dump` mode 0600. Đã restore thật vào hai database tạm tên riêng, kiểm 6/101 public tables và audit_log hiện hữu, rồi xóa đúng DB tạm; DB gốc giữ nguyên. Chưa offsite/encrypted backup hoặc reboot nghiệm thu. Audit release/restore được append actor deployment-admin, 53 entries valid.

Rollback: cấu hình trước ở `/opt/aiops/releases/0d0cb9b/deployments-before.yaml` và `api-config-before.yaml`. Quay image API/collector về `82c3094`, Web về `fec34b1` bằng set image, kiểm rollout/readiness rồi đổi current symlink; không apply toàn bộ dump chứa spec/status cũ hoặc xóa PVC. UI authenticated QA bản mới đang chờ chủ tài khoản đăng nhập lại; SSO cũ đã hết phiên, không reset mật khẩu để kiểm thử.

## Trạng thái mới nhất — 5036269

API/collector/Web `5036269`, `/opt/aiops/current` → `/opt/aiops/releases/5036269`; source archive SHA256 `3417dbbae5c52fd3b0ec215c5385b3ed51b804dc711b5083e640f4e7ab1a7d50`. 8 Deployment ready/2 PVC Bound; nội bộ ready, reader/SSO/HTTPS và anonymous new endpoint 401 đạt. Runbooks bật, pgvector extension 0.8.7, role aiops_runtime; Telegram + durable outbox bật, queue trống. LLM/executor vẫn tắt, GitOps targets rỗng. Không thay DB image/PVC hoặc thêm quyền Kubernetes.

Backup pre-rollout `/var/backups/aiops/5036269` 0600 được restore thật vào DB tạm với vector extension/runbooks, 7/101 public tables; dọn DB tạm. Rollback Deployment/config trước release ở release directory; source rollback API/collector/Web `34992f3` (runbook bật, notifier best effort); đối chiếu pending queue trước rollback, không xóa bảng/audit/PVC. Audit cuối 61 entries valid. Không gửi lại incident cũ hoặc test Telegram mới.

Mật khẩu aiops-admin đã reset theo yêu cầu trực tiếp, cập nhật `/root/aiops-access.txt` 0600 và SSO login đạt. Keycloak recovery tạm đã cleanup hoàn toàn, tài khoản platform-admin giữ nguyên; mật khẩu quản trị từng ghi trước đó không đăng nhập được nên file handoff đã đánh dấu lịch sử. Backup trước recovery ở `/var/backups/aiops/password-reset-20261108`. Hướng dẫn RECOVER-ACCESS.md. Không còn file credential tạm trên máy làm việc/VPS; không in password vào report.

Authenticated QA GitOps/Memory/Alerts và mobile 390px đạt; ảnh và checkpoint đầy đủ trong REPORT-PHASE2-3.md. Không coi queue trống là live delivery hoặc hệ thống paging đã nghiệm thu.

## Web Now / FinOps — 09/11/2026

Web image `aiops-web:d827447`, source tại `/opt/aiops/ui-releases/d827447`. API/collector và release nền vẫn `5036269`; cập nhật chỉ Deployment Web. `/now` và `/finops` HTTPS 200. Browser SSO kiểm chứng Now dữ liệu thật và FinOps dùng fixture QA cục bộ, export thành công. Rollback Web có manifest trước rollout trong cùng thư mục. Không mở quyền AWS hoặc bật transport; endpoint registry AWS mới chỉ có trong source.

## AWS FinOps R2 và hướng dẫn chức năng — 09/11/2026

API và Web chạy image commit 329f071. Collector tiếp tục dùng 5036269. Archive source ở /opt/aiops/releases/329f071 có SHA256 ad27d905dc5622c762125cbee54c0aea763a89cb19c4315514c1f0762653b743. Cả tám Deployment Ready, API readiness qua Postgres, Redis và OPA. HTTPS /now và /finops trả 200. AWS registry không có phiên SSO trả 401. Audit ghi release và verify 72 bản ghi.

Bảng aws_cost_reads đã tạo và có 0 dòng. AWS_COST_TRANSPORT_ENABLED=false được đặt trực tiếp trên Deployment API. Kiểm thử STS và Cost Explorer dùng mock. AWS thật cần workload identity, Billing View, IAM role và OIDC subject.

Backup trước rollout ở /var/backups/aiops/329f071/aiops.dump, quyền 0600. Đã kiểm catalog pg_restore. Rollout có bản lưu Deployment tại /opt/aiops/releases/329f071/deployments-before.yaml. Nếu cần rollback, đối chiếu revision rồi đưa API về 5036269 và Web về d827447, kiểm readiness và HTTP. Schema mới mang tính bổ sung và có thể giữ khi rollback image.

Tài liệu thao tác tại [Hướng dẫn sử dụng](USER-GUIDE.md) và [Kết nối AWS](CONNECT-AWS-FINOPS.md).


## Chuyển sang VPS duy nhất và ràng buộc UID incident — 09/11/2026

Đã gỡ 13 container AIOps trên Docker Desktop, gồm 10 container Compose, kind control plane, proxy lab và Postgres kiểm thử. Kiểm lại còn 0 container. Giữ volume `aiops-platform_postgres_data`. Các kiểm thử có dịch vụ phụ trợ dùng container tạm trên VPS với mạng riêng và database `aiops_test`. Đã gỡ container PostgreSQL tạm sau kiểm thử.

API chạy `f12b408`, Web chạy `329f071`, collector chạy `5036269`. Source archive ở `/opt/aiops/releases/f12b408`. Tám Deployment Ready, hai PVC Bound, API readiness kiểm Postgres, Redis và OPA. Now trả HTTPS 200. Proposal không có SSO trả 401. Audit ghi rollout và xác minh 73 bản ghi. Kiểm tra cấu hình xác nhận executor, LLM provider và GitOps targets chưa bật. Outbox đang bật.

Hồi quy trên PostgreSQL/pgvector tạm đạt 810 ca và bỏ qua 16. Ca renderer còn lại cần thư mục `.local` ghi được, đã chạy lại với mount riêng và đạt. Bộ kiểm thử RAM trên local đạt 645 ca và bỏ qua 182 sau khi cô lập gateway của hai test trạng thái tích hợp khỏi database. Các ca RAM không cần container.

Quay lại API `329f071` nếu cần bằng `kubectl --context minikube -n aiops set image deployment/aiops-api aiops-api=aiops-api:329f071` dưới tài khoản vận hành Minikube. Kiểm tra rollout và `/ready` sau khi đổi image. Cấu hình trước rollout lưu tại `/opt/aiops/releases/f12b408/api-before.yaml`.


## Terraform và Audit — 09/11/2026

API và Web chạy `c5629da` sau khi kiểm chứng release catalog/Audit `1d48d05`. Collector chạy `5036269`. Tám Deployment Ready. Readiness Postgres, Redis và OPA đạt. HTTPS `/iac`, `/audit` và `/now` trả 200. Gợi ý Terraform và xuất Audit không có SSO trả 401. Audit rollout được ghi và xác minh 75 bản ghi. Các luồng đã đăng nhập kiểm qua API test. LLM thật chưa cấu hình và không tạo tài nguyên cloud.

- PostgreSQL/pgvector với source runtime `c5629da` đạt 832 test và bỏ qua 16. Web build đạt, 21 test frontend đạt.
- OPA đạt 38 test. Terraform 1.11.4 validate và mock plan đạt cho AWS, Azure và GCP. Sandbox chạy CLI kiểm chứng từ chối plan ngoài loại mạng và plan bị sửa sau khi lấy hash.
- Checkov 3.4.0 quét source với mạng tắt. Azure đạt 2/2. AWS đạt 1 và còn `CKV2_AWS_12` (security group mặc định) cùng `CKV2_AWS_11` (flow logs). GCP còn `CKV2_GCP_18` (firewall riêng). Kết quả ở release VPS. Không bỏ qua kiểm tra.
- Backup PostgreSQL trước rollout lưu tại `/var/backups/aiops/1d48d05/aiops.dump` quyền 0600. Đã restore vào PostgreSQL/pgvector tạm trên mạng Docker nội bộ và xác minh 73 bản ghi audit của bản backup. Đã gỡ container thử nghiệm.

Để quay lại phiên bản trước, đưa image API/Web về `1d48d05` và kiểm tra rollout/readiness. Nếu cần quay trước đợt Terraform/Audit, image tương ứng là API `f12b408` và Web `329f071`. Manifest rollback lưu tại thư mục release. Xem [hướng dẫn vận hành và nghiệm thu](IAC-OPERATIONS.md).


Vault Raft drill dùng hai container thử nghiệm tắt mạng trên VPS. Snapshot nguồn đã khôi phục sang node mới, unseal bằng key của nguồn và đọc lại đúng marker. Mọi container và file tạm của drill đã dọn. VPS AIOps hiện chưa có Vault runtime để nghiệm thu HA hoặc restore production. Kết quả ở `/opt/aiops/releases/c5629da/vault-restore-lab.log`.

## 09/11/2026 — Rollout nghiệm thu Giai đoạn 1–4

API và Web chạy `phase14-26e6b923-r1`. Tag lấy tiền tố SHA-256 của archive workspace và hậu tố sửa Dockerfile. Source và log rollout nằm trong `/opt/aiops/releases/phase14-26e6b923-r1`. Collector chạy `5036269`. Tám Deployment Ready. Readiness PostgreSQL, Redis và OPA đều đạt.

- 879 bài Python đạt, 7 bỏ qua, trên PostgreSQL/pgvector riêng và OPA binary. OPA đạt 44/44, Web image build đạt. Container, mạng và thư mục thử nghiệm đã được dọn.
- Rollout đầu tự quay về `c5629da` vì tài khoản API thiếu quyền duyệt thư mục catalog trong image. Dockerfile chuẩn hóa quyền đọc và duyệt thư mục template, rồi chạy `catalog()` dưới tài khoản API trong lúc build. Image sửa đọc được catalog AWS, Azure và GCP trước rollout.
- HTTPS trả 200 cho IaC, Incidents, Approvals và GitOps. Catalog không có phiên trả 401. Keycloak PKCE Admin, chặn dùng lại authorization code, logout và API đọc Incidents, IaC, GitOps và Audit đạt. Audit xác minh 81 bản ghi sau khi ghi rollout.
- Reader được đọc Pod, Pod log, Deployment và ReplicaSet trong `aiops-demo`. Kiểm tra từ chối đọc Secret, patch Deployment, xóa Namespace/PV và đọc Pod ở `kube-system` đều đạt.
- Backup trước rollout tại `/var/backups/aiops/phase14-26e6b923-r1/aiops.dump`, quyền 0600, catalog có 18 bảng. File cấu hình trước rollout nằm trong thư mục release. Để quay lại, đưa image API và Web về `c5629da`, rồi kiểm tra rollout và readiness.

Nghiệm thu LLM, PR thật và watchdog vẫn cần provider, target GitOps và Temporal executor. Slack/Teams–Alertmanager và các mục IaC còn mở được theo dõi trong [checklist](CHECKLIST.md).
