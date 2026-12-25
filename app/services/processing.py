from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PaymentStatus
from app.services.gateway import process_payment
from app.services.payment import PaymentService
from app.services.webhook import send_webhook


class PaymentProcessor:
    def __init__(self, session: AsyncSession):
        self.service = PaymentService(session)

    async def process(self, payment_id: UUID) -> None:
        async with self.service.locked_payment(payment_id) as payment:
            if payment.status == PaymentStatus.PENDING:
                self.service.set_process_status(payment, await process_payment())

        async with self.service.locked_payment(payment_id) as payment:
            if payment.webhook_sent_at is None:
                await send_webhook(payment)
                self.service.mark_webhook_sent(payment)
