from fastapi import APIRouter, Depends, HTTPException, Request

from common.contracts import CLOSED_STATUSES
from common.permissions import ticket_visible as visible
from common.schemas import now
from common.security import actor
from services.dialogs.domain import MessageCreate, emit_reply, record_message

router = APIRouter()


async def ticket_for(request, ticket_id, viewer):
    ticket = await request.app.state.http.request("tickets", "GET", f"/tickets/{ticket_id}")
    visible(ticket, viewer)
    return ticket


@router.post("/messages", status_code=201)
async def send(data: MessageCreate, request: Request, viewer=Depends(actor)):
    if data.sender != "operator" and viewer["role"] != "internal":
        raise HTTPException(403, "Only internal producers may send as client/system")
    ticket = await ticket_for(request, data.ticket_id, viewer)
    if data.sender == "operator":
        if ticket["status"] in CLOSED_STATUSES:
            raise HTTPException(409, "Cannot reply to a closed ticket")
    for file_id in data.attachment_ids:
        info = await request.app.state.http.request("attachments", "GET", f"/files/{file_id}/metadata")
        if info["ticket_id"] != data.ticket_id or info["message_id"] != data.message_id:
            raise HTTPException(422, "Attachment belongs to another ticket")
    async with request.app.state.db.transaction() as tx:
        key = f"max:{data.external_message_id}" if data.external_message_id else None
        return await record_message(tx, data, ticket, viewer["id"], dedup_key=key)


@router.get("/tickets/{ticket_id}/messages")
async def messages(ticket_id: str, request: Request, viewer=Depends(actor),
                   offset: int = 0, limit: int = 50):
    await ticket_for(request, ticket_id, viewer)
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid pagination")
    async with request.app.state.db.transaction() as tx:
        values = await tx.list("message", ticket_id=ticket_id)
    values.sort(key=lambda m: (m["created_at"], m["id"]))
    return {"messages": values[offset:offset + limit], "total": len(values)}


@router.post("/tickets/{ticket_id}/read")
async def mark_read(ticket_id: str, request: Request, viewer=Depends(actor)):
    ticket = await ticket_for(request, ticket_id, viewer)
    if viewer["role"] == "internal":
        raise HTTPException(403, "An employee must mark messages read")
    if ticket["assigned_to"] and ticket["assigned_to"] != viewer["id"]:
        raise HTTPException(403, "Only the assigned operator sees the unread badge")
    if not ticket["assigned_to"] and not viewer.get("is_primary_admin", False):
        raise HTTPException(403, "Unassigned tickets belong to the administrator")
    cursor_id = f"read:{ticket_id}:{viewer['id']}"
    async with request.app.state.db.transaction() as tx:
        data = {"ticket_id": ticket_id, "staff_id": viewer["id"], "last_read_at": now()}
        if await tx.get("read_cursor", cursor_id):
            return await tx.update("read_cursor", cursor_id, data)
        return await tx.create("read_cursor", data, entity_id=cursor_id)


@router.get("/tickets/{ticket_id}/unread")
async def unread(ticket_id: str, request: Request, viewer=Depends(actor)):
    ticket = await ticket_for(request, ticket_id, viewer)
    eligible = (ticket["assigned_to"] == viewer["id"] or
                (ticket["assigned_to"] is None and viewer.get("is_primary_admin", False)))
    if not eligible:
        return {"unread": 0}
    async with request.app.state.db.transaction() as tx:
        cursor = await tx.get("read_cursor", f"read:{ticket_id}:{viewer['id']}")
        values = await tx.list("message", ticket_id=ticket_id, sender="client")
    return {"unread": sum(m["created_at"] > (cursor["last_read_at"] if cursor else "") for m in values)}


@router.post("/messages/{message_id}/retry")
async def retry(message_id: str, request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        message = await tx.require("message", message_id)
    ticket = await ticket_for(request, message["ticket_id"], viewer)
    async with request.app.state.db.transaction() as tx:
        message = await tx.require("message", message_id, lock=True)
        if message["delivery_status"] != "failed":
            raise HTTPException(409, "Only failed deliveries may be retried")
        message = await tx.update("message", message_id, {
            "delivery_status": "pending", "delivery_attempt": message["delivery_attempt"] + 1,
            "delivery_error": None,
        })
        await emit_reply(tx, message, ticket)
        return message
