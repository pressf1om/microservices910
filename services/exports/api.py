from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse

from common.contracts import Period
from common.permissions import artifact_visible
from common.schemas import new_id, now
from common.security import actor
from services.exports.domain import build_excel

router = APIRouter()


@router.post("/exports", status_code=201)
async def create(data: Period, request: Request, viewer=Depends(actor)):
    params = {"start": data.start, "end": data.end}
    if viewer["role"] == "support_agent":
        params["assigned_to"] = viewer["id"]
    tickets = await request.app.state.http.request(
        "tickets", "GET", "/tickets", params=params
    )
    tickets = [ticket for ticket in tickets if ticket["service_type"]]
    export_id = new_id()
    target = request.app.state.settings.data_dir / f"{export_id}.xlsx"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_excel(tickets))
    try:
        async with request.app.state.db.transaction() as tx:
            result = await tx.create("export", {
                **data.model_dump(mode="json"), "count": len(tickets), "created_at": now(), "owner_id": viewer["id"],
            }, entity_id=export_id)
            await tx.emit("export.created", {"export_id": export_id, "count": len(tickets)})
            return result
    except BaseException:
        target.unlink(missing_ok=True)
        raise


@router.get("/exports")
async def find(request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        exports = await tx.list("export")
        return [r for r in exports if viewer["role"] in ("admin", "internal") or r["owner_id"] == viewer["id"]]


@router.get("/exports/{export_id}")
async def get(export_id: str, request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        result = await tx.require("export", export_id)
        artifact_visible(result, viewer)
        return result


@router.get("/exports/{export_id}/excel")
async def download(export_id: str, request: Request, viewer=Depends(actor)):
    from uuid import UUID

    from fastapi import HTTPException
    try:
        UUID(export_id)
    except ValueError as exc:
        raise HTTPException(422, "Invalid export ID") from exc
    await get(export_id, request, viewer)
    target = request.app.state.settings.data_dir / f"{export_id}.xlsx"
    if not target.is_file():
        raise HTTPException(404, "Export file unavailable")
    return FileResponse(target, filename=f"export-{export_id}.xlsx")
