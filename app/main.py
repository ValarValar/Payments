import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.errors import validation_error
from app.api.payments import router
from app.database import engine
from app.messaging.runner import run_publisher


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(run_publisher())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await engine.dispose()


app = FastAPI(title="Payments API", redoc_url=None, lifespan=lifespan)
app.add_exception_handler(RequestValidationError, validation_error)
app.include_router(router)
