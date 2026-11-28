from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from common.security import actor
from services.tickets.domain import TicketCreate, TicketUpdate, change_ticket, open_ticket, visible

router = APIRouter()


@router.post("/tickets", status_code=201, dependencies=[Depends(actor)])
async def create(data: TicketCreate, request: Request):
    http = request.app.state.http
    client = await http.request("clients", "GET", f"/clients/{data.client_id}")
    data.serial_number = data.serial_number or client.get("serial_number", "")
    printer = None
    if data.serial_number:
        printer = await http.request("equipment", "POST", "/serial/resolve",
                                     json={"serial_number": data.serial_number})
        data.serial_number = printer["serial_number"]
    async with request.app.state.db.transaction() as tx:
        return await open_ticket(tx, data, client, printer)


@router.get("/tickets")
async def find(request: Request, start: date | None = None, end: date | None = None,
               client_id: str | None = None, tag: str = "", serial: str = "",
               assigned_to: str | None = None, viewer=Depends(actor)):
    if start and end and start > end:
        raise HTTPException(422, "Invalid date range")
    async with request.app.state.db.transaction() as tx:
        tickets = await tx.list("ticket")
    return [
        t for t in tickets
        if (not start or t["created_at"][:10] >= start.isoformat())
        and (not end or t["created_at"][:10] <= end.isoformat())
        and (not client_id or t["client_id"] == client_id)
        and (not assigned_to or t["assigned_to"] == assigned_to)
        and (not tag or any(tag.casefold() in value.casefold() for value in t["tags"]))
        and (not serial or serial.upper() in t["serial_number"].upper())
        and (viewer["role"] != "support_agent" or t["assigned_to"] == viewer["id"])
    ]


@router.get("/tickets/{ticket_id}")
async def get(ticket_id: str, request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        ticket = await tx.require("ticket", ticket_id)
        visible(ticket, viewer)
        return ticket


@router.patch("/tickets/{ticket_id}")
async def update(ticket_id: str, data: TicketUpdate, request: Request, viewer=Depends(actor)):
    changes = data.model_dump(exclude_unset=True, mode="json")
    async with request.app.state.db.transaction() as tx:
        visible(await tx.require("ticket", ticket_id), viewer)
    http = request.app.state.http
    if "assigned_to" in changes:
        if viewer["role"] not in ("admin", "internal"):
            raise HTTPException(403, "Only an administrator can assign tickets")
        if data.assigned_to:
            staff = await http.request("staff", "GET", f"/staff/{data.assigned_to}")
            if not staff["is_active"] or staff["role"] != "support_agent":
                raise HTTPException(422, "Active support operator required")
    if data.serial_number:
        printer = await http.request("equipment", "POST", "/serial/resolve",
                                     json={"serial_number": data.serial_number})
        changes.update(printer_model=printer["model"], serial_number=printer["serial_number"])
    if changes.get("status") is None:
        changes.pop("status", None)
    async with request.app.state.db.transaction() as tx:
        return await change_ticket(tx, ticket_id, changes)
