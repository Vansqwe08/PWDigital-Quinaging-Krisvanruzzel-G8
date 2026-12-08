# PWDigital

PWDigital is a Django-based web application for digital PWD application submission, applicant tracking, and authorized LGU/PDAO staff review.

## Live Deployment

- **Deployment Link:** https://pw-digital-quinaging-krisvanruzzel.vercel.app/
- **GitHub Repository:** https://github.com/Vansqwe08/PWDigital-Quinaging-Krisvanruzzel-G8
- **Hosting Stack:** Vercel (Python 3.12 WSGI via `config/wsgi.py` + WhiteNoise static files) & Supabase PostgreSQL

## Test Accounts

Use these dedicated test accounts to verify each role on the deployed site:

| Role | Username | Email | Password |
|---|---|---|---|
| **Admin** | `admin` | `admin@pwdigital.local` | `AdminPass!2026` |
| **LGU_Staff** | `lgu_staff` | `staff@pwdigital.local` | `StaffPass!2026` |
| **Applicant** | `applicant_demo` | `applicant@pwdigital.local` | `ApplicantPass!2026` |
| **Partner** | `partner_demo` | `partner@pwdigital.local` | `PartnerPass!2026` |

## Requirements

- Python 3.12+
- PostgreSQL 14+ or Supabase PostgreSQL (SQLite is intentionally unsupported)

## Local Setup

1. Create a virtual environment and install dependencies:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in your real values:
   ```powershell
   Copy-Item .env.example .env
   ```
   Required variables:
   - `DJANGO_SECRET_KEY`: Long random Django secret key.
   - `DEBUG`: `True` locally, `False` in production.
   - `ALLOWED_HOSTS`: Comma-separated hostnames (e.g., `127.0.0.1,localhost`).
   - `DATABASE_URL`: PostgreSQL URI (`postgresql://...`). For Supabase, use the **Session pooler** URI (`postgresql://postgres.<project-ref>:<password>@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres`).
   - `DATABASE_SSL_REQUIRE`: `True` for Supabase PostgreSQL (`False` for local PostgreSQL).

3. Apply database migrations and create an admin account if needed:
   ```powershell
   python manage.py migrate
   python manage.py createsuperuser
   ```
   The initial migration seeds `Applicant`, `LGU_Staff`, `Partner`, and `Admin` roles automatically.

4. Run locally:
   ```powershell
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/`.

## Deployment Steps Followed (Vercel + Supabase)

1. **Hosted PostgreSQL (Supabase):** Created a Supabase PostgreSQL project, copied the **Session pooler** URI into `DATABASE_URL` with `DATABASE_SSL_REQUIRE=True`, and ran `python manage.py migrate` to apply all migrations and seed the 4 user roles.
2. **WSGI & Static Files:** Configured `vercel.json` (`@vercel/python`, Python 3.12 routing to `config/wsgi.py`), exposed `app = application` in `config/wsgi.py`, and enabled `WhiteNoiseMiddleware` (`WHITENOISE_USE_FINDERS = True`, `STATIC_ROOT = BASE_DIR / "staticfiles"`) so CSS, JS, and images serve reliably with `DEBUG=False`.
3. **Production Security Settings:** Configured `config/settings.py` to enforce `DEBUG=False`, load `DJANGO_SECRET_KEY` and `DATABASE_URL` strictly from environment variables, trust `.vercel.app` / `VERCEL_URL` in `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`, enable HTTPS proxy/secure cookie flags (`SECURE_PROXY_SSL_HEADER`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`), and use `/tmp` for ephemeral media writes on Vercel's read-only filesystem.
4. **Vercel Environment Variables & Production Deploy:** Connected the GitHub repository to Vercel (Production tracking `main`), added `DJANGO_SECRET_KEY`, `DEBUG=False`, `DATABASE_URL`, and `DATABASE_SSL_REQUIRE=True` in **Vercel → Settings → Environment Variables**, and deployed `main` over HTTPS.
5. **Verification:** Verified public HTTPS access, static assets, custom `404` and `403` pages with `DEBUG=False`, and all 4 role test accounts.

## Core Features

- **PWD Application Submission & Tracking (`Applicant`):** Applicants submit an application with their government ID number, disability type, additional information, and 3 required documents (Government ID, Medical Certificate, 2x2 Photo; max 5 MB; magic-byte/Pillow validated). Applicants can view their own applications, download their own private documents, edit `Pending` or `Needs Resubmission` applications, and delete `Pending` applications (POST with confirmation). Applicants are limited to 1 non-rejected application at a time and cannot reapply once approved unless a previous application was rejected.
- **LGU Staff Application Review (`LGU_Staff`):** Staff open the review queue, filter by status or reference/applicant, inspect submitted details and documents, and transition applications (`Under Review`, `Approved`, `Needs Resubmission`, `Rejected`) with mandatory feedback on rejection or resubmission requests.
- **Role-Based Dashboards & Profile (`All Roles`):** Registration, login/logout, role-protected dashboards (`Applicant`, `LGU_Staff`, `Partner`, `Admin`), and profile editing. Partner QR verification and Health Organization Access are marked as future work.

## Tests

Ensure `DATABASE_URL` in `.env` points to a PostgreSQL database, then run:

```powershell
python manage.py test --keepdb -v 2
```
