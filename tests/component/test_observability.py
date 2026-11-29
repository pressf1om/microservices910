import httpx
from asgi_lifespan import LifespanManager

from common.app import create_app
from common.config import Settings


async def test_metrics_record_route_templates_and_actual_http_status(tmp_path):
    settings = Settings(
        service_name="tickets",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tickets.db'}",
        broker_enabled=False,
        observability_enabled=True,
    )
    app = create_app(settings)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            missing_id = "missing-test-ticket"
            response = await client.get(f"/tickets/{missing_id}", headers={"X-Internal-Key": settings.internal_api_key})
            assert response.status_code == 404
            assert (await client.get("/health")).status_code == 200
            await client.get("/metrics")
            metrics = await client.get("/metrics")
            assert metrics.status_code == 200
            assert metrics.headers["content-type"].startswith("application/openmetrics-text;")
            assert (
                'service_http_request_duration_seconds_count'
                '{method="GET",route="/tickets/{ticket_id}",service="tickets",status="404"} 1.0'
            ) in metrics.text
            assert 'route="/health",service="tickets",status="200"' in metrics.text
            assert missing_id not in metrics.text
            assert 'route="/metrics"' not in metrics.text
            assert metrics.text.endswith("# EOF\n")
