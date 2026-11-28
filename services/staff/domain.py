from typing import Literal

from fastapi import HTTPException
from pydantic import Field, field_validator

from common.schemas import Input
from common.security import password_hash, verify_password


class StaffCreate(Input):
    email: str
    password: str = Field(min_length=10, max_length=128)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    role: Literal["admin", "support_agent"] = "support_agent"

    @field_validator("email")
    @classmethod
    def email_valid(cls, value):
        value = value.lower()
        if value.count("@") != 1 or "." not in value.split("@")[-1]:
            raise ValueError("Invalid email")
        return value


class Login(Input):
    email: str
    password: str


class StaffUpdate(Input):
    is_active: bool


def public(user):
    return {k: v for k, v in user.items() if k != "password_hash"}


async def register(tx, data: StaffCreate):
    payload = data.model_dump(exclude={"password"})
    payload.update(password_hash=password_hash(data.password), is_active=True, is_primary_admin=False)
    user = await tx.create("staff", payload, unique_key=data.email)
    await tx.emit("staff.created", {"staff_id": user["id"]})
    return public(user)


async def login(tx, data: Login):
    users = await tx.list("staff", email=data.email.lower())
    if not users or not verify_password(data.password, users[0]["password_hash"]):
        raise HTTPException(401, "Invalid credentials")
    if not users[0]["is_active"]:
        raise HTTPException(403, "Account disabled")
    return public(users[0])
