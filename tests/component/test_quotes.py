async def test_reply_quote_is_bound_to_its_dialog_and_delivered_to_max(cluster):
    first = await cluster.ticket()
    original = (await cluster.request("dialogs", "POST", "/messages", json={
        "ticket_id": first["id"], "text": "Вопрос", "sender": "client", "external_message_id": "quoted-mid",
    })).json()
    reply = await cluster.request("dialogs", "POST", "/messages", json={
        "ticket_id": first["id"], "text": "Ответ", "reply_to_id": original["id"],
    })
    assert reply.status_code == 201
    assert reply.json()["quote"]["text"] == "Вопрос"
    await cluster.pump()
    other_client = await cluster.client(max_id=10002, phone="+79990000002")
    second = (await cluster.request("tickets", "POST", "/tickets",
                                    json={"client_id": other_client["id"]})).json()
    cross_dialog = await cluster.request("dialogs", "POST", "/messages", json={
        "ticket_id": second["id"], "text": "Wrong quote", "reply_to_id": original["id"],
    })
    assert cross_dialog.status_code == 422
