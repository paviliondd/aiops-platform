from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .audit import AuditService
from .auth import User, require_role, require_everything
from .deps import get_audit_service, get_llm_gateway
from .llm import LLMError, LLMGateway

router = APIRouter(prefix="/api/llm")


class CompleteBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=60000)
    system: str = Field(default="", max_length=4000)
    purpose: str = Field(default="playground", max_length=100)
    max_output_tokens: int | None = Field(default=None, ge=1, le=8000)


@router.get("/status")
def status(_: User = Depends(require_role("viewer")), gw: LLMGateway = Depends(get_llm_gateway)) -> dict:
    return gw.status()


@router.get("/usage")
def usage(
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_everything("approver")),
    gw: LLMGateway = Depends(get_llm_gateway),
) -> dict:
    return {"items": [r.to_dict() for r in gw.usage.recent(limit)]}


@router.post("/complete")
def complete(
    body: CompleteBody,
    user: User = Depends(require_role("operator")),
    gw: LLMGateway = Depends(get_llm_gateway),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    """Thu goi LLM qua gateway. Audit Log chi ghi metadata (KHONG ghi noi dung prompt)."""
    try:
        r = gw.complete(
            actor=user.username, prompt=body.prompt, system=body.system,
            purpose=body.purpose, max_output_tokens=body.max_output_tokens,
        )
    except LLMError as e:
        try:
            audit.record(user.username, "llm.failed", body.purpose, {"code": e.code})
        except Exception:
            pass
        raise HTTPException(e.http_status, detail={"code": e.code, "message": e.message, **e.extra})
    audit.record(
        user.username, "llm.complete", body.purpose,
        {"provider": r["provider"], "model": r["model"], "input_tokens": r["input_tokens"],
         "output_tokens": r["output_tokens"], "cost_usd": r["cost_usd"], "redactions": r["redactions"]},
    )
    return r
