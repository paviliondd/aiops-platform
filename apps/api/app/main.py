from contextlib import asynccontextmanager

import psycopg
import redis
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .access_log import install as install_access_log_redaction

install_access_log_redaction()
from .config import settings
from .routes_approvals import router as approvals_router
from .routes_audit import router as audit_router
from .routes_llm import router as llm_router
from .routes_secure import router as secure_router
from .routes_execution import router as execution_router
from .routes_explorer import router as explorer_router
from .routes_clusters import router as clusters_router
from .routes_tools import router as tools_router
from .routes_postmortem import router as postmortem_router
from .routes_integrations import router as integrations_router
from .routes_gitops import router as gitops_router
from .routes_runbooks import router as runbooks_router
from .routes_aws_costs import router as aws_costs_router
from .routes_decisions import router as decisions_router
from .routes_finops import router as finops_router
from .routes_iac import router as iac_router
from .routes_iac_cloud import router as iac_cloud_router
from .routes_ops import router as ops_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Tao bang khi khoi dong; neu DB chua san sang thi de lan dung dau tien tu tao (khong lam sap API)
    try:
        db.ensure_schema(settings.database_url)
    except Exception:
        pass
    yield


app = FastAPI(title="AIOps Platform API", version="0.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(secure_router)
app.include_router(audit_router)
app.include_router(approvals_router)
app.include_router(tools_router)
app.include_router(llm_router)
app.include_router(clusters_router)
app.include_router(explorer_router)
app.include_router(execution_router)
app.include_router(postmortem_router)
app.include_router(integrations_router)
app.include_router(gitops_router)
app.include_router(runbooks_router)
app.include_router(aws_costs_router)
app.include_router(decisions_router)
app.include_router(finops_router)
app.include_router(iac_router)
app.include_router(iac_cloud_router)
app.include_router(ops_router)


@app.get("/health")
def health() -> dict:
    """Liveness: tien trinh API con song."""
    return {"status": "ok"}


def _check_postgres() -> bool:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


def _check_redis() -> bool:
    try:
        return bool(redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping())
    except Exception:
        return False


def _check_opa() -> bool:
    try:
        import httpx

        return httpx.get(f"{settings.opa_url}/health", timeout=2).status_code == 200
    except Exception:
        return False


@app.get("/ready")
def ready(response: Response) -> dict:
    """Readiness: cac phu thuoc (Postgres, Redis, OPA) san sang."""
    checks = {"postgres": _check_postgres(), "redis": _check_redis(), "opa": _check_opa()}
    ok = all(checks.values())
    if not ok:
        response.status_code = 503
    return {"status": "ready" if ok else "degraded", "checks": checks}
