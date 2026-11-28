import re

from fastapi import HTTPException
from pydantic import Field, field_validator

from common.schemas import Input, now


class ClientCreate(Input):
    max_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=255)
    phone: str
    city: str = Field(min_length=1, max_length=255)
    consent: bool

    @field_validator("phone")
    @classmethod
    def phone_valid(cls, value):
        phone = re.sub(r"[\s()+-]", "", value)
        if not phone.isascii() or not phone.isdigit() or not 10 <= len(phone) <= 15:
            raise ValueError("Phone must contain 10–15 digits")
        if len(phone) == 11 and phone.startswith("8"):
            phone = "7" + phone[1:]
        return "+" + phone


class ClientUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    city: str | None = Field(default=None, min_length=1, max_length=255)
    avatar_url: str | None = Field(default=None, max_length=1000)


async def register(tx, data):
    if not data.consent:
        raise HTTPException(400, "Personal data consent required")
    if await tx.list("client", max_id=data.max_id):
        raise HTTPException(409, "MAX identity already registered")
    user = await tx.create("client", {**data.model_dump(), "created_at": now()},
                           unique_key=data.phone)
    # Reserve the external identity in SQL, atomically with the client.
    await tx.create("max_identity", {"client_id": user["id"]}, unique_key=str(data.max_id))
    await tx.emit("client.registered", {"client_id": user["id"], "max_id": data.max_id})
    return user
