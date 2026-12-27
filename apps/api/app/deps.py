"""Cac dependency dung chung (singleton kho luu tru). Test thay the bang dependency_overrides."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from .approvals import ApprovalService, PostgresApprovalStore
from .audit import AuditService, PostgresAuditStore
from .config import settings
from .llm import LLMGateway, PostgresUsageStore
from .policy import PolicyClient


@lru_cache(maxsize=1)
def _audit_store() -> PostgresAuditStore:
    return PostgresAuditStore(settings.database_url)


@lru_cache(maxsize=1)
def _approval_store() -> PostgresApprovalStore:
    return PostgresApprovalStore(settings.database_url)


@lru_cache(maxsize=1)
def _policy_client() -> PolicyClient:
    return PolicyClient(settings.opa_url)


@lru_cache(maxsize=1)
def _llm_gateway() -> LLMGateway:
    return LLMGateway.from_settings(settings, PostgresUsageStore(settings.database_url))


def get_llm_gateway() -> LLMGateway:
    return _llm_gateway()


def get_audit_service() -> AuditService:
    return AuditService(_audit_store())


def get_policy_client() -> PolicyClient:
    return _policy_client()


def get_approval_service(
    audit: AuditService = Depends(get_audit_service),
    policy: PolicyClient = Depends(get_policy_client),
) -> ApprovalService:
    return ApprovalService(_approval_store(), audit, policy.evaluate)


@lru_cache(maxsize=1)
def _log_store():
    from .logscan import PostgresLogStore
    return PostgresLogStore(settings.database_url)


@lru_cache(maxsize=1)
def _status_store():
    from .collector_status import PostgresStatusStore
    return PostgresStatusStore(settings.database_url)


def get_log_store():
    return _log_store()


def get_status_store():
    return _status_store()


@lru_cache(maxsize=1)
def _documents():
    from .documents import PostgresDocuments
    return PostgresDocuments(settings.database_url)


@lru_cache(maxsize=1)
def _telemetry():
    from .telemetry import PostgresTelemetry
    return PostgresTelemetry(settings.database_url)


def get_documents():
    return _documents()


def get_telemetry():
    return _telemetry()
