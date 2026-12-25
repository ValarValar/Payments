import asyncio
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.models import EventType, Outbox, Payment
from tests.base import PAYMENT_DATA, PAYMENTS_URL, PaymentTestCase


class PaymentApiTests(PaymentTestCase):
    async def test_create_and_get_payment(self):
        response = await self.post_payment()
        self.assertEqual(response.status_code, 202)
        created = response.json()
        self.assertEqual(set(created), {"payment_id", "status", "created_at"})
        self.assertEqual(created["status"], "pending")

        details = await self.client.get(f"{PAYMENTS_URL}/{created['payment_id']}")
        self.assertEqual(details.status_code, 200)
        expected = {**PAYMENT_DATA, **created, "processed_at": None, "idempotency_key": "order-42"}
        self.assertEqual(details.json(), expected)

    async def test_concurrent_requests_create_one_payment_and_one_event(self):
        requests = [self.create_payment(key="same-order") for _ in range(5)]
        payment_ids = await asyncio.gather(*requests)
        self.assertEqual(len(set(payment_ids)), 1)

        async with self.sessions() as session:
            payment = (await session.scalars(select(Payment))).one()
            event = (await session.scalars(select(Outbox))).one()
            self.assertEqual(payment.id, payment_ids[0])
            self.assertEqual(event.payment_id, payment.id)
            self.assertEqual(event.event_type, EventType.PAYMENT_CREATED)
            self.assertIsNone(event.published_at)

    async def test_outbox_failure_rolls_back_payment(self):
        async with self.engine.begin() as connection:
            await connection.exec_driver_sql(
                f'ALTER TABLE "{self.schema}".outbox ADD CONSTRAINT reject_event CHECK (false)'
            )
        with self.assertRaises(IntegrityError):
            await self.post_payment()
        async with self.sessions() as session:
            self.assertIsNone(await session.scalar(select(Payment)))

    async def test_same_key_with_different_amount_returns_conflict(self):
        await self.create_payment()
        response = await self.post_payment(amount="99")
        self.assertEqual(response.status_code, 409)

    async def test_metadata_distinguishes_number_and_boolean(self):
        first = await self.post_payment(metadata={"value": 1})
        second = await self.post_payment(metadata={"value": True})
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 409)

    async def test_api_accepts_payments_while_broker_is_offline(self):
        offline_broker = AsyncMock()
        offline_broker.__aenter__.side_effect = ConnectionError()
        with (
            patch("app.messaging.runner.create_broker", return_value=offline_broker),
            self.assertLogs("app.messaging.runner"),
        ):
            async with app.router.lifespan_context(app):
                await asyncio.sleep(0)
                offline_broker.__aenter__.assert_awaited_once()
                await self.create_payment()

        async with self.sessions() as session:
            event = (await session.scalars(select(Outbox))).one()
            self.assertIsNone(event.published_at)

    async def test_client_cannot_set_payment_status(self):
        response = await self.post_payment(status="failed")
        self.assertEqual(response.json()["status"], "pending")

    async def test_unknown_payment_returns_404(self):
        response = await self.client.get(f"{PAYMENTS_URL}/{uuid4()}")
        self.assertEqual(response.status_code, 404)

    async def test_both_endpoints_require_api_key(self):
        del self.client.headers["X-API-Key"]
        missing_key = await self.client.get(f"{PAYMENTS_URL}/{uuid4()}")
        self.client.headers["X-API-Key"] = "wrong"
        invalid_key = await self.post_payment()
        self.assertEqual(missing_key.status_code, 401)
        self.assertEqual(invalid_key.status_code, 401)

    async def test_idempotency_key_is_required(self):
        for key in (None, " ", "a" * 256):
            with self.subTest(key=key):
                headers = {} if key is None else {"Idempotency-Key": key}
                response = await self.client.post(PAYMENTS_URL, headers=headers, json=PAYMENT_DATA)
                self.assertEqual(response.status_code, 422)
                self.assertIn("Idempotency-Key", response.json()["detail"][0]["msg"])

    async def test_invalid_amount_or_currency(self):
        for changes in ({"amount": "0"}, {"amount": "-1"}, {"amount": "0.001"}, {"currency": "GBP"}):
            with self.subTest(changes=changes):
                response = await self.post_payment(**changes)
                self.assertEqual(response.status_code, 422)
