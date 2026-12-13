"""Engine pool wiring (E-6)."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from app.db.session import build_engine
from pydantic import ValidationError
from sqlalchemy.pool import QueuePool


def test_engine_uses_configured_pool_size_overflow_and_recycle() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:secret@127.0.0.1:1/researchos",
        database_pool_size=4,
        database_pool_overflow=6,
        database_pool_recycle_seconds=900,
        database_connect_timeout_seconds=1,
    )
    engine = build_engine(settings)
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 4
        assert engine.pool._max_overflow == 6
        assert engine.pool._recycle == 900
        assert engine.pool._pre_ping is True
    finally:
        engine.dispose()


def test_pool_settings_are_validated() -> None:
    with pytest.raises(ValidationError, match="database_pool_size"):
        Settings(_env_file=None, database_pool_size=0)
    with pytest.raises(ValidationError, match="database_pool_overflow"):
        Settings(_env_file=None, database_pool_overflow=-1)
    with pytest.raises(ValidationError, match="database_pool_recycle_seconds"):
        Settings(_env_file=None, database_pool_recycle_seconds=-1)
