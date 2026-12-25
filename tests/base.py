from unittest import IsolatedAsyncioTestCase
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from app.config import settings
from app.database import Base, database_url, get_session
from app.main import app

PAYMENTS_URL = "/api/v1/payments"
PAYMENT_DATA = {
    "amount": "125.50",
    "currency": "RUB",
    "description": "Order 42",
    "metadata": {"order": 42},
    "webhook_url": "https://example.org/hook",
}


class PaymentTestCase(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = f"test_{uuid4().hex}"
        self.engine = create_async_engine(
            database_url, execution_options={"schema_translate_map": {None: self.schema}}
        )
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as connection:
            await connection.execute(CreateSchema(self.schema))
            await connection.run_sync(Base.metadata.create_all)
        self.addAsyncCleanup(self.drop_schema)

        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        app.dependency_overrides[get_session] = self.get_test_session
        self.addCleanup(app.dependency_overrides.pop, get_session)

        self.client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": settings.api_key},
        )
        self.addAsyncCleanup(self.client.aclose)

    async def drop_schema(self):
        async with self.engine.begin() as connection:
            await connection.execute(DropSchema(self.schema, cascade=True))

    async def get_test_session(self):
        async with self.sessions() as session:
            yield session

    async def post_payment(self, key="order-42", **changes):
        return await self.client.post(
            PAYMENTS_URL,
            headers={"Idempotency-Key": key},
            json={**PAYMENT_DATA, **changes},
        )

    async def create_payment(self, key="order-42"):
        response = await self.post_payment(key)
        self.assertEqual(response.status_code, 202, response.text)
        return UUID(response.json()["payment_id"])
