from collections import Counter


def aggregate(tickets):
    return {
        "total": len(tickets),
        "by_status": dict(Counter(t["status"] for t in tickets)),
        "by_model": dict(Counter(t.get("printer_model") or "Не определена" for t in tickets)),
        "by_operator": dict(Counter(t.get("assigned_to") or "Не назначен" for t in tickets)),
    }
