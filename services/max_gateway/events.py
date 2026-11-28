import httpx
from fastapi import HTTPException

from common.schemas import Event


async def handle(event, state):
    if event.type != "reply.recorded":
        return
    data = event.payload
    receipt = {k: data[k] for k in ("message_id", "ticket_id", "delivery_attempt")}
    try:
        attachments = []
        if state.settings.max_mode == "live":
            for file_id in data["attachment_ids"]:
                meta = await state.http.request("attachments", "GET", f"/files/{file_id}/metadata")
                response = await state.http.client.get(
                    state.settings.attachments_url + f"/files/{file_id}/content"
                )
                response.raise_for_status()
                attachments.append(await state.max_adapter.upload_file(
                    response.content, meta["filename"], meta["content_type"]
                ))
        result = await state.max_adapter.send(
            data["max_id"], data["text"], attachments=attachments,
            delivery_id=f"{data['message_id']}:{data['delivery_attempt']}",
            reply_to_mid=data.get("reply_external_message_id"),
        )
        receipt.update(result)
    except (httpx.HTTPError, HTTPException, ValueError, RuntimeError, KeyError) as exc:
        receipt["error"] = type(exc).__name__
        receipt_type = "max.failed"
    else:
        receipt_type = "max.delivered"
    await state.broker.publish(Event(type=receipt_type, producer="max_gateway", payload=receipt))
