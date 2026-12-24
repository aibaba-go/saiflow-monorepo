import pytest
from sqlalchemy import text

from tests.integration.tenancy_helpers import tenant
from tests.integration.test_payment_orders import PAYMENTS, setup_payment
from tests.integration.test_payment_webhooks import notify
from tests.unit.test_recurring_invoice_period import invoice_fixture

pytestmark = pytest.mark.integration


async def paid_checkout(api, db, line, mail):
    fake, owner, _, org, admin = await setup_payment(api, db, line, mail)
    response = await owner.post(
        PAYMENTS, headers=tenant(org), json={"plan_code": "starter", "period": "month"}
    )
    assert response.status_code == 201, response.text
    order = response.json()["order"]
    session = fake.sessions["cs_1"]
    session.update(status="complete", payment_status="paid", subscription="sub_1")
    fake.subscriptions["sub_1"] = {
        "id": "sub_1",
        "customer": session["customer"],
        "livemode": False,
        "status": "active",
        "cancel_at_period_end": False,
        "metadata": {"reference": session["client_reference_id"]},
        "items": {
            "data": [
                {
                    "id": "si_month",
                    "quantity": 1,
                    "price": {
                        "id": "price_month",
                        "recurring": {"interval": "month", "interval_count": 1},
                    },
                    "current_period_start": 1796083200,
                    "current_period_end": 1798761600,
                }
            ],
            "has_more": False,
        },
    }
    invoice = invoice_fixture()
    invoice.update(
        id="in_1",
        customer=session["customer"],
        livemode=False,
        status="paid",
        amount_paid=2000,
        total=2000,
        currency="usd",
        status_transitions={"paid_at": 1796083210},
        payments={
            "has_more": False,
            "data": [
                {
                    "status": "paid",
                    "amount_paid": 2000,
                    "payment": {"type": "payment_intent", "payment_intent": "pi_1"},
                }
            ],
        },
    )
    fake.invoices["in_1"] = invoice
    fake.intents["pi_1"] = {
        "id": "pi_1",
        "customer": session["customer"],
        "livemode": False,
        "status": "succeeded",
        "currency": "usd",
        "amount_received": 2000,
        "latest_charge": {"refunded": False, "disputed": False},
    }
    return fake, owner, org, admin, order


@pytest.mark.parametrize(
    "event_type,reason", [("charge.refunded", "refunded"), ("charge.dispute.created", "disputed")]
)
async def test_recurring_refund_or_dispute_preserves_rights_and_attention(
    api, db, line, mail, event_type, reason
):
    fake, _, org, _, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_invoice", "invoice.paid", "in_1")).status_code == 200
    assert (
        await notify(api, "evt_charge", event_type, "ch_1", payment_intent="pi_1", livemode=False)
    ).status_code == 200
    row = (
        await db.execute(
            text(
                "select needs_attention,reason,subscription_id from stripe_invoices "
                "where stripe_invoice_id='in_1'"
            )
        )
    ).one()
    assert row.needs_attention and row.reason == reason and row.subscription_id is not None
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )
    assert (
        await db.scalar(
            text("select needs_attention from recurring_subscriptions where tenant_id=:t"),
            {"t": org},
        )
        is True
    )
    assert (await notify(api, "evt_late_paid", "invoice.paid", "in_1")).status_code == 200
    assert (
        await db.scalar(text("select reason from stripe_invoices where stripe_invoice_id='in_1'"))
        == reason
    )


async def test_subscription_created_binds_without_granting_rights(api, db, line, mail):
    _, _, org, _, _ = await paid_checkout(api, db, line, mail)
    assert (
        await notify(api, "evt_created", "customer.subscription.created", "sub_1")
    ).status_code == 200
    assert (
        await db.scalar(
            text("select stripe_subscription_id from recurring_subscriptions where tenant_id=:t"),
            {"t": org},
        )
        == "sub_1"
    )
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 0
    )


async def test_paid_invoice_is_idempotent_across_events_and_recheck(api, db, line, mail):
    fake, _, org, _, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_invoice", "invoice.paid", "in_1")).status_code == 200
    assert (
        await notify(api, "evt_invoice_again", "invoice.payment_succeeded", "in_1")
    ).status_code == 200
    from app.services.recurring_payment_service import reconcile_invoice

    await reconcile_invoice(db, fake, "in_1")
    await db.commit()
    rows = (
        await db.execute(
            text(
                "select id,extract(epoch from starts_at)::bigint,"
                "extract(epoch from ends_at)::bigint from subscriptions where tenant_id=:t"
            ),
            {"t": org},
        )
    ).all()
    assert len(rows) == 1 and tuple(rows[0])[1:] == (1796083200, 1798761600)
    assert await db.scalar(text("select subscription_id from stripe_invoices")) == rows[0].id


async def test_active_subscription_and_unpaid_invoice_grant_nothing(api, db, line, mail):
    fake, _, org, _, _ = await paid_checkout(api, db, line, mail)
    fake.invoices["in_1"]["status"] = "open"
    fake.invoices["in_1"]["amount_paid"] = 0
    assert (
        await notify(api, "evt_active", "customer.subscription.updated", "sub_1")
    ).status_code == 200
    assert (await notify(api, "evt_unpaid", "invoice.payment_failed", "in_1")).status_code == 200
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 0
    )


@pytest.mark.parametrize("mutation", ["customer", "livemode", "amount", "manual_payment", "price"])
async def test_invalid_invoice_preserves_attention_without_entitlement(
    api, db, line, mail, mutation
):
    fake, _, org, _, _ = await paid_checkout(api, db, line, mail)
    invoice = fake.invoices["in_1"]
    if mutation == "customer":
        invoice["customer"] = "cus_other"
    elif mutation == "livemode":
        invoice["livemode"] = True
    elif mutation == "amount":
        invoice["total"] = 1
    elif mutation == "manual_payment":
        invoice["payments"]["data"] = []
    else:
        invoice["lines"]["data"][0]["pricing"]["price_details"]["price"] = "price_other"
    assert (await notify(api, "evt_invalid", "invoice.paid", "in_1")).status_code == 200
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 0
    )
    assert await db.scalar(text("select needs_attention from stripe_invoices")) is True


async def test_late_failure_does_not_revoke_paid_invoice(api, db, line, mail):
    fake, _, org, _, _ = await paid_checkout(api, db, line, mail)
    assert (await notify(api, "evt_paid", "invoice.paid", "in_1")).status_code == 200
    fake.invoices["in_1"].update(status="open", amount_paid=0)
    assert (await notify(api, "evt_late", "invoice.payment_failed", "in_1")).status_code == 200
    assert (
        await db.scalar(text("select count(*) from subscriptions where tenant_id=:t"), {"t": org})
        == 1
    )
    assert await db.scalar(text("select status from stripe_invoices")) == "paid"
