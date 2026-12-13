"""FastAPI application setup, middleware, and router registration."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ticket_api.errors import register_exception_handlers
from ticket_api.routers import ai, auth, tasks

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers and not logging.getLogger().handlers:
    # Uvicorn's default logging config leaves the root logger without handlers,
    # so attach a local handler to make this module's INFO logs visible in the
    # server terminal without changing third-party/root logger configuration.
    logger.addHandler(logging.StreamHandler())
    logger.propagate = False

app = FastAPI(title="Ticket Management API", version="1.0.0")
register_exception_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static and more specific ticket routes are registered before the dynamic
# /tickets/{ticket_id} routes in the tasks router.
app.include_router(auth.router)
app.include_router(ai.router)
app.include_router(tasks.router)
