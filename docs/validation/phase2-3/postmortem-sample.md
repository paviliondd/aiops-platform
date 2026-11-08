# Incident post-mortem

Bản nháp dựa trên bằng chứng đã lưu; cần người vận hành rà soát.

## Phạm vi

    {
      "id": "10cec002-212e-4fb0-ba26-db5334774b5c",
      "cluster_id": "vps-minikube",
      "namespace": "aiops-demo",
      "pod": "aiops-incident-smoke",
      "signals": [
        "CrashLoopBackOff"
      ],
      "evidence_hash": "695470f4a146e4a7ed3cd402e0c92b20c5bdd8a2b2215c1a2dcc36fa30613032"
    }

## Timeline quan sát

    {"at": "2026-11-07T09:15:16.968064+00:00", "kind": "detected"}

    {"at": "2026-11-07T09:18:04.445786+00:00", "kind": "observation_changed", "state": "unknown", "previous": "observed"}

Sự kiện timeline bị giới hạn: 0.

## RCA

Chưa có kết quả RCA; không suy diễn nguyên nhân từ một dấu hiệu lỗi.

## Hành động và kết quả

Chỉ liệt kê approval được liên kết tường minh với incident; liên kết không chứng minh quan hệ nhân quả.

Chưa có hành động được liên kết. Điều này không chứng minh chưa từng có thay đổi bên ngoài nền tảng.

## Thời gian phục hồi / MTTR

Chưa xác định: observation không phải trạng thái resolved. Không tính MTTR từ lúc Pod biến mất hoặc chỉ từ controller Ready.

## Phòng ngừa và việc cần làm

- Rà soát RCA và bằng chứng gốc trước khi đề xuất biện pháp phòng ngừa.
- Xác minh error rate, latency và thời điểm phục hồi bằng telemetry của ứng dụng.
- Ghi nhận thay đổi Git/rollout liên quan; tạo proposal riêng nếu cần sửa hệ thống.

## Giới hạn

Đối chiếu tối đa 0 approval gần nhất; báo cáo không thay thế audit đầy đủ hoặc lịch sử Git.
Không xuất log/manifest/env, credential hoặc stdout/stderr của execution.
Generated UTC: 2026-11-08T08:02:24.827175+00:00
