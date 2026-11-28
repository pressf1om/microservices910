from contextlib import AsyncExitStack
from importlib import import_module
from urllib.parse import urlparse

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from common.app import create_app
from common.broker import SUBSCRIPTIONS
from common.config import SERVICE_NAMES, Settings
from common.database import Outbox
from common.schemas import Event

KEY = "test-internal-key-with-sufficient-length"
PASSWORD = "StudyPassword123!"


class ClusterTransport(httpx.AsyncBaseTransport):
    def __init__(self, apps):
        self.apps = apps

    async def handle_async_request(self, request):
        host = urlparse(str(request.url)).hostname
        if host not in self.apps:
            raise httpx.ConnectError(f"Unknown test service: {host}", request=request)
        return await httpx.ASGITransport(app=self.apps[host]).handle_async_request(request)


class FakeBroker:
    ready = True

    def __init__(self, cluster):
        self.cluster = cluster

    async def publish(self, event):
        self.cluster.events.append(event)


class Cluster:
    def __init__(self):
        self.apps = {}
        self.events = []
        self.transport = ClusterTransport(self.apps)
        self.http = httpx.AsyncClient(transport=self.transport, headers={"X-Internal-Key": KEY})

    async def request(self, service, method, path, **kwargs):
        return await self.http.request(method, f"http://{service}{path}", **kwargs)

    async def deliver(self, event):
        for service, topics in SUBSCRIPTIONS.items():
            if event.type in topics:
                await import_module(f"services.{service}.events").handle(event, self.apps[service].state)

    async def pump(self):
        """In-process delivery, with the real domain handlers and SQL inbox/outbox."""
        for _ in range(20):
            batch, self.events = self.events, []
            for app in self.apps.values():
                if app.state.db is None:
                    continue
                async with app.state.db.sessions.begin() as session:
                    rows = (await session.scalars(
                        select(Outbox).where(Outbox.published.is_(False))
                    )).all()
                    batch.extend(Event.model_validate(row.event) for row in rows)
                    for row in rows:
                        row.published = True
            if not batch:
                return
            for event in batch:
                await self.deliver(event)
        raise AssertionError("Event cycle did not settle")

    async def client(self, max_id=10001, phone="+79990000001"):
        response = await self.request("clients", "POST", "/clients", json={
            "max_id": max_id, "phone": phone, "name": "Матвей", "city": "Москва", "consent": True,
        })
        assert response.status_code == 201, response.text
        return response.json()

    async def ticket(self, **fields):
        client = await self.client()
        response = await self.request("tickets", "POST", "/tickets",
                                      json={"client_id": client["id"], **fields})
        assert response.status_code == 201, response.text
        return response.json()

    async def operator(self, email="operator@example.test"):
        response = await self.request("staff", "POST", "/staff", json={
            "email": email, "password": PASSWORD, "first_name": "Матвей", "role": "support_agent",
        })
        assert response.status_code == 201, response.text
        user = response.json()
        login = await self.request("staff", "POST", "/auth/login",
                                  json={"email": email, "password": PASSWORD})
        assert login.status_code == 200, login.text
        return user, login.json()["access_token"]


@pytest.fixture
async def cluster(tmp_path):
    cluster = Cluster()
    async with AsyncExitStack() as stack:
        for service in SERVICE_NAMES:
            settings = Settings(
                _env_file=None, service_name=service, broker_enabled=False,
                database_url=f"sqlite+aiosqlite:///{tmp_path / (service + '.db')}",
                data_dir=tmp_path / service, internal_api_key=KEY,
                jwt_secret="test-jwt-secret-with-at-least-32-characters",
                bootstrap_admin_password="", max_mode="mock",
                **{f"{name}_url": f"http://{name}" for name in
                   ("clients", "staff", "tickets", "dialogs", "equipment", "attachments")},
            )
            app = create_app(settings, transport=cluster.transport)
            cluster.apps[service] = app
            await stack.enter_async_context(LifespanManager(app))
            app.state.broker = FakeBroker(cluster)
        yield cluster
        await cluster.http.aclose()
