import logging
from datetime import UTC, datetime
from functools import wraps

from httpx import HTTPStatusError
from faststream.exceptions import NackMessage
from faststream.rabbit import RabbitExchange, RabbitQueue
from pamqp.commands import Basic

logger = logging.getLogger(__name__)


def retry_on_error(
    retry_exchange: RabbitExchange,
    retry_queues: tuple[RabbitQueue, ...],
    dead_letter_exchange: RabbitExchange,
    dead_letter_queue: RabbitQueue,
    *,
    source_queue: RabbitQueue,
    retry_for: type[Exception] | tuple[type[Exception], ...],
):
    max_attempts = len(retry_queues) + 1

    def decorate(handler):
        @wraps(handler)
        async def wrapper(body, message, publisher, *args, **kwargs):
            try:
                return await handler(body, message, publisher, *args, **kwargs)
            except retry_for as exc:
                logger.exception("Ошибка обработки сообщения в %s", handler.__name__)
                headers = {
                    "original_queue": source_queue.name,
                    "failed_at": datetime.now(UTC).isoformat(),
                    "error_type": type(exc).__name__,
                }
                cause = exc.__cause__
                if cause is not None:
                    headers["cause_type"] = type(cause).__name__
                if isinstance(cause, HTTPStatusError):
                    headers["http_status"] = cause.response.status_code

            attempt = message.headers.get("attempt", 1)
            if type(attempt) is not int or not 1 <= attempt <= max_attempts:
                attempt = max_attempts

            if attempt < max_attempts:
                exchange, queue = retry_exchange, retry_queues[attempt - 1]
                attempt += 1
            else:
                exchange, queue = dead_letter_exchange, dead_letter_queue

            try:
                confirmation = await publisher.publish(
                    body,
                    exchange=exchange,
                    routing_key=queue.name,
                    headers={**headers, "attempt": attempt},
                    message_id=message.raw_message.message_id,
                    persist=True,
                    mandatory=True,
                    timeout=5,
                )
                if not isinstance(confirmation, Basic.Ack):
                    raise RuntimeError("RabbitMQ не подтвердил публикацию")
            except Exception as exc:
                logger.exception("Не удалось отправить сообщение в %s", queue.name)
                raise NackMessage(requeue=True) from exc

        return wrapper

    return decorate
