from fastapi import APIRouter, Depends, HTTPException, Request

from common.security import actor, internal
from services.clients.domain import ClientCreate, ClientUpdate, register
from services.clients.registration import RegistrationStep, advance

router = APIRouter()


@router.post("/registrations/{max_id}", dependencies=[Depends(internal)])
async def registration(max_id: int, data: "RegistrationStep", request: Request):
    if max_id <= 0:
        raise HTTPException(422, "MAX ID must be positive")
    resolved = None
    if data.action == "serial":
        resolved = await request.app.state.http.request(
            "equipment", "POST", "/serial/resolve", json={"serial_number": data.value}
        )
    async with request.app.state.db.transaction() as tx:
        return await advance(tx, max_id, data, resolved)


@router.post("/clients", status_code=201, dependencies=[Depends(internal)])
async def create(data: ClientCreate, request: Request):
    async with request.app.state.db.transaction() as tx:
        return await register(tx, data)


@router.get("/clients", dependencies=[Depends(actor)])
async def find(request: Request, max_id: int):
    async with request.app.state.db.transaction() as tx:
        users = await tx.list("client", max_id=max_id)
        if not users:
            raise HTTPException(404, "Client not found")
        return users[0]


@router.get("/clients/{client_id}", dependencies=[Depends(actor)])
async def get(client_id: str, request: Request):
    async with request.app.state.db.transaction() as tx:
        return await tx.require("client", client_id)


@router.patch("/clients/{client_id}", dependencies=[Depends(actor)])
async def update(client_id: str, data: ClientUpdate, request: Request):
    async with request.app.state.db.transaction() as tx:
        result = await tx.update("client", client_id, data.model_dump(exclude_none=True))
        await tx.emit("client.updated", {"client_id": client_id})
        return result
