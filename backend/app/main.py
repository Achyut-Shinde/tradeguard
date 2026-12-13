"""TradeGuard AI backend. Run from backend/:  uv run uvicorn app.main:app --reload   (docs at /docs)

/web/*  — the web app's API (what the browser uses, via the frontend's /api proxy)
other   — internal / integration API (screening, batch, exploration, reports)."""
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api import auth as auth_api
from app.api import chat, explore, screening, web
from app.core.auth import require_admin
from app.core.config import get_settings
from app.core.llm import llm_available
from app.core.neo4j import run_read
from app.core.security import SecurityHeaders, unhandled_error

settings = get_settings()
production = settings.app_env.lower() == "production"

app = FastAPI(title="TradeGuard AI", version="0.2.0",
              description="Supplier ownership screening (OFAC 50% rule) on a Neo4j knowledge graph. "
                          "Rules decide the verdict; the LLM explains; the officer makes the final call.",
              docs_url=None if production else "/docs", redoc_url=None,
              openapi_url=None if production else "/openapi.json")
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(SecurityHeaders)
app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in settings.frontend_origins.split(",") if o.strip()],
                   allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type", "Accept"],
                   allow_credentials=True)
app.add_exception_handler(Exception, unhandled_error)
app.include_router(auth_api.router)
app.include_router(web.router)                     # signed-in accounts only (see web.py)
admin_only = [Depends(require_admin)]              # internal / integration API
app.include_router(screening.router, dependencies=admin_only)
app.include_router(explore.router, dependencies=admin_only)
app.include_router(chat.router, dependencies=admin_only)


@app.get("/health", tags=["health"])
def health() -> dict:
    try:
        entities = run_read("MATCH (e:Entity) RETURN count(e) AS n")[0]["n"]
        neo4j = "ok"
    except Exception as exc:  # noqa: BLE001
        entities, neo4j = 0, f"down: {type(exc).__name__}"
    return {"neo4j": neo4j, "entities": entities, "llm": "ready" if llm_available() else "off (template findings)",
            "data_snapshot": settings.data_snapshot_date}
