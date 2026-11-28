"""Shared wire contracts, without database access or service implementations."""
from datetime import date
from typing import Literal

from pydantic import model_validator

from common.schemas import Input


class Period(Input):
    start: date
    end: date
    channel: Literal["max"]

    @model_validator(mode="after")
    def valid_period(self):
        if self.start > self.end:
            raise ValueError("Start date must not exceed end date")
        return self


CLOSED_STATUSES = {"Завершенные", "Закрытые", "Успешно реализовано", "Закрыто и не реализовано"}
