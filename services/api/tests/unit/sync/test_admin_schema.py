import pytest
from pydantic import ValidationError


def body():
    return {
        "name": "PO",
        "host": "127.0.0.1",
        "port": 5432,
        "database": "sync_po",
        "username": "writer",
        "password": "private-password",
        "ssl_mode": "disable",
    }


def test_target_input_defaults_and_secret_repr():
    from app.schemas.sync import SyncTargetIn

    target = SyncTargetIn.model_validate(body())
    assert target.schema_name == "public" and target.description == ""
    assert target.model_dump(by_alias=True)["schema"] == "public"
    assert "private-password" not in repr(target)
    assert SyncTargetIn.model_validate({**body(), "password": None}).password is None
    assert SyncTargetIn.model_validate({**body(), "password": ""}).password == ""


@pytest.mark.parametrize(
    "field,value",
    [
        ("port", 0),
        ("port", 65536),
        ("port", True),
        ("port", "5432"),
        ("ssl_mode", "prefer"),
        ("name", ""),
        ("name", "   "),
        ("host", ""),
        ("database", "a\x00b"),
        ("schema", ""),
        ("username", ""),
    ],
)
def test_target_input_validates_boundary(field, value):
    from app.schemas.sync import SyncTargetIn

    with pytest.raises(ValidationError):
        SyncTargetIn.model_validate({**body(), field: value})
