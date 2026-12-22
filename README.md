# Tender Registration and Management System (TRMS)

## 1. Project Overview

The Tender Registration and Management System (TRMS) is a
web-based procurement application developed for the Advanced
Software Security assignment at Asia Pacific University (APU).

The system supports company registration, tender publication,
proposal submission, evaluation and multi-level approval.
Security controls are integrated throughout the application
to protect sensitive procurement information and maintain
the integrity of tender decisions.

## 2. System Features

- Company registration and representative management
- Company registration review and approval
- Tender creation and publication
- Tender proposal submission and document versioning
- Tender evaluation and scoring
- Multi-level approval and award decisions
- User account and role administration
- Audit event monitoring
- Background document scanning and email notifications
- Encrypted backup and recovery

## 3. Security Features

- Role-Based Access Control (RBAC)
- Staff multi-factor authentication (TOTP)
- Separation of duties
- Object-level access control
- Secure password hashing and recovery
- Session management and revocation
- Cross-Site Request Forgery (CSRF) protection
- Content Security Policy (CSP)
- Secure HTTP response headers
- Document quarantine and malware scanning
- SHA-256 document integrity verification
- Database least-privilege enforcement
- Restricted audit log access
- Concurrent approval decision protection
- Encrypted backup and recovery verification

## 4. Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python 3.12.3 |
| Web framework | Django 5.2.20 |
| Database | PostgreSQL 19 |
| Frontend | HTML, CSS and Bootstrap |
| Database driver | Psycopg |
| Multi-factor authentication | PyOTP |
| Encryption | Python cryptography |
| Malware scanning | ClamAV |
| Local email testing | Mailpit |
| Backup encryption | 7-Zip |
| Static code analysis | Ruff |
| Dependency vulnerability assessment | pip-audit |
| Version control | Git and GitHub |

## 5. Prerequisites

The application was developed and tested on Windows 11
using PowerShell.

The following software is required to reproduce the full
development environment.

- Python 3.12
- PostgreSQL 19
- Git
- ClamAV with updated signature databases
- Mailpit
- 7-Zip

Visual Studio Code is recommended for development.

### 5.1 Expected Installation Paths

| Component | Location |
|---|---|
| PostgreSQL | `C:\Program Files\PostgreSQL\19\bin` |
| ClamAV | `C:\Program Files\ClamAV` |
| 7-Zip | `C:\Program Files\7-Zip` |
| TRMS application data | `%LOCALAPPDATA%\TRMS` |

Installation paths may require adjustment if the software
is installed in a different directory.

## 6. Installation

### 6.1 Clone the Repository

Open PowerShell in the intended installation directory.

```powershell
git clone https://github.com/DylanToh/ASC.git
cd ASC
```

### 6.2 Create a Virtual Environment

```powershell
py -3.12 -m venv .venv
```

Activate the virtual environment.

```powershell
.\.venv\Scripts\Activate.ps1
```

### 6.3 Install Python Dependencies

```powershell
python -m pip install -r requirements.txt
```

Verify dependency compatibility.

```powershell
python -m pip check
```

The expected output is:

```text
No broken requirements found.
```

### 6.4 Verify the Installation

```powershell
python --version
python -m django --version
```

The development environment uses Python 3.12.3 and
Django 5.2.20.

## 7. PostgreSQL Database Configuration

TRMS uses separate PostgreSQL accounts to enforce database
privilege separation.

| Database Account | Purpose |
|---|---|
| `postgres` | Initial database administration |
| `trms_migrator` | Database migrations and schema management |
| `trms_app` | Application runtime operations |
| `trms_audit_reader` | Restricted access to audit records and notification metadata |

### 7.1 Connect to PostgreSQL

Open PowerShell and run the following command.

```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" `
    -h 127.0.0.1 -U postgres -d postgres
```

Enter the PostgreSQL administrator password when prompted.

### 7.2 Create Database Accounts

Execute the following commands inside PostgreSQL.

```sql
CREATE ROLE trms_migrator
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOREPLICATION
    NOBYPASSRLS;

CREATE ROLE trms_app
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOREPLICATION
    NOBYPASSRLS;
```

Assign a unique password to each account using the interactive
password prompts.

```sql
\password trms_migrator
```

```sql
\password trms_app
```

Store both passwords securely. Do not include database
passwords in source code or version control.

### 7.3 Create the Database

```sql
CREATE DATABASE trms_db
    TEMPLATE template0;

REVOKE ALL ON DATABASE trms_db FROM PUBLIC;

GRANT CONNECT ON DATABASE trms_db
TO trms_migrator, trms_app;
```

Connect to the newly created database.

```sql
\connect trms_db
```

### 7.4 Create the Application Schema

```sql
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA trms
AUTHORIZATION trms_migrator;
```

Configure the default schema for both database accounts.

```sql
ALTER ROLE trms_migrator
IN DATABASE trms_db
SET search_path = trms;

ALTER ROLE trms_app
IN DATABASE trms_db
SET search_path = trms;
```

The migration account owns the application schema.
Application permissions are assigned separately after
Django migrations have been completed.

### 7.5 Verify Database Configuration

```sql
SELECT
    current_database(),
    schema_name,
    schema_owner
FROM information_schema.schemata
WHERE schema_name = 'trms';
```

Expected result:

| current_database | schema_name | schema_owner |
|---|---|---|
| trms_db | trms | trms_migrator |

Exit PostgreSQL.

```sql
\q
```

## 8. Environment Configuration

### 8.1 Create the Environment File

From the project root directory, copy the environment template
if a local configuration file does not already exist.

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
}
```

Open the `.env` file and configure the following values for
local development.

```env
SECRET_KEY=replace_with_generated_secret_key
DEBUG=True
ALLOWED_HOSTS=127.0.0.1,localhost

DB_NAME=trms_db
DB_USER=trms_app
DB_HOST=127.0.0.1
DB_PORT=5432
```

### 8.2 Generate the Django Secret Key

Run the following command inside the activated virtual
environment.

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Copy the generated value into the `SECRET_KEY` field in
the `.env` file and enclose it in single quotes.

The generated key must remain confidential.

Database passwords are requested interactively by the
startup script and relevant management commands.

### 8.3 Generate the MFA Encryption Key

TRMS uses a separate Fernet encryption key to protect
staff authenticator secrets.

Run the following command during initial installation.

```powershell
@'
import os
from pathlib import Path
from cryptography.fernet import Fernet

directory = Path(os.environ["LOCALAPPDATA"]) / "TRMS"
directory.mkdir(parents=True, exist_ok=True)

key_file = directory / "mfa.key"

if key_file.exists():
    print("Existing MFA key preserved.")
else:
    with key_file.open("xb") as file:
        file.write(Fernet.generate_key())

    print("MFA encryption key created.")
'@ | python -
```

The encryption key is stored at the following location.

```text
%LOCALAPPDATA%\TRMS\mfa.key
```

The MFA encryption key must be protected and backed up
separately.

Replacing or losing this key prevents the application
from decrypting existing staff authenticator secrets.

### 8.4 Initialize the Development Environment

```powershell
.\start.ps1
```

Enter the `trms_app` database password when prompted.

The startup script performs the following operations:

- Validates environment prerequisites.
- Activates the Python virtual environment.
- Requests the application database password.
- Creates missing document storage directories.
- Executes the Django system configuration check.

The following directories are initialized automatically.

```text
%LOCALAPPDATA%\TRMS\storage\private
%LOCALAPPDATA%\TRMS\storage\quarantine
%LOCALAPPDATA%\TRMS\storage\temp
```

Keep this PowerShell session open for the remaining
configuration steps.

## 9. Database Initialization and Access Control

### 9.1 Apply Database Migrations

```powershell
python manage.py migrate
```

Enter the `trms_migrator` password when prompted.

The management command automatically selects the dedicated
migration account to create the required database tables.

### 9.2 Initialize Application Roles

```powershell
python manage.py setup_roles
```

The command creates the required application role groups
without modifying existing group memberships.

### 9.3 Apply Application Database Permissions

Run the following command from the project root directory.

```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" `
    -h 127.0.0.1 `
    -U trms_migrator `
    -d trms_db `
    -v ON_ERROR_STOP=1 `
    -f ".\database\permissions.sql"
```

The permission script grants the application account
access to the required tables and columns while restricting
sensitive database operations.

The script also verifies critical permission restrictions
before committing the changes.

### 9.4 Configure the Audit Reader Account

Run the following command once during initial installation.

```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" `
    -h 127.0.0.1 `
    -U postgres `
    -d trms_db `
    -v ON_ERROR_STOP=1 `
    -f ".\database\audit_reader.sql"
```

Enter the PostgreSQL administrator password followed by a
new password for the `trms_audit_reader` account when prompted.

The script performs the following operations:

- Creates a dedicated audit reader account.
- Grants access to authorized audit columns.
- Grants access to notification delivery metadata.
- Enables read-only transactions by default.
- Verifies restrictions on sensitive database operations.

Both permission scripts should complete with a successful
`COMMIT` message.

### 9.5 Verify Database Initialization

```powershell
python manage.py showmigrations
python manage.py check
```

All applied migrations should display `[X]`.

The expected Django system check output is:

```text
System check identified no issues (0 silenced).
```


## 10. ClamAV and Mailpit Configuration

### 10.1 ClamAV Configuration

TRMS uses ClamAV to inspect uploaded documents before
allowing access to them.

Download and install ClamAV from the official website.

https://www.clamav.net/downloads

The application expects the scanner executable at the
following location.

```text
C:\Program Files\ClamAV\clamscan.exe
```

Create the local signature database directory.

```powershell
$clamRoot = "$env:LOCALAPPDATA\TRMS\clamav"

New-Item -ItemType Directory `
    -Path "$clamRoot\database" `
    -Force
```

Create the FreshClam configuration file if it does not
already exist.

```powershell
if (-not (Test-Path "$clamRoot\freshclam.conf")) {
    "DatabaseMirror database.clamav.net" |
        Set-Content "$clamRoot\freshclam.conf" -Encoding ASCII
}
```

Download or update the official malware signature databases.

```powershell
& "$env:ProgramFiles\ClamAV\freshclam.exe" `
    --config-file="$clamRoot\freshclam.conf" `
    --datadir="$clamRoot\database"
```

Verify the installed signature databases.

```powershell
Get-ChildItem "$clamRoot\database" |
    Select-Object Name, Length, LastWriteTime
```

The following signature databases must be available in
either CVD or CLD format.

| Signature Database | Purpose |
|---|---|
| main | Main malware signature database |
| daily | Frequently updated malware signatures |
| bytecode | Additional malware detection logic |

Verify the scanner version.

```powershell
& "$env:ProgramFiles\ClamAV\clamscan.exe" `
    --database="$clamRoot\database" `
    --version
```

TRMS applies the following document scanning controls:

- Official signature databases only.
- Signature age restriction of seven days.
- Encrypted document detection.
- Scan size restrictions.
- Scanner execution timeout of 90 seconds.
- Explicit confirmation of clean scanning results.

Documents that encounter scanner errors remain unavailable
until successfully processed.

Signature databases should be updated regularly.

### 10.2 Mailpit Configuration

Mailpit provides a local SMTP testing environment for
development and demonstration purposes.

Download Mailpit from its official repository.

https://github.com/axllent/mailpit/releases

Extract the Windows executable and make it available
through the system PATH.

Verify the installation.

```powershell
mailpit version
```

Start Mailpit in a separate PowerShell terminal.

```powershell
mailpit --smtp 127.0.0.1:1025 --listen 127.0.0.1:8025
```

The local email configuration is shown below.

| Configuration | Value |
|---|---|
| SMTP host | 127.0.0.1 |
| SMTP port | 1025 |
| Web interface port | 8025 |
| Default sender | no-reply@trms.test |
| SMTP authentication | Disabled for local testing |

Open the Mailpit web interface.

http://127.0.0.1:8025

Keep Mailpit running while testing email notifications
and password recovery functionality.

The local TRMS background worker restricts email delivery
to the configured local Mailpit endpoint.


## 11. Starting the Application

### 11.1 Create Demonstration Staff Accounts

The application provides a development management command
for creating demonstration staff accounts with multi-factor
authentication.

This command requires DEBUG=True and an unused demonstration
email address.

Run the following commands individually during initial setup.

```powershell
python manage.py setup_demo_officer --account admin1
```

```powershell
python manage.py setup_demo_officer --account admin2
```

```powershell
python manage.py setup_demo_officer --account procurement
```

```powershell
python manage.py setup_demo_officer --account evaluator
```

```powershell
python manage.py setup_demo_officer --account committee1
```

```powershell
python manage.py setup_demo_officer --account committee2
```

```powershell
python manage.py setup_demo_officer --account committee3
```

For each account:

1. Enter the migration database password.
2. Create and confirm a staff account password.
3. Register the generated private setup key in a compatible
   authenticator application.
4. Enter the current authenticator code.
5. Wait for the next authenticator code before signing in.

Passwords and authenticator setup keys must remain confidential.

### 11.2 Demonstration Account Roles

| Account | Intended Role | Assignment Method |
|---|---|---|
| admin1@example.test | System Administrator | Initial provisioning |
| admin2@example.test | System Administrator | Initial provisioning |
| procurement@example.test | Procurement Officer | Initial provisioning |
| evaluator@example.test | Evaluation Officer | Administrative approval |
| committee1@example.test | Approval Committee | Administrative approval |
| committee2@example.test | Approval Committee | Administrative approval |
| committee3@example.test | Approval Committee | Administrative approval |

Company representatives can register through the public
company registration interface.

### 11.3 Start the Django Development Server

Open PowerShell in the project root directory.

```powershell
.\start.ps1
```

Enter the application database password when prompted.

Start the development server.

```powershell
python manage.py runserver
```

Enter the audit reader database password when prompted.

The application will be available at:

http://127.0.0.1:8000/

### 11.4 Start Background Workers

Open another PowerShell terminal in the project root
directory.

```powershell
.\start.ps1
```

Start the background workers.

```powershell
python manage.py run_workers
```

The background workers process document inspection and
email notification queues independently.

| Worker | Batch Limit |
|---|---:|
| Document inspection | 2 |
| Email notification delivery | 10 |

Each worker waits 10 seconds between processing batches.

For a single processing cycle, use the following command.

```powershell
python manage.py run_workers --once
```

Press Ctrl+C to stop continuous background processing.

### 11.5 Assign Remaining Staff Roles

After starting the application, complete the administrative
role assignment process.

1. Sign in using the first system administrator account.
2. Open the System Administration dashboard.
3. Navigate to Request an access change.
4. Enter the target staff account email.
5. Select Grant and the appropriate role.
6. Provide a reason for the requested access.
7. Submit the request for review.
8. Sign out and sign in using the second administrator.
9. Review the request under Pending decisions.
10. Approve the request after verifying its details.

Repeat this procedure for the evaluation officer and
all three approval committee members.

The separation of administrative responsibilities prevents
an administrator from approving their own access request.

### 11.6 Application Access Points

| Interface | URL |
|---|---|
| Company login | http://127.0.0.1:8000/ |
| Company registration | http://127.0.0.1:8000/register/ |
| Password recovery | http://127.0.0.1:8000/recover/ |
| Staff login | http://127.0.0.1:8000/staff/ |
| Procurement dashboard | http://127.0.0.1:8000/procurement/ |
| Tender management | http://127.0.0.1:8000/procurement/tenders/ |
| Evaluation dashboard | http://127.0.0.1:8000/evaluations/ |
| Approval dashboard | http://127.0.0.1:8000/approvals/ |
| System administration | http://127.0.0.1:8000/administration/ |
| Audit dashboard | http://127.0.0.1:8000/administration/audit/ |
| Mailpit | http://127.0.0.1:8025/ |

Access to restricted interfaces depends on authentication,
assigned roles and applicable authorization requirements.

### 11.7 Required Running Services

The following services should remain active during a full
system demonstration.

| Service | Function |
|---|---|
| PostgreSQL | Application database |
| Django development server | Web application |
| Mailpit | Local email delivery |
| TRMS background workers | Document inspection and notification processing |

ClamAV is invoked directly by the document inspection worker.
A separate ClamAV daemon is not required.

## 12. Security Testing and Verification

TRMS includes automated regression tests and separate
integration exercises to verify application functionality
and security controls.

### 12.1 Django System Checks

Initialize the development environment before testing.

```powershell
.\start.ps1
```

Run the Django configuration check.

```powershell
python manage.py check
```

Verify that model changes have corresponding migrations.

```powershell
python manage.py makemigrations --check --dry-run --settings=trms.test_settings
```

### 12.2 Automated Regression Testing

Execute the complete automated regression suite.

```powershell
python manage.py test --settings=trms.test_settings -v 1
```

For detailed test results, use the following command.

```powershell
python manage.py test --settings=trms.test_settings -v 2
```

The application uses an isolated in-memory SQLite database
and an in-memory email backend for the standard test suite.

The current verified test baseline contains 68 passing tests.

| Module | Security and Functional Coverage |
|---|---|
| Accounts | Authentication, MFA, session security and password recovery |
| Administration | Dual authorization and transaction rollback |
| Companies | Registration approval and representative access |
| Documents | Upload validation, scanning and download authorization |
| Tenders | Company isolation, deadlines and duplicate submissions |
| Evaluations | Assignment restrictions and evaluation integrity |
| Approvals | Approval sequence and unauthorized decision prevention |
| Audit | Access restrictions, event integrity and notification retries |

### 12.3 Additional Security Test Cases

| Test ID | Test Scenario | Verification Method |
|---|---|---|
| T01 | Session revocation following account reactivation | Automated test |
| T02 | Cross-company data isolation | Automated test |
| T03 | Document scanner failure and recovery | Automated test |
| T04 | Company registration approval enforcement | Automated test |
| T05 | Concurrent approval decisions | PostgreSQL integration exercise |
| T06 | Administrator privilege removal during pending requests | Automated test |
| T07 | Administrative transaction and audit rollback | Automated test |
| T08 | Duplicate submission and notification recovery | Automated and SMTP integration tests |

### 12.4 PostgreSQL Concurrency Testing

The PostgreSQL concurrency exercise verifies competing
approval decisions using a temporary PostgreSQL database.

```powershell
python -m database.t05
```

Enter the PostgreSQL administrator and migration account
passwords when requested.

The exercise verifies that:

- Competing transactions are serialized.
- Only one decision is committed at each approval level.
- Duplicate decisions are prevented.
- Each committed decision produces one corresponding
  audit event and one queued notification.
- Further approval is blocked following rejection.

The expected completion message is:

```text
T05 PostgreSQL concurrency exercise passed.
```

The temporary database is removed after the exercise.

### 12.5 SMTP Failure and Recovery Testing

The SMTP integration exercise uses a temporary Mailpit
instance to simulate email delivery failure and recovery.

Ensure that mailpit.exe is accessible through the
system PATH.

```powershell
python manage.py test notifications.t08.T08 --settings=trms.test_settings -v 1
```

The exercise verifies that:

- A duplicate submission retains the original tender bid.
- Only one submission audit event is generated.
- Only one notification job is created.
- Failed email delivery remains pending.
- Premature retries are prevented.
- Successful delivery occurs after SMTP recovery.

The exercise includes an approximately 60-second retry delay.

When prompted, open the displayed temporary Mailpit URL
to inspect the delivered notification. Press Enter to
complete the exercise.

For unattended execution, use:

```powershell
"" | python manage.py test notifications.t08.T08 --settings=trms.test_settings -v 1
```

### 12.6 Static Code Analysis

A separate assessment environment can be created to avoid
modifying application dependencies.

```powershell
py -3.12 -m venv "$env:LOCALAPPDATA\TRMS\assessment"

$assessment = "$env:LOCALAPPDATA\TRMS\assessment\Scripts\python.exe"

& $assessment -m pip install ruff==0.17.8 pip-audit==2.10.1
```

Run Ruff against the application source code.

```powershell
& $assessment -m ruff check `
    accounts companies documents tenders evaluations `
    approvals audit notifications trms database manage.py `
    --extend-exclude migrations `
    --no-cache
```

The generated Django migration files are excluded from
the source code assessment.

### 12.7 Dependency Vulnerability Assessment

Run pip-audit against the pinned project requirements.

```powershell
& $assessment -m pip_audit -r requirements.txt --no-deps --disable-pip
```

The assessment checks the explicitly listed dependencies
against known vulnerability records available at the
time of execution.

Results may change as new vulnerabilities are published.

## 13. Backup and Recovery

TRMS provides encrypted backup and recovery rehearsal
utilities for PostgreSQL records and approved document files.

### 13.1 Backup Prerequisites

The following components are required:

- PostgreSQL 19 command-line utilities.
- 7-Zip.
- Access to the migration database account.
- Access to the private document storage directory.
- Completed document inspections.

Pending or failed document inspections must be resolved
before creating a backup.

### 13.2 Create an Encrypted Backup

Run the following command from the project root directory.

```powershell
python .\database\backup.py
```

Enter the following information when prompted:

1. A new archive passphrase.
2. Confirmation of the archive passphrase.
3. The migration database password.
4. The migration password again for pg_dump.

The archive passphrase must contain at least 16 printable
ASCII characters without leading or trailing spaces.

The backup procedure performs the following operations:

- Creates a consistent PostgreSQL database snapshot.
- Excludes active Django session data.
- Identifies cleared document versions.
- Excludes rejected document files.
- Verifies document sizes and SHA-256 hashes.
- Encrypts archive contents and filenames.
- Tests the encrypted archive.
- Generates an archive SHA-256 hash.

Backup archives are stored outside the project repository.

```text
%LOCALAPPDATA%\TRMS\backups
```

The archive follows the naming convention below.

```text
TRMS-YYYYMMDD-HHMMSS-ffffff.7z
```

### 13.3 Verify Backup Integrity

List the available backup archives.

```powershell
Get-ChildItem "$env:LOCALAPPDATA\TRMS\backups" |
    Select-Object Name, Length, LastWriteTime
```

Calculate their SHA-256 hashes.

```powershell
Get-ChildItem "$env:LOCALAPPDATA\TRMS\backups" -Filter "*.7z" |
    Get-FileHash -Algorithm SHA256 |
    Format-List
```

Compare the calculated hash against the trusted hash
recorded during backup creation.

Store the archive passphrase and trusted hash separately
from the backup archive.

### 13.4 Recovery Rehearsal

Run the recovery rehearsal using the backup filename and
its previously recorded SHA-256 hash.

```powershell
python .\database\rehearse.py "<archive-filename>" "<trusted-sha256-hash>"
```

Replace both placeholders with the corresponding backup
information.

The recovery procedure performs the following checks:

- Archive filename and SHA-256 verification.
- Archive decryption.
- Temporary PostgreSQL database creation.
- Database restoration.
- Document size and integrity verification.
- Evaluation document reference verification.
- Approval audit trail verification.
- Confirmation that active sessions were excluded.
- Temporary database and file cleanup.

The expected completion message is:

```text
Recovery exercise passed. Temporary files removed.
```

### 13.5 Demonstration Dataset Requirements

The existing recovery rehearsal includes application-specific
verification against the following demonstration record.

| Attribute | Expected Value |
|---|---|
| Tender reference | TRMS-2026-IT-001 |
| Company | Nexus Digital Solutions Sdn Bhd |
| Award amount | RM 85,000.00 |
| Submission status | Awarded |
| Approval levels | 3 |
| Restored sessions | 0 |

A backup created from a fresh installation without this
demonstration record will fail the corresponding verification.

The recovery rehearsal restores data into an isolated
temporary database and does not replace the active database.

The MFA encryption key must be backed up separately because
it is not included in the encrypted application archive.

## 14. Deployment Considerations and Limitations

### 14.1 Development Environment

The current implementation is configured for local academic
demonstration and security testing.

The development environment uses:

- Django's development server.
- Local PostgreSQL database services.
- Local ClamAV document inspection.
- Mailpit email simulation.
- Local private document storage.
- Manually started background workers.

### 14.2 Production Deployment Requirements

Before production deployment, the following configurations
must be reviewed and completed.

- Disable Django debug mode.
- Configure the authorized production hostname.
- Configure a trusted HTTPS password recovery origin using
  TRMS_RESET_ORIGIN.
- Install and configure a valid TLS certificate.
- Deploy using a production-ready WSGI or ASGI server.
- Configure production static file delivery.
- Configure secure SMTP delivery and adapt the local-only
  worker configuration.
- Protect database credentials and encryption keys.
- Restrict application storage permissions.
- Configure automatic malware signature updates.
- Configure supervised background worker execution.
- Establish scheduled backups and recovery procedures.
- Configure centralized security logging and monitoring.

### 14.3 Deployment Security Checks

After configuring the production environment, execute:

```powershell
python manage.py check --deploy --fail-level WARNING
```

The production configuration simulation identified two
remaining deployment considerations.

| Warning | Description |
|---|---|
| security.W005 | HSTS inclusion of subdomains remains disabled |
| security.W021 | HSTS preload remains disabled |

These settings are intentionally deferred until the
deployment domain and HTTPS coverage have been verified.

### 14.4 Known Limitations

The current implementation has the following limitations:

- Production HTTPS deployment has not been completed.
- Email delivery has been evaluated through Mailpit.
- Document scanning depends on available ClamAV signatures.
- Background workers require manual startup.
- Standard automated tests use SQLite, with selected
  concurrency scenarios evaluated separately using PostgreSQL.
- Recovery verification depends on the demonstration dataset.
- Backup scheduling and off-site replication remain future
  deployment considerations.
- High-availability infrastructure and large-scale load
  testing have not been implemented.

### 14.5 Sensitive Information

The following information must remain outside the source
code repository:

- Environment configuration files containing secrets.
- Database passwords.
- Django secret keys.
- MFA encryption keys.
- Authenticator setup secrets.
- Uploaded private documents.
- Backup archives and archive passphrases.

The project includes an environment configuration template
and Git exclusion rules to support secure configuration
management.