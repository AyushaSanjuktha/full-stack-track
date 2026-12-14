"""FastAPI application setup, middleware, and router registration."""

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from ticket_api.errors import register_exception_handlers
from ticket_api.observability import configure_structured_logging, configure_tracing
from ticket_api.routers import ai, auth, health, tasks

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers and not logging.getLogger().handlers:
    # Uvicorn's default logging config leaves the root logger without handlers,
    # so attach a local handler to make this module's INFO logs visible in the
    # server terminal without changing third-party/root logger configuration.
    logger.addHandler(logging.StreamHandler())
    logger.propagate = False

# Configure output and install the tracer provider before the app is
# instrumented so the request spans use the configured provider.
configure_structured_logging()
configure_tracing()

DEFAULT_CORS_ALLOW_ORIGINS = "http://localhost:5173"


def parse_cors_origins(value: str) -> list[str]:
    """Parse a comma-separated origin list, falling back to localhost:5173."""
    origins = [origin.strip() for origin in value.split(",") if origin.strip()]
    return origins or [DEFAULT_CORS_ALLOW_ORIGINS]


CORS_ALLOW_ORIGINS = parse_cors_origins(
    os.getenv("CORS_ALLOW_ORIGINS", DEFAULT_CORS_ALLOW_ORIGINS)
)

app = FastAPI(title="Ticket Management API", version="1.0.0")
register_exception_handlers(app)
if not getattr(app, "_is_instrumented_by_opentelemetry", False):
    FastAPIInstrumentor.instrument_app(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static and more specific ticket routes are registered before the dynamic
# /tickets/{ticket_id} routes in the tasks router.
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(ai.router)
app.include_router(tasks.router)
