#!/bin/sh
# Wird nur beim allerersten Start der Datenbank ausgeführt.
# Legt das eingeschränkte App-Konto an (darf z. B. das Audit-Log nicht ändern).
set -e
case "$APP_DB_PASSWORD" in
  *[!A-Za-z0-9]*|"") echo "APP_DB_PASSWORD muss alphanumerisch sein" >&2; exit 1;;
esac
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
CREATE ROLE zeit_app LOGIN PASSWORD '${APP_DB_PASSWORD}';
REVOKE ALL ON DATABASE "${POSTGRES_DB}" FROM PUBLIC;
GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO zeit_app;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO zeit_app;
ALTER DEFAULT PRIVILEGES FOR ROLE "${POSTGRES_USER}" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO zeit_app;
ALTER DEFAULT PRIVILEGES FOR ROLE "${POSTGRES_USER}" IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO zeit_app;
EOSQL
