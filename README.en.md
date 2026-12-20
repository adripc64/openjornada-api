> 🇪🇸 [Leer en español](README.md)

# OpenJornada API

Backend API for the OpenJornada system, built with FastAPI and MongoDB.

## 🚀 Features

- **FastAPI**: Modern and fast framework for building APIs with Python
- **MongoDB + Motor**: NoSQL database with async driver for maximum performance
- **JWT Authentication**: For admin users and trackers
- **Request-based Authentication**: For workers registering their work hours
- **Soft Delete**: Logical deletion to maintain data integrity
- **Permission System**: Granular role-based access control
- **Pydantic Validation**: Robust data validation
- **Automatic Timezone**: Correct timezone handling in records
- **Company System**: Multi-company support with associated workers
- **Work Centers**: Optional subdivision of each company (`/api/work-centers`, granular `*_work_centers` permissions); worker assignment to a center **per company** (`PUT /api/workers/{id}/work-center` and bulk `POST /api/workers/bulk-work-center`); every time record stores the historical center snapshot and the monthly report/export includes a "Work center" column
- **Email Sending**: Password recovery via SMTP
- **Incident Management**: Complete reporting and tracking system
- **Backup System**: Automatic backups with multiple backends (S3, SFTP, Local)
- **Reports and Export**: Monthly reports, overtime and export to CSV/XLSX/PDF
- **Labor Inspection Access**: Endpoints for access compliant with Spanish labor law (art. 34.9 Workers' Statute and RD-Ley 8/2019)
- **Integrity Verification**: SHA-256 hash for records and exports
- **Monthly Worker Signature**: Digital signature of monthly records by the worker
- **SMS Reminders**: Automatic SMS sending to workers who forget to clock out (LabsMobile provider)
- **Absence and Leave Management**: Optional per-company module (`absence_management_enabled`) with configurable policy (days/year, working-day or calendar-day accrual, absence types, notice period, half-day/hours, blackout periods, max overlap), single-level request and approval with audit trail and atomic transition, on-the-fly balance, supporting documents in GridFS, validation (overlaps, blackout, balance) and integration with the monthly report (approved days do not count as missing work time). Endpoints `/api/absences` and `/api/absence-policies`
- **Shift Planning**: Optional per-company module (`shift_planning_enabled`) with shift types, a weekly roster edited per cell (draft), publication by range with pending-change tracking, non-blocking warnings (rest under 12 h, approved absence), copy of the previous week, email to affected workers (es/en/ca) and a worker view of their published shifts. Endpoints `/api/shift-types` and `/api/shift-plans`

## 📋 Requirements

- Python 3.11+
- MongoDB 7.0+
- Docker and Docker Compose (recommended)
- Additional dependencies for reports: openpyxl 3.1.2, reportlab 4.1.0

## 🛠️ Installation

### With Docker (Recommended)

```bash
# Clone the repository
cd openjornada-api

# Set up environment variables
cp .env.example .env
# Edit .env with your settings

# Start services
docker-compose up -d

# View logs
docker-compose logs -f api
```

### Without Docker

```bash
# Install dependencies
pip install -r requirements.txt

# Set up environment variables
cp .env.example .env
# Edit .env with your settings

# Make sure MongoDB is running
# mongodb://localhost:27017

# Start the API
python -m api.main
```

## 🔧 Configuration

### Environment Variables

Create a `.env` file based on `.env.example`:

```env
# API Configuration
API_PORT=8000
API_HOST=0.0.0.0
DEBUG=True

# Security
SECRET_KEY=your_secret_key_here  # REQUIRED: the API refuses to start if missing/empty
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

# Login rate limiting (POST /api/token)
LOGIN_RATE_LIMIT=5/minute

# CORS: comma-separated allowed origins (never "*" combined with credentials)
CORS_ALLOWED_ORIGINS=http://localhost:5173,http://localhost:3000,http://localhost:3001

# Database
MONGO_URL=mongodb://mongodb:27017
DB_NAME=time_tracking_db

# SMTP Configuration
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=your_email@example.com
SMTP_PASSWORD=your_password
SMTP_FROM_EMAIL=noreply@example.com
SMTP_FROM_NAME=OpenJornada
EMAIL_APP_NAME=OpenJornada

# SMS Configuration (LabsMobile)
# SMS_ENABLED=false
# SMS_PROVIDER=labsmobile
# SMS_LABSMOBILE_API_TOKEN=  # Base64(username:api_key)
# SMS_SENDER_ID=OpenJornada
# SMS_UNLIMITED_BALANCE=0
```

## 👥 API User Management

The API includes a CLI script for managing admin users:

```bash
# Create user
python -m api.manage_api_users create <username> <email> <role>
# Roles: admin, tracker

# List users
python -m api.manage_api_users list

# Show user details
python -m api.manage_api_users show <username>

# Change role
python -m api.manage_api_users role <username> <new_role>

# Change password
python -m api.manage_api_users password <username>

# Enable/disable user
python -m api.manage_api_users toggle <username>

# Delete user
python -m api.manage_api_users delete <username>
```

### Example: Create admin user

```bash
python -m api.manage_api_users create admin admin@example.com admin
```

## 📚 API Documentation

Once the API is running, you can access:

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

## 🏗️ Project Structure

```
openjornada-api/
├── api/
│   ├── auth/              # Authentication and permissions
│   ├── models/            # Pydantic models
│   │   ├── reports.py     # Report and export models
│   │   ├── sms.py          # SMS models (logs, config, templates)
│   │   └── ...
│   ├── routers/           # API endpoints
│   │   ├── reports.py     # Reports, export and Labor Inspection
│   │   ├── sms.py          # SMS endpoints
│   │   └── ...
│   ├── services/          # Services
│   │   ├── report_service.py     # Monthly and overtime report generation
│   │   ├── export_service.py     # Export to CSV, XLSX and PDF
│   │   ├── integrity_service.py  # SHA-256 integrity verification
│   │   ├── sms_service.py        # SMS service (LabsMobile)
│   │   └── ...
│   ├── database.py        # MongoDB configuration
│   ├── main.py           # Application entry point
│   └── manage_api_users.py # CLI for user management
├── docker/               # Dockerfiles
├── docs/                 # Additional documentation
├── scripts/              # Verification and utility scripts
├── tests/                # Tests
│   └── unit/
│       ├── test_reports.py       # Report unit tests (68 tests)
│       ├── test_sms_service.py   # SMS service tests (24 tests)
│       └── test_scheduler_sms.py # SMS scheduler tests (17 tests)
├── requirements.txt      # Python dependencies
├── docker-compose.yml    # Local Docker configuration
└── README.md            # This file
```

## 🔐 Permission System

### Available Roles

- **admin**: Full access to all endpoints
- **inspector**: Read-only access to reports, companies and work centers (Labor Inspection)
- **tracker**: Can only create time records

### Permissions by Role

**Admin**:
- create_users, view_users
- create_workers, view_workers, update_workers, delete_workers
- create_time_records, view_all_time_records, view_worker_time_records
- manage_pause_types, view_pause_types
- view_change_requests, manage_change_requests, create_change_requests
- create_companies, view_companies, update_companies, delete_companies
- create_work_centers, view_work_centers, update_work_centers, delete_work_centers
- view_incidents, manage_incidents
- view_settings, update_settings
- view_backups, manage_backups
- view_reports, export_reports, manage_inspection
- manage_sms_config, view_sms_logs, view_sms_dashboard

**Inspector**:
- view_reports, export_reports, view_companies, view_work_centers

**Tracker**:
- create_time_records, create_change_requests, view_pause_types

## 📊 MongoDB Collections

### Workers
Workers who register their work hours:
- Fields: first_name, last_name, email, phone_number, id_number, hashed_password
- company_ids: Array of associated company IDs
- work_center_assignments: Map `company_id → work_center_id` (center assigned per company, optional)
- Soft delete: deleted_at, deleted_by

### TimeRecords
Clock-in/clock-out records:
- Automatic type based on last record
- Stores UTC + local time with timezone
- Fields: worker_id, company_id, company_name, type, timestamp
- work_center_id / work_center_name: snapshot of the center assigned at clock-in time (optional)
- Automatically calculates duration

### Companies
System companies:
- Fields: name, created_at, updated_at
- Soft delete: deleted_at, deleted_by

### WorkCenters
Work centers (subdivision of a company):
- Fields: name, code, address, company_id
- Soft delete: deleted_at, deleted_by

### APIUsers
Admin users:
- Fields: username, email, hashed_password, role, is_active
- Roles: admin, tracker, inspector

### Incidents
Incidents reported by workers:
- Fields: worker_id, description, status
- Statuses: pending, in_review, resolved

### MonthlySignatures
Monthly worker signatures:
- Fields: worker_id, company_id, year, month, signed_at
- Unique index: (worker_id, company_id, year, month)
- Validation: A worker can only sign once per month/company

### Settings
Global configuration:
- `contact_email` sets the support address shown in all emails, including admin invitations. Configure the sender separately with `SMTP_FROM_EMAIL`.
- webapp_url: Web application URL
- backup_config: Automatic backup configuration

### SmsLogs
Sent SMS log:
- Fields: worker_id, company_id, phone_number, message, status, provider_message_id, cost, reminder_number
- Statuses: pending, sent, delivered, failed
- Indexes: (company_id, created_at), (worker_id, time_record_entry_id, reminder_number)

### Backups
Backup records:
- Fields: filename, storage_path, storage_type, size_bytes, status, trigger
- Statuses: in_progress, completed, failed
- Trigger: scheduled, manual, pre_restore

## 🔄 Main Flows

### Work Hours Registration

1. Worker authenticates with email/password
2. System validates credentials
3. Verifies associated company
4. Checks last record
5. If last is "exit" or none exists → creates "entry"
6. If last is "entry" → creates "exit" with duration
7. **Critical validation**: Does not allow simultaneous clock-in at multiple companies

### Password Recovery

1. Worker requests reset via email
2. System generates secure token (valid for 1 hour)
3. Sends email with recovery link
4. Worker uses token to set new password
5. Rate limit: maximum 3 attempts per hour

## 📝 Main Endpoints

### Authentication
- `POST /api/token` - Get JWT token

### Companies (Admin only)
- `GET /api/companies/` - List companies
- `POST /api/companies/` - Create company
- `PATCH /api/companies/{id}` - Update company
- `DELETE /api/companies/{id}` - Delete company

### Work Centers (Admin)
- `GET /api/work-centers/` - List centers (optional `company_id` filter; includes `company_name`)
- `POST /api/work-centers/` - Create center
- `GET /api/work-centers/{id}` - Get center
- `PUT /api/work-centers/{id}` - Update center (`name`/`code`/`address`; `company_id` immutable)
- `DELETE /api/work-centers/{id}` - Delete center (soft delete + automatic unassignment)

### Workers (Admin)
- `GET /api/workers/` - List workers (optional `work_center_id` filter; includes `work_center_assignments`/`work_center_names`)
- `POST /api/workers/` - Create worker
- `PUT /api/workers/{id}` - Update worker
- `PUT /api/workers/{id}/work-center` - Assign/clear the worker's center for a company
- `POST /api/workers/bulk-work-center` - Assign/clear the center for several workers at once (`clear` can be scoped to a company)
- `DELETE /api/workers/{id}` - Delete worker

### Workers (Public)
- `POST /api/workers/my-companies` - Get worker's companies
- `PATCH /api/workers/change-password` - Change password
- `POST /api/workers/forgot-password` - Request password reset
- `POST /api/workers/reset-password` - Reset password

### Time Records
- `POST /api/time-records/` - Create record (public with auth)
- `GET /api/time-records/` - List all (admin)
- `GET /api/time-records/{worker_id}/latest` - Latest record

The listings return the optional `daily_total_minutes`, `weekly_total_minutes` and
`monthly_total_minutes` fields on each record: the worker's worked minutes for the day, the ISO week
(Monday-Sunday) and the calendar month containing the record. They are computed on the fly from
clock-out events (open shifts contribute no minutes) and honor the `timezone` parameter.

### Incidents
- `POST /api/incidents/` - Create incident (public with auth)
- `GET /api/incidents/` - List incidents (admin)
- `PATCH /api/incidents/{id}` - Update incident (admin)

### Reports and Export (Admin/Inspector)
- `GET /api/reports/monthly` - Company monthly summary
- `GET /api/reports/monthly/worker/{worker_id}` - Worker monthly summary
- `GET /api/reports/overtime` - Overtime report
- `GET /api/reports/export/monthly` - Export monthly report (CSV/XLSX/PDF)
- `GET /api/reports/export/overtime` - Export overtime report (CSV/XLSX/PDF)
- `GET /api/reports/integrity/{record_id}` - Verify record integrity
- `GET /api/reports/integrity/monthly-signature/{signature_id}` - Verify monthly signature (verified/mismatch/legacy)

### Worker Reports (Request-based auth)
- `POST /api/reports/worker/monthly` - View own monthly summary
- `POST /api/reports/worker/monthly/export` - Export own report (CSV/PDF)
- `POST /api/reports/worker/monthly/sign` - Sign monthly records
- `POST /api/reports/worker/signatures/status` - Signature status (last 12 months)

Monthly exports accept the optional `locale` value `es`, `en` or `ca`.
`GET /api/reports/export/monthly` resolves it in this order: request `locale`,
the API user's language preference, the company's notification language, then
`es`. `POST /api/reports/worker/monthly/export` uses the request body's
`locale`, the worker's language preference, the company's language, then `es`.
Unsupported values return HTTP 422. With no parameter or preferences, output
remains Spanish.

### Settings (Admin only)
- `GET /api/settings/` - Get settings
- `PATCH /api/settings/` - Update settings

### Backups (Admin only)
- `GET /api/backups/` - List backups
- `POST /api/backups/trigger` - Create manual backup
- `GET /api/backups/{id}` - Backup details
- `DELETE /api/backups/{id}` - Delete backup
- `POST /api/backups/{id}/restore` - Restore from backup
- `GET /api/backups/{id}/download-url` - Download URL
- `POST /api/backups/test-connection` - Test storage connection
- `GET /api/backups/schedule/status` - Scheduler status

### SMS (Admin only)
- `GET /api/sms/credits` - SMS provider credits and status
- `GET /api/sms/config` - Get company SMS configuration
- `PATCH /api/sms/config` - Update SMS configuration
- `GET /api/sms/template` - Get SMS message template
- `PUT /api/sms/template` - Update template
- `POST /api/sms/template/reset` - Restore default template
- `GET /api/sms/stats` - Sending statistics
- `GET /api/sms/history` - Sent SMS history
- `DELETE /api/sms/history` - Clear history
- `POST /api/workers/{id}/sms/send` - Send manual SMS to worker

### Absence Policies (Admin only)
- `GET /api/absence-policies/{company_id}` - Get the company's absence policy
- `PUT /api/absence-policies/{company_id}` - Create/update the policy and its type catalog
- `GET /api/absence-policies/{company_id}/types` - Company type catalog

### Absences and Leave (Admin)
- `GET /api/absences/` - List requests (filters: `company_id` required, `status`, `worker_id`, `start_date`, `end_date`)
- `GET /api/absences/{id}` - Detail (includes `validation_errors` if pending)
- `PATCH /api/absences/{id}` - Approve/reject
- `GET /api/absences/calendar` - Team calendar (admin view)
- `GET /api/absences/attachments/{attachment_id}` - Download supporting document

### Absences and Leave (Worker - Request-based auth)
- `POST /api/absences/` - Create request
- `POST /api/absences/me` - List own requests
- `POST /api/absences/me/balance` - Leave balance
- `POST /api/absences/me/{id}/cancel` - Cancel (only if pending)
- `POST /api/absences/me/calendar` - Team calendar (without type/reason)
- `POST /api/absences/me/types` - Company type catalog
- `POST /api/absences/attachments` - Upload supporting document (multipart) → `attachment_id`

### Shift Planning (Admin only; module enabled per company)
- `GET /api/shift-types?company_id=` - List shift types
- `POST /api/shift-types` - Create type
- `PUT /api/shift-types/{id}?company_id=` - Edit type
- `DELETE /api/shift-types/{id}?company_id=` - Delete type (logical)
- `GET /api/shift-plans?company_id=&start_date=&end_date=[&work_center_id=]` - Roster (max 42 days)
- `PUT /api/shift-plans/cell` - Replace the shifts of a worker/day cell (draft)
- `POST /api/shift-plans/copy-week` - Copy a week (`skip` | `overwrite`)
- `POST /api/shift-plans/publish` - Publish a range (`notify`, `acknowledge_warnings`)

### Shift Planning (Worker - Request-based auth)
- `POST /api/shift-plans/me` - Own published shifts in a date range

## 💾 Backup System

The API includes a complete MongoDB backup system:

### Features

- **Automatic scheduling**: Daily, weekly or monthly backups via APScheduler
- **Multiple storage backends**:
  - **S3-compatible**: AWS S3, Backblaze B2, MinIO, DigitalOcean Spaces
  - **SFTP**: Servers with SFTP access
  - **Local**: Server storage (bind mount)
- **Configurable retention**: Default 730 days (2 years)
- **Safe restore**: Automatic pre-restore backup
- **Encrypted credentials**: Fernet encryption using SECRET_KEY

### Configuration from Admin UI

1. Go to **Settings → Backups**
2. Enable scheduled backups
3. Configure frequency (daily/weekly/monthly)
4. Select UTC time
5. Choose storage backend
6. Configure storage credentials
7. Test connection
8. Save

For S3, the destination prefix (`backup_config.s3_config.prefix`) is optional and defaults to `backups` when left blank. For example, setting it to `backups/openjornada` stores new backups under `backups/openjornada/YYYY/MM/`. Changing the prefix only affects new backups. Existing backups keep their original keys in the same bucket.

### Docker Configuration for Local Backups

For local storage, the backup directory must be a **bind mount**:

```yaml
# docker-compose.yml
services:
  api:
    volumes:
      - ./backups:/app/backups
```

```bash
# On the server, create directory before deployment
sudo mkdir -p /opt/openjornada/backups
sudo chown 1000:1000 /opt/openjornada/backups
```

### Note on Replicas

For local backups, use `API_REPLICAS=1` to avoid conflicts. With S3/SFTP, multiple replicas can be used.

## 📱 SMS Reminder System

The API includes an SMS reminder system for workers who forget to clock out:

### Features

- **Automatic sending**: The scheduler checks for open shifts every 5 minutes
- **LabsMobile provider**: Integration via REST API with HTTP Basic authentication
- **Customizable template**: Dynamic tags ({%worker_name%}, {%company_name%}, {%hours_open%}, {%reminder_number%})
- **Configurable active hours**: Only sends within the defined schedule (default 08:00-23:00)
- **Frequency control**: First reminder, interval between reminders and maximum per day
- **Per-worker opt-out**: Each worker can disable SMS from their profile
- **Encrypted credentials**: Fernet encryption using SECRET_KEY
- **Unlimited balance**: Development mode without consuming real credits

### Configuration

1. Configure SMS environment variables (see Environment Variables section)
2. Go to **Admin → SMS Reminders**
3. Configure active hours and reminder frequency
4. Customize the message template
5. Enable the service

## 📊 Reports and Export System

The API includes a complete reporting system for labor law compliance:

### Available Reports

- **Monthly Summary per Worker**: Daily detail with clock-in, clock-out, minutes worked, breaks and open session status
- **Monthly Summary per Company**: Aggregates all active workers with records in the month
- **Overtime Report**: Detects workers exceeding expected hours (8h/day by default)

### Export Formats

| Format | Features |
|--------|----------|
| **CSV** | `;` separator, UTF-8 encoding with BOM (Spanish Excel compatibility) |
| **XLSX** | 2 sheets: Summary + Daily Detail, professional styling |
| **PDF** | Landscape A4, formatted tables, legal compliance footer |

Fixed CSV, XLSX and PDF labels use the resolved language (`es`, `en` or `ca`);
user-provided data remains unchanged. The download filename prefix is localized
(`informe_` in Spanish/Catalan, `report_` in English). The optional `locale`
parameter can force the language on either monthly export endpoint;
unsupported values return HTTP 422.

### Integrity and Compliance

- **SHA-256 hash** computed and stored (`integrity_hash` field) at the moment each time record
  is created. `GET /api/reports/integrity/{record_id}` recomputes the hash from the record's
  current fields and compares it to the stored one, returning an explicit `status`:
  - `verified`: the record has not been altered since creation.
  - `tampered`: a hashed field (`worker_id`, `company_id`, `type`, `timestamp`,
    `duration_minutes`, `created_at`) was changed directly in the database outside the audited
    correction workflow.
  - `legacy`: the record predates this capability and has no stored `integrity_hash` (does not
    imply tampering). Can be populated with `python -m api.manage_integrity backfill`.
  - Corrections approved via change-request automatically recompute the hash, so a legitimate,
    audited change is not flagged as tampering.
  - **Important**: this is tamper-**evidence** for parties without database access (auditors,
    workers, the managed cloud), not a cryptographic guarantee against whoever administers the
    server/database itself (self-hosted deployments).
- **Export hash** returned in HTTP header `X-Report-Hash`
- **Monthly worker signature**: Workers can sign their monthly records; status queryable (last 12 months). The signature is bound to the signed content — see next section.
- **Legal footer**: "Generated by OpenJornada. Record compliant with Spanish labor law (art. 34.9 Workers' Statute and RD-Ley 8/2019)."

### Monthly signature and content digest

When signing (`POST /api/reports/worker/monthly/sign`), the API computes a **SHA-256 month
digest**: every covered time record is re-hashed from its current field values (never from
its stored `integrity_hash`), the resulting hashes are sorted and aggregated under an
algorithm version (`v1`). The signature persists `content_hash`, `content_hash_version`,
`record_count`, and the `timezone` used to delimit the month, resolved server-side from the
worker's record (falling back to `Europe/Madrid` when the worker has no configured zone).
The request `timezone` is accepted and ignored for backwards compatibility with already
deployed clients, so verification reproduces exactly the window the worker saw when signing.

Only **closed months** can be signed: the current and future months are rejected with a 400
error. A month that can still receive punches is not a stable thing to bind a signature to.

Verification: `GET /api/reports/integrity/monthly-signature/{signature_id}` (requires the
`view_reports` permission) recomputes the digest over current data and returns:

- `verified`: the record set is identical to the one signed (detects edits, deletions and
  back-dated insertions).
- `mismatch`: the content changed after signing. The response includes the signed and current
  `record_count`, plus an `audited_corrections` list of change-requests approved for the same
  worker and month after `signed_at` (who approved and when): a `mismatch` with entries is a
  set of legitimate audited corrections, not tampering; a `mismatch` with an empty list has
  no explanation and must be investigated.
- `legacy`: the signature predates this capability and carries no digest. It is **never
  back-filled**: computing a digest today over data that may already have been altered would
  present unverified history as verified. It is also reported as `legacy` —not an error— when
  the signature stores a `timezone` this build cannot resolve and therefore cannot reproduce
  the signed window.

What the signature does and does not guarantee:

- **Guarantees**: the signature is cryptographically bound to a specific set of time records
  at a specific moment, and any later edit, deletion or insertion in that month is detectable
  through verification.
- **Does not guarantee** immutability against whoever administers the database: with direct
  access they can also rewrite the signature document. This is *tamper-evidence*, not
  *tamper-proof*. External timestamp token sealing of the digest (RFC 3161 / TSA) would remove
  that limitation and is planned as a later phase.

### Timezone

All timestamps are stored in UTC. Reports group by calendar day in local timezone (default `Europe/Madrid`). The `timezone` parameter allows adjustment to any IANA timezone.

## 🧪 Testing

### Integration Tests

The project includes end-to-end integration tests that validate the complete flow:

```bash
# Install dependencies
pip install -r requirements.txt

# Run all tests
pytest

# Run with verbose output
pytest -v -s

# Run only integration tests
pytest tests/integration/ -v
```

### Available Tests

**Integration Tests** (`tests/integration/`):

| Test | Description |
|------|-------------|
| `test_01_create_company` | Creates company and verifies in DB |
| `test_02_create_worker` | Creates associated worker |
| `test_03_create_entry_record` | Registers clock-in |
| `test_04_create_exit_record` | Registers clock-out with duration |
| `test_05_create_change_request` | Creates change request |
| `test_06_approve_change_request` | Approves request |
| `test_07_verify_final_state` | Verifies API ↔ DB consistency |
| `test_99_cleanup` | Cleans up test data |

**Unit Tests** (`tests/unit/`):

| Module | Tests | Description |
|--------|-------|-------------|
| `test_reports.py` | 68 | IntegrityService, report models, ReportService (process_day_records, group_records_by_day), ExportService (CSV/XLSX/PDF), permissions |
| `test_sms_service.py` | 24 | SmsService: initialization (env, DB, fallback), sending (disabled, no balance, success, failure), reload |
| `test_scheduler_sms.py` | 17 | SMS Scheduler: active hours, intervals, max reminders, opt-out, no phone, thresholds |

```bash
# Run unit tests
pytest tests/unit/ -v

# Run report tests specifically
pytest tests/unit/test_reports.py -v
```

For complete testing documentation, see [`docs/TESTING.md`](./docs/TESTING.md).

### With Docker

```bash
# Run tests in container
docker-compose exec api pytest tests/integration/ -v
```

### Manual Verification Scripts

The `scripts/` folder contains manual verification scripts:

```bash
# Verify incident system
python scripts/test_incidents.py

# Verify password recovery
python scripts/verify_password_reset.py
```

For more information about available scripts, see [`scripts/README.md`](./scripts/README.md).

## 📖 Additional Documentation

Check the [`docs/`](./docs/) folder for more information:

- [TESTING.md](./docs/TESTING.md) - Integration tests
- [TESTING_STRATEGY.md](./docs/TESTING_STRATEGY.md) - Testing strategy
- [PERMISSIONS_IMPLEMENTATION.md](./docs/PERMISSIONS_IMPLEMENTATION.md) - Permission system
- [INCIDENTS_API.md](./docs/INCIDENTS_API.md) - Incident system
- [PASSWORD_RESET_IMPLEMENTATION.md](./docs/PASSWORD_RESET_IMPLEMENTATION.md) - Password recovery

## 🐛 Debugging

### View logs in real time

```bash
docker-compose logs -f api
```

### Access the container

```bash
docker-compose exec api bash
```

### Verify MongoDB connection

```bash
docker-compose exec mongodb mongosh
```

## 🐳 Docker Image

The official image is available on GitHub Container Registry:

```bash
# Latest version
docker pull ghcr.io/openjornada/openjornada-api:latest

# Specific version
docker pull ghcr.io/openjornada/openjornada-api:1.0.0
```

**Supported platforms:** linux/amd64, linux/arm64

## 🚀 Production Deployment

For production deployment:

1. Use `docker-compose.prod.yml`
2. Configure secure environment variables
3. Use a strong SECRET_KEY
4. Configure real SMTP
5. Disable DEBUG
6. Configure CORS appropriately
7. Use HTTPS
8. Configure MongoDB backups

## PIN kiosk mode

Set `PIN_HMAC_SECRET` to a secret separate from `SECRET_KEY` (for example,
`openssl rand -hex 32`). The API will not start without it. Rotating this secret
invalidates existing PINs, which must then be regenerated. Six-digit PINs are
stored as HMAC-SHA256; plaintext is only returned during generation or included
in an explicitly requested email.

Using the usual API-user JWT:

- Admin: `GET/POST /api/kiosk-devices`,
  `POST /api/kiosk-devices/{id}/activation-code`,
  `POST /api/kiosk-devices/{id}/revoke`, `DELETE /api/kiosk-devices/{id}`.
- Worker/admin: `POST /api/workers/pin/regenerate` and
  `POST /api/workers/{id}/pin`.
- Tablet: `POST /api/kiosk/activate`, `GET /api/kiosk/me`,
  `POST /api/kiosk/login`, `POST /api/kiosk/logout`.

The kiosk client sends `X-Kiosk-Device-Token` and, after PIN login,
`X-Worker-Session`. Sessions are revoked when the device is revoked or the PIN
is regenerated, expire after 15 minutes, and require activity at least every
60 seconds. Five failed PIN attempts lock the device with an increasing delay,
up to 15 minutes. A PIN only works with an active device.

## 📄 License

GNU Affero General Public License v3.0 (AGPL-3.0) - See LICENSE file in the project root.

## 👨‍💻 Author

OpenJornada is a project developed by **[HappyAndroids](https://happyandroids.com)**.

## 🤝 Contributing

Contributions are welcome. Please open an issue before making large changes.

## 🔗 Links

- **Website**: [www.openjornada.es](https://www.openjornada.es)
- **Developed by**: [HappyAndroids](https://happyandroids.com)
- **Email**: info@openjornada.es

---

A project by [HappyAndroids](https://happyandroids.com) | [OpenJornada](https://www.openjornada.es)
