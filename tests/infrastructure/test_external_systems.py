"""Opt-in checks of existing external systems. NEVER start containers."""
import os
from uuid import uuid4

import aio_pika
import pytest

from common.database import Database, Outbox

pytestmark = pytest.mark.infrastructure


@pytest.fixture
def database_url():
    url = os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL not configured; Docker will not be started")
    return url


async def test_real_postgres_commit_rollback_and_outbox(database_url):
    database = Database(database_url, "infrastructure_test")
    await database.initialize()
    unique = str(uuid4())
    try:
        async with database.transaction() as tx:
            created = await tx.create("test", {"value": 123}, unique_key=unique)
            event = await tx.emit("test.created", {"entity_id": created["id"]})
        async with database.transaction() as tx:
            assert (await tx.require("test", created["id"]))["value"] == 123
            assert (await tx.session.get(Outbox, event.id)).published is False
        with pytest.raises(RuntimeError):
            async with database.transaction() as tx:
                await tx.create("rollback", {"key": unique}, unique_key=unique)
                raise RuntimeError("rollback")
        async with database.transaction() as tx:
            assert await tx.list("rollback", key=unique) == []
            await tx.delete("test", created["id"])
            await tx.session.delete(await tx.session.get(Outbox, event.id))
    finally:
        await database.close()


async def test_real_rabbitmq_persistent_routing_and_ack():
    url = os.getenv("TEST_AMQP_URL")
    if not url:
        pytest.skip("TEST_AMQP_URL not configured; Docker will not be started")
    async with await aio_pika.connect_robust(url) as connection:
        channel = await connection.channel(publisher_confirms=True)
        queue = await channel.declare_queue("test." + str(uuid4()), durable=True)
        try:
            await channel.default_exchange.publish(
                aio_pika.Message(b"persistent", delivery_mode=aio_pika.DeliveryMode.PERSISTENT),
                routing_key=queue.name, mandatory=True,
            )
            message = await queue.get(timeout=5)
            assert message.body == b"persistent"
            assert message.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
            await message.ack()
        finally:
            await queue.delete()
