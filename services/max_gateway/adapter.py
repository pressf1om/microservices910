import logging
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)


class MaxAdapter:
    """Text and binary-file adapter; mock mode never calls MAX."""

    def __init__(self, settings, client=None):
        self.settings = settings
        self.client = client or httpx.AsyncClient(timeout=30)

    async def send(self, max_id, text, *, attachments=None, delivery_id="reply", reply_to_mid=None):
        if self.settings.max_mode == "mock":
            log.info("MOCK MAX delivery %s", delivery_id)
            return {"external_delivery_id": f"mock:{delivery_id}", "mode": "mock"}
        if not self.settings.max_token:
            raise RuntimeError("MAX_TOKEN is required in live mode")
        body = {"text": text, "attachments": attachments or []}
        if reply_to_mid:
            body["link"] = {"type": "reply", "mid": reply_to_mid}
        response = await self.client.post(
            self.settings.max_api_url + "/messages",
            headers={"Authorization": self.settings.max_token},
            params={"user_id": max_id},
            json=body,
        )
        response.raise_for_status()
        result = response.json()
        return {"external_delivery_id": result.get("message", {}).get("body", {}).get("mid"),
                "mode": "live"}

    async def upload_file(self, content, filename, content_type):
        response = await self.client.post(
            self.settings.max_api_url + "/uploads", params={"type": "file"},
            headers={"Authorization": self.settings.max_token},
        )
        response.raise_for_status()
        endpoint = response.json()
        url = endpoint["url"]
        if urlparse(url).scheme != "https":
            raise ValueError("MAX upload endpoint must use HTTPS")
        # CDN requests use their signed URL, without forwarding the bot token.
        uploaded = await self.client.post(
            url, files={"data": (filename, content, content_type)}
        )
        uploaded.raise_for_status()
        payload = uploaded.json() if uploaded.content else {}
        if "token" not in payload and endpoint.get("token"):
            payload["token"] = endpoint["token"]
        if not payload.get("token"):
            raise ValueError("MAX upload returned no token")
        return {"type": "file", "payload": payload}

    async def download_media(self, url):
        host = (urlparse(url).hostname or "").lower()
        if urlparse(url).scheme != "https" or not any(
            host == domain or host.endswith("." + domain)
            for domain in ("max.ru", "oneme.ru", "okcdn.ru", "ok.ru")
        ):
            raise ValueError("Unsupported MAX media host")
        chunks, size = [], 0
        async with self.client.stream("GET", url, follow_redirects=False) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > 10 * 1024 * 1024:
                    raise ValueError("MAX attachment exceeds 10 MiB")
                chunks.append(chunk)
        return b"".join(chunks)

    async def close(self):
        await self.client.aclose()
