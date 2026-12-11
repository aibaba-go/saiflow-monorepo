import json

import psycopg
import pytest

from app.models import SyncTarget


@pytest.fixture
def target():
    return SyncTarget(
        id=1,
        name="PO",
        host="10.0.0.5",
        port=5432,
        database="sync_po",
        username="writer",
        password_cipher="encrypted-secret",
        ssl_mode="require",
    )


def test_scrub_removes_password_and_host(target):
    from app.sync.worker import error_record

    error = psycopg.OperationalError(
        'connection to server at "10.0.0.5", port 5432 failed: FATAL: '
        'password authentication failed for user "writer" password=s3cret'
    )
    record = error_record(error, target, "s3cret")
    output = json.dumps(record)
    assert "s3cret" not in output and "10.0.0.5" not in output
    assert "encrypted-secret" not in output
    assert record["message"]


@pytest.mark.parametrize(
    "connection",
    [
        "host=10.0.0.5 hostaddr=10.0.0.5 user=writer password=s3cret dbname=sync_po",
        "postgresql://writer:s3cret@10.0.0.5:5432/sync_po",
        "postgres://writer:s3cret@10.0.0.5/sync_po",
        "host='10.0.0.5' user='writer' password='word with spaces'",
    ],
)
def test_scrub_connection_strings_without_decrypted_password(target, connection):
    from app.sync.worker import error_record

    record = error_record(psycopg.OperationalError(connection), target, None)
    message = record["message"]
    assert "10.0.0.5" not in message and "s3cret" not in message
    assert "word with spaces" not in message
    assert "user=" not in message and "password=" not in message
    assert "postgresql://" not in message and "postgres://" not in message


def test_step_failure_keeps_location_and_limits_message(target):
    from app.sync.executor import StepFailure
    from app.sync.worker import error_record

    error = StepFailure(
        step="lines",
        column="qty",
        row_no=2,
        sqlstate="23514",
        message="constraint " * 200,
    )
    record = error_record(error, target, "s3cret")
    assert (record["step"], record["column"], record["row_no"], record["sqlstate"]) == (
        "lines",
        "qty",
        2,
        "23514",
    )
    assert len(record["message"]) <= 1000
