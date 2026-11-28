from datetime import date
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from common.schemas import Input, now

STATUSES = (
    "Первичный контакт", "Оффлайн ремонт", "Платные обращения",
    "Проверка серийного номера", "В работе ожидаю ответа", "В работе не гарантия",
    "Ожидают запчасти", "Ждем адрес", "Ждут отправления", "Отправили",
    "Завершенные", "Закрытые", "Успешно реализовано", "Закрыто и не реализовано",
)
CLOSED = set(STATUSES[-4:])


class TicketFields(Input):
    reason: str = Field(default="", max_length=5000)
    full_name: str = Field(default="", max_length=255)
    contact_phone: str = Field(default="", max_length=32)
    delivery_address: str = Field(default="", max_length=1000)
    serial_number: str = Field(default="", max_length=30)
    warranty_case: bool | None = None
    purchased_from: str = Field(default="", max_length=255)
    sku: str = Field(default="", max_length=255)
    sku_remark: str = Field(default="", max_length=1000)
    delivery_cost: float = Field(default=0, ge=0)
    solution_description: str = Field(default="", max_length=5000)
    amo_link: str = Field(default="", max_length=1000)
    service_type: Literal["repair", "replacement"] | None = None
    first_contact_date: date | None = None
    replenishment_requirement: Literal["Yes", "No"] = "No"
    service_solution: str = Field(default="", max_length=255)
    warranty_status: Literal["Warranty", "Non-Warranty"] | None = None
    issue_type_l1: str = Field(default="", max_length=255)
    issue_type_l2: str = Field(default="", max_length=255)
    issue_type_l3: str = Field(default="", max_length=255)
    used_quantity: int = Field(default=0, ge=0)
    replacement_quantity: int = Field(default=0, ge=0)
    replenishment_quantity: int = Field(default=0, ge=0)
    purchase_order: str = Field(default="", max_length=255)
    additional_serial_number: str = Field(default="", max_length=30)
    product_type: str = Field(default="", max_length=255)
    parts: list[str] = Field(default_factory=list, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=30)


class TicketCreate(TicketFields):
    client_id: str = Field(min_length=1)
    source_key: str | None = Field(default=None, max_length=200)


class TicketUpdate(TicketFields):
    status: str | None = None
    assigned_to: str | None = None


def visible(ticket, viewer):
    if viewer["role"] == "support_agent" and ticket.get("assigned_to") != viewer["id"]:
        raise HTTPException(403, "Ticket assigned to another operator")


async def open_ticket(tx, data, client, printer=None):
    if data.source_key:
        previous = await tx.list("source_ticket", source_key=data.source_key)
        if previous:
            return await tx.require("ticket", previous[0]["ticket_id"])
    reservation = await tx.list("open_ticket", client_id=data.client_id)
    if reservation:
        ticket = await tx.require("ticket", reservation[0]["ticket_id"])
        if data.source_key:
            await tx.create("source_ticket", {"source_key": data.source_key, "ticket_id": ticket["id"]},
                            unique_key=data.source_key)
        return ticket
    payload = data.model_dump(mode="json", exclude={"source_key"})
    payload.update(
        channel="max", max_id=client["max_id"], status=STATUSES[0],
        assigned_to=None, printer_model=printer["model"] if printer else None,
        created_at=now(), updated_at=now(), last_message_at=None, tracking_number=None,
    )
    payload["full_name"] = payload["full_name"] or client["name"]
    payload["contact_phone"] = payload["contact_phone"] or client["phone"]
    ticket = await tx.create("ticket", payload)
    await tx.create("open_ticket", {"client_id": data.client_id, "ticket_id": ticket["id"]},
                    unique_key=data.client_id)
    await tx.emit("ticket.opened", {"ticket_id": ticket["id"], "client_id": data.client_id})
    if data.source_key:
        await tx.create("source_ticket", {"source_key": data.source_key, "ticket_id": ticket["id"]},
                        unique_key=data.source_key)
    return ticket


async def change_ticket(tx, ticket_id, changes):
    ticket = await tx.require("ticket", ticket_id, lock=True)
    if ticket["status"] in CLOSED:
        raise HTTPException(409, "Closed ticket cannot be changed; open a new ticket")
    status = changes.get("status", ticket["status"])
    if status not in STATUSES:
        raise HTTPException(422, "Unknown ticket status")
    changes["updated_at"] = now()
    result = await tx.update("ticket", ticket_id, changes)
    if status in CLOSED:
        reservations = await tx.list("open_ticket", ticket_id=ticket_id)
        for reservation in reservations:
            await tx.delete("open_ticket", reservation["id"])
        await tx.emit("ticket.closed", {
            "ticket_id": ticket_id, "max_id": ticket["max_id"],
            "text": "Ваша заявка закрыта. Спасибо за обращение!",
        })
    elif "status" in changes:
        await tx.emit("ticket.status_changed", {"ticket_id": ticket_id, "status": status})
    if "assigned_to" in changes:
        await tx.emit("ticket.assigned", {"ticket_id": ticket_id, "staff_id": changes["assigned_to"]})
    return result
