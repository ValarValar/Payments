from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import CONNECTION_ERRORS, DatabaseUnavailableError
from app.models import EventType, Outbox, Payment, PaymentStatus
from app.schemas.payment import PaymentCreate


class IdempotencyConflict(Exception):
    pass


class PaymentService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_payment(self, payment_id: UUID) -> Payment | None:
        return await self.session.get(Payment, payment_id)

    @asynccontextmanager
    async def locked_payment(self, payment_id: UUID):
        try:
            async with self.session.begin():
                try:
                    # Другой consumer мог отправить webhook между транзакциями.
                    payment = await self.session.get(
                        Payment, payment_id, with_for_update=True, populate_existing=True
                    )
                except CONNECTION_ERRORS as exc:
                    raise DatabaseUnavailableError("PostgreSQL недоступен") from exc
                if payment is None:
                    raise ValueError(f"Платёж {payment_id} не найден")
                yield payment
        except DBAPIError as exc:
            if exc.connection_invalidated:
                raise DatabaseUnavailableError("Потеряно соединение с PostgreSQL") from exc
            raise

    def set_process_status(self, payment: Payment, status: PaymentStatus) -> None:
        payment.status = status
        payment.processed_at = datetime.now(UTC)

    def mark_webhook_sent(self, payment: Payment) -> None:
        payment.webhook_sent_at = datetime.now(UTC)

    async def create_payment(self, data: PaymentCreate, idempotency_key: str) -> Payment:
        values = {
            "amount": data.amount,
            "currency": data.currency,
            "description": data.description,
            "metadata_": data.metadata,
            "webhook_url": str(data.webhook_url),
        }
        statement = (
            insert(Payment)
            .values(**values, idempotency_key=idempotency_key)
            .on_conflict_do_nothing(index_elements=[Payment.idempotency_key])
            .returning(Payment)
        )

        async with self.session.begin():
            payment = await self.session.scalar(statement)
            if payment is not None:
                self.session.add(Outbox(payment_id=payment.id, event_type=EventType.PAYMENT_CREATED))
            else:
                payment = await self.session.scalar(
                    select(Payment).filter_by(idempotency_key=idempotency_key, **values)
                )
                if payment is None:
                    raise IdempotencyConflict

        return payment
