from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from forge.config import get_settings


settings = get_settings()

async_engine = create_async_engine(settings.database_url, pool_pre_ping=True)
async_sessionmaker = async_sessionmaker(async_engine, expire_on_commit=False, class_=AsyncSession)
