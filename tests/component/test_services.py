from datetime import date
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from common.database import Outbox
from common.schemas import Event
from tests.conftest import PASSWORD


async def test_ten_independent_apps_and_endpoint_budget(cluster):
    for service, app in cluster.apps.items():
        response = await cluster.request(service, "GET", "/health")
        assert response.status_code == 200
        operations = sum(
            len([m for m in methods if m in ("get", "post", "patch", "put", "delete")])
            for path, methods in app.openapi()["paths"].items() if path != "/health"
        )
        assert 2 <= operations <= 5, (service, operations)
    assert cluster.apps["max_gateway"].state.db is None
    assert len({str(app.state.db.engine.url) for app in cluster.apps.values() if app.state.db}) == 9


async def test_registration_consent_phone_and_max_identity_are_unique(cluster):
    body = {"max_id": 1, "phone": "+79990000001", "name": "Имя", "city": "Москва", "consent": False}
    assert (await cluster.request("clients", "POST", "/clients", json=body)).status_code == 400
    body["consent"] = True
    assert (await cluster.request("clients", "POST", "/clients", json=body)).status_code == 201
    body["max_id"] = 2
    assert (await cluster.request("clients", "POST", "/clients", json=body)).status_code == 409
    body["phone"] = "+79990000002"
    body["max_id"] = 1
    assert (await cluster.request("clients", "POST", "/clients", json=body)).status_code == 409


async def test_registration_wizard_is_stored_in_clients_not_bot(cluster):
    for action, value, stage in (
        ("begin", "", "consent"), ("consent", "да", "phone"),
        ("phone", "89990000001", "name"), ("name", "Матвей", "city"),
        ("city", "Москва", "serial"), ("serial", "00M123456789012", "registered"),
    ):
        result = await cluster.request("clients", "POST", "/registrations/12",
                                       json={"action": action, "value": value})
        assert result.status_code == 200, result.text
        assert result.json()["stage"] == stage
    assert cluster.apps["max_gateway"].state.db is None
    found = await cluster.request("clients", "GET", "/clients", params={"max_id": 12})
    assert found.json()["phone"] == "+79990000001"


async def test_staff_password_not_exposed_and_inactive_login_rejected(cluster):
    user, token = await cluster.operator()
    assert "password" not in user and "password_hash" not in user
    assert (await cluster.request("staff", "PATCH", f"/staff/{user['id']}",
                                  json={"is_active": False})).status_code == 200
    login = await cluster.request("staff", "POST", "/auth/login",
                                   json={"email": user["email"], "password": PASSWORD})
    assert login.status_code == 403
    async with httpx.AsyncClient(transport=cluster.transport) as client:
        response = await client.get(f"http://staff/staff/{user['id']}",
                                    headers={"Authorization": "Bearer " + token})
        assert response.status_code == 403


async def test_ticket_resolution_assignment_and_operator_access(cluster):
    ticket = await cluster.ticket()
    again = await cluster.request("tickets", "POST", "/tickets",
                                   json={"client_id": ticket["client_id"]})
    assert again.json()["id"] == ticket["id"]
    operator, token = await cluster.operator()
    async with httpx.AsyncClient(transport=cluster.transport,
                                 headers={"Authorization": "Bearer " + token}) as client:
        assert (await client.get(f"http://tickets/tickets/{ticket['id']}")).status_code == 403
        assigned = await cluster.request("tickets", "PATCH", f"/tickets/{ticket['id']}",
                                          json={"assigned_to": operator["id"]})
        assert assigned.status_code == 200, assigned.text
        assert (await client.get(f"http://tickets/tickets/{ticket['id']}")).status_code == 200
        assert (await client.patch(f"http://tickets/tickets/{ticket['id']}",
                                   json={"assigned_to": None})).status_code == 403


async def test_equipment_catalog_and_unknown_prefix(cluster):
    known = await cluster.request("equipment", "POST", "/serial/resolve",
                                    json={"serial_number": "sn 00m123456789012"})
    assert known.json()["model"] == "X1C"
    unknown = await cluster.request("equipment", "POST", "/serial/resolve",
                                      json={"serial_number": "ZZZ123456789012"})
    assert unknown.status_code == 422
    imported = await cluster.request("equipment", "POST", "/models/import",
                                      json={"models": [{"prefix": "ZZZ", "model": "Test"}]})
    assert imported.status_code == 200
    known = await cluster.request("equipment", "POST", "/serial/resolve",
                                   json={"serial_number": "ZZZ123456789012"})
    assert known.json()["model"] == "Test"


async def test_max_to_dialog_event_dedup_and_delivery_receipt(cluster):
    await cluster.client()
    update = {"max_id": 10001, "external_message_id": "original-1", "text": "Принтер не печатает"}
    first = await cluster.request("max_gateway", "POST", "/max/updates", json=update)
    second = await cluster.request("max_gateway", "POST", "/max/updates", json=update)
    assert first.status_code == second.status_code == 202
    await cluster.pump()
    ticket_id = first.json()["ticket_id"]
    messages = await cluster.request("dialogs", "GET", f"/tickets/{ticket_id}/messages")
    assert messages.json()["total"] == 1
    reply = await cluster.request("dialogs", "POST", "/messages",
                                   json={"ticket_id": ticket_id, "text": "Проверим вместе"})
    assert reply.status_code == 201
    await cluster.pump()
    messages = (await cluster.request("dialogs", "GET", f"/tickets/{ticket_id}/messages")).json()
    assert next(m for m in messages["messages"] if m["id"] == reply.json()["id"])["delivery_status"] == "delivered"


async def test_closed_ticket_keeps_history_and_creates_system_message(cluster):
    ticket = await cluster.ticket()
    await cluster.request("dialogs", "POST", "/messages",
                           json={"ticket_id": ticket["id"], "text": "Здравствуйте"})
    closed = await cluster.request("tickets", "PATCH", f"/tickets/{ticket['id']}",
                                    json={"status": "Закрытые"})
    assert closed.status_code == 200
    await cluster.pump()
    messages = (await cluster.request("dialogs", "GET", f"/tickets/{ticket['id']}/messages")).json()
    assert messages["total"] == 2
    assert any(m["sender"] == "system" for m in messages["messages"])
    assert (await cluster.request("dialogs", "POST", "/messages",
                                   json={"ticket_id": ticket["id"], "text": "late"})).status_code == 409
    new_ticket = await cluster.request("tickets", "POST", "/tickets",
                                        json={"client_id": ticket["client_id"]})
    assert new_ticket.json()["id"] != ticket["id"]


async def test_shipment_requires_address_and_emits_status_change(cluster):
    ticket = await cluster.ticket()
    body = {"ticket_id": ticket["id"], "parts": ["сопло"]}
    assert (await cluster.request("shipments", "POST", "/shipments", json=body)).status_code == 422
    await cluster.request("tickets", "PATCH", f"/tickets/{ticket['id']}",
                           json={"delivery_address": "Москва, ул. Пушкина, 1"})
    shipment = await cluster.request("shipments", "POST", "/shipments", json=body)
    assert shipment.status_code == 201
    path = f"/shipments/{shipment.json()['id']}/dispatch"
    assert (await cluster.request("shipments", "POST", path, json={"tracking_number": "TRACK001"})).status_code == 200
    assert (await cluster.request("shipments", "POST", path, json={"tracking_number": "TRACK002"})).status_code == 409
    await cluster.pump()
    actual = (await cluster.request("tickets", "GET", f"/tickets/{ticket['id']}")).json()
    assert actual["status"] == "Отправили" and actual["tracking_number"] == "TRACK001"


async def test_attachment_bytes_and_owner_are_separate_from_dialog(cluster):
    ticket = await cluster.ticket()
    message_id = str(uuid4())
    uploaded = await cluster.request(
        "attachments", "POST", "/files",
        data={"ticket_id": ticket["id"], "message_id": message_id},
        files={"file": ("../photo.txt", b"printer image", "text/plain")},
    )
    assert uploaded.status_code == 201, uploaded.text
    file = uploaded.json()
    assert file["filename"] == "photo.txt"
    bad = await cluster.request("dialogs", "POST", "/messages", json={
        "ticket_id": ticket["id"], "text": "", "attachment_ids": [file["id"]],
    })
    assert bad.status_code == 422
    good = await cluster.request("dialogs", "POST", "/messages", json={
        "message_id": message_id, "ticket_id": ticket["id"], "attachment_ids": [file["id"]],
    })
    assert good.status_code == 201
    content = await cluster.request("attachments", "GET", f"/files/{file['id']}/content")
    assert content.content == b"printer image"
    assert "printer image" not in str(good.json())


async def test_analytics_and_specialized_excel_only_read_tickets(cluster):
    ticket = await cluster.ticket(service_type="repair", sku="NOZZLE")
    period = {"start": date.today().isoformat(), "end": date.today().isoformat(), "channel": "max"}
    report = await cluster.request("analytics", "POST", "/reports", json=period)
    assert report.status_code == 201, report.text
    assert report.json()["total"] == 1
    exported = await cluster.request("exports", "POST", "/exports", json=period)
    assert exported.status_code == 201, exported.text
    excel = await cluster.request("exports", "GET", f"/exports/{exported.json()['id']}/excel")
    sheet = load_workbook(BytesIO(excel.content)).active
    assert sheet.title == "BatchImport"
    assert sheet["A2"].value == "Repair" and sheet["L2"].value == "NOZZLE"
    actual = (await cluster.request("tickets", "GET", f"/tickets/{ticket['id']}")).json()
    assert actual == ticket


async def test_failed_delivery_retry_and_stale_receipt(cluster, monkeypatch):
    ticket = await cluster.ticket()
    adapter = cluster.apps["max_gateway"].state.max_adapter
    real_send = adapter.send

    async def fail(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(adapter, "send", fail)
    message = (await cluster.request("dialogs", "POST", "/messages",
                                     json={"ticket_id": ticket["id"], "text": "Ответ"})).json()
    await cluster.pump()
    monkeypatch.setattr(adapter, "send", real_send)
    retry = await cluster.request("dialogs", "POST", f"/messages/{message['id']}/retry")
    assert retry.status_code == 200, retry.text
    await cluster.pump()
    await cluster.deliver(Event(type="max.failed", producer="max_gateway", payload={
        "message_id": message["id"], "ticket_id": ticket["id"], "delivery_attempt": 1,
    }))
    messages = (await cluster.request("dialogs", "GET", f"/tickets/{ticket['id']}/messages")).json()
    assert messages["messages"][0]["delivery_status"] == "delivered"
    assert messages["messages"][0]["delivery_attempt"] == 2


async def test_inbox_prevents_replaying_close_notification(cluster):
    ticket = await cluster.ticket()
    event = Event(type="ticket.closed", producer="tickets", payload={
        "ticket_id": ticket["id"], "text": "Закрыто", "max_id": ticket["max_id"],
    })
    await cluster.deliver(event)
    await cluster.deliver(event)
    messages = (await cluster.request("dialogs", "GET", f"/tickets/{ticket['id']}/messages")).json()
    assert messages["total"] == 1


async def test_failed_transaction_does_not_leave_an_outbox_event(cluster):
    state = cluster.apps["clients"].state
    with pytest.raises(RuntimeError):
        async with state.db.transaction() as tx:
            await tx.create("client", {"name": "rollback"})
            await tx.emit("client.registered", {"client_id": "rollback"})
            raise RuntimeError("rollback")
    async with state.db.transaction() as tx:
        assert await tx.list("client") == []
        assert (await tx.session.scalars(select(Outbox))).all() == []


async def test_public_endpoints_require_authorization(cluster):
    async with httpx.AsyncClient(transport=cluster.transport) as client:
        for service, path in [("tickets", "/tickets"), ("staff", "/staff"), ("equipment", "/models"),
                              ("exports", "/exports"), ("analytics", "/reports")]:
            assert (await client.get(f"http://{service}{path}")).status_code == 401
        response = await client.post("http://max_gateway/max/webhook", json={})
        assert response.status_code == 401
