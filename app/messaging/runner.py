import asyncio
import logging

from app.database import session_factory
from app.messaging.broker import create_broker, declare_topology
from app.messaging.outbox import OutboxPublisher

logger = logging.getLogger(__name__)


async def run_publisher() -> None:
    while True:
        try:
            async with create_broker() as broker:
                await declare_topology(broker)
                publisher = OutboxPublisher(session_factory, broker)
                await publisher.run()
        except Exception:
            logger.exception("Ошибка публикации outbox, повтор через 5 секунд")
            await asyncio.sleep(5)
