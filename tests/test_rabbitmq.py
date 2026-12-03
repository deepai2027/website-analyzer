import asyncio
import logging
import signal
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app import analyzer
from app.config import Settings
from app.main import app
from app.rabbitmq import worker
from app.rabbitmq.connection import declare_queue
from app.rabbitmq.consumer import Consumer, InvalidJob, parse_job
from app.url_safety import TemporaryDNSFailure, validate_url

BODY = b'{"url":"https://example.com/login"}'
SUCCESS = {"scan_status": "completed", "llm_summary": {"status": "skipped"}}


def delivery(body=BODY, *, retry=0, message_id=None):
    return SimpleNamespace(
        body=body,
        headers={"x-delivery-count": retry},
        redelivered=retry > 0,
        message_id=message_id,
        ack=AsyncMock(),
        reject=AsyncMock(),
        nack=AsyncMock(),
    )


def test_parse_job():
    job = parse_job(b'{"url":"https://example.com/login","message_id":"scan-12345"}')
    assert str(job.url) == "https://example.com/login"
    assert job.message_id == "scan-12345"


@pytest.mark.parametrize(
    "body",
    [
        b"{",
        b"\xff",
        b"{}",
        b'{"url":null}',
        b'{"url":""}',
        b'{"url":"example.com"}',
        b'{"url":"ftp://example.com"}',
        b'{"url":"https:/example.com"}',
        b'{"url":"https:///example.com"}',
        b'{"url":"https://example.com:99999"}',
        b'{"url":"https://user:password@example.com"}',
        b'{"url":["https://example.com"]}',
        b'[{"url":"https://example.com"}]',
        b'{"url":"https://example.com","url":"https://example.org"}',
        b'{"url":"https://example.com","other":NaN}',
    ],
)
def test_invalid_jobs_are_rejected_without_analysis(body):
    with pytest.raises(InvalidJob):
        parse_job(body)
    message = delivery(body)
    analyzer = AsyncMock()
    asyncio.run(Consumer(3, analyzer).process(message))
    message.reject.assert_awaited_once_with(requeue=False)
    message.ack.assert_not_awaited()
    message.nack.assert_not_awaited()
    analyzer.assert_not_awaited()


def test_awaits_analysis_before_ack():
    message = delivery()

    async def analyzer(url):
        assert url == "https://example.com/login"
        message.ack.assert_not_awaited()
        await asyncio.sleep(0)
        message.ack.assert_not_awaited()
        return SUCCESS

    asyncio.run(Consumer(3, analyzer).process(message))
    message.ack.assert_awaited_once_with()
    message.reject.assert_not_awaited()
    message.nack.assert_not_awaited()


def test_worker_uses_shared_analyzer_and_api_can_run_without_broker(monkeypatch):
    browser = AsyncMock(return_value={"dom": {"title": "Login"}})
    monkeypatch.setattr(analyzer, "inspect", browser)
    monkeypatch.setattr(analyzer, "validate_url", Mock())
    monkeypatch.setattr(analyzer, "run_llm", AsyncMock(return_value={"status": "skipped"}))
    message = delivery()
    asyncio.run(Consumer(3).process(message))
    browser.assert_awaited_once_with("https://example.com/login", True)
    message.ack.assert_awaited_once_with()

    async def request():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            health = await client.get("/health")
            assert health.json() == {"status": "ok"}
            return await client.post(
                "/analyze", json={"url": "https://example.com/login", "include_screenshot": False}
            )

    response = asyncio.run(request())
    assert response.status_code == 200
    assert response.json()["page_title"] == "Login"
    browser.assert_awaited_with("https://example.com/login", False)


@pytest.mark.parametrize("attempt,limit,requeue", [(0, 3, True), (2, 3, True), (3, 3, False), (0, 0, False)])
def test_analyzer_failure_retries_or_dead_letters(attempt, limit, requeue, caplog):
    message = delivery(retry=attempt)
    analyzer = AsyncMock(side_effect=RuntimeError("secret-api-key"))
    with caplog.at_level(logging.INFO):
        asyncio.run(Consumer(limit, analyzer).process(message))
    analyzer.assert_awaited_once_with("https://example.com/login")
    message.reject.assert_awaited_once_with(requeue=requeue)
    message.ack.assert_not_awaited()
    message.nack.assert_not_awaited()
    assert "secret-api-key" not in caplog.text
    expected_event = "rabbitmq_retry_scheduled" if requeue else "rabbitmq_dead_letter_requested"
    assert expected_event in caplog.text


@pytest.mark.parametrize(
    "report",
    [
        {"scan_status": "partial_or_failed", "llm_summary": {"status": "completed"}},
        {"scan_status": "completed", "llm_summary": {"status": "error"}},
    ],
)
def test_failed_report_is_retried(report):
    message = delivery()
    asyncio.run(Consumer(3, AsyncMock(return_value=report)).process(message))
    message.reject.assert_awaited_once_with(requeue=True)
    message.ack.assert_not_awaited()


@pytest.mark.parametrize(
    "error,requeue",
    [
        (HTTPException(400, "Private network"), False),
        (TemporaryDNSFailure(400, "Try again"), True),
        (HTTPException(429, "Rate limited"), True),
    ],
)
def test_analyzer_url_and_transient_errors(error, requeue):
    message = delivery()
    asyncio.run(Consumer(3, AsyncMock(side_effect=error)).process(message))
    message.reject.assert_awaited_once_with(requeue=requeue)
    message.ack.assert_not_awaited()


def test_temporary_dns_error_preserves_http_response(monkeypatch):
    lookup = Mock(side_effect=socket.gaierror(socket.EAI_AGAIN, "Try again"))
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    with pytest.raises(TemporaryDNSFailure) as error:
        validate_url("https://example.com/login")
    assert error.value.status_code == 400
    assert error.value.detail == "Hostname could not be resolved."


def test_redelivery_after_failed_ack_reuses_success():
    first = delivery(b'{"url":"https://example.com/login","message_id":"scan-1"}')
    second = delivery(retry=1, message_id="scan-1")
    different_url = delivery(b'{"url":"https://example.org","message_id":"scan-1"}')
    first.ack.side_effect = ConnectionError
    analyzer = AsyncMock(return_value=SUCCESS)

    async def process():
        consumer = Consumer(3, analyzer)
        with pytest.raises(ConnectionError):
            await consumer.process(first)
        await consumer.process(second)
        await consumer.process(different_url)

    asyncio.run(process())
    assert analyzer.await_count == 2
    for message in (first, second, different_url):
        message.ack.assert_awaited_once_with()
        message.reject.assert_not_awaited()
        message.nack.assert_not_awaited()


def test_jobs_without_id_are_independent():
    analyzer = AsyncMock(return_value=SUCCESS)

    async def process():
        consumer = Consumer(3, analyzer)
        await consumer.process(delivery())
        await consumer.process(delivery())

    asyncio.run(process())
    assert analyzer.await_count == 2


def test_durable_queue_routes_terminal_rejections_to_dlq():
    connection = Mock()
    channel = AsyncMock()
    connection.channel = AsyncMock(return_value=channel)
    dlx = SimpleNamespace(name="jobs.dlx")
    dlq = SimpleNamespace(name="jobs.dlq", bind=AsyncMock())
    queue = SimpleNamespace(name="jobs")
    channel.declare_exchange.return_value = dlx
    channel.declare_queue.side_effect = [dlq, queue]
    config = Settings(rabbitmq_queue="jobs", rabbitmq_retry_limit=5, rabbitmq_prefetch_count=2)

    assert asyncio.run(declare_queue(connection, config)) is queue
    channel.set_qos.assert_awaited_once_with(prefetch_count=2)
    assert channel.declare_exchange.await_args.kwargs["durable"]
    dlq.bind.assert_awaited_once_with(dlx, routing_key="jobs.dlq")
    dlq_call, source_call = channel.declare_queue.await_args_list
    assert dlq_call.args == ("jobs.dlq",)
    assert dlq_call.kwargs == {"durable": True, "arguments": {"x-queue-type": "quorum"}}
    assert source_call.args == ("jobs",)
    assert source_call.kwargs["durable"]
    assert source_call.kwargs["arguments"] == {
        "x-queue-type": "quorum",
        "x-dead-letter-exchange": "jobs.dlx",
        "x-dead-letter-routing-key": "jobs.dlq",
        "x-dead-letter-strategy": "at-least-once",
        "x-overflow": "reject-publish",
        "x-delivery-limit": 5,
        "x-delayed-retry-type": "failed",
        "x-delayed-retry-min": 1000,
        "x-delayed-retry-max": 10000,
    }


def test_shutdown_drains_active_job_and_returns_prefetched_job(monkeypatch):
    queue = Mock()
    queue.cancel = AsyncMock()
    connection = Mock()
    active = delivery()
    buffered = delivery()

    async def subscribe(callback, **kwargs):
        assert kwargs["no_ack"] is False
        await callback(active)
        await callback(buffered)
        return "consumer-tag"

    async def scenario():
        stop = asyncio.Event()
        queue.consume = AsyncMock(side_effect=subscribe)
        monkeypatch.setattr(worker, "declare_queue", AsyncMock(return_value=queue))

        async def analyze(_url):
            stop.set()
            await asyncio.sleep(0)
            queue.cancel.assert_not_awaited()
            return SUCCESS

        await asyncio.wait_for(worker.consume(connection, Settings(), Consumer(3, analyze), stop), 1)

    asyncio.run(scenario())
    active.ack.assert_awaited_once_with()
    active.reject.assert_not_awaited()
    buffered.ack.assert_not_awaited()
    buffered.nack.assert_awaited_once_with(requeue=True)
    queue.cancel.assert_awaited_once_with("consumer-tag")


def test_idle_connection_loss_ends_session(monkeypatch):
    queue = Mock(consume=AsyncMock(), cancel=AsyncMock())
    connection = Mock()
    analyzer = AsyncMock()
    monkeypatch.setattr(worker, "declare_queue", AsyncMock(return_value=queue))

    async def scenario():
        stop = asyncio.Event()

        async def subscribe(*_args, **_kwargs):
            disconnect = connection.close_callbacks.add.call_args.args[0]
            asyncio.get_running_loop().call_soon(disconnect)
            return "consumer-tag"

        queue.consume.side_effect = subscribe
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(
                worker.consume(connection, Settings(), Consumer(3, analyzer), stop), 1
            )

    asyncio.run(scenario())
    analyzer.assert_not_awaited()
    queue.cancel.assert_not_awaited()


def test_reconnects_after_connect_and_session_failures(monkeypatch):
    connection = AsyncMock()
    connection.__aenter__.return_value = connection
    connect = AsyncMock(side_effect=[ConnectionError, connection, connection])
    monkeypatch.setattr(worker, "connect", connect)
    monkeypatch.setattr(worker, "RECONNECT_DELAY", 0)

    async def scenario():
        stop = asyncio.Event()
        sessions = AsyncMock(side_effect=[ConnectionError, None])

        async def consume(*args):
            await sessions(*args)
            stop.set()

        monkeypatch.setattr(worker, "consume", consume)
        config = Settings(rabbitmq_user="test", rabbitmq_password="test")
        await asyncio.wait_for(worker.run(stop, config), 1)
        assert sessions.await_count == 2

    asyncio.run(scenario())
    assert connect.await_count == 3
    assert connection.__aexit__.await_count == 2


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_shutdown_signals_set_stop_event(monkeypatch, sig):
    existing = Mock()
    handlers = {signal.SIGINT: existing, signal.SIGTERM: signal.SIG_DFL}

    def install(signum, handler):
        previous = handlers.get(signum, signal.SIG_DFL)
        handlers[signum] = handler
        return previous

    async def run(stop):
        handlers[sig](sig, None)
        await asyncio.wait_for(stop.wait(), 1)

    monkeypatch.setattr(signal, "signal", install)
    monkeypatch.setattr(signal, "getsignal", handlers.get)
    monkeypatch.setattr(worker, "run", run)
    asyncio.run(worker.run_with_signals())
    assert handlers == {signal.SIGINT: existing, signal.SIGTERM: signal.SIG_DFL}
