"""FastAPI application entrypoint for AI Bug Triage Service."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.config import get_settings
from app.db.session import init_db
from app.logging_config import configure_logging

settings = get_settings()
configure_logging(settings.log_level)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure pgvector extension and tables exist when running outside init.sql."""
    if settings.app_env != "testing":
        try:
            await init_db()
        except Exception:
            # Allow app startup in environments where DB initializes slightly later
            pass
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Інтелектуальна система автоматизованого виявлення, векторної дедуплікації, "
        "LLM-класифікації та маршрутизації програмних помилок (Sentry → pgvector → OpenAI → Asana + Calamari)."
    ),
    lifespan=lifespan,
)
app.include_router(router)
