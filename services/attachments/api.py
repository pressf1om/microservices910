import hashlib
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from common.permissions import read_ticket
from common.schemas import new_id, now
from common.security import actor

router = APIRouter()
MAX_FILE_SIZE = 10 * 1024 * 1024


@router.post("/files", status_code=201)
async def upload(request: Request, file: UploadFile, ticket_id: str = Form(),
                 message_id: UUID = Form(), viewer=Depends(actor)):
    await read_ticket(request.app.state, ticket_id, viewer)
    directory = request.app.state.settings.data_dir
    directory.mkdir(parents=True, exist_ok=True)
    file_id = new_id()
    target = directory / file_id
    digest = hashlib.sha256()
    size = 0
    try:
        with target.open("xb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_FILE_SIZE:
                    raise HTTPException(413, "File exceeds 10 MiB")
                digest.update(chunk)
                output.write(chunk)
        if size == 0:
            raise HTTPException(422, "Empty file")
        # All original names are metadata, never filesystem paths.
        name = Path((file.filename or "file").replace("\\", "/")).name[:255]
        async with request.app.state.db.transaction() as tx:
            result = await tx.create("file", {
                "ticket_id": ticket_id, "message_id": str(message_id),
                "filename": name, "content_type": file.content_type or "application/octet-stream",
                "size": size, "sha256": digest.hexdigest(), "created_at": now(),
            }, entity_id=file_id)
            await tx.emit("file.saved", {"file_id": file_id, "message_id": str(message_id)})
        return result
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/files/{file_id}/metadata")
async def metadata(file_id: UUID, request: Request, viewer=Depends(actor)):
    async with request.app.state.db.transaction() as tx:
        result = await tx.require("file", str(file_id))
    await read_ticket(request.app.state, result["ticket_id"], viewer)
    return result


@router.get("/files/{file_id}/content")
async def content(file_id: UUID, request: Request, viewer=Depends(actor)):
    result = await metadata(file_id, request, viewer)
    target = request.app.state.settings.data_dir / str(file_id)
    if not target.is_file():
        raise HTTPException(404, "File content unavailable")
    return FileResponse(
        target, media_type=result["content_type"], filename=result["filename"],
        headers={"X-Content-Type-Options": "nosniff"},
    )
