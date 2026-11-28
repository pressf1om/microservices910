from fastapi import APIRouter, Depends, Request

from common.permissions import read_ticket
from common.security import actor
from services.shipments.domain import Dispatch, ShipmentCreate, create_shipment, dispatch

router = APIRouter()


@router.post("/shipments", status_code=201)
async def create(data: ShipmentCreate, request: Request, viewer=Depends(actor)):
    ticket = await read_ticket(request.app.state, data.ticket_id, viewer)
    async with request.app.state.db.transaction() as tx:
        return await create_shipment(tx, data, ticket)


@router.get("/shipments")
async def find(ticket_id: str, request: Request, viewer=Depends(actor)):
    await read_ticket(request.app.state, ticket_id, viewer)
    async with request.app.state.db.transaction() as tx:
        return await tx.list("shipment", ticket_id=ticket_id)


@router.get("/shipments/{shipment_id}")
async def get(shipment_id: str, request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        shipment = await tx.require("shipment", shipment_id)
    await read_ticket(request.app.state, shipment["ticket_id"], viewer)
    return shipment


@router.post("/shipments/{shipment_id}/dispatch")
async def send(shipment_id: str, data: Dispatch, request: Request, viewer=Depends(actor)):
    await get(shipment_id, request, viewer)
    async with request.app.state.db.transaction() as tx:
        return await dispatch(tx, shipment_id, data)
