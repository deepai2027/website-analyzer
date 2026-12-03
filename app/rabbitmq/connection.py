import logging

import aio_pika
from aio_pika.abc import AbstractRobustConnection, AbstractRobustQueue

from ..config import Settings

logger = logging.getLogger(__name__)
BROKER_TIMEOUT = 5


async def connect(config: Settings) -> AbstractRobustConnection:
    return await aio_pika.connect_robust(
        host=config.rabbitmq_host,
        port=config.rabbitmq_port,
        login=config.rabbitmq_user,
        password=config.rabbitmq_password.get_secret_value(),
        virtualhost=config.rabbitmq_vhost,
        heartbeat=config.rabbitmq_heartbeat,
        timeout=BROKER_TIMEOUT,
    )


async def declare_queue(
    connection: AbstractRobustConnection, config: Settings
) -> AbstractRobustQueue:
    channel = await connection.channel(publisher_confirms=False)
    await channel.set_qos(prefetch_count=config.rabbitmq_prefetch_count)
    name = config.rabbitmq_queue
    dead_letters = await channel.declare_exchange(
        f"{name}.dlx", aio_pika.ExchangeType.DIRECT, durable=True
    )
    dlq = await channel.declare_queue(
        f"{name}.dlq", durable=True, arguments={"x-queue-type": "quorum"}
    )
    await dlq.bind(dead_letters, routing_key=dlq.name)
    queue = await channel.declare_queue(
        name,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": dead_letters.name,
            "x-dead-letter-routing-key": dlq.name,
            "x-dead-letter-strategy": "at-least-once",
            "x-overflow": "reject-publish",
            # The consumer enforces zero retries itself.
            "x-delivery-limit": max(1, config.rabbitmq_retry_limit),
            "x-delayed-retry-type": "failed",
            "x-delayed-retry-min": 1000,
            "x-delayed-retry-max": 10000,
        },
    )
    logger.info(
        "rabbitmq_queue_declared queue=%s dlq=%s prefetch=%d",
        queue.name,
        dlq.name,
        config.rabbitmq_prefetch_count,
    )
    return queue
