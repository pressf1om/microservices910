from typing import Literal

from fastapi import HTTPException
from pydantic import Field, model_validator

from common.schemas import Input, new_id, now


class MessageCreate(Input):
    message_id: str = Field(default_factory=new_id)
    ticket_id: str = Field(min_length=1)
    text: str = Field(default="", max_length=10000)
    sender: Literal["client", "operator", "system"] = "operator"
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)
    reply_to_id: str | None = None
    external_message_id: str | None = None

    @model_validator(mode="after")
    def content_required(self):
        if not self.text and not self.attachment_ids:
            raise ValueError("Message text or attachment required")
        return self


async def record_message(tx, data, ticket, author_id=None, *, dedup_key=None):
    if dedup_key:
        existing = await tx.list("message", source_key=dedup_key)
        if existing:
            return existing[0]
    quote = None
    if data.reply_to_id:
        original = await tx.require("message", data.reply_to_id)
        if original["ticket_id"] != data.ticket_id:
            raise HTTPException(422, "Quote must belong to the same dialog")
        quote = {
            "message_id": original["id"], "text": original["text"],
            "external_message_id": original.get("external_message_id") or original.get("external_delivery_id"),
        }
    payload = data.model_dump()
    payload.update(
        created_at=now(), author_id=author_id, quote=quote,
        delivery_status="pending" if data.sender != "client" else None,
        source_key=dedup_key, delivery_attempt=1,
    )
    message = await tx.create("message", payload, unique_key=dedup_key, entity_id=data.message_id)
    if data.sender == "client":
        await tx.emit("message.received", {"ticket_id": data.ticket_id, "message_id": message["id"]})
    else:
        await emit_reply(tx, message, ticket)
    return message


async def emit_reply(tx, message, ticket):
    await tx.emit("reply.recorded", {
        "message_id": message["id"], "ticket_id": ticket["id"],
        "max_id": ticket["max_id"], "text": message["text"],
        "attachment_ids": message["attachment_ids"],
        "delivery_attempt": message["delivery_attempt"],
        "reply_external_message_id": (message.get("quote") or {}).get("external_message_id"),
    })
