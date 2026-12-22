BEGIN;

SET LOCAL search_path = trms;


-- Verify database and migration account
DO $guard$
BEGIN

    IF current_database() <> 'trms_db'
       OR current_user <> 'trms_migrator'
       OR current_schema() IS DISTINCT FROM 'trms'
    THEN
        RAISE EXCEPTION 'Unexpected migration environment';
    END IF;

END $guard$;


-- Allow application schema access
GRANT USAGE ON SCHEMA trms TO trms_app;


-- Read-only Django framework tables
GRANT SELECT ON
    django_migrations,
    django_content_type,
    auth_permission,
    auth_group,
    auth_group_permissions,
    accounts_user_user_permissions
TO trms_app;


-- Role membership management
GRANT SELECT, INSERT, DELETE
ON accounts_user_groups
TO trms_app;


-- Session management
GRANT SELECT, INSERT, UPDATE, DELETE
ON django_session
TO trms_app;


-- Application data creation and retrieval
GRANT SELECT, INSERT ON
    accounts_user,
    accounts_rolechangerequest,
    companies_company,
    companies_companyrepresentative,
    companies_registrationreview,
    tenders_tendercategory,
    tenders_tender,
    tenders_tendersubmission,
    documents_document,
    documents_documentversion,
    evaluations_evaluation,
    approvals_approvalstage,
    approvals_approvaldecision,
    notifications_emailjob
TO trms_app;


-- Account management
GRANT UPDATE (
    password,
    last_login,
    first_name,
    last_name,
    email,
    is_active,
    access_version
)
ON accounts_user
TO trms_app;

-- Staff MFA verification
GRANT SELECT
ON accounts_staffdevice
TO trms_app;

GRANT UPDATE (last_step)
ON accounts_staffdevice
TO trms_app;

-- Role change authorization
GRANT UPDATE (
    status,
    reviewer_id,
    reviewed_at
)
ON accounts_rolechangerequest
TO trms_app;


-- Company information
GRANT UPDATE (
    name,
    email,
    phone,
    address,
    status,
    updated_at
)
ON companies_company
TO trms_app;


-- Representative access requests
GRANT SELECT, INSERT
ON companies_accessrequest
TO trms_app;

GRANT UPDATE (state)
ON companies_accessrequest
TO trms_app;


-- Representative revocation
GRANT UPDATE (revoked_at)
ON companies_companyrepresentative
TO trms_app;


-- Tender category management
GRANT UPDATE (name, is_active)
ON tenders_tendercategory
TO trms_app;


-- Tender publication and cancellation
GRANT UPDATE (status)
ON tenders_tender
TO trms_app;


-- Tender submission workflow
GRANT UPDATE (
    proposal,
    amount,
    status,
    submitted_at
)
ON tenders_tendersubmission
TO trms_app;


-- Document inspection results
GRANT UPDATE (
    status,
    inspected_at
)
ON documents_documentversion
TO trms_app;


-- Evaluation results
GRANT UPDATE (
    technical,
    financial,
    remarks,
    revision,
    finalized_at
)
ON evaluations_evaluation
TO trms_app;


-- Notification delivery management
GRANT UPDATE (
    status,
    attempts,
    next_attempt,
    sent_at,
    last_error
)
ON notifications_emailjob
TO trms_app;


-- Restricted audit logging
GRANT INSERT (
    actor_id,
    action,
    resource,
    resource_id,
    created_at
),
SELECT (id)
ON audit_auditevent
TO trms_app;


-- Verify critical permission restrictions
DO $guard$
BEGIN

    IF has_schema_privilege(
        'trms_app', 'trms', 'CREATE'
    )

    OR has_any_column_privilege(
        'trms_app', 'audit_auditevent', 'UPDATE'
    )

    OR has_column_privilege(
        'trms_app', 'audit_auditevent', 'action', 'SELECT'
    )

    OR has_table_privilege(
        'trms_app', 'audit_auditevent', 'DELETE,TRUNCATE'
    )

    OR has_any_column_privilege(
        'trms_app', 'approvals_approvaldecision', 'UPDATE'
    )

    OR has_table_privilege(
        'trms_app', 'approvals_approvaldecision', 'DELETE,TRUNCATE'
    )

    THEN
        RAISE EXCEPTION
            'Unexpected existing privileges. Inspect role grants.';
    END IF;

END $guard$;


COMMIT;