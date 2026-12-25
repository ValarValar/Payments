from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.dependencies import check_api_key, get_payment_service
from app.models import Payment
from app.schemas.payment import PaymentAccepted, PaymentCreate, PaymentDetail
from app.services.payment import IdempotencyConflict, PaymentService

router = APIRouter(prefix="/api/v1/payments", dependencies=[Depends(check_api_key)])
Service = Annotated[PaymentService, Depends(get_payment_service)]


@router.post("", status_code=202, response_model=PaymentAccepted)
async def post_payment(
    data: PaymentCreate,
    service: Service,
    idempotency_key: Annotated[str, Header(max_length=255, pattern=r"\S")],
) -> Payment:
    try:
        return await service.create_payment(data, idempotency_key)
    except IdempotencyConflict as exc:
        raise HTTPException(409, "Этот ключ идемпотентности уже использован с другими данными") from exc


@router.get("/{payment_id}", response_model=PaymentDetail)
async def get_payment(payment_id: UUID, service: Service) -> Payment:
    payment = await service.get_payment(payment_id)
    if payment is None:
        raise HTTPException(404, "Платёж не найден")
    return payment
