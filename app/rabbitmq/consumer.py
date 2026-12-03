import json
import logging
import traceback
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from aio_pika.abc import AbstractIncomingMessage
from fastapi import HTTPException
from pydantic import HttpUrl

from ..analyzer import analyze
from ..url_safety import TemporaryDNSFailure

logger = logging.getLogger(__name__)
Analyzer = Callable[[str], Awaitable[Mapping[str, Any]]]
RECENT_COMPLETIONS = 4096


class InvalidJob(ValueError):
    """A message that cannot be analyzed."""


class IncompleteAnalysis(RuntimeError):
    """The analyzer returned a report with a failed stage."""


@dataclass(frozen=True)
class Job:
    url: HttpUrl
    message_id: str | None


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return fields


def reject_non_json_constant(_token: str) -> None:
    raise ValueError("Invalid JSON constant")


def parse_job(body: bytes) -> Job:
    try:
        payload = json.loads(
            body, object_pairs_hook=unique_fields, parse_constant=reject_non_json_constant
        )
    except (ValueError, RecursionError):
        raise InvalidJob("invalid_json") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("url"), str):
        raise InvalidJob("expected_one_url")

    raw_url = payload["url"]
    try:
        authority = urlsplit(raw_url).netloc
        url = HttpUrl(raw_url)
    except ValueError:
        raise InvalidJob("invalid_url") from None
    if url.username is not None or url.password is not None:
        raise InvalidJob("embedded_credentials")
    # HttpUrl normalizes some malformed values, including missing slashes.
    if (
        not raw_url.lower().startswith(("http://", "https://"))
        or not authority
        or "\\" in authority
        or any(char.isspace() or ord(char) < 32 for char in raw_url)
        or url.port == 0
    ):
        raise InvalidJob("expected_absolute_url")

    message_id = payload.get("message_id")
    if message_id is not None and (
        not isinstance(message_id, str) or not message_id.strip() or len(message_id) > 255
    ):
        raise InvalidJob("invalid_message_id")
    return Job(url, message_id)


def log_failure(event: str, error: Exception) -> None:
    # Exception messages and locals can contain URLs, API keys, or credentials.
    frames = traceback.extract_tb(error.__traceback__)
    location = " > ".join(f"{frame.name}:{frame.lineno}" for frame in frames)
    logger.error("%s error_type=%s stack=%s", event, type(error).__name__, location)


class Consumer:
    def __init__(self, retry_limit: int, analyzer: Analyzer = analyze) -> None:
        self.retry_limit = retry_limit
        self.analyzer = analyzer
        self.completed: OrderedDict[tuple[str, str], None] = OrderedDict()

    async def process(self, message: AbstractIncomingMessage) -> None:
        headers = message.headers or {}
        delivery_count = headers.get("x-delivery-count", 0) if message.redelivered else 0
        attempt = delivery_count if type(delivery_count) is int and delivery_count >= 0 else 0
        logger.info("rabbitmq_message_received retry_count=%d", attempt)
        try:
            job = parse_job(message.body)
        except InvalidJob as exc:
            await self.reject(message, str(exc))
            return

        message_id = job.message_id or message.message_id
        url = str(job.url)
        key = (message_id, url) if message_id else None
        logger.info("rabbitmq_url_extracted scheme=%s has_message_id=%s", job.url.scheme, key is not None)
        if key is not None and key in self.completed:
            self.completed.move_to_end(key)
            await message.ack()
            logger.info("rabbitmq_duplicate_acknowledged")
            return

        try:
            logger.info("rabbitmq_analysis_started retry_count=%d", attempt)
            report = await self.analyzer(url)
            if report["scan_status"] != "completed" or report["llm_summary"]["status"] == "error":
                raise IncompleteAnalysis
        except HTTPException as exc:
            if exc.status_code == 400 and not isinstance(exc, TemporaryDNSFailure):
                await self.reject(message, "url_rejected")
                return
            await self.retry(message, attempt, exc)
            return
        except Exception as exc:
            await self.retry(message, attempt, exc)
            return

        if key is not None:
            # Remember success before ACK in case the connection drops during settlement.
            self.completed[key] = None
            if len(self.completed) > RECENT_COMPLETIONS:
                self.completed.popitem(last=False)
        logger.info("rabbitmq_analysis_completed")
        await message.ack()

    async def reject(self, message: AbstractIncomingMessage, reason: str) -> None:
        await message.reject(requeue=False)
        logger.warning("rabbitmq_message_rejected reason=%s", reason)
        logger.info("rabbitmq_dead_letter_requested reason=%s", reason)

    async def retry(self, message: AbstractIncomingMessage, attempt: int, error: Exception) -> None:
        log_failure("rabbitmq_analysis_failed", error)
        if attempt >= self.retry_limit:
            await self.reject(message, "retry_limit_reached")
            return
        # basic.reject increments the quorum delivery count on RabbitMQ 4.3.
        await message.reject(requeue=True)
        logger.info("rabbitmq_retry_scheduled retry=%d limit=%d", attempt + 1, self.retry_limit)
