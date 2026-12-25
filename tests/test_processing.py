import asyncio
from datetime import UTC, datetime
from unittest.mock import patch

from httpx import AsyncClient, ReadTimeout, Request, Response

from app.models import Payment, PaymentStatus
from app.services.payment import PaymentService
from app.services.processing import PaymentProcessor
from app.services.webhook import WebhookDeliveryError
from tests.base import PAYMENT_DATA, PaymentTestCase


class ProcessingTests(PaymentTestCase):
    async def process(self, payment_id):
        async with self.sessions() as session:
            await PaymentProcessor(session).process(payment_id)

    async def test_lock_refreshes_payment_after_another_worker_sends_webhook(self):
        payment_id = await self.create_payment()
        sent_at = datetime.now(UTC)
        async with self.sessions() as session:
            service = PaymentService(session)
            async with service.locked_payment(payment_id) as payment:
                self.assertIsNone(payment.webhook_sent_at)

            async with self.sessions.begin() as other_session:
                other_payment = await other_session.get(Payment, payment_id)
                other_payment.webhook_sent_at = sent_at

            async with service.locked_payment(payment_id) as refreshed_payment:
                self.assertEqual(refreshed_payment.webhook_sent_at, sent_at)

    async def test_gateway_decline_is_reported_to_client(self):
        payment_id = await self.create_payment()
        with (
            patch("app.services.processing.process_payment", return_value=PaymentStatus.FAILED),
            patch("app.services.processing.send_webhook") as send_webhook,
        ):
            await self.process(payment_id)

        send_webhook.assert_awaited_once()
        notified_payment = send_webhook.await_args.args[0]
        self.assertEqual(notified_payment.status, PaymentStatus.FAILED)
        self.assertIsNotNone(notified_payment.processed_at)

    async def test_webhook_retry_does_not_repeat_payment(self):
        payment_id = await self.create_payment()
        request = Request("POST", PAYMENT_DATA["webhook_url"])
        responses = [
            ReadTimeout("Webhook timed out"),
            Response(503, request=request),
            Response(204, request=request),
        ]
        with (
            patch("app.services.processing.process_payment", return_value=PaymentStatus.SUCCEEDED) as gateway,
            patch.object(AsyncClient, "post", side_effect=responses) as webhook,
        ):
            for _ in range(2):
                with self.assertRaises(WebhookDeliveryError):
                    await self.process(payment_id)

            async with self.sessions() as session:
                payment = await session.get(Payment, payment_id)
                self.assertEqual(payment.status, PaymentStatus.SUCCEEDED)
                self.assertIsNotNone(payment.processed_at)
                self.assertIsNone(payment.webhook_sent_at)

            await asyncio.gather(self.process(payment_id), self.process(payment_id))

        gateway.assert_awaited_once()
        self.assertEqual(webhook.await_count, 3)
        async with self.sessions() as session:
            payment = await session.get(Payment, payment_id)
            self.assertIsNotNone(payment.webhook_sent_at)
