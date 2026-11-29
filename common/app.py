import asyncio
import importlib
import json
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from common.broker import Broker, outbox_loop
from common.config import SERVICE_NAMES, Settings
from common.database import Database
from common.http import ServiceClient
from common.observability import HttpMetrics, make_tracer_provider

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


class DisabledBroker:
    ready = False

    async def publish(self, event):
        raise HTTPException(503, "RabbitMQ disabled; event was not accepted")


def create_app(settings: Settings, *, transport=None):
    if settings.service_name not in SERVICE_NAMES:
        raise ValueError("Unknown service name")
    api = importlib.import_module(f"services.{settings.service_name}.api")
    tracer_provider = make_tracer_provider(settings)

    @asynccontextmanager
    async def lifespan(app):
        state = app.state
        state.settings = settings
        state.db = None
        state.http = ServiceClient(settings, transport, tracer_provider=tracer_provider)
        state.broker = DisabledBroker()
        state.max_adapter = None
        task = None
        try:
            if settings.service_name != "max_gateway":
                state.db = Database(settings.database_url, settings.service_name)
                await state.db.initialize()
                await seed(state)
            else:
                from services.max_gateway.adapter import MaxAdapter
                if settings.max_mode not in ("mock", "live"):
                    raise ValueError("MAX_MODE must be mock or live")
                state.max_adapter = MaxAdapter(settings)
            if settings.broker_enabled:
                async def handler(event):
                    module = importlib.import_module(f"services.{settings.service_name}.events")
                    await module.handle(event, state)
                state.broker = Broker(settings, handler)
                await state.broker.start()
                if state.db:
                    task = asyncio.create_task(outbox_loop(state.db, state.broker))
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            if isinstance(state.broker, Broker):
                await state.broker.close()
            if state.max_adapter:
                await state.max_adapter.close()
            await state.http.close()
            if state.db:
                await state.db.close()
            if tracer_provider is not None:
                await asyncio.to_thread(tracer_provider.shutdown)

    app = FastAPI(title=f"Service desk — {settings.service_name}", version="1.0.0", lifespan=lifespan)
    app.include_router(api.router)
    if settings.observability_enabled:
        metrics = HttpMetrics(settings.service_name)
        app.add_middleware(metrics.middleware)
        app.add_api_route("/metrics", metrics.scrape, methods=["GET"], include_in_schema=False)
    if tracer_provider is not None:
        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=tracer_provider,
            excluded_urls=r"/(?:health|metrics)(?:\?.*)?$", exclude_spans=["receive", "send"],
        )

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": "Duplicate identifier or unique value"})

    @app.get("/health", tags=["technical"])
    async def health():
        if app.state.db:
            async with app.state.db.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        if settings.broker_enabled and not app.state.broker.ready:
            raise HTTPException(503, "RabbitMQ not ready")
        return {"service": settings.service_name, "status": "ok",
                "broker": "connected" if settings.broker_enabled else "disabled"}

    return app


async def seed(state):
    name = state.settings.service_name
    async with state.db.transaction() as tx:
        if name == "equipment" and not await tx.list("model"):
            seed_path = Path(__file__).parents[1] / "services/equipment/seed.json"
            for item in json.loads(seed_path.read_text(encoding="utf-8")):
                await tx.create("model", item, unique_key=item["prefix"])
        if name == "staff" and state.settings.bootstrap_admin_password:
            from services.staff.domain import StaffCreate, register
            if not await tx.list("staff", email=state.settings.bootstrap_admin_email.lower()):
                user = await register(tx, StaffCreate(
                    email=state.settings.bootstrap_admin_email,
                    password=state.settings.bootstrap_admin_password,
                    first_name="Администратор", role="admin",
                ))
                await tx.update("staff", user["id"], {"is_primary_admin": True})
