"""dARK Core Resolver API entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import build_api_router
from app.config import get_settings
from app.crosswalks.render import Crosswalks
from app.dependencies import build_core_client, build_storage
from app.services.resolver_service import ResolverService


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = app.state.settings
    crosswalks = Crosswalks(settings.crosswalk_max_bytes, settings.crosswalk_concurrency)
    chain = build_core_client(settings)
    storage = build_storage(settings)
    try:
        app.state.resolver = ResolverService(
            chain, storage, crosswalks, settings.resolver_redirect_status,
            default_metadata_schema=settings.resolver_default_metadata_schema,
        )
        app.state.chain = chain
        app.state.storage = storage
        yield
    finally:
        storage.close()
        del app.state.resolver, app.state.chain, app.state.storage


def create_app() -> FastAPI:
    app = FastAPI(
        title="dARK Core Resolver API",
        description="Read-only ARK resolution backed by blockchain and shared metadata storage.",
        version="0.1.0", lifespan=lifespan,
    )
    app.state.settings = get_settings()
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "HEAD"])
    app.include_router(build_api_router(app.state.settings.resolver_default_metadata_schema), prefix="/api/v1")

    @app.get("/health/live", tags=["Health"])
    async def liveness_check():
        return {"status": "alive"}

    @app.get("/health", tags=["Health"])
    def health_check(request: Request):
        state = request.app.state
        result = {"status": "healthy", "storage_type": state.settings.metadata_storage_type}
        try:
            result["current_block"] = state.chain.get_block_number()
            result["blockchain_connected"] = True
        except Exception:
            result.update(status="degraded", blockchain_connected=False, blockchain_error="RPC unavailable")
        try:
            available = state.storage.health_check()
        except Exception:
            available = False
        result["metadata_storage"] = "healthy" if available else "unhealthy"
        if not available:
            result.update(status="degraded", metadata_storage_error="Storage unavailable")
        return result

    return app


app = create_app()


def run_server():
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.resolver_api_host, port=settings.resolver_api_port)
