from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import Field, model_validator

from common.schemas import Input


class Incoming(Input):
    max_id: int = Field(gt=0)
    external_message_id: str = Field(min_length=1, max_length=100)
    text: str = Field(default="", max_length=10000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def has_content(self):
        if not self.text and not self.attachment_ids:
            raise ValueError("Message text or attachment required")
        return self


def message_id(external_id):
    return str(uuid5(NAMESPACE_URL, f"support:max:{external_id}"))


def parse_update(update):
    if update.get("update_type") != "message_created":
        return None
    message = update.get("message") or {}
    sender = message.get("sender") or {}
    body = message.get("body") or {}
    if not sender.get("user_id") or not body.get("mid"):
        raise HTTPException(422, "MAX sender and message ID required")
    return {
        "max_id": sender["user_id"], "external_message_id": str(body["mid"]),
        "text": (body.get("text") or "").strip(),
        "media": body.get("attachments") or [],
    }
