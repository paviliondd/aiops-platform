"""Post-incident report in Markdown. Evidence and action diagnostics are never exported raw."""
from datetime import datetime, timezone

from aiops_scrubber import scrub_text

from . import lifecycle
from .incident_history import history_view

EVENTS = {
    "detected": ("Phát hiện sự cố", "Incident detected"), "signals_changed": ("Xuất hiện dấu hiệu mới", "New signals appeared"), "alert_added": ("Có thêm cảnh báo khác", "Another alert arrived"), "cause_changed": ("Nguyên nhân thay đổi sau khi pod được thay", "The cause changed after the pod was replaced"),
    "reopened": ("Mở lại", "Reopened"), "acknowledged": ("Có người nhận xử lý", "Someone took it"), "assigned": ("Đổi người xử lý", "Reassigned"),
    "resolved": ("Đã xử lý xong", "Resolved"), "auto_resolved": ("Tự đóng vì workload đã khỏe", "Closed automatically, the workload is healthy"),
    "escalated": ("Báo lên cấp trên", "Escalated"), "analysis_complete": ("AI phân tích xong", "AI analysis finished"),
    "analysis_failed": ("AI phân tích lỗi", "AI analysis failed"),
    "recovery_healthy": ("Sau thay đổi, workload khỏe", "The workload is healthy after the change"), "recovery_degraded": ("Sau thay đổi, workload chưa khỏe", "The workload is not healthy after the change"),
    "recovery_unknown": ("Sau thay đổi, chưa kết luận được", "The result of the change could not be confirmed"),
    "rolled_back": ("Đã tự hoàn tác thay đổi", "The change was undone automatically"), "rollback_failed": ("Tự hoàn tác không thành công", "The automatic undo did not succeed"),
}
OUTCOMES = {"healthy": ("khỏe", "healthy"), "degraded": ("chưa khỏe", "not healthy"), "unknown": ("chưa kết luận được", "could not be confirmed"),
            "succeeded": ("đã hoàn tác", "undone"), "failed": ("hoàn tác lỗi", "undo failed"), "refused": ("không hoàn tác vì tình trạng đã khác", "not undone, the situation had changed")}
STATES = {"observed": ("Còn thấy lỗi", "Still failing"), "not_observed": ("Không còn thấy lỗi", "No longer failing"), "unknown": ("Không đọc được trạng thái", "State could not be read")}


def block(value, empty="—"):
    # Indented code prevents untrusted text from becoming links, HTML or headings.
    return "\n".join("    " + line for line in scrub_text(str(value or "")).splitlines()) or "    " + empty


def code(value):
    return "`" + scrub_text(str(value)).replace("`", "'").replace("\n", " ")[:300] + "`"


def span(seconds, t):
    if seconds is None:
        return t("Chưa xác định", "Not determined")
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    parts = [(hours, "giờ", "h"), (minutes, "phút", "min"), (rest, "giây", "s")]
    return " ".join(f"{n} {t(vi, en)}" for n, vi, en in parts if n) or t("dưới 1 giây", "under 1 second")


def moment(value):
    return str(value or "—").replace("T", " ")[:19]


def build_postmortem(document, approvals, execution_store, language="vi"):
    def t(vi, en):
        return vi if language == "vi" else en

    row = history_view(document)
    took = lifecycle.durations(row)
    linked = [a for a in approvals if a.doc().get("binding", {}).get("incident_id") == row["id"]
              and a.doc()["binding"].get("cluster_id") == row["cluster_id"]
              and all(x.get("namespace") == row["namespace"] for x in a.doc()["actions"])]
    title = f"{row['workload']['kind']}/{row['workload']['name']}"
    lines = [t("# Báo cáo sau sự cố", "# Incident post-mortem"), "",
             t("Bản nháp dựng từ dữ liệu đã lưu. Nhóm xử lý cần kiểm tra và bổ sung các mục còn trống.",
               "A draft built from stored records. The team should review it and fill in the empty sections."), "",
             t("## Tóm tắt", "## Summary"), "",
             f"- Workload: {code(title)}, namespace {code(row['namespace'])}, {t('cụm', 'cluster')} {code(row['cluster_id'])}",
             f"- {t('Mức độ', 'Severity')}: {row.get('severity') or '—'}; {t('dấu hiệu', 'signals')}: {code(', '.join(row['signals']))}",
             f"- {t('Bắt đầu', 'Started')}: {moment(row['first_seen'])} UTC",
             f"- {t('Thời gian có người nhận', 'Time to acknowledge')}: {span(took['time_to_acknowledge_seconds'], t)}",
             f"- {t('Thời gian xử lý xong (MTTR)', 'Time to resolve (MTTR)')}: {span(took['time_to_resolve_seconds'], t)}",
             f"- {t('Người xử lý', 'Handled by')}: {code(row.get('assignee') or row.get('resolved_by') or '—')}",
             f"- {t('Mã sự cố', 'Incident id')}: {code(row['id'])}", "",
             t("## Ảnh hưởng", "## Impact"), "",
             t("_Điền: ai bị ảnh hưởng, trong bao lâu, mức nào._", "_Fill in: who was affected, for how long, how badly._"), "",
             t("## Nguyên nhân", "## Root cause"), ""]
    plan, findings = row.get("plan"), (row.get("diagnosis") or {}).get("findings") or []
    if plan and plan.get("rejected"):
        lines += [t("Kết luận của AI đã bị loại vì không có bằng chứng nào khớp dữ liệu thu được.", "The AI conclusion was dropped because none of its evidence matched the collected data."), ""]
    elif plan:
        confidence = plan.get("confidence")
        lines += [t("Kết luận của AI", "AI conclusion") + (f" ({round(confidence * 100)}%)" if isinstance(confidence, (int, float)) else "") + ":", "",
                  block(plan.get("root_cause")), "", block(plan.get("explanation")), ""]
    if findings:
        lines += [t("Bộ luật có sẵn nhận ra:", "The built-in rules recognised:"), ""]
        lines += [f"- **{f['title'][language]}.** {f['cause'][language]}" for f in findings[:3]] + [""]
    if not plan and not findings:
        lines += [t("Chưa có chẩn đoán. Đừng suy ra nguyên nhân chỉ từ một dấu hiệu lỗi.", "No diagnosis yet. Do not infer a cause from a single symptom."), ""]
    if row.get("resolution"):
        lines += [t("Cách khắc phục do người xử lý ghi:", "What fixed it, as recorded by the responder:"), "", block(row["resolution"]), ""]

    lines += [t("## Diễn biến (UTC)", "## Timeline (UTC)"), ""]
    entries = []
    for item in row["timeline"]:
        if item["kind"] == "observation_changed":
            entries.append((item["at"], t(*STATES.get(item.get("state"), STATES["unknown"]))))
        elif item["kind"] in EVENTS:
            entries.append((item["at"], t(*EVENTS[item["kind"]]) + (f" ({code(item['actor'])})" if item.get("actor") else "")))
    for note in row.get("notes") or []:
        entries.append((note["at"], f"{t('Ghi chú của', 'Note by')} {code(note['actor'])}: {code(note['text'])}"))
    lines += [f"- {moment(at)} — {text}" for at, text in sorted(entries)] + [""]
    if row["timeline_omitted"]:
        lines += [t(f"{row['timeline_omitted']} sự kiện ở giữa không được liệt kê.", f"{row['timeline_omitted']} intermediate events are not listed."), ""]

    lines += [t("## Thay đổi đã thực hiện qua AIOps", "## Changes made through AIOps"), ""]
    for approval in linked:
        execution = execution_store.get(approval.id) or {}
        for action in approval.doc()["actions"]:
            lines.append(f"- {code(action.get('type'))} {code(str(action.get('kind')) + '/' + str(action.get('name')))}: "
                         f"{t('phê duyệt', 'approval')} {approval.status}, {t('thực thi', 'execution')} {execution.get('state', t('chưa chạy', 'not run'))} ({code(approval.id)})")
        for key, label in (("recovery", t("phục hồi", "recovery")), ("rollback", t("hoàn tác", "rollback"))):
            found = execution.get(key)
            state = (found.get("verdict") or found.get("state")) if isinstance(found, dict) else None
            if state:
                why = f" ({code(found['reason'])})" if found.get("reason") else ""
                basis = t(", chỉ dựa trên trạng thái workload vì không có số đo", ", from the workload state only because no metrics are connected") if found.get("basis") == "workload" else ""
                lines.append(f"  - {label}: {t(*OUTCOMES.get(state, (state, state)))}{basis}{why}")
    if not linked:
        lines.append(t("Không có thay đổi nào gắn với sự cố này. Thay đổi làm bên ngoài AIOps sẽ không xuất hiện ở đây.",
                       "No change is linked to this incident. Changes made outside AIOps do not appear here."))
    prevention = (plan or {}).get("prevention") or []
    lines += ["", t("## Rút kinh nghiệm", "## Lessons"), "",
              f"- {t('Điều làm tốt', 'What went well')}: ", f"- {t('Điều cần cải thiện', 'What to improve')}: ", "",
              t("## Việc cần làm", "## Follow-up actions"), "",
              t("| Việc | Người phụ trách | Hạn |", "| Action | Owner | Due |"), "|---|---|---|", "|  |  |  |", ""]
    if prevention:
        lines += [t("AI gợi ý để phòng ngừa:", "Prevention suggested by AI:"), "", *[block("- " + str(p)) for p in prevention[:8]], ""]
    lines += [t("## Phạm vi của báo cáo", "## What this report covers"), "",
              t(f"Đối chiếu {len(approvals)} yêu cầu phê duyệt gần nhất. Không chứa log, cấu hình hay thông tin đăng nhập; xem bằng chứng trong AIOps.",
                f"Checked against the latest {len(approvals)} approval requests. It contains no logs, configuration or credentials; see the evidence in AIOps."),
              t("Tạo lúc", "Generated at") + f" {moment(datetime.now(timezone.utc).isoformat())} UTC.", ""]
    return "\n".join(lines)
