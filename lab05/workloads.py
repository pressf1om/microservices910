"""Lab 5: four variants from the unified seminar guide, printed pp. 32–33."""
import argparse
import asyncio
import math
import os
import random

import aio_pika

# exchange, persistent queue/messages, rule for seconds of simulated work
VARIANTS = {
    1: ("topic", False, "dots"),
    2: ("direct", True, "length"),
    3: ("fanout", False, "random"),
    4: ("direct", True, "number"),
}
PARTICIPANTS = {
    "participant_1": {"name": "Participant 1", "ticket": "TEST002", "calculated": 2, "variant": 2},
    "participant_2": {"name": "Participant 2", "ticket": "TEST008", "calculated": 4, "variant": 4},
    "participant_3": {"name": "Participant 3", "ticket": "TEST003", "calculated": 3, "variant": 3},
    "participant_4": {"name": "Participant 4", "ticket": "TEST007", "calculated": 3, "variant": 1},
}


def delay_seconds(variant, text):
    rule = VARIANTS[variant][2]
    if rule == "dots":
        return text.count(".")
    if rule == "length":
        return len(text)
    if rule == "random":
        return random.randint(1, 5)
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Delay must be a finite non-negative number")
    return value


async def run(args):
    exchange_type, persistent, rule = VARIANTS[args.variant]
    async with await aio_pika.connect_robust(args.url) as connection:
        channel = await connection.channel(publisher_confirms=True)
        await channel.set_qos(prefetch_count=1)
        exchange = await channel.declare_exchange(
            f"{args.owner}_v{args.variant}", exchange_type, durable=persistent
        )
        if args.role == "producer":
            for text in args.messages:
                if rule != "random":
                    delay_seconds(args.variant, text)  # Reject invalid input before publishing.
                await exchange.publish(aio_pika.Message(
                    text.encode(), content_type="text/plain; charset=utf-8",
                    delivery_mode=(aio_pika.DeliveryMode.PERSISTENT if persistent
                                   else aio_pika.DeliveryMode.NOT_PERSISTENT),
                ), routing_key=args.routing, mandatory=False)
                print(f"SENT exchange={exchange.name} routing={args.routing} body={text!r}", flush=True)
            return
        queue = await channel.declare_queue(
            args.queue or args.owner, durable=persistent, auto_delete=not persistent
        )
        await queue.bind(exchange, routing_key=args.binding)
        print(f"WORKER queue={queue.name} rule={rule} prefetch=1 ack=manual", flush=True)
        async with queue.iterator() as messages:
            async for message in messages:
                async with message.process(requeue=True):
                    text = message.body.decode()
                    delay = delay_seconds(args.variant, text)
                    print(f"START body={text!r} sleep={delay}s", flush=True)
                    await asyncio.sleep(delay)
                    print(f"DONE body={text!r}; ACK after processing", flush=True)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--url", default=os.getenv("AMQP_URL", "amqp://study:local-rabbit-password@localhost:5673/"))
    result.add_argument("--owner", required=True, help="<group>_<surname>")
    result.add_argument("--variant", type=int, choices=VARIANTS, required=True)
    result.add_argument("--role", choices=["producer", "worker"], required=True)
    result.add_argument("--queue")
    result.add_argument("--routing", default="ticket.max.created")
    result.add_argument("--binding", default="ticket.max.*")
    result.add_argument("--messages", nargs="+", default=["Task.."])
    return result


if __name__ == "__main__":
    asyncio.run(run(parser().parse_args()))
