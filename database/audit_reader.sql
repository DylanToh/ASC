BEGIN;

-- Confirm the intended database
DO $guard$
BEGIN

    IF current_database() <> 'trms_db' THEN

        RAISE EXCEPTION 'Incorrect database';

    END IF;

END $guard$;


-- Create a dedicated audit reader
CREATE ROLE trms_audit_reader
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOREPLICATION
    NOBYPASSRLS;


-- Request the new password securely through psql
\password trms_audit_reader


-- Allow database connection
GRANT CONNECT ON DATABASE trms_db
TO trms_audit_reader;


-- Allow application schema access
GRANT USAGE ON SCHEMA trms
TO trms_audit_reader;


-- Read authorized audit columns
GRANT SELECT (
    id,
    actor_id,
    action,
    resource,
    resource_id,
    created_at
)
ON trms.audit_auditevent
TO trms_audit_reader;


-- Read notification delivery metadata
GRANT SELECT (
    id,
    event_id,
    recipient_id,
    status,
    attempts,
    next_attempt,
    sent_at
)
ON trms.notifications_emailjob
TO trms_audit_reader;


-- Configure default schema
ALTER ROLE trms_audit_reader
IN DATABASE trms_db
SET search_path = trms;


-- Enable read-only transactions by default
ALTER ROLE trms_audit_reader
IN DATABASE trms_db
SET default_transaction_read_only = on;


-- Verify critical permission restrictions
DO $guard$
BEGIN

    IF has_schema_privilege(
        'trms_audit_reader',
        'trms',
        'CREATE'
    )

    OR has_any_column_privilege(
        'trms_audit_reader',
        'trms.audit_auditevent',
        'INSERT,UPDATE'
    )

    OR has_table_privilege(
        'trms_audit_reader',
        'trms.audit_auditevent',
        'DELETE,TRUNCATE'
    )

    OR has_any_column_privilege(
        'trms_audit_reader',
        'trms.notifications_emailjob',
        'INSERT,UPDATE'
    )

    OR has_table_privilege(
        'trms_audit_reader',
        'trms.notifications_emailjob',
        'DELETE,TRUNCATE'
    )

    OR has_any_column_privilege(
        'trms_audit_reader',
        'trms.accounts_user',
        'SELECT'
    )

    OR has_column_privilege(
        'trms_app',
        'trms.audit_auditevent',
        'action',
        'SELECT'
    )

    THEN

        RAISE EXCEPTION
            'Unexpected database privileges detected.';

    END IF;

END $guard$;


COMMIT;