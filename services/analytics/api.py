from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from common.contracts import Period
from common.excel import workbook_bytes
from common.permissions import artifact_visible
from common.schemas import now
from common.security import actor
from services.analytics.domain import aggregate

router = APIRouter()


@router.post("/reports", status_code=201)
async def create(data: Period, request: Request, viewer=Depends(actor)):
    params = {"start": data.start, "end": data.end}
    if viewer["role"] == "support_agent":
        params["assigned_to"] = viewer["id"]
    tickets = await request.app.state.http.request(
        "tickets", "GET", "/tickets", params=params
    )
    async with request.app.state.db.transaction() as tx:
        report = await tx.create("report", {
            **data.model_dump(mode="json"), **aggregate(tickets), "created_at": now(), "owner_id": viewer["id"],
        })
        await tx.emit("report.created", {"report_id": report["id"]})
        return report


@router.get("/reports")
async def find(request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        reports = await tx.list("report")
        return [r for r in reports if viewer["role"] in ("admin", "internal") or r["owner_id"] == viewer["id"]]


@router.get("/reports/{report_id}")
async def get(report_id: str, request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        report = await tx.require("report", report_id)
        artifact_visible(report, viewer)
        return report


@router.get("/reports/{report_id}/excel")
async def download(report_id: str, request: Request, viewer=Depends(actor)):
    report = await get(report_id, request, viewer)
    rows = [["Всего заявок", report["total"]]]
    for field in ("by_status", "by_model", "by_operator"):
        rows.extend([f"{field}: {key}", count] for key, count in report[field].items())
    return Response(workbook_bytes(["Показатель", "Значение"], rows, "Аналитика"),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="report-{report_id}.xlsx"'})
