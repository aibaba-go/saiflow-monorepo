import pytest
from pydantic import ValidationError


def test_defaults_and_confirmed_retention():
    from app.integration.runtime import IntegrationRuntime

    runtime = IntegrationRuntime()
    assert runtime.query_timeout_seconds == 10
    assert runtime.default_page_size == 100
    assert runtime.max_page_size == 500
    assert runtime.log_retention_days == 30
    assert runtime.model_config["frozen"]


@pytest.mark.parametrize(
    "values",
    [
        {"default_page_size": 101, "max_page_size": 100},
        {"max_page_size": 501},
        {"pool_max_per_target": 21},
        {"query_timeout_seconds": 0},
        {"log_retention_days": 0},
        {"unknown": 1},
    ],
)
def test_invalid_runtime_rejected(values):
    from app.integration.runtime import IntegrationRuntime

    with pytest.raises(ValidationError):
        IntegrationRuntime(**values)
