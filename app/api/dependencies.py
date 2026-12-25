from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.services.payment import PaymentService

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def check_api_key(key: Annotated[str | None, Depends(api_key_header)]) -> None:
    if not key or not compare_digest(key.encode(), settings.api_key.encode()):
        raise HTTPException(status_code=401, detail="API-ключ отсутствует или неверен")


def get_payment_service(session: Annotated[AsyncSession, Depends(get_session)]) -> PaymentService:
    return PaymentService(session)
