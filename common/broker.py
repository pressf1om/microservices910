import asyncio
import logging

import aio_pika
from sqlalchemy import select

from common.database import Outbox
from common.schemas import Event

log = logging.getLogger(__name__)
SUBSCRIPTIONS = {
    "tickets": ["message.received", "shipment.sent"],
    "dialogs": ["max.inbound", "ticket.closed", "max.delivered", "max.failed"],
    "max_gateway": ["reply.recorded"],
}


class Broker:
    def __init__(self, settings, handler):
        self.settings, self.handler = settings, handler
        self.connection = self.channel = self.exchange = None
        self.ready = False

    async def start(self):
        self.connection = await aio_pika.connect_robust(self.settings.amqp_url)
        self.channel = await self.connection.channel(publisher_confirms=True, on_return_raises=True)
        await self.channel.set_qos(prefetch_count=1)
        self.exchange = await self.channel.declare_exchange("support.events", "topic", durable=True)
        dead = await self.channel.declare_exchange("support.dead", "direct", durable=True)
        audit = await self.channel.declare_queue("support.audit", durable=True)
        await audit.bind(self.exchange, routing_key="#")
        for service, topics in SUBSCRIPTIONS.items():
            queue = await self.channel.declare_queue(f"support.{service}", durable=True)
            for topic in topics:
                await queue.bind(self.exchange, routing_key=topic)
            dlq = await self.channel.declare_queue(f"support.{service}.dead", durable=True)
            await dlq.bind(dead, routing_key=service)
            await self.channel.declare_queue(
                f"support.{service}.retry", durable=True,
                arguments={
                    "x-message-ttl": 3000, "x-dead-letter-exchange": "",
                    "x-dead-letter-routing-key": queue.name,
                },
            )
        if self.settings.service_name in SUBSCRIPTIONS:
            queue = await self.channel.get_queue(f"support.{self.settings.service_name}")
            await queue.consume(self.consume)
        self.ready = True

    async def publish(self, event):
        await self.exchange.publish(
            aio_pika.Message(
                event.model_dump_json().encode(), content_type="application/json",
                message_id=event.id, delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ), routing_key=event.type, mandatory=True,
        )

    async def consume(self, message):
        try:
            await self.handler(Event.model_validate_json(message.body))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Event processing failed")
            attempts = int((message.headers or {}).get("attempt", 0)) + 1
            retry = aio_pika.Message(
                message.body, content_type="application/json",
                message_id=message.message_id, delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                headers={"attempt": attempts},
            )
            try:
                if attempts < 4:
                    await self.channel.default_exchange.publish(
                        retry, routing_key=f"support.{self.settings.service_name}.retry", mandatory=True
                    )
                else:
                    dead = await self.channel.get_exchange("support.dead")
                    await dead.publish(retry, routing_key=self.settings.service_name, mandatory=True)
            except Exception:
                await message.nack(requeue=True)
                return
        await message.ack()

    async def close(self):
        self.ready = False
        if self.connection:
            await self.connection.close()


async def outbox_loop(db, broker):
    while True:
        try:
            async with db.sessions.begin() as session:
                rows = (await session.scalars(
                    select(Outbox).where(Outbox.published.is_(False))
                    .limit(50).with_for_update(skip_locked=True)
                )).all()
                for row in rows:
                    event = Event.model_validate(row.event)
                    await broker.publish(event)
                    row.published = True
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Outbox retry pending")
        await asyncio.sleep(0.25)
