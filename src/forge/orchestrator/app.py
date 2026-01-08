from __future__ import annotations

from fastapi import FastAPI

from forge.config import get_settings
from forge.logging import configure_logging
from forge.orchestrator.routes import router


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(title="Forge Orchestrator", version="0.1.0")
    app.include_router(router, prefix="/api/v1")
    return app


app = create_app()
