import asyncio
from datetime import UTC, datetime

from faststream.rabbit import RabbitBroker
from pamqp.commands import Basic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.messaging.broker import payments_exchange, payments_queue
from app.models import EventType, Outbox


class OutboxPublisher:
    def __init__(self, sessions: async_sessionmaker, broker: RabbitBroker):
        self.sessions = sessions
        self.broker = broker

    async def run(self) -> None:
        while True:
            if not await self.publish_one():
                await asyncio.sleep(1)

    async def publish_one(self) -> bool:
        statement = (
            select(Outbox)
            .where(Outbox.published_at.is_(None), Outbox.event_type == EventType.PAYMENT_CREATED)
            .order_by(Outbox.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        async with self.sessions.begin() as session:
            event = await session.scalar(statement)
            if event is None:
                return False

            confirmation = await self.broker.publish(
                {"payment_id": str(event.payment_id)},
                exchange=payments_exchange,
                routing_key=payments_queue.name,
                message_id=str(event.id),
                persist=True,
                mandatory=True,
                timeout=5,
            )
            if not isinstance(confirmation, Basic.Ack):
                raise RuntimeError(f"RabbitMQ не подтвердил событие {event.id}")
            event.published_at = datetime.now(UTC)
        return True
