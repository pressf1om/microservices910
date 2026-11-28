from fastapi import HTTPException
from pydantic import Field

from common.schemas import Input, now


class ShipmentCreate(Input):
    ticket_id: str = Field(min_length=1)
    parts: list[str] = Field(min_length=1, max_length=100)
    cost: float = Field(default=0, ge=0)


class Dispatch(Input):
    tracking_number: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


async def create_shipment(tx, data, ticket):
    if not ticket["delivery_address"].strip():
        raise HTTPException(422, "Delivery address required in ticket")
    shipment = await tx.create("shipment", {
        **data.model_dump(), "address": ticket["delivery_address"],
        "contact_name": ticket["full_name"], "contact_phone": ticket["contact_phone"],
        "tracking_number": None, "status": "created", "created_at": now(),
    })
    await tx.emit("shipment.created", {"ticket_id": data.ticket_id, "shipment_id": shipment["id"]})
    return shipment


async def dispatch(tx, shipment_id, data):
    shipment = await tx.require("shipment", shipment_id, lock=True)
    if shipment["status"] == "sent":
        raise HTTPException(409, "Shipment already sent")
    await tx.create("tracking", {"shipment_id": shipment_id}, unique_key=data.tracking_number)
    result = await tx.update("shipment", shipment_id, {
        "tracking_number": data.tracking_number, "status": "sent", "sent_at": now(),
    })
    await tx.emit("shipment.sent", {
        "ticket_id": shipment["ticket_id"], "shipment_id": shipment_id,
        "tracking_number": data.tracking_number,
    })
    return result
