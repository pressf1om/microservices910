from types import SimpleNamespace
from unittest.mock import AsyncMock

from common.broker import Broker
from common.config import Settings
from common.schemas import Event


async def test_consumer_acks_only_after_successful_handler():
    handler = AsyncMock()
    broker = Broker(Settings(_env_file=None, service_name="tickets"), handler)
    message = SimpleNamespace(
        body=Event(type="message.received", producer="dialogs", payload={}).model_dump_json().encode(),
        ack=AsyncMock(), nack=AsyncMock(), headers={}, message_id="event-id",
    )
    await broker.consume(message)
    handler.assert_awaited_once()
    message.ack.assert_awaited_once()
    message.nack.assert_not_awaited()


async def test_retry_publish_failure_requeues_original_instead_of_losing_it():
    broker = Broker(Settings(_env_file=None, service_name="tickets"), AsyncMock(side_effect=RuntimeError()))
    broker.channel = SimpleNamespace(
        default_exchange=SimpleNamespace(publish=AsyncMock(side_effect=RuntimeError()))
    )
    message = SimpleNamespace(
        body=Event(type="message.received", producer="dialogs", payload={}).model_dump_json().encode(),
        ack=AsyncMock(), nack=AsyncMock(), headers={}, message_id="event-id",
    )
    await broker.consume(message)
    message.ack.assert_not_awaited()
    message.nack.assert_awaited_once_with(requeue=True)


async def test_poison_message_goes_to_dead_letter_queue_after_bounded_retries():
    broker = Broker(Settings(_env_file=None, service_name="tickets"), AsyncMock(side_effect=RuntimeError()))
    dead = SimpleNamespace(publish=AsyncMock())
    broker.channel = SimpleNamespace(get_exchange=AsyncMock(return_value=dead))
    message = SimpleNamespace(
        body=b"bad json", ack=AsyncMock(), nack=AsyncMock(),
        headers={"attempt": 3}, message_id="event-id",
    )
    await broker.consume(message)
    broker.channel.get_exchange.assert_awaited_once_with("support.dead")
    dead.publish.assert_awaited_once()
    message.ack.assert_awaited_once()
