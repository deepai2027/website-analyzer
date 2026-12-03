import asyncio
import logging
import signal

from aio_pika.abc import AbstractIncomingMessage, AbstractRobustConnection
from aio_pika.exceptions import AMQPException, ChannelInvalidStateError

from ..config import Settings, settings
from .connection import BROKER_TIMEOUT, connect, declare_queue
from .consumer import Consumer, log_failure

logger = logging.getLogger(__name__)
RECONNECT_DELAY = 5


async def consume(
    connection: AbstractRobustConnection,
    config: Settings,
    consumer: Consumer,
    stop: asyncio.Event,
) -> None:
    disconnected = asyncio.Event()

    def mark_disconnected(*_args: object) -> None:
        disconnected.set()

    connection.close_callbacks.add(mark_disconnected)
    async with asyncio.timeout(BROKER_TIMEOUT):
        queue = await declare_queue(connection, config)
        queue.close_callbacks.add(mark_disconnected)
        # Broker QoS bounds this buffer. Only the loop below runs the analyzer.
        inbox: asyncio.Queue[AbstractIncomingMessage] = asyncio.Queue()
        tag = await queue.consume(inbox.put, no_ack=False, robust=False)

    stopping = asyncio.create_task(stop.wait())
    closing = asyncio.create_task(disconnected.wait())
    receive = None
    try:
        while not stop.is_set() and not disconnected.is_set():
            receive = asyncio.create_task(inbox.get())
            await asyncio.wait((receive, stopping, closing), return_when=asyncio.FIRST_COMPLETED)
            if stop.is_set() or disconnected.is_set():
                break
            message = receive.result()
            receive = None
            await consumer.process(message)
    finally:
        tasks = [stopping, closing]
        if receive is not None:
            # The receive may have won the race with a shutdown signal.
            if receive.done() and not receive.cancelled():
                inbox.put_nowait(receive.result())
            tasks.append(receive)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    if disconnected.is_set():
        raise ConnectionError("RabbitMQ session disconnected")
    # Return prefetched messages without charging an analysis retry on orderly stop.
    # If cancellation or settlement fails, closing the connection returns unsettled deliveries.
    async with asyncio.timeout(BROKER_TIMEOUT):
        await queue.cancel(tag)
        while not inbox.empty():
            await inbox.get_nowait().nack(requeue=True)


async def run(
    stop: asyncio.Event, config: Settings = settings, consumer: Consumer | None = None
) -> None:
    if not config.rabbitmq_user or not config.rabbitmq_password.get_secret_value():
        raise SystemExit("Set RABBITMQ_USER and RABBITMQ_PASSWORD to start the worker.")
    if consumer is None:
        consumer = Consumer(config.rabbitmq_retry_limit)
    try:
        while not stop.is_set():
            try:
                async with await connect(config) as connection:
                    logger.info("rabbitmq_connection_established")
                    await consume(connection, config, consumer, stop)
            except (AMQPException, ChannelInvalidStateError, OSError, TimeoutError) as exc:
                log_failure("rabbitmq_connection_lost_or_unavailable", exc)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=RECONNECT_DELAY)
                except TimeoutError:
                    pass
    finally:
        logger.info("rabbitmq_worker_shutdown")


async def run_with_signals() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def on_signal(_signum: int, _frame: object) -> None:
        loop.call_soon_threadsafe(stop.set)

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        await run(stop)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Clients may include full broker URLs or HTTP request URLs in diagnostic logs.
    for name in ("aio_pika", "aiormq", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    try:
        asyncio.run(run_with_signals())
    except Exception as exc:
        log_failure("rabbitmq_worker_failed", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
