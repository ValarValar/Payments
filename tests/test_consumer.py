from unittest.mock import AsyncMock, patch
from uuid import uuid4

from faststream.exceptions import NackMessage
from pamqp.commands import Basic
from sqlalchemy.exc import DBAPIError, IntegrityError, TimeoutError as PoolTimeoutError

from app.messaging.consumer import consume_payment
from app.services.webhook import WebhookDeliveryError
from tests.base import PaymentTestCase


class ConsumerTests(PaymentTestCase):
    async def test_transient_database_errors_retry(self):
        message = AsyncMock()
        message.headers = {}
        message.raw_message.message_id = "42"
        for error in (
            ConnectionRefusedError(), TimeoutError(), PoolTimeoutError(),
            DBAPIError(None, None, Exception(), connection_invalidated=True),
        ):
            publisher = AsyncMock()
            publisher.publish.return_value = Basic.Ack()
            async with self.sessions() as session:
                with patch.object(session, "get", side_effect=error), self.assertLogs("app.messaging.retry"):
                    await consume_payment({"payment_id": str(uuid4())}, message, publisher, session)
            publisher.publish.assert_awaited_once()
            headers = publisher.publish.await_args.kwargs["headers"]
            self.assertEqual(headers["attempt"], 2)
            self.assertEqual(headers["error_type"], "DatabaseUnavailableError")
            self.assertEqual(headers["cause_type"], type(error).__name__)

    async def test_integrity_error_skips_retry(self):
        publisher = AsyncMock()
        async with self.sessions() as session:
            with patch.object(session, "get", side_effect=IntegrityError(None, None, Exception())):
                with self.assertRaises(IntegrityError):
                    await consume_payment(
                        {"payment_id": str(uuid4())}, AsyncMock(), publisher, session
                    )
        publisher.publish.assert_not_awaited()

    async def test_retry_publish_failure_requeues_original(self):
        message = AsyncMock()
        message.headers = {}
        message.raw_message.message_id = "42"
        publisher = AsyncMock()
        publisher.publish.side_effect = ConnectionError("test")
        async with self.sessions() as session:
            with (
                patch("app.messaging.consumer.PaymentProcessor") as processor,
                self.assertLogs("app.messaging.retry"),
            ):
                processor.return_value.process = AsyncMock(side_effect=WebhookDeliveryError())
                with self.assertRaises(NackMessage) as raised:
                    await consume_payment(
                        {"payment_id": str(uuid4())}, message, publisher, session
                    )
                self.assertTrue(raised.exception.extra_options["requeue"])
