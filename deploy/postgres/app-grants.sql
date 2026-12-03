-- Rechte des eingeschränkten App-Kontos (nach Restore erneut anwenden)
GRANT USAGE ON SCHEMA public TO zeit_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO zeit_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO zeit_app;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM zeit_app;
REVOKE DELETE, TRUNCATE ON time_events FROM zeit_app;
REVOKE DELETE, TRUNCATE ON absences FROM zeit_app;
REVOKE DELETE, TRUNCATE ON absence_documents FROM zeit_app;
REVOKE DELETE, TRUNCATE ON correction_requests FROM zeit_app;
REVOKE ALL ON alembic_version FROM zeit_app;
GRANT SELECT ON alembic_version TO zeit_app;
