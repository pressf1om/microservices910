import httpx
from fastapi import HTTPException
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor


class ServiceClient:
    def __init__(self, settings, transport=None, *, tracer_provider=None):
        self.settings = settings
        self.client = httpx.AsyncClient(
            transport=transport, timeout=settings.http_timeout,
            headers={"X-Internal-Key": settings.internal_api_key},
        )
        if tracer_provider is not None:
            HTTPXClientInstrumentor.instrument_client(self.client, tracer_provider=tracer_provider)

    async def request(self, service, method, path, **kwargs):
        try:
            response = await self.client.request(
                method, self.settings.url(service) + path, **kwargs
            )
        except httpx.HTTPError as exc:
            raise HTTPException(503, f"{service} unavailable") from exc
        if response.status_code >= 500:
            raise HTTPException(503, f"{service} unavailable")
        if response.is_error:
            raise HTTPException(response.status_code, response.json().get("detail", "Upstream error"))
        return response.json()

    async def close(self):
        await self.client.aclose()
