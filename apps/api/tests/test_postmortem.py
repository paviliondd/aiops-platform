import json
import pytest
from fastapi.testclient import TestClient
from app import main
from app.postmortem import build_postmortem
from app.routes_clusters import get_registry, get_incident_store
from app.routes_execution import get_execution_service
from app.clusters import Registry
from .test_clusters import incident_store, config
from .test_incident_history import document
from .test_execution import svc, execution_store, ACTION, OP, AP
from .helpers import bearer, make_token


def test_export_does_not_invent_recovery_or_expose_evidence(svc):
    row = document('incident')
    row['evidence']['secret'] = 'NEVER_EXPORT_RAW_EVIDENCE'
    row['plan'] = {'root_cause':'<script>evil()</script>\n![beacon](https://example.invalid)', 'explanation':'password=abcdef123', 'confidence':0.3}
    text = build_postmortem(row, [], svc.store)
    assert 'NEVER_EXPORT_RAW_EVIDENCE' not in text and 'abcdef123' not in text
    assert all(line.startswith('    ') for line in text.splitlines() if '<script>' in line or '![beacon]' in line)
    assert 'Chưa xác định' in text and 'MTTR' in text
    assert 'Không có thay đổi nào gắn với sự cố này' in text


def test_report_is_readable_in_both_languages_and_keeps_hostile_text_inert(svc):
    row = document('incident')
    row.update(first_seen='2026-12-01T10:00:00+00:00', opened_at='2026-12-01T10:00:00+00:00', acknowledged_at='2026-12-01T10:02:05+00:00',
               resolved_at='2026-12-01T10:30:00+00:00', status='resolved', assignee='lan',
               notes=[{'at': '2026-12-01T10:05:00+00:00', 'actor': 'lan', 'text': 'checked `x`\n# Not a heading'}],
               diagnosis={'findings': [{'title': {'vi': 'Hết bộ nhớ', 'en': 'Out of memory'}, 'cause': {'vi': 'Vượt giới hạn.', 'en': 'Over the limit.'}}]})
    vi, en = build_postmortem(row, [], svc.store), build_postmortem(row, [], svc.store, 'en')
    assert '30 phút' in vi and '2 phút 5 giây' in vi and 'Hết bộ nhớ' in vi
    assert '30 min' in en and 'Out of memory' in en and 'Hết bộ nhớ' not in en
    assert '{' not in en and '\n# Not a heading' not in en


def test_export_only_correlated_scope_and_safe_execution_summary(svc):
    a = svc.propose('local', ACTION, OP, incident_id='incident')
    svc.approvals.approve(a.id, user=AP.username, role=AP.role)
    svc.execute(a.id, a.action_hash, AP)
    row = svc.store.get(a.id); row['result']['stdout'] = 'PRIVATE_DIAGNOSTIC'; svc.store.save(a.id,row)
    text = build_postmortem(document('incident'), svc.approvals.store.list(200), svc.store)
    assert a.id in text and 'succeeded' in text and 'PRIVATE_DIAGNOSTIC' not in text
    assert a.id not in build_postmortem(document('other'), svc.approvals.store.list(200), svc.store)
    assert a.id not in build_postmortem(document('incident',namespace='private'), svc.approvals.store.list(200), svc.store)


def test_postmortem_route_authorizes_namespace_and_records_audit(svc,incident_store):
    main.app.dependency_overrides[get_registry] = lambda: svc.registry
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    main.app.dependency_overrides[get_execution_service] = lambda: svc
    incident_store.upsert(document('allowed')); incident_store.upsert(document('hidden',namespace='private'))
    client = TestClient(main.app)
    headers = bearer(make_token(['viewer'], username='ap', sub='ap-sub'))
    assert client.get('/api/incidents/allowed/postmortem').status_code == 401
    response = client.get('/api/incidents/allowed/postmortem',headers=headers)
    assert response.status_code == 200 and response.json()['draft']
    assert '# Báo cáo sau sự cố' in response.json()['markdown']
    assert client.get('/api/incidents/hidden/postmortem',headers=headers).status_code == 403
    outsider = bearer(make_token(['viewer'],username='outsider'))
    assert client.get('/api/incidents/allowed/postmortem',headers=outsider).status_code == 403


def test_proposal_incident_link_requires_same_authorized_scope(svc,incident_store):
    main.app.dependency_overrides[get_registry] = lambda: svc.registry
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    main.app.dependency_overrides[get_execution_service] = lambda: svc
    incident_store.upsert(document('allowed'));incident_store.upsert(document('hidden',namespace='private'))
    client=TestClient(main.app);headers=bearer(make_token(['operator'],username='op',sub='op-sub'))
    path='/api/clusters/local/proposals'
    assert client.post(path,headers=headers,json={'action':ACTION,'incident_id':'hidden'}).status_code==403
    assert client.post(path,headers=headers,json={'action':{**ACTION,'namespace':'private'},'incident_id':'allowed'}).status_code==409
    assert client.post(path,headers=headers,json={'action':ACTION,'incident_id':'missing'}).status_code==404
    response=client.post(path,headers=headers,json={'action':ACTION,'incident_id':'allowed'})
    assert response.status_code==201 and response.json()['binding']['incident_id']=='allowed'


@pytest.mark.parametrize(("owner", "gitops", "expected"), [
    ({"status": "available", "workload": {"kind": "Deployment", "name": "web", "uid": "uid-web"}}, [], None),
    ({"status": "available", "workload": {"kind": "Deployment", "name": "web", "uid": "old-uid"}}, [], "incident_workload_changed"),
    ({"status": "available", "workload": {"kind": "Deployment", "name": "other", "uid": "uid-web"}}, [], "incident_workload_changed"),
    ({"status": "unavailable"}, [], "incident_owner_unresolved"),
    ({"status": "available", "workload": {"kind": "Deployment", "name": "web", "uid": "uid-web"}}, ["Flux"], "gitops_requires_pr"),
])
def test_hotfix_proposal_matches_incident_owner(svc, incident_store, owner, gitops, expected):
    main.app.dependency_overrides[get_registry] = lambda: svc.registry
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    main.app.dependency_overrides[get_execution_service] = lambda: svc
    row = document("linked")
    row["evidence"].update(owner=owner, gitops=gitops)
    incident_store.upsert(row)
    headers = bearer(make_token(["operator"], username="op", sub="op-sub"))
    response = TestClient(main.app).post(
        "/api/clusters/local/proposals", headers=headers,
        json={"action": ACTION, "incident_id": "linked"},
    )
    if expected is None:
        assert response.status_code == 201
        assert response.json()["binding"]["target"]["uid"] == "uid-web"
    else:
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == expected
        assert svc.approvals.store.list(200) == []
