from common.excel import workbook_bytes

# Header order follows BambuLab Support's BATCH_HEADERS/BatchImport sheet.
HEADERS = [
    "Service Type", "Service Time", "Replenishment Requirement", "SN",
    "Order ID", "Purchase Channel", "Service Channel", "Service Solution",
    "Product Type", "Warranty Status", "Service Order Remark", "SKU",
    "Issue Type", "Sub Issue Type", "Third-Level Issue Type",
    "Qty used", "Replacement Qty", "Replenishment Qty", "SKU Remark",
]


def export_row(ticket):
    day = (ticket.get("first_contact_date") or ticket["created_at"])[:10]
    return [
        {"repair": "Repair", "replacement": "Replacement"}.get(ticket.get("service_type"), ""),
        day, ticket["replenishment_requirement"],
        "; ".join(filter(None, [ticket["serial_number"], ticket["additional_serial_number"]])),
        ticket["purchase_order"] or "none", ticket["purchased_from"], "MAX",
        ticket["service_solution"], ticket["product_type"] or ticket.get("printer_model"),
        ticket["warranty_status"] or "", ticket["solution_description"], ticket["sku"],
        ticket["issue_type_l1"], ticket["issue_type_l2"], ticket["issue_type_l3"],
        ticket["used_quantity"], ticket["replacement_quantity"], ticket["replenishment_quantity"],
        ticket.get("sku_remark", ""),
    ]


def build_excel(tickets):
    return workbook_bytes(HEADERS, [export_row(t) for t in tickets], "BatchImport")
