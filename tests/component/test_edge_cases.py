from uuid import uuid4

import httpx

from common.schemas import Event


async def test_replayed_inbound_after_close_does_not_open_an_extra_ticket(cluster):
    await cluster.client()
    update = {"max_id": 10001, "external_message_id": "late-replay", "text": "Помогите"}
    first = await cluster.request("max_gateway", "POST", "/max/updates", json=update)
    assert first.status_code == 202
    await cluster.pump()
    ticket_id = first.json()["ticket_id"]
    await cluster.request("tickets", "PATCH", f"/tickets/{ticket_id}", json={"status": "Закрытые"})
    await cluster.pump()
    replay = await cluster.request("max_gateway", "POST", "/max/updates", json=update)
    assert replay.status_code == 202
    await cluster.pump()
    tickets = (await cluster.request("tickets", "GET", "/tickets")).json()
    assert len(tickets) == 1
    assert replay.json()["ticket_id"] == ticket_id


async def test_duplicate_registration_webhook_cannot_skip_a_stage(cluster):
    headers = {"X-Max-Bot-Api-Secret": "local-study-webhook-secret"}

    def update(mid, text):
        return {"update_type": "message_created", "message": {
            "sender": {"user_id": 99}, "body": {"mid": mid, "text": text},
        }}

    for mid, text in [("r1", "/start"), ("r2", "да"), ("r3", "89990000001"), ("r3", "89990000001")]:
        result = await cluster.request("max_gateway", "POST", "/max/webhook",
                                        headers=headers, json=update(mid, text))
        assert result.status_code == 200, result.text
    state = await cluster.request("clients", "POST", "/registrations/99", json={"action": "read"})
    assert state.json()["stage"] == "name"


async def test_unread_badge_belongs_to_assigned_operator(cluster):
    ticket = await cluster.ticket()
    operator, token = await cluster.operator()
    await cluster.request("tickets", "PATCH", f"/tickets/{ticket['id']}",
                           json={"assigned_to": operator["id"]})
    await cluster.request("dialogs", "POST", "/messages",
                           json={"ticket_id": ticket["id"], "sender": "client", "text": "Вопрос"})
    async with httpx.AsyncClient(transport=cluster.transport,
                                 headers={"Authorization": "Bearer " + token}) as client:
        response = await client.get(f"http://dialogs/tickets/{ticket['id']}/unread")
        assert response.json() == {"unread": 1}
        assert (await client.post(f"http://dialogs/tickets/{ticket['id']}/read")).status_code == 200
        response = await client.get(f"http://dialogs/tickets/{ticket['id']}/unread")
        assert response.json() == {"unread": 0}


async def test_same_delivery_attempt_cannot_downgrade_success(cluster):
    ticket = await cluster.ticket()
    message = (await cluster.request("dialogs", "POST", "/messages",
                                     json={"ticket_id": ticket["id"], "text": "Ответ"})).json()
    await cluster.pump()
    await cluster.deliver(Event(type="max.failed", producer="max_gateway", payload={
        "message_id": message["id"], "ticket_id": ticket["id"], "delivery_attempt": 1,
    }))
    messages = (await cluster.request("dialogs", "GET", f"/tickets/{ticket['id']}/messages")).json()
    assert messages["messages"][0]["delivery_status"] == "delivered"


async def test_attachment_limit_and_invalid_pagination(cluster):
    ticket = await cluster.ticket()
    result = await cluster.request(
        "attachments", "POST", "/files", data={"ticket_id": ticket["id"], "message_id": str(uuid4())},
        files={"file": ("large.bin", b"x" * (10 * 1024 * 1024 + 1))},
    )
    assert result.status_code == 413
    assert not list(cluster.apps["attachments"].state.settings.data_dir.iterdir())
    response = await cluster.request("dialogs", "GET", f"/tickets/{ticket['id']}/messages",
                                      params={"limit": 1000})
    assert response.status_code == 422
