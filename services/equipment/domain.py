import re

from fastapi import HTTPException
from pydantic import Field, field_validator

from common.schemas import Input


class ModelEntry(Input):
    prefix: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z0-9]{3}$")
    model: str = Field(min_length=1, max_length=100)

    @field_validator("prefix")
    @classmethod
    def normalize_prefix(cls, value):
        return value.upper()


class Catalog(Input):
    models: list[ModelEntry] = Field(min_length=1, max_length=1000)


class Serial(Input):
    serial_number: str


def normalize_serial(value: str):
    value = re.sub(r"\s+", "", value).upper()
    if value.startswith("SN"):
        value = value[2:]
    if len(value) not in (15, 18) or not re.fullmatch(r"[A-Z0-9]+", value):
        raise HTTPException(422, "Serial must contain 15 or 18 Latin letters/digits")
    return value


async def resolve(tx, serial):
    normalized = normalize_serial(serial)
    entries = await tx.list("model", prefix=normalized[:3])
    if not entries:
        raise HTTPException(422, "Unknown serial prefix")
    return {"serial_number": normalized, "model": entries[0]["model"]}
