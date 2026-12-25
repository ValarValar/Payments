import httpx

from app.models import Payment


class WebhookDeliveryError(Exception):
    pass


async def send_webhook(payment: Payment) -> None:
    payload = {
        "payment_id": str(payment.id),
        "status": payment.status.value,
        "amount": str(payment.amount),
        "currency": payment.currency.value,
        "processed_at": payment.processed_at.isoformat(),
    }
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            response = await client.post(payment.webhook_url, json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise WebhookDeliveryError(
                f"Не удалось отправить webhook для платежа {payment.id}"
            ) from exc
