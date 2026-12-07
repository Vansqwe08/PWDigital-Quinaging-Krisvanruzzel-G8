# PWDigital

PWDigital is a Django-based digital PWD ID and verification system. It includes account management, applicant PWD application submission and tracking, and authorized LGU Staff application review and status updates.

## Requirements

- Python 3.12+
- PostgreSQL 14+ or Supabase PostgreSQL
- VS Code or another terminal environment

## Setup

1. Create a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and provide real values.

3. Create a PostgreSQL database, for example:
   ```sql
   CREATE DATABASE pwdigital;
   ```

4. Run migrations:
   ```powershell
   python manage.py migrate
   python manage.py createsuperuser
   ```

The initial migration creates the Applicant, LGU_Staff, Partner, and Admin roles. `createsuperuser` assigns the Admin role automatically.

For Supabase PostgreSQL, copy the PostgreSQL connection URI from **Supabase Dashboard → Connect** into `DATABASE_URL`; do not use the project's `https://` URL or an API key. Set `DATABASE_SSL_REQUIRE=True`. If the direct database URI is not reachable from your network or host, use the session pooler URI provided by Supabase. Keep the URI and its password in your local `.env` and never commit them.

After switching from a local PostgreSQL database to Supabase, run the migrations against Supabase with `python manage.py migrate`. Existing local users and data are not copied automatically; create a new admin or staff account in the Supabase database if needed.

SQLite is intentionally unsupported.

## PWD application submission

Applicants can submit an application with their account name, government ID number, disability type, additional application information, and required government ID, medical certificate, and 2x2 photo documents. They can view their own applications, update Pending or Needs Resubmission applications, and delete Pending applications. New applications start as Pending, and only one active application may exist for a government ID number.

Application records and document metadata are stored in PostgreSQL. Uploaded documents are stored privately outside the public media directory and are available only through authenticated applicant-owned download routes. Each document is limited to 5 MB; supported formats are PDF, JPG/JPEG, and PNG (the 2x2 photo must be an image).

After checking out a branch containing the application workflow, apply its migrations:

```powershell
python manage.py migrate
```

After logging in with an Applicant account, use **Submit application** or **My applications** in the dashboard navigation.

The private filesystem document storage is suitable for local development. Vercel's filesystem is not persistent across deployments; production deployment needs a persistent private storage backend before relying on uploaded documents.

## Application review

LGU/PDAO staff can open the application review queue from their dashboard or sidebar, filter by status and applicant/reference, inspect submitted details and privately stored documents, and move Pending applications to Under Review, Approved, Needs Resubmission, or Rejected. Under Review applications can be Approved, sent back for resubmission, or Rejected. Feedback is required when requesting resubmission or rejecting an application. Applicants can see the feedback in their application details; updating a Needs Resubmission application returns it to Pending.

## Run

```powershell
python manage.py runserver
```

Open `http://127.0.0.1:8000/`.

## Tests

Configure a real PostgreSQL test database in `.env`, then run:

```powershell
python manage.py test
```

A Supabase PostgreSQL test database may preserve a named test database. Use `python manage.py test --keepdb` only when an existing test database should be reused; this does not switch the project to SQLite.
