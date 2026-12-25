from collections.abc import AsyncIterator

from asyncpg.exceptions import CannotConnectNowError, PostgresConnectionError, TooManyConnectionsError
from sqlalchemy import URL
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


class Base(DeclarativeBase):
    pass


class DatabaseUnavailableError(Exception):
    pass


CONNECTION_ERRORS = (
    ConnectionError,
    TimeoutError,
    PoolTimeoutError,
    CannotConnectNowError,
    TooManyConnectionsError,
    PostgresConnectionError,
)


database_url = URL.create(
    "postgresql+asyncpg",
    username=settings.postgres_user,
    password=settings.postgres_password,
    host=settings.postgres_host,
    port=settings.postgres_port,
    database=settings.postgres_db,
)
engine = create_async_engine(database_url)
session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session
