import httpx
import pytest

from app.dependencies import get_db
from app.main import create_app


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/targets"),
        ("GET", "/targets/defaults"),
        ("POST", "/targets/test"),
        ("POST", "/targets"),
        ("GET", "/targets/1"),
        ("PUT", "/targets/1"),
        ("POST", "/targets/1/status"),
        ("DELETE", "/targets/1"),
        ("GET", "/settings/runtime"),
        ("PUT", "/settings/runtime"),
        ("GET", "/events"),
        ("POST", "/events/retry"),
        ("POST", "/events/delete"),
        ("GET", "/overview"),
        ("POST", "/rules/1/backfill"),
    ],
)
async def test_sync_routes_require_admin_before_body_validation(settings, method, path):
    app = create_app(settings)

    async def db():
        yield object()

    app.dependency_overrides[get_db] = db
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://test",
        headers={"X-Requested-With": "SaiFlow"},
    ) as client:
        response = await client.request(method, f"/api/v1/admin/sync{path}", json={})
    assert response.status_code == 401
