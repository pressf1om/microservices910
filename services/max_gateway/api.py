import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from common.schemas import Event
from common.security import internal
from services.max_gateway.domain import Incoming, message_id, parse_update

router = APIRouter()
PROMPTS = {
    "consent": "Для регистрации подтвердите согласие на обработку телефона, имени и города. Напишите «согласен».",
    "phone": "Укажите номер телефона.",
    "name": "Укажите ваше имя.",
    "city": "Укажите город.",
    "serial": "Укажите серийный номер принтера (15 или 18 символов).",
    "registered": "Регистрация завершена. Опишите проблему текстом или приложите файл.",
    "none": "Для регистрации отправьте /start.",
}


async def accept(state, data):
    client = await state.http.request("clients", "GET", "/clients", params={"max_id": data.max_id})
    ticket = await state.http.request("tickets", "POST", "/tickets", json={
        "client_id": client["id"], "source_key": f"max:{data.external_message_id}",
    })
    for file_id in data.attachment_ids:
        meta = await state.http.request("attachments", "GET", f"/files/{file_id}/metadata")
        if meta["ticket_id"] != ticket["id"] or meta["message_id"] != message_id(data.external_message_id):
            raise HTTPException(422, "Attachment owner does not match the inbound message")
    event = Event(type="max.inbound", producer="max_gateway", payload={
        **data.model_dump(), "ticket_id": ticket["id"],
        "message_id": message_id(data.external_message_id),
    })
    # HTTP 200/202 is returned only after a confirmed publish, so MAX may retry
    # on broker failures; the dialog deduplicates by external message ID.
    await state.broker.publish(event)
    return {"accepted": True, "ticket_id": ticket["id"], "event_id": event.id}


@router.post("/max/updates", status_code=202, dependencies=[Depends(internal)])
async def update(data: Incoming, request: Request):
    return await accept(request.app.state, data)


@router.post("/max/registration/{max_id}", dependencies=[Depends(internal)])
async def registration(max_id: int, request: Request, data: dict):
    return await request.app.state.http.request(
        "clients", "POST", f"/registrations/{max_id}", json=data
    )


@router.get("/max/status", dependencies=[Depends(internal)])
async def status(request: Request):
    return {"mode": request.app.state.settings.max_mode, "database": None,
            "broker_ready": request.app.state.broker.ready}


@router.post("/max/webhook")
async def webhook(request: Request, x_max_bot_api_secret: str = Header(default="")):
    state = request.app.state
    if not hmac.compare_digest(x_max_bot_api_secret, state.settings.max_webhook_secret):
        raise HTTPException(401, "Invalid MAX webhook secret")
    raw = await request.json()
    incoming = parse_update(raw)
    if incoming is None:
        return {"ignored": True}
    max_id, text = incoming["max_id"], incoming["text"]
    draft = await state.http.request("clients", "POST", f"/registrations/{max_id}",
                                     json={"action": "read", "update_id": incoming["external_message_id"]})
    if draft.get("duplicate"):
        return {"duplicate": True}
    if text.lower() in ("/start", "start") or draft["stage"] != "registered":
        action = "begin" if text.lower() in ("/start", "start") else draft["stage"]
        if action == "none":
            await state.max_adapter.send(max_id, PROMPTS["none"])
            return {"registration": "none"}
        try:
            draft = await state.http.request(
                "clients", "POST", f"/registrations/{max_id}",
                json={"action": action, "value": text, "update_id": incoming["external_message_id"]},
            )
            answer = PROMPTS[draft["stage"]]
        except HTTPException as exc:
            if exc.status_code >= 500:
                raise
            answer = f"Проверьте введённые данные. {PROMPTS.get(draft['stage'], '')}"
        await state.max_adapter.send(max_id, answer)
        return {"registration": draft["stage"]}
    attachment_ids = []
    if incoming["media"]:
        client = await state.http.request("clients", "GET", "/clients", params={"max_id": max_id})
        ticket = await state.http.request("tickets", "POST", "/tickets", json={
            "client_id": client["id"], "source_key": f"max:{incoming['external_message_id']}",
        })
        for media in incoming["media"]:
            if media.get("type") not in ("image", "photo", "video", "audio", "file"):
                continue
            payload = media.get("payload") or {}
            if not payload.get("url"):
                raise HTTPException(422, "MAX attachment has no download URL")
            content = await state.max_adapter.download_media(payload["url"])
            meta = await state.http.request(
                "attachments", "POST", "/files",
                data={"ticket_id": ticket["id"], "message_id": message_id(incoming["external_message_id"])},
                files={"file": (payload.get("filename") or "attachment", content)},
            )
            attachment_ids.append(meta["id"])
    return await accept(state, Incoming(
        max_id=max_id, external_message_id=incoming["external_message_id"],
        text=text, attachment_ids=attachment_ids,
    ))
