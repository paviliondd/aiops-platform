from aiops_scrubber import scrub
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .auth import User, require_role

router = APIRouter(prefix="/api/tools")


class ScrubBody(BaseModel):
    text: str = Field(max_length=20000)


@router.post("/scrub")
def scrub_text(body: ScrubBody, _: User = Depends(require_role("viewer"))) -> dict:
    """Thu bo loc bi mat: tra ve van ban da che va thong ke loai bi mat bi phat hien."""
    r = scrub(body.text)
    return {"text": r.text, "findings": r.findings}
