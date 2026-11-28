from io import BytesIO

from openpyxl import Workbook


def workbook_bytes(headers, rows, title="Report"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    sheet.append(headers)
    for row in rows:
        sheet.append([("'" + v) if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                      for v in row])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = 24
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
