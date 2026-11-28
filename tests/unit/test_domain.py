from datetime import date
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook
from pydantic import ValidationError

from common.contracts import Period
from common.excel import workbook_bytes
from common.security import password_hash, verify_password
from services.analytics.domain import aggregate
from services.clients.domain import ClientCreate
from services.dialogs.domain import MessageCreate
from services.equipment.domain import normalize_serial
from services.max_gateway.domain import message_id, parse_update


@pytest.mark.parametrize("value", ["", "123", "00М123456789012", "00M12345678901!"])
def test_invalid_serial(value):
    with pytest.raises(HTTPException):
        normalize_serial(value)


def test_serial_normalization():
    assert normalize_serial(" sn 00m123456789012 ") == "00M123456789012"


def test_phone_normalization():
    client = ClientCreate(max_id=1, name="Имя", city="Москва", consent=True, phone="8 (999) 123-45-67")
    assert client.phone == "+79991234567"


@pytest.mark.parametrize("phone", ["", "hello", "+123", "７９９９０００００００"])
def test_invalid_phone(phone):
    with pytest.raises(ValidationError):
        ClientCreate(max_id=1, name="Имя", city="Москва", consent=True, phone=phone)


def test_period_rejects_reverse_dates():
    with pytest.raises(ValidationError):
        Period(start=date(2026, 11, 8), end=date(2026, 11, 7), channel="max")


def test_channel_is_required():
    with pytest.raises(ValidationError):
        Period(start=date.today(), end=date.today())


def test_message_needs_content():
    with pytest.raises(ValidationError):
        MessageCreate(ticket_id="ticket", text=" ")


def test_passwords_are_salted_and_verified():
    one, two = password_hash("password"), password_hash("password")
    assert one != two
    assert verify_password("password", one)
    assert not verify_password("wrong", one)
    assert not verify_password("password", "invalid")


def test_analytics_counts_statuses():
    result = aggregate([
        {"status": "Закрытые", "printer_model": "X1C", "assigned_to": None},
        {"status": "Закрытые", "printer_model": "X1C", "assigned_to": None},
    ])
    assert result["total"] == 2
    assert result["by_status"] == {"Закрытые": 2}


def test_excel_does_not_execute_user_formulas():
    workbook = load_workbook(BytesIO(workbook_bytes(["text"], [["=1+2"]])))
    assert workbook.active["A2"].data_type == "s"
    assert workbook.active["A2"].value == "'=1+2"


def test_max_update_parser_and_stable_message_identity():
    result = parse_update({
        "update_type": "message_created",
        "message": {"sender": {"user_id": 42}, "body": {"mid": "mid1", "text": "hello"}},
    })
    assert result["max_id"] == 42
    assert message_id("mid1") == message_id("mid1")
    assert parse_update({"update_type": "unknown"}) is None
