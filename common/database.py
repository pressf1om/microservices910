"""Separate SQL database per context, local JSON documents and transactional events.

Each domain validates its own payload with Pydantic. Unique constraints and
the outbox/inbox are enforced in SQL. SQLite is for isolated tests; Compose
uses PostgreSQL with different databases and logins for every owner.
"""
from contextlib import asynccontextmanager
from typing import Any

from fastapi import HTTPException
from sqlalchemy import JSON, Integer, String, UniqueConstraint, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from common.schemas import Event, new_id, now


class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "records"
    __table_args__ = (UniqueConstraint("kind", "unique_key"),)
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    kind: Mapped[str] = mapped_column(String(50), index=True)
    unique_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    data: Mapped[dict] = mapped_column(JSON)


class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    event: Mapped[dict] = mapped_column(JSON)
    published: Mapped[bool] = mapped_column(default=False, index=True)


class Inbox(Base):
    __tablename__ = "inbox"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    processed_at: Mapped[str] = mapped_column(String(50), default=now)


class Revision(Base):
    __tablename__ = "schema_revision"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)


class UnitOfWork:
    def __init__(self, session, service):
        self.session, self.service = session, service

    async def get(self, kind, entity_id, *, lock=False):
        query = select(Record).where(Record.id == entity_id, Record.kind == kind)
        if lock:
            query = query.with_for_update()
        row = await self.session.scalar(query)
        return {"id": row.id, **row.data} if row else None

    async def require(self, kind, entity_id, *, lock=False):
        row = await self.get(kind, entity_id, lock=lock)
        if row is None:
            raise HTTPException(404, f"{kind} not found")
        return row

    async def list(self, kind, **filters: Any):
        rows = (await self.session.scalars(
            select(Record).where(Record.kind == kind).order_by(Record.id)
        )).all()
        return [
            {"id": row.id, **row.data} for row in rows
            if all(row.data.get(k) == v for k, v in filters.items())
        ]

    async def create(self, kind, data, *, unique_key=None, entity_id=None):
        entity_id = entity_id or new_id()
        self.session.add(Record(id=entity_id, kind=kind, unique_key=unique_key, data=dict(data)))
        await self.session.flush()
        return {"id": entity_id, **data}

    async def update(self, kind, entity_id, changes):
        row = await self.session.scalar(
            select(Record).where(Record.id == entity_id, Record.kind == kind).with_for_update()
        )
        if row is None:
            raise HTTPException(404, f"{kind} not found")
        row.data = {**row.data, **{k: v for k, v in changes.items() if k != "id"}}
        await self.session.flush()
        return {"id": entity_id, **row.data}

    async def emit(self, event_type, payload):
        event = Event(type=event_type, producer=self.service, payload=payload)
        self.session.add(Outbox(id=event.id, event=event.model_dump(mode="json")))
        return event

    async def delete(self, kind, entity_id):
        row = await self.session.scalar(
            select(Record).where(Record.id == entity_id, Record.kind == kind).with_for_update()
        )
        if row is not None:
            await self.session.delete(row)
            await self.session.flush()

    async def claim(self, event):
        if await self.session.get(Inbox, event.id):
            return False
        self.session.add(Inbox(id=event.id))
        await self.session.flush()
        return True


class Database:
    def __init__(self, url, service):
        self.engine = create_async_engine(url, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.service = service

    async def initialize(self):
        # Baseline migration v1. Future changes must introduce a new revision.
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions.begin() as session:
            revision = await session.get(Revision, 1)
            if revision is None:
                session.add(Revision(id=1, version=1))
            elif revision.version != 1:
                raise RuntimeError("Unsupported database revision")

    @asynccontextmanager
    async def transaction(self):
        async with self.sessions.begin() as session:
            yield UnitOfWork(session, self.service)

    async def close(self):
        await self.engine.dispose()
