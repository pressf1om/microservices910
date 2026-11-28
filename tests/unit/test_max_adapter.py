import httpx

from common.config import Settings
from services.max_gateway.adapter import MaxAdapter


async def test_live_adapter_uses_max_protocol_without_sending_a_real_message():
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/uploads":
            return httpx.Response(200, json={"url": "https://cdn.okcdn.ru/upload", "token": "file-token"})
        if request.url.host == "cdn.okcdn.ru":
            assert "Authorization" not in request.headers
            return httpx.Response(200, json={"token": "file-token"})
        assert request.headers["Authorization"] == "fake-token"
        return httpx.Response(200, json={"message": {"body": {"mid": "sent-1"}}})

    settings = Settings(_env_file=None, max_mode="live", max_token="fake-token")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = MaxAdapter(settings, client)
        attachment = await adapter.upload_file(b"abc", "file.txt", "text/plain")
        result = await adapter.send(42, "Ответ", attachments=[attachment])
    assert result["external_delivery_id"] == "sent-1"
    assert str(requests[-1].url).endswith("/messages?user_id=42")
