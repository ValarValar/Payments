from fastapi import Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError


async def validation_error(request: Request, exc: RequestValidationError):
    for error in exc.errors():
        if error["loc"] == ("header", "idempotency-key"):
            error["msg"] = "Укажите непустой заголовок Idempotency-Key длиной до 255 символов"
    return await request_validation_exception_handler(request, exc)
