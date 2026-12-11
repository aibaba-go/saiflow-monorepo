import json
import os
import subprocess
import unittest
from pathlib import Path

import psycopg
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "scripts" / "deploy"


class ComposeTests(unittest.TestCase):
    def test_query_replicas_have_isolated_credentials_and_health_checks(self):
        services = yaml.safe_load((DEPLOY / "compose.yaml").read_text(encoding="utf-8"))["services"]
        for number in (1, 2):
            name = f"saiflow-be-query-{number}"
            self.assertIn(name, services)
            service = services[name]
            self.assertEqual(service["image"], services["saiflow-be-api"]["image"])
            self.assertEqual(
                service["command"],
                ["uvicorn", "app.query_main:app", "--host", "0.0.0.0", "--port", "8000"],
            )
            self.assertEqual(service["environment"]["DB_USER"], "saiflow_v3_query")
            self.assertEqual(
                service["environment"]["DB_PASSWORD"],
                "${QUERY_DB_PASSWORD:-${SYNC_DB_PASSWORD:-}}",
            )
            self.assertEqual(service["environment"]["QUERY_REPLICA"], f"query-{number}")
            self.assertNotIn("SYNC_DB_PASSWORD", service["environment"])
            self.assertNotIn("SYNC_READER_PASSWORD", service["environment"])
            self.assertNotIn("ports", service)
            self.assertIn("healthcheck", service)
            self.assertIn(name, services["caddy"]["depends_on"])


class RoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = os.environ["TEST_DB_NAME"]
        if "test" not in cls.database.lower() or os.environ["TEST_DB_HOST"] != "127.0.0.1":
            raise RuntimeError("Only the disposable local test database is permitted")
        cls.env = {
            **os.environ,
            "PGHOST": os.environ["TEST_DB_HOST"],
            "PGPORT": os.environ["TEST_DB_PORT"],
            "PGUSER": os.environ["TEST_DB_USER"],
            "PGPASSWORD": os.environ["TEST_DB_PASSWORD"],
            "PGDATABASE": cls.database,
            "DB_MIGRATE_PASSWORD": "local-migrate",
            "REPORT_DB_PASSWORD": "",
            "QUERY_DB_PASSWORD": "local-query",
            "SYNC_DB_PASSWORD": "local-deploy-writer",
            "SYNC_READER_PASSWORD": "local-deploy-reader",
        }
        cls.admin = psycopg.connect(
            host=cls.env["PGHOST"],
            port=cls.env["PGPORT"],
            user=cls.env["PGUSER"],
            password=cls.env["PGPASSWORD"],
            dbname=cls.database,
            autocommit=True,
        )
        cls.sync_database = "saiflow_test_query_deploy"
        cls.writer = cls.sync_database + "_writer"
        cls.reader = cls.sync_database + "_reader"

    @classmethod
    def tearDownClass(cls):
        cls.admin.execute("ALTER ROLE saiflow_v3_query LOGIN PASSWORD 'local-query'")
        cls.admin.close()

    def apply(self, script, extra=(), overrides=None):
        env = {**self.env, **(overrides or {})}
        env = {key: value for key, value in env.items() if value is not None}
        sql = (DEPLOY / script).read_text(encoding="utf-8")
        sql = sql.replace("ON DATABASE saiflow ", f'ON DATABASE "{self.database}" ')
        result = subprocess.run(
            [os.environ.get("PSQL_BINARY", "psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1", *extra],
            input=sql,
            env=env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_query_role_is_disabled_without_password_and_bounded_when_enabled(self):
        self.apply("db-roles.sql", overrides={"QUERY_DB_PASSWORD": "", "SYNC_DB_PASSWORD": ""})
        row = self.admin.execute(
            "SELECT rolcanlogin FROM pg_roles WHERE rolname='saiflow_v3_query'"
        ).fetchone()
        self.assertEqual(row, (False,))
        self.apply("db-roles.sql")
        row = self.admin.execute(
            "SELECT rolcanlogin, rolconnlimit, rolsuper, rolcreatedb, rolcreaterole, "
            "rolinherit, rolreplication, rolbypassrls FROM pg_roles "
            "WHERE rolname='saiflow_v3_query'"
        ).fetchone()
        self.assertEqual(row, (True, 20, False, False, False, False, False, False))
        with psycopg.connect(
            host=self.env["PGHOST"],
            port=self.env["PGPORT"],
            dbname=self.database,
            user="saiflow_v3_query",
            password="local-query",
            autocommit=True,
        ) as query:
            self.assertEqual(query.execute("SHOW statement_timeout").fetchone(), ("15s",))
            query.execute("SELECT appid FROM saiflow_v3.integration_apps")
            query.execute(
                "INSERT INTO saiflow_v3.integration_query_logs "
                "(request_id, replica, duration_ms, status_code) "
                "VALUES ('deploy-check', 'query-1', 1, 401)"
            )
            query.execute(
                "DELETE FROM saiflow_v3.integration_query_logs WHERE request_id='deploy-check'"
            )
            for sql in (
                "UPDATE saiflow_v3.sync_rules SET api_published=true",
                "DELETE FROM saiflow_v3.integration_apps",
                "CREATE TABLE public.query_should_not_create (id int)",
            ):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    query.execute(sql)

    def test_processing_permissions_survive_rebootstrap(self):
        for _ in range(2):
            self.apply("db-roles.sql")
            for role in ("saiflow_v3_app", "saiflow_v3_query"):
                for table in ("integration_consumptions", "integration_consumption_attempts"):
                    self.assertEqual(
                        self.admin.execute(
                            "SELECT has_table_privilege(%s,%s,'UPDATE'), "
                            "has_table_privilege(%s,%s,'DELETE'), "
                            "has_table_privilege(%s,%s,'TRUNCATE')",
                            (role, "saiflow_v3." + table) * 3,
                        ).fetchone(),
                        (True, False, False),
                    )
                self.assertEqual(
                    self.admin.execute(
                        "SELECT has_table_privilege(%s,%s,'INSERT'), "
                        "has_table_privilege(%s,%s,'UPDATE'), "
                        "has_table_privilege(%s,%s,'DELETE'), "
                        "has_table_privilege(%s,%s,'TRUNCATE')",
                        (role, "saiflow_v3.integration_consumption_changes") * 4,
                    ).fetchone(),
                    (True, False, False, False),
                )

    def test_query_role_reuses_sync_password_without_expanding_writer_access(self):
        args = ["-v", f"sync_db={self.sync_database}", "-v", f"sync_user={self.writer}"]
        self.apply("sync-db.sql", args)
        for password in (None, ""):
            with self.subTest(query_password=password):
                self.apply("db-roles.sql", overrides={"QUERY_DB_PASSWORD": password})
                self.assertEqual(
                    self.admin.execute(
                        "SELECT rolcanlogin FROM pg_roles WHERE rolname='saiflow_v3_query'"
                    ).fetchone(),
                    (True,),
                )
                with psycopg.connect(
                    host=self.env["PGHOST"],
                    port=self.env["PGPORT"],
                    dbname=self.database,
                    user="saiflow_v3_query",
                    password="local-deploy-writer",
                    autocommit=True,
                ) as query:
                    query.execute("SELECT appid FROM saiflow_v3.integration_apps")
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        query.execute("DELETE FROM saiflow_v3.integration_apps")
                self.assertEqual(
                    self.admin.execute(
                        "SELECT has_database_privilege(%s, %s, 'CONNECT')",
                        (self.writer, self.database),
                    ).fetchone(),
                    (False,),
                )
                with self.assertRaises(psycopg.OperationalError):
                    psycopg.connect(
                        host=self.env["PGHOST"],
                        port=self.env["PGPORT"],
                        dbname=self.database,
                        user=self.writer,
                        password="local-deploy-writer",
                    )

    def test_sync_reader_has_only_select_on_existing_and_future_tables(self):
        args = ["-v", f"sync_db={self.sync_database}", "-v", f"sync_user={self.writer}"]
        self.apply("sync-db.sql", args)
        row = self.admin.execute(
            "SELECT rolcanlogin, rolconnlimit, rolsuper, rolcreatedb, rolcreaterole, "
            "rolinherit, rolreplication, rolbypassrls FROM pg_roles WHERE rolname=%s",
            (self.reader,),
        ).fetchone()
        self.assertEqual(row, (True, 12, False, False, False, False, False, False))
        with psycopg.connect(
            host=self.env["PGHOST"],
            port=self.env["PGPORT"],
            user=self.env["PGUSER"],
            password=self.env["PGPASSWORD"],
            dbname=self.sync_database,
            autocommit=True,
        ) as owner:
            owner.execute("CREATE TABLE IF NOT EXISTS public.deployment_orders (id int)")
            owner.execute("TRUNCATE public.deployment_orders")
            owner.execute("INSERT INTO public.deployment_orders VALUES (7)")
            owner.execute(
                psycopg.sql.SQL(
                    "GRANT INSERT, UPDATE, DELETE ON public.deployment_orders TO {}"
                ).format(psycopg.sql.Identifier(self.reader))
            )
            owner.execute("DROP TABLE IF EXISTS public.future_orders")
            self.apply("sync-db.sql", args)
            owner.execute("CREATE TABLE public.future_orders (id int)")
        with psycopg.connect(
            host=self.env["PGHOST"],
            port=self.env["PGPORT"],
            dbname=self.sync_database,
            user=self.reader,
            password="local-deploy-reader",
            autocommit=True,
        ) as reader:
            self.assertEqual(
                reader.execute("SHOW default_transaction_read_only").fetchone(), ("on",)
            )
            self.assertEqual(
                reader.execute("SELECT id FROM public.deployment_orders").fetchall(), [(7,)]
            )
            reader.execute("SELECT id FROM public.future_orders")
            reader.execute("SET default_transaction_read_only=off")
            for sql in (
                "INSERT INTO public.deployment_orders VALUES (8)",
                "UPDATE public.deployment_orders SET id=8",
                "DELETE FROM public.deployment_orders",
                "CREATE TABLE public.reader_should_not_create (id int)",
                "CREATE TEMP TABLE reader_should_not_create (id int)",
            ):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    reader.execute(sql)
        self.apply("sync-db.sql", args, overrides={"SYNC_READER_PASSWORD": ""})
        self.assertEqual(
            self.admin.execute(
                "SELECT rolcanlogin FROM pg_roles WHERE rolname=%s", (self.reader,)
            ).fetchone(),
            (False,),
        )


class CaddyTests(unittest.TestCase):
    def test_compiled_integration_routes_and_log_redaction(self):
        env = {
            **os.environ,
            "APP_HOST": "app.localhost",
            "ADMIN_HOST": "admin.localhost",
            "LINE_HOST": "line.localhost",
        }
        result = subprocess.run(
            [
                os.environ.get("CADDY_BINARY", "caddy"),
                "adapt",
                "--config",
                str(DEPLOY / "Caddyfile"),
                "--adapter",
                "caddyfile",
            ],
            env=env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(result.stdout)
        found = []

        def visit(node):
            if isinstance(node, dict):
                if node.get("match") == [{"path": ["/api/integration/*"]}]:
                    found.append(node)
                for value in node.values():
                    visit(value)
            elif isinstance(node, list):
                for value in node:
                    visit(value)

        visit(config["apps"]["http"]["servers"])
        self.assertEqual(len(found), 1)
        proxy = found[0]["handle"][0]["routes"][0]["handle"][0]
        self.assertEqual(proxy["handler"], "reverse_proxy")
        self.assertEqual(
            proxy["upstreams"],
            [{"dial": "saiflow-be-query-1:8000"}, {"dial": "saiflow-be-query-2:8000"}],
        )
        self.assertEqual(proxy["load_balancing"]["selection_policy"]["policy"], "round_robin")
        self.assertEqual(proxy["health_checks"]["active"]["uri"], "/api/integration/healthz")
        self.assertGreater(proxy["health_checks"]["passive"]["fail_duration"], 0)
        filters = []
        for log in config["logging"]["logs"].values():
            if log.get("encoder", {}).get("format") == "filter":
                filters.append(log["encoder"]["fields"])
        self.assertTrue(filters)
        for fields in filters:
            self.assertEqual(fields["request>headers>Appsecret"], {"filter": "delete"})
            self.assertEqual(fields["request>headers>Appid"], {"filter": "delete"})


if __name__ == "__main__":
    unittest.main()
