from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import psycopg
import pytest

from app.integration.pools import ReaderPools


@pytest.mark.parametrize("error", [psycopg.errors.QueryCanceled, psycopg.errors.UndefinedTable])
async def test_pool_preserves_statement_error_for_safe_http_classification(error):
    class Pool:
        @asynccontextmanager
        async def connection(self):
            yield object()

    pools = ReaderPools()
    pools._pool = AsyncMock(return_value=Pool())
    with pytest.raises(error):
        async with pools.connection(None, None, None):
            raise error("private database diagnostic")
