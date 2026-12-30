import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration


async def test_recurring_payment_constraints(db):
    names = set(
        (
            await db.execute(text("select tablename from pg_tables where schemaname='saiflow_v3'"))
        ).scalars()
    )
    assert {"stripe_customers", "recurring_subscriptions", "stripe_invoices"} <= names
    tenant_id = await db.scalar(
        text("insert into tenants(kind) values('organization') returning id")
    )
    customer_id = await db.scalar(
        text(
            "insert into stripe_customers(tenant_id,livemode,creation_state,"
            "creation_idempotency_key) values(:t,false,'ready','customer-1') returning id"
        ),
        {"t": tenant_id},
    )
    order_id = await db.scalar(
        text(
            "insert into payment_orders(tenant_id,amount,currency,livemode,billing_mode) "
            "values(:t,59900,'thb',false,'subscription') returning id"
        ),
        {"t": tenant_id},
    )
    sql = text(
        "insert into recurring_subscriptions(tenant_id,livemode,customer_id,initial_order_id,"
        "plan_code,period,stripe_price_id,amount,currency,blocking) "
        "values(:t,false,:c,:o,'starter','month','price_month',59900,'thb',true)"
    )
    await db.execute(sql, {"t": tenant_id, "c": customer_id, "o": order_id})
    other_order = await db.scalar(
        text(
            "insert into payment_orders(tenant_id,amount,currency,livemode,billing_mode) "
            "values(:t,59900,'thb',false,'subscription') returning id"
        ),
        {"t": tenant_id},
    )
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(sql, {"t": tenant_id, "c": customer_id, "o": other_order})
    second_tenant = await db.scalar(
        text("insert into tenants(kind) values('organization') returning id")
    )
    second_customer = await db.scalar(
        text(
            "insert into stripe_customers(tenant_id,livemode,creation_idempotency_key) "
            "values(:t,false,'customer-2') returning id"
        ),
        {"t": second_tenant},
    )
    second_order = await db.scalar(
        text(
            "insert into payment_orders(tenant_id,amount,currency,livemode) "
            "values(:t,59900,'thb',false) returning id"
        ),
        {"t": second_tenant},
    )
    await db.execute(sql, {"t": second_tenant, "c": second_customer, "o": second_order})
    invoice_sql = text(
        "insert into stripe_invoices(livemode,stripe_invoice_id,status,amount_paid,total,"
        "currency) values(:live,'in_1','paid',59900,59900,'thb')"
    )
    await db.execute(invoice_sql, {"live": False})
    await db.execute(invoice_sql, {"live": True})
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(invoice_sql, {"live": False})


async def test_migration_preserves_one_time_orders(db):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    from tests.integration.db_fixtures import _migration

    migration = _migration("0035_stripe_recurring_subscriptions.py")

    def migrate(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
            connection.execute(
                text(
                    "insert into payment_orders(reference,amount,currency,livemode,status,"
                    "closed_session_ids,cancelled_at) "
                    "values('legacy-order',59900,'thb',false,'cancelled','[\"cs_old\"]',now())"
                )
            )
            before = connection.execute(
                text(
                    "select reference,status,amount,closed_session_ids,cancelled_at "
                    "from payment_orders where reference='legacy-order'"
                )
            ).one()
            migration.upgrade()
            after = connection.execute(
                text(
                    "select reference,status,amount,closed_session_ids,cancelled_at "
                    "from payment_orders where reference='legacy-order'"
                )
            ).one()
            assert tuple(before) == tuple(after)
            assert (
                connection.scalar(
                    text("select billing_mode from payment_orders where reference='legacy-order'")
                )
                == "one_time"
            )

    connection = await db.connection()
    await connection.run_sync(migrate)


async def test_app_role_can_use_recurring_tables(app_role_db):
    for name in ("stripe_customers", "recurring_subscriptions", "stripe_invoices"):
        await app_role_db.execute(text(f"select id from {name} limit 1"))
