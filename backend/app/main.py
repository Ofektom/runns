"""Runns API application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.admin.agents_router import router as admin_agents_router
from app.admin.ai_usage_router import router as admin_ai_usage_router
from app.admin.chats_router import router as admin_chats_router
from app.admin.disputes_router import router as admin_disputes_router
from app.admin.finance_router import router as admin_finance_router
from app.admin.live_router import router as admin_live_router
from app.admin.markets_router import router as admin_markets_router
from app.admin.places_router import router as admin_places_router
from app.admin.router import router as admin_users_router
from app.admin.settings_router import router as admin_settings_router
from app.agents.home_router import router as agent_home_router
from app.agents.orders_router import router as agent_orders_router
from app.agents.router import router as agent_router
from app.auth.router import me_router
from app.auth.router import router as auth_router
from app.catalog.router import router as catalog_router
from app.channels.whatsapp.webhook import router as whatsapp_router
from app.conversation.router import router as conversations_router
from app.core.config import Settings, get_settings
from app.core.db import dispose_engine, get_engine
from app.core.errors import install_error_handlers
from app.core.health import router as health_router
from app.core.http import RequestIdMiddleware
from app.core.logging import configure_logging
from app.disputes.router import router as disputes_router
from app.jobs.runner import InProcessWorker
from app.orders.live_router import router as orders_live_router
from app.orders.router import router as orders_router
from app.parsing.router import router as parsing_router
from app.payments.webhook import router as paystack_router
from app.public.router import router as public_router

log = structlog.get_logger(__name__)


def _register_agent_channel(settings: Settings) -> None:
    """WhatsApp agent mode (4B Part D) reaches agents through the WhatsApp adapter."""
    from app.channels.agents import use_agent_channel
    from app.channels.whatsapp.outbox import WhatsAppAdapter

    use_agent_channel(WhatsAppAdapter(settings))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.check_production_secrets()
    configure_logging(settings.log_level, json=settings.app_env != "dev")
    _register_agent_channel(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        get_engine()
        worker = InProcessWorker(settings) if settings.jobs_mode == "inprocess" else None
        if worker is not None:
            await worker.start()
        app.state.worker = worker
        from app.ops import procstats

        log.info(
            "api_started",
            version=settings.git_sha,
            env=settings.app_env,
            jobs_mode=settings.jobs_mode,
            **procstats.snapshot(),
        )
        try:
            yield
        finally:
            if worker is not None:
                await worker.stop()
            await dispose_engine()
            log.info("api_stopped")

    app = FastAPI(
        title="Runns API",
        version=settings.git_sha,
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production_like else None,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_allowed_origin_regex,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(me_router)
    app.include_router(admin_users_router)
    app.include_router(admin_markets_router)
    app.include_router(admin_chats_router)
    app.include_router(catalog_router)
    app.include_router(conversations_router)
    app.include_router(whatsapp_router)
    app.include_router(paystack_router)
    app.include_router(admin_finance_router)
    app.include_router(admin_ai_usage_router)
    app.include_router(admin_places_router)
    app.include_router(admin_settings_router)
    app.include_router(public_router)
    app.include_router(parsing_router)
    app.include_router(orders_router)
    app.include_router(orders_live_router)
    app.include_router(agent_router)
    app.include_router(agent_orders_router)
    app.include_router(agent_home_router)
    app.include_router(admin_agents_router)
    app.include_router(admin_live_router)
    app.include_router(admin_disputes_router)
    app.include_router(disputes_router)
    return app
