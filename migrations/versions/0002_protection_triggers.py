"""Schutz-Trigger: Audit-Log unveränderbar, Stempel nicht löschbar.

Revision ID: 0002
Revises: 0001
"""
import os

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE OR REPLACE FUNCTION zeit_audit_immutable() RETURNS trigger AS $$
    BEGIN
      RAISE EXCEPTION 'audit_log ist unveraenderbar (% verboten)', TG_OP;
    END $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER audit_log_no_update_delete
      BEFORE UPDATE OR DELETE ON audit_log
      FOR EACH ROW EXECUTE FUNCTION zeit_audit_immutable();
    """)
    op.execute("""
    CREATE TRIGGER audit_log_no_truncate
      BEFORE TRUNCATE ON audit_log
      FOR EACH STATEMENT EXECUTE FUNCTION zeit_audit_immutable();
    """)
    # Stempel: niemals löschen; nach dem Anlegen darf nur noch die Stornierung gesetzt werden
    op.execute("""
    CREATE OR REPLACE FUNCTION zeit_events_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Stempel duerfen nicht geloescht werden, nur storniert';
      END IF;
      IF NEW.user_id IS DISTINCT FROM OLD.user_id OR NEW.kind IS DISTINCT FROM OLD.kind
         OR NEW.ts IS DISTINCT FROM OLD.ts OR NEW.source IS DISTINCT FROM OLD.source
         OR NEW.created_at IS DISTINCT FROM OLD.created_at
         OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
         OR NEW.note IS DISTINCT FROM OLD.note THEN
        RAISE EXCEPTION 'Stempel sind unveraenderbar, nur Stornierung erlaubt';
      END IF;
      IF OLD.voided_at IS NOT NULL THEN
        RAISE EXCEPTION 'Stornierung kann nicht geaendert werden';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql;
    """)
    op.execute("""
    CREATE TRIGGER time_events_guard
      BEFORE UPDATE OR DELETE ON time_events
      FOR EACH ROW EXECUTE FUNCTION zeit_events_guard();
    """)
    op.execute("""
    CREATE TRIGGER time_events_no_truncate
      BEFORE TRUNCATE ON time_events
      FOR EACH STATEMENT EXECUTE FUNCTION zeit_audit_immutable();
    """)

    # Rechte für das eingeschränkte App-Konto (falls APP_DB_USER gesetzt ist)
    app_user = os.environ.get("APP_DB_USER")
    if app_user:
        if not app_user.replace("_", "").isalnum():
            raise ValueError("APP_DB_USER enthält ungültige Zeichen")
        op.execute(f'GRANT USAGE ON SCHEMA public TO "{app_user}"')
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{app_user}"')
        op.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM "{app_user}"')
        op.execute(f'REVOKE DELETE, TRUNCATE ON time_events FROM "{app_user}"')
        op.execute(f'REVOKE ALL ON alembic_version FROM "{app_user}"')
        op.execute(f'GRANT SELECT ON alembic_version TO "{app_user}"')
        op.execute(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{app_user}"')


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS time_events_no_truncate ON time_events")
    op.execute("DROP TRIGGER IF EXISTS time_events_guard ON time_events")
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log")
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS zeit_events_guard()")
    op.execute("DROP FUNCTION IF EXISTS zeit_audit_immutable()")
