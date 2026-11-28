from services.dialogs.domain import MessageCreate, record_message


async def handle(event, state):
    payload = event.payload
    ticket = None
    if event.type in ("max.inbound", "ticket.closed"):
        ticket = await state.http.request("tickets", "GET", f"/tickets/{payload['ticket_id']}")
    async with state.db.transaction() as tx:
        if not await tx.claim(event):
            return
        if event.type == "max.inbound":
            data = MessageCreate(
                message_id=payload["message_id"],
                ticket_id=payload["ticket_id"], text=payload["text"], sender="client",
                attachment_ids=payload.get("attachment_ids", []),
                external_message_id=payload["external_message_id"],
            )
            await record_message(tx, data, ticket, dedup_key=f"max:{data.external_message_id}")
        elif event.type == "ticket.closed":
            data = MessageCreate(ticket_id=payload["ticket_id"], text=payload["text"], sender="system")
            await record_message(tx, data, ticket, dedup_key=f"close:{payload['ticket_id']}")
        elif event.type in ("max.delivered", "max.failed"):
            message = await tx.require("message", payload["message_id"], lock=True)
            if (payload.get("delivery_attempt", 1) == message["delivery_attempt"]
                    and not (message["delivery_status"] == "delivered" and event.type == "max.failed")):
                await tx.update("message", message["id"], {
                    "delivery_status": "delivered" if event.type == "max.delivered" else "failed",
                    "delivery_error": payload.get("error"),
                    "external_delivery_id": payload.get("external_delivery_id"),
                })
