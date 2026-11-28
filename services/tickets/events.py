from common.schemas import now
from services.tickets.domain import CLOSED


async def handle(event, state):
    async with state.db.transaction() as tx:
        if not await tx.claim(event):
            return
        ticket_id = event.payload["ticket_id"]
        ticket = await tx.require("ticket", ticket_id, lock=True)
        if event.type == "message.received":
            await tx.update("ticket", ticket_id, {"last_message_at": event.occurred_at})
        elif event.type == "shipment.sent" and ticket["status"] not in CLOSED:
            await tx.update("ticket", ticket_id, {
                "status": "Отправили", "tracking_number": event.payload["tracking_number"],
                "updated_at": now(),
            })
