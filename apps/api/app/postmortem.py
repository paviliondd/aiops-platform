"""Read-only Markdown export. Evidence and action diagnostics are never exported raw."""
import json
from datetime import datetime, timezone
from aiops_scrubber import scrub_text
from .incident_history import history_view


def block(value):
    # Indented code prevents untrusted RCA text from becoming links/HTML/headings.
    return '\n'.join('    ' + line for line in scrub_text(str(value)).splitlines()) or '    (không có)'


def build_postmortem(document, approvals, execution_store):
    row = history_view(document)
    linked = [a for a in approvals if a.doc().get('binding', {}).get('incident_id') == row['id']
              and a.doc()['binding'].get('cluster_id') == row['cluster_id']
              and all(x.get('namespace') == row['namespace'] for x in a.doc()['actions'])]
    lines = ['# Incident post-mortem', '', 'Bản nháp dựa trên bằng chứng đã lưu; cần người vận hành rà soát.', '',
             '## Phạm vi', '', block(json.dumps({k: row[k] for k in ('id', 'cluster_id', 'namespace', 'pod', 'signals', 'evidence_hash')}, ensure_ascii=False, indent=2)), '',
             '## Timeline quan sát', '']
    for item in sorted(row['timeline'], key=lambda x: x['at']):
        lines += [block(json.dumps({k:v for k,v in item.items() if k in ('at','kind','state','previous')}, ensure_ascii=False)), '']
    lines += [f"Sự kiện timeline bị giới hạn: {row['timeline_omitted']}.", '', '## RCA', '']
    plan = row.get('plan')
    if plan:
        lines += [block(json.dumps({k:plan.get(k) for k in ('root_cause','explanation','confidence')}, ensure_ascii=False, indent=2)), '']
    else:
        lines += ['Chưa có kết quả RCA; không suy diễn nguyên nhân từ một dấu hiệu lỗi.', '']
    lines += ['## Hành động và kết quả', '', 'Chỉ liệt kê approval được liên kết tường minh với incident; liên kết không chứng minh quan hệ nhân quả.', '']
    for approval in linked:
        execution = execution_store.get(approval.id)
        summary = {'approval_id':approval.id, 'approval_status':approval.status, 'action_hash':approval.action_hash,
                   'actions':approval.doc()['actions'], 'route':execution.get('route','hotfix') if execution else None, 'execution_state':execution.get('state') if execution else 'not_claimed',
                   'recovery':execution.get('recovery') if execution else None,
                   'rollback':execution.get('rollback') if execution else None}
        lines += [block(json.dumps(summary, ensure_ascii=False, indent=2)), '']
    if not linked:
        lines += ['Chưa có hành động được liên kết. Điều này không chứng minh chưa từng có thay đổi bên ngoài nền tảng.', '']
    lines += ['## Thời gian phục hồi / MTTR', '',
              'Chưa xác định: observation không phải trạng thái resolved. Không tính MTTR từ lúc Pod biến mất hoặc chỉ từ controller Ready.', '',
              '## Phòng ngừa và việc cần làm', '',
              '- Rà soát RCA và bằng chứng gốc trước khi đề xuất biện pháp phòng ngừa.',
              '- Xác minh error rate, latency và thời điểm phục hồi bằng telemetry của ứng dụng.',
              '- Ghi nhận thay đổi Git/rollout liên quan; tạo proposal riêng nếu cần sửa hệ thống.', '',
              '## Giới hạn', '',
              f'Đối chiếu tối đa {len(approvals)} approval gần nhất; báo cáo không thay thế audit đầy đủ hoặc lịch sử Git.',
              'Không xuất log/manifest/env, credential hoặc stdout/stderr của execution.',
              'Generated UTC: ' + datetime.now(timezone.utc).isoformat(), '']
    return '\n'.join(lines)
