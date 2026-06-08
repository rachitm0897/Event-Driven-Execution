import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from app.common.settings import settings

logger = logging.getLogger(__name__)


async def create_producer() -> AIOKafkaProducer:
    while True:
        producer = AIOKafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            value_serializer=lambda value: json.dumps(value).encode("utf-8"),
        )
        try:
            await producer.start()
            return producer
        except Exception:
            await producer.stop()
            logger.exception("Kafka producer unavailable; retrying")
            await asyncio.sleep(2)


async def consume_topic(
    topic: str,
    group_id: str,
    handler: Callable[[dict], Awaitable[None]],
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=settings.kafka_bootstrap_servers,
            group_id=group_id,
            auto_offset_reset="latest",
            value_deserializer=lambda value: json.loads(value.decode("utf-8")),
        )
        try:
            await consumer.start()
            async for message in consumer:
                await handler(message.value)
                if stop_event.is_set():
                    break
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Kafka consumer unavailable; retrying")
            await asyncio.sleep(2)
        finally:
            await consumer.stop()


async def consume_candles(
    handler: Callable[[dict], Awaitable[None]],
    stop_event: asyncio.Event,
) -> None:
    await consume_topic(
        "market.candles",
        "backend-api-live-candles",
        handler,
        stop_event,
    )
