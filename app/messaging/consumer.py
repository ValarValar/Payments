from typing import Any
from uuid import UUID

from faststream import AckPolicy, Depends, FastStream
from pydantic import BaseModel
from faststream.rabbit.annotations import RabbitBroker, RabbitMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import DatabaseUnavailableError, get_session
from app.messaging.broker import (
    create_broker, dead_letter_exchange, dead_letter_queue, declare_topology,
    payments_exchange, payments_queue, retry_exchange, retry_queues,
)
from app.messaging.retry import retry_on_error
from app.services.processing import PaymentProcessor
from app.services.webhook import WebhookDeliveryError

broker = create_broker()
app = FastStream(broker)


class PaymentMessage(BaseModel):
    payment_id: UUID


@app.on_startup
async def setup_topology() -> None:
    await broker.connect()
    await declare_topology(broker)


@broker.subscriber(payments_queue, payments_exchange, ack_policy=AckPolicy.REJECT_ON_ERROR)
@retry_on_error(
    retry_exchange, retry_queues, dead_letter_exchange, dead_letter_queue,
    source_queue=payments_queue,
    retry_for=(WebhookDeliveryError, DatabaseUnavailableError),
)
async def consume_payment(
    body: Any,
    message: RabbitMessage,
    publisher: RabbitBroker,
    session: AsyncSession = Depends(get_session),
) -> None:
    payment = PaymentMessage.model_validate(body)
    await PaymentProcessor(session).process(payment.payment_id)


if __name__ == "__main__":
    import asyncio

    asyncio.run(app.run())
