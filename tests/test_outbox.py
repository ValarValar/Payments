import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from aio_pika.exceptions import DeliveryError
from faststream.rabbit import RabbitExchange, RabbitQueue
from pamqp.commands import Basic
from sqlalchemy import select

from app.messaging.broker import create_broker, payments_queue
from app.messaging.outbox import OutboxPublisher
from app.models import Outbox
from tests.base import PaymentTestCase


class OutboxTests(PaymentTestCase):
    async def test_outbox_commits_each_event(self):
        for key in ("first", "second"):
            await self.create_payment(key)

        broker = AsyncMock()
        publisher = OutboxPublisher(self.sessions, broker)
        broker.publish.side_effect = [Basic.Ack(), TimeoutError(), Basic.Ack()]
        self.assertTrue(await publisher.publish_one())
        with self.assertRaises(TimeoutError):
            await publisher.publish_one()

        async with self.sessions() as session:
            first, second = (await session.scalars(select(Outbox).order_by(Outbox.id))).all()
            self.assertIsNotNone(first.published_at)
            self.assertIsNone(second.published_at)

        self.assertTrue(await publisher.publish_one())
        self.assertFalse(await publisher.publish_one())
        published_ids = [call.kwargs["message_id"] for call in broker.publish.await_args_list]
        self.assertEqual(published_ids, [str(first.id), str(second.id), str(second.id)])

    async def test_publisher_skips_event_locked_by_another_worker(self):
        await self.create_payment()
        broker = AsyncMock()
        publisher = OutboxPublisher(self.sessions, broker)
        async with self.sessions.begin() as session:
            await session.scalar(select(Outbox).with_for_update())
            self.assertFalse(await publisher.publish_one())
        broker.publish.assert_not_awaited()

    async def test_unroutable_event_is_delivered_after_queue_binding(self):
        payment_id = await self.create_payment()
        name = f"test.{uuid4().hex}"
        exchange = RabbitExchange(name, auto_delete=True)
        with patch("app.messaging.outbox.payments_exchange", exchange):
            async with create_broker() as broker:
                publisher = OutboxPublisher(self.sessions, broker)
                declared_exchange = await broker.declare_exchange(exchange)
                queue = await broker.declare_queue(RabbitQueue(name, exclusive=True))
                with self.assertRaises(DeliveryError):
                    await publisher.publish_one()

                async with self.sessions() as session:
                    event = await session.scalar(select(Outbox))
                    self.assertIsNone(event.published_at)

                await queue.bind(declared_exchange, routing_key=payments_queue.name)
                self.assertTrue(await publisher.publish_one())
                self.assertFalse(await publisher.publish_one())
                message = await queue.get(timeout=5)
                async with message.process():
                    self.assertEqual(json.loads(message.body), {"payment_id": str(payment_id)})
                    self.assertEqual(message.message_id, str(event.id))
                    self.assertEqual(message.delivery_mode, 2)
