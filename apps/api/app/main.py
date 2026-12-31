import logging
import threading
from contextlib import asynccontextmanager

import psycopg
import redis
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from . import connections, db
from .access_log import install as install_access_log_redaction

install_access_log_redaction()
from .auth import _local_auth
from .config import settings
from .deps import get_audit_service, get_documents, get_status_store
from .routes_approvals import router as approvals_router
from .routes_audit import router as audit_router
from .routes_llm import router as llm_router
from .routes_secure import router as secure_router
from .routes_execution import router as execution_router
from .routes_explorer import router as explorer_router
from .routes_connections import router as connections_router
from .routes_coverage import router as coverage_router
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
from .routes_infra import router as infra_router
from .routes_ops import router as ops_router
from .routes_logs import router as logs_router
from .routes_memory import router as memory_router
from .routes_local_auth import router as local_auth_router
from .routes_people import router as people_router
from .intake import router as intake_router
from .routes_services import router as services_router
from .routes_story import router as story_router
from .routes_reliability import router as reliability_router
from .routes_response import router as response_router
from .routes_chat import router as chat_router
from .version import VERSION

log = logging.getLogger("aiops.api")


def prepare_database():
    db.ensure_schema(settings.database_url)
    if settings.auth_mode == "local":
        _local_auth().bootstrap(settings.local_admin_username, settings.local_admin_password)


def prepare_when_ready(stop, pause=3):
    """On a new install the API often starts before the database. Without a retry the first administrator would never exist."""
    while not stop.wait(pause):
        try: prepare_database()
        except Exception: continue
        log.warning("startup_database_ready")
        return


@asynccontextmanager
async def lifespan(_: FastAPI):
    stop = threading.Event()
    try:
        prepare_database()
    except Exception as error:
        log.warning("startup_database_unavailable type=%s", type(error).__name__)
        threading.Thread(target=prepare_when_ready, args=(stop,), daemon=True, name="prepare-database").start()
    connections.live.watch(get_documents, stop)
    if settings.execution_backend == "inline":
        from .executor import start
        from .routes_execution import get_execution_service
        start(get_execution_service, get_status_store(), stop)
    if settings.self_watch_enabled:
        from . import selfwatch
        from .notifications import get_notifier
        selfwatch.start(lambda: (get_status_store(), get_documents(), get_notifier(), get_audit_service()), stop)
    yield
    stop.set()


app = FastAPI(title="AIOps Platform API", version=VERSION, lifespan=lifespan)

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
app.include_router(logs_router)
app.include_router(story_router)
app.include_router(local_auth_router)
for extra in (intake_router, services_router, reliability_router, response_router, chat_router, memory_router, coverage_router, connections_router, people_router, infra_router):
    app.include_router(extra)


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
    checks = {"postgres": _check_postgres(), "opa": _check_opa()}
    if settings.redis_url:
        checks["redis"] = _check_redis()
    ok = all(checks.values())
    if not ok:
        response.status_code = 503
    return {"status": "ready" if ok else "degraded", "checks": checks}
