import pytest

from app.logging_setup import configure_logging
from app.main import create_app
from tests.conftest import get_health

pytestmark = pytest.mark.integration


async def test_password_absent_from_logs_and_response(db_settings, capsys, caplog):  # 003-02
    configure_logging()
    app = create_app(db_settings)
    r = await get_health(app)
    pw = db_settings.db_password.get_secret_value()
    assert pw not in r.text and pw not in caplog.text and pw not in capsys.readouterr().out


async def test_query_pool_diagnostics_do_not_echo_connection_errors(caplog):
    import logging

    from app.integration.pools import ReaderPools

    pools = ReaderPools()
    logging.getLogger("psycopg.pool").warning(
        "error connecting in %r: %s", "query-target-1", "password=reader-sensitive business-json"
    )
    assert "reader-sensitive" not in caplog.text and "business-json" not in caplog.text
    await pools.close_all()
