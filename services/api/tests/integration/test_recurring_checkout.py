import asyncio

import pytest
from sqlalchemy import text

from tests.integration.tenancy_helpers import tenant
from tests.integration.test_payment_orders import PAYMENTS, setup_payment

pytestmark = pytest.mark.integration


async def test_checkout_unknown_result_recovers_same_attempt(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    fake.lose_checkout_response = True
    response = await owner.post(
        PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
    )
    assert response.status_code == 503
    reserved = (
        await db.execute(text("select id,reference,checkout_request from payment_orders"))
    ).one()
    from app.services.recurring_payment_service import recover_checkout

    restored, payment_url = await recover_checkout(db, fake, reserved.id)
    assert restored.id == reserved.id and restored.reference == reserved.reference
    assert restored.checkout_request == reserved.checkout_request
    assert payment_url == fake.sessions["cs_1"]["url"]
    assert len(fake.customers) == len(fake.sessions) == 1


async def test_old_unknown_attempt_never_replays_creation(api, db, line, mail):
    from app.errors import AppError
    from app.services import recurring_payment_service

    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    fake.lose_checkout_response = True
    assert (
        await owner.post(
            PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
        )
    ).status_code == 503
    await db.execute(
        text("update payment_orders set checkout_started_at=now()-interval '25 hours'")
    )
    await db.commit()
    fake.hidden_sessions.add("cs_1")
    before = len(fake.requests)
    order_id = await db.scalar(text("select id from payment_orders"))
    with pytest.raises(AppError):
        await recurring_payment_service.recover_checkout(db, fake, order_id)
    assert len(fake.requests) == before
    assert len(fake.sessions) == 1
    assert await db.scalar(text("select blocking from recurring_subscriptions"))


async def test_two_clients_create_one_payable_checkout(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    responses = await asyncio.gather(
        *[
            owner.post(
                PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
            )
            for _ in range(2)
        ]
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    assert len(fake.customers) == len(fake.sessions) == 1
    assert await db.scalar(text("select count(*) from recurring_subscriptions where blocking")) == 1


async def test_portal_configuration_blocks_new_checkout(api, db, line, mail):
    fake, owner, _, org, _ = await setup_payment(api, db, line, mail)
    fake.portal_config["features"]["subscription_cancel"]["mode"] = "immediately"
    response = await owner.post(
        PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
    )
    assert response.status_code == 409
    assert len(fake.customers) == len(fake.sessions) == 0
