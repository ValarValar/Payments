import asyncio

from alembic import context

import app.models
from app.database import Base, engine


def run_migrations(connection=None):
    context.configure(
        connection=connection,
        url=engine.url,
        target_metadata=Base.metadata,
        literal_binds=context.is_offline_mode(),
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online():
    async with engine.connect() as connection:
        await connection.run_sync(run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations()
else:
    asyncio.run(run_online())
