# FastAPI backend and frontend client

## Repository layout

- `backend/` contains the FastAPI application, Python dependencies, and environment configuration template.
- `frontend/src/lib/api.js` contains a small browser API helper for login, logout, and cookie-based token refresh. It is not a complete frontend application.

## Start the backend

Use Python 3.12 or newer and [uv](https://docs.astral.sh/uv/). In PowerShell:

```powershell
Set-Location backend
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `backend/.env` and set `DATABASE_URL` and a `SECRET_KEY` of at least 32 characters. For the browser cookie flow, keep `REFRESH_COOKIE_ENABLED=true`. Use HTTPS with `COOKIE_SECURE=true`; set `COOKIE_SECURE=false` only for local plain-HTTP development.

Then install dependencies and start the API from the `backend` directory:

```powershell
uv sync
uv run uvicorn app.main:app --reload
```

The app creates missing tables and seeds the built-in permissions and roles at startup. It does not create a superuser. The frontend helper calls `/api/v1` on the same origin, so serve it behind the same origin or configure a development proxy to the backend.

## Purge expired refresh sessions

The app stores one `refresh_sessions` row per login session and updates it in place during token rotation. Expired sessions remain in the table until cleanup runs. The cleanup command is implemented in `backend/scripts/purge_sessions.py`.

Run it from `backend/` to delete expired rows:

```powershell
uv run python -m scripts.purge_sessions
```

Schedule it periodically with Windows Task Scheduler or cron. It reports how many expired sessions it removed and leaves active sessions untouched.

## Create the first superuser

Run this from `backend/` to generate an Argon2 password hash. The password is entered at a hidden prompt:

```powershell
uv run python -c "import getpass; from pwdlib import PasswordHash; print(PasswordHash.recommended().hash(getpass.getpass('Admin password: ')))"
```

Copy the printed hash. Replace the email, name, and hash placeholders in the SQL below, then run it against the database configured by `DATABASE_URL`. Use an email that is not already in `users`.

```sql
BEGIN;

DO $$
DECLARE
    admin_role_id integer;
    new_user_id integer;
BEGIN
    SELECT id INTO admin_role_id
    FROM roles
    WHERE name = 'admin';

    IF admin_role_id IS NULL THEN
        RAISE EXCEPTION 'Admin role not found. Start the app once to seed RBAC first.';
    END IF;

    INSERT INTO users (
        email,
        full_name,
        hashed_password,
        is_active,
        is_superuser
    )
    VALUES (
        'admin@example.com',
        'Admin User',
        'PASTE_ARGON2_HASH_HERE',
        TRUE,
        TRUE
    )
    RETURNING id INTO new_user_id;

    INSERT INTO user_roles (user_id, role_id)
    VALUES (new_user_id, admin_role_id);
END
$$;

COMMIT;
```

The `is_superuser` flag bypasses permission checks; linking the `admin` role keeps the account aligned with the seeded RBAC data. Log in at `/api/v1/auth/login`, using the email as the form's `username` field.
