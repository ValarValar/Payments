import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from faststream.rabbit import RabbitExchange, RabbitQueue
from faststream.rabbit.annotations import RabbitBroker, RabbitMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.messaging.broker import create_broker
from app.messaging.consumer import consume_payment
from app.messaging.retry import retry_on_error


class RabbitTests(IsolatedAsyncioTestCase):
    async def test_consumer_receives_rabbitmq_message(self):
        name = f"test.{uuid4().hex}"
        exchange = RabbitExchange(name, auto_delete=True)
        queue = RabbitQueue(name, exclusive=True, routing_key=name)
        handled = asyncio.Event()
        payment_id = uuid4()

        async def process(received_id):
            self.assertEqual(received_id, payment_id)
            handled.set()

        async with create_broker() as broker:
            broker.subscriber(queue, exchange)(consume_payment)
            with patch("app.messaging.consumer.PaymentProcessor") as processor:
                processor.return_value.process = AsyncMock(side_effect=process)
                await broker.start()
                await broker.publish({"payment_id": str(payment_id)}, exchange=exchange, routing_key=name)
                await asyncio.wait_for(handled.wait(), timeout=5)
                self.assertIsInstance(processor.call_args.args[0], AsyncSession)

    async def test_third_failure_sends_message_to_dead_letter_queue(self):
        name = f"test.{uuid4().hex}"
        orders = RabbitQueue(name, exclusive=True)
        dead_letters = RabbitQueue(f"{name}.dlq", exclusive=True)
        exchange = RabbitExchange(name, auto_delete=True)
        delays_ms = (100, 200)
        retry_routes = tuple(
            RabbitQueue(
                f"{name}.retry.{delay_ms}",
                exclusive=True,
                arguments={
                    "x-message-ttl": delay_ms,
                    "x-dead-letter-exchange": name,
                    "x-dead-letter-routing-key": orders.name,
                },
            )
            for delay_ms in delays_ms
        )
        attempts = []

        @retry_on_error(
            exchange, retry_routes, exchange, dead_letters,
            source_queue=orders, retry_for=RuntimeError,
        )
        async def consume_order(body: dict, message: RabbitMessage, publisher: RabbitBroker):
            attempts.append(message.headers.get("attempt", 1))
            raise RuntimeError("Order processing failed")

        async with create_broker() as broker:
            broker.subscriber(orders, exchange)(consume_order)
            declared_exchange = await broker.declare_exchange(exchange)
            for queue in retry_routes:
                retry_queue = await broker.declare_queue(queue)
                await retry_queue.bind(declared_exchange, routing_key=queue.name)
            dead_letter_queue = await broker.declare_queue(dead_letters)
            await dead_letter_queue.bind(declared_exchange, routing_key=dead_letters.name)

            order = {"order_id": str(uuid4())}
            with self.assertLogs("app.messaging.retry"):
                await broker.start()
                await broker.publish(order, exchange=exchange, routing_key=orders.name)
                async with dead_letter_queue.iterator() as messages:
                    failed_order = await asyncio.wait_for(anext(messages), timeout=10)
                    async with failed_order.process():
                        self.assertEqual(json.loads(failed_order.body), order)
                        self.assertEqual(failed_order.headers["attempt"], 3)
                        self.assertEqual(failed_order.headers["original_queue"], orders.name)
                        self.assertEqual(failed_order.headers["error_type"], "RuntimeError")
                        self.assertIn("failed_at", failed_order.headers)

        self.assertEqual(attempts, [1, 2, 3])
