from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from common.schemas import Input
from services.clients.domain import ClientCreate, register


class RegistrationStep(Input):
    action: Literal["read", "begin", "consent", "phone", "name", "city", "serial"]
    value: str = Field(default="", max_length=255)
    update_id: str | None = Field(default=None, max_length=100)


async def advance(tx, max_id, data, resolved_model=None):
    key = f"{max_id}:{data.update_id}" if data.update_id else None
    if key:
        previous = await tx.list("registration_update", source_key=key)
        if previous:
            return {**previous[0]["result"], "duplicate": True}
    result = await advance_step(tx, max_id, data, resolved_model)
    if key and data.action != "read":
        await tx.create("registration_update", {"source_key": key, "result": result}, unique_key=key)
    return result


async def advance_step(tx, max_id, data, resolved_model=None):
    users = await tx.list("client", max_id=max_id)
    if users:
        return {"stage": "registered", "client_id": users[0]["id"]}
    drafts = await tx.list("registration", max_id=max_id)
    draft = drafts[0] if drafts else None
    if data.action == "read":
        return draft or {"stage": "none"}
    if data.action == "begin":
        payload = {"max_id": max_id, "stage": "consent", "consent": False}
        if draft:
            return await tx.update("registration", draft["id"], payload)
        return await tx.create("registration", payload, unique_key=str(max_id))
    if not draft or draft["stage"] != data.action:
        raise HTTPException(409, "Unexpected registration step")
    changes = {}
    if data.action == "consent":
        if data.value.casefold() not in ("согласен", "согласна", "да", "agree"):
            raise HTTPException(422, "Consent required")
        changes = {"consent": True, "stage": "phone"}
    elif data.action == "phone":
        try:
            phone = ClientCreate.phone_valid(data.value)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if await tx.list("client", phone=phone):
            raise HTTPException(409, "Phone already registered")
        changes = {"phone": phone, "stage": "name"}
    elif data.action in ("name", "city"):
        if not data.value:
            raise HTTPException(422, "Value required")
        changes = {data.action: data.value, "stage": "city" if data.action == "name" else "serial"}
    elif data.action == "serial":
        if not resolved_model:
            raise HTTPException(422, "Printer model required")
        client = await register(tx, ClientCreate(
            max_id=max_id, consent=True, phone=draft["phone"], name=draft["name"], city=draft["city"]
        ))
        await tx.update("client", client["id"], {
            "serial_number": resolved_model["serial_number"], "printer_model": resolved_model["model"],
        })
        changes = {"stage": "registered", "client_id": client["id"]}
    return await tx.update("registration", draft["id"], changes)
