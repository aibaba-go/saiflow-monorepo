-- One sync database and its writer account (result-sync-db D1, FR-ENTRY-010). Idempotent;
-- run as POSTGRES_USER. db-roles.sh applies it on every deploy for the default sync database;
-- for another one, on the server:
--   SYNC_DB_PASSWORD=… psql -U "$POSTGRES_USER" -d saiflow -v sync_db=… -v sync_user=… -f sync-db.sql
-- The writer may connect only to its own sync database, create temporary tables there (the
-- built-in views of SQL steps) and read and write the tables in public; nothing else.
-- Tests mirror these statements in services/api/tests/integration/sync_fixtures.py.
\set ON_ERROR_STOP on
\getenv sync_password SYNC_DB_PASSWORD
SELECT coalesce(:'sync_password', '') = '' AS missing_sync_password \gset
\if :missing_sync_password
  \echo 'sync-db: SYNC_DB_PASSWORD is empty'
  SELECT 1 / 0;
\endif

SELECT format('CREATE ROLE %I LOGIN', :'sync_user')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'sync_user') \gexec
ALTER ROLE :"sync_user" LOGIN PASSWORD :'sync_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5;

SELECT format('CREATE DATABASE %I', :'sync_db')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'sync_db') \gexec
REVOKE CONNECT, TEMPORARY ON DATABASE :"sync_db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"sync_db" TO :"sync_user";

SELECT current_user AS sync_owner \gset
\connect :"sync_db"
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"sync_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"sync_user";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"sync_user";
-- tables the DBA creates later as POSTGRES_USER
ALTER DEFAULT PRIVILEGES FOR ROLE :"sync_owner" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"sync_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"sync_owner" IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO :"sync_user";
