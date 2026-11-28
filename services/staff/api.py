from fastapi import APIRouter, Depends, HTTPException, Request

from common.security import actor, admin, issue_token
from services.staff.domain import Login, StaffCreate, StaffUpdate, login, public, register

router = APIRouter()


@router.post("/staff", status_code=201, dependencies=[Depends(admin)])
async def create_staff(data: StaffCreate, request: Request):
    async with request.app.state.db.transaction() as tx:
        return await register(tx, data)


@router.post("/auth/login")
async def authenticate(data: Login, request: Request):
    async with request.app.state.db.transaction() as tx:
        user = await login(tx, data)
    return {"access_token": issue_token(user, request.app.state.settings), "token_type": "bearer"}


@router.get("/staff", dependencies=[Depends(admin)])
async def list_staff(request: Request):
    async with request.app.state.db.transaction() as tx:
        return [public(user) for user in await tx.list("staff")]


@router.get("/staff/{staff_id}")
async def get_staff(staff_id: str, request: Request, viewer=Depends(actor)):
    if viewer["role"] not in ("admin", "internal") and viewer["id"] != staff_id:
        raise HTTPException(403, "Access denied")
    async with request.app.state.db.transaction() as tx:
        return public(await tx.require("staff", staff_id))


@router.patch("/staff/{staff_id}", dependencies=[Depends(admin)])
async def update_staff(staff_id: str, data: StaffUpdate, request: Request):
    async with request.app.state.db.transaction() as tx:
        user = await tx.update("staff", staff_id, data.model_dump())
        await tx.emit("staff.disabled" if not data.is_active else "staff.enabled", {"staff_id": staff_id})
        return public(user)
