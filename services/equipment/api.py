from fastapi import APIRouter, Depends, Request

from common.security import actor, admin
from services.equipment.domain import Catalog, Serial, resolve

router = APIRouter()


@router.post("/models/import", dependencies=[Depends(admin)])
async def import_models(data: Catalog, request: Request):
    async with request.app.state.db.transaction() as tx:
        for item in data.models:
            existing = await tx.list("model", prefix=item.prefix)
            if existing:
                await tx.update("model", existing[0]["id"], item.model_dump())
            else:
                await tx.create("model", item.model_dump(), unique_key=item.prefix)
        await tx.emit("equipment.catalog_updated", {"count": len(data.models)})
    return {"imported": len(data.models)}


@router.get("/models", dependencies=[Depends(actor)])
async def models(request: Request):
    async with request.app.state.db.transaction() as tx:
        return await tx.list("model")


@router.post("/serial/resolve", dependencies=[Depends(actor)])
async def resolve_serial(data: Serial, request: Request):
    async with request.app.state.db.transaction() as tx:
        return await resolve(tx, data.serial_number)
