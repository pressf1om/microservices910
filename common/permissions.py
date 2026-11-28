from fastapi import HTTPException


def ticket_visible(ticket, viewer):
    if viewer["role"] == "support_agent" and ticket.get("assigned_to") != viewer["id"]:
        raise HTTPException(403, "Ticket assigned to another operator")


async def read_ticket(state, ticket_id, viewer):
    ticket = await state.http.request("tickets", "GET", f"/tickets/{ticket_id}")
    ticket_visible(ticket, viewer)
    return ticket


def artifact_visible(artifact, viewer):
    if viewer["role"] not in ("admin", "internal") and artifact.get("owner_id") != viewer["id"]:
        raise HTTPException(403, "Artifact belongs to another employee")
