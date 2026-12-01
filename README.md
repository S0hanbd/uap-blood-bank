# UAP Blood Bank

A blood donor directory for the University of Asia Pacific community, built with Django.

- **Find donors** by blood group, area, name or department. Donors who can give today come first. Turn on "Include every compatible blood group" to see everyone who can help a patient.
- **Blood requests**: post an urgent need (group, whole blood, platelets or plasma, bags, hospital, date and time, contact). Share it on WhatsApp or edit it. Matching donors see it on their profile page. Requests close when marked fulfilled or cancelled, or when their date passes.
- **Donor profile**: private details and health answers decide whether a donor is listed (age 18 to 60, at least 50 kg). A rest countdown (90 days for men, 120 for women), donation history, hide or show in search, and delete account.
- **Contact**: members with a confirmed email get Call and WhatsApp buttons. Nobody else sees phone numbers, batches or request details.
- **Confirmations**: members confirm donors they reached, at most two a day, and never themselves.
- **Reports and moderation**: members report a donor or a request; moderators handle reports and suspend accounts in `/admin/`.
- **Accounts**: register with a `@uap-bd.edu` email address, log in with UAP ID, reset passwords by email, and manage everything in `/admin/`.
- **Help and policies**: `/help/` explains every feature and who can give blood. `/terms/` and `/privacy/` hold the terms of use and privacy notice, linked from the footer and the sign-up form. Set `CONTACT_EMAIL` to show a contact address on them.

A doctor must approve the health questions, the age and weight limits and the rest periods before launch.

All rules are enforced on the server, and the whole site works without JavaScript.

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser   # asks for UAP ID, email, name, phone
python manage.py runserver
```

Open http://127.0.0.1:8000. In development, password-reset emails print to the terminal.

Run the tests with `python manage.py test donors`.

## Deploy

Every setting comes from environment variables. [.env.example](.env.example) lists them all. The required ones in production:

Set `DEBUG=False` for the build command and every production command. The Docker image sets it for its build and runtime; Procfile hosts must set it for their build and runtime environments.

| Variable | Example |
|---|---|
| `DEBUG` | `False` |
| `SECRET_KEY` | a long random string (`python -c "import secrets; print(secrets.token_urlsafe(50))"`) |
| `ALLOWED_HOSTS` | `blood.example.com` |
| `CSRF_TRUSTED_ORIGINS` | `https://blood.example.com` |
| `DATABASE_URL` or `SQLITE_PATH` | PostgreSQL URL or path to a persistent SQLite file; set one in production |
| `EMAIL_HOST` | `smtp.example.com` (required; password reset) |
| `CONTACT_EMAIL` | `bloodbank@blood.example.com` (required; policy contact) |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | SMTP credentials, if required by the provider |
| `TRUST_X_FORWARDED_FOR` | `True` only behind a trusted proxy |

Set `TRUST_X_FORWARDED_FOR=True` only behind a trusted proxy that replaces `X-Forwarded-For`; without the proxy, forwarded addresses cannot be trusted. When a proxy is present and this setting is off, all visitors share its address.

### Option A: Docker (any VPS, Fly.io, Railway, Render)

```bash
docker build -t uap-blood-bank .
docker run -p 8000:8000 --env-file .env -e SQLITE_PATH=/app/data/db.sqlite3 -v bloodbank-data:/app/data uap-blood-bank
```

The image collects static files at build time. At start it runs migrations, then gunicorn. The Docker command uses a persistent volume for SQLite; hosts with a temporary disk must use PostgreSQL.

### Option B: Procfile hosts (Heroku, Render native, Railway)

- **Build command:** `DEBUG=False pip install -r requirements.txt && DEBUG=False python manage.py collectstatic --noinput`
- **Start:** set `DEBUG=False` in the host environment; the `Procfile` runs `migrate` as the release step, then gunicorn on `$PORT`.

After the first deploy, create an admin with `DEBUG=False python manage.py createsuperuser`.
Verify email delivery with `DEBUG=False python manage.py sendtestemail you@uap-bd.edu`.

### Production behaviour

- WhiteNoise serves static files compressed, with cache-busting names. No nginx is needed.
- HTTPS is assumed behind the host's proxy. HTTP redirects to HTTPS, cookies are secure, and HSTS is on (`SECURE_HSTS_SECONDS`, default 1 hour; raise it once HTTPS is confirmed).
- The app refuses to start with `DEBUG=False` and no `SECRET_KEY`.
- The app refuses to start with `DEBUG=False` and no `EMAIL_HOST` or `CONTACT_EMAIL`.
- Logs go to stdout.

## Backups

Backups contain personal and health data. Keep them private and access-controlled; copy each off the server and do not rely on a server's temporary disk.

Create a backup with Django's `dumpdata` command:

```bash
mkdir -p backups
python -X utf8 manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions -o backups/bloodbank-YYYYMMDD.json
```

For a daily 2 a.m. backup, add a cron job from the project directory. Replace `/path/to/app` and use the same Python environment and database settings as the running app:

```cron
0 2 * * * cd /path/to/app && mkdir -p backups && python -X utf8 manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions -o "backups/bloodbank-$(date +\%Y\%m\%d).json"
```

For a large SQLite database, copying the file with SQLite's own backup is much faster than `dumpdata`:

```bash
python -c "import sqlite3; s = sqlite3.connect('db.sqlite3'); d = sqlite3.connect('backups/bloodbank.sqlite3'); s.backup(d)"
```

Use your `SQLITE_PATH` in place of `db.sqlite3`. To restore that copy, stop the site and put it back in place of the database file.

Old login sessions are cleared at each deploy. On a server that runs for months, also run this daily:

```cron
30 2 * * * cd /path/to/app && DEBUG=False python manage.py clearsessions
```

To restore a `dumpdata` backup into an empty database, run migrations first, then load the backup:

```bash
python manage.py migrate
python -X utf8 manage.py loaddata backups/<file>.json
```

## Moderating

Moderators work in `/admin/`.

1. **Make a moderator group.** As a superuser, add a group named "Moderators" with these permissions: view and change user, view and change donor profile, view and change blood request, view and change report, view donation. Add trusted people to it and tick **Staff status** on their accounts.
2. **Trusted people only.** Donor profiles show date of birth, address, weight and health answers.
3. **Handle a report.** Open **Reports** (new ones come first), check the donor or request, act, then tick **Resolved**.
4. **Suspend an account.** In **Users**, select it and run **Suspend selected accounts**. It disappears from search and requests at once. **Restore selected accounts** undoes this. Staff accounts are skipped.

## Project layout

```
Bloodseream/      settings (env-driven), root URLs, WSGI
donors/           models, forms, views, URLs, admin, tests
templates/        pages (base, donors/, registration/, 404, 500)
static/           site.css, favicon
```

The earlier React prototype lives in its own repository, [S0hanbd/bloodstream-blueprint](https://github.com/S0hanbd/bloodstream-blueprint). It isn't part of this project.

## Working with AI agents

Coding agents (Junie and others) follow [AGENTS.md](AGENTS.md) and work through [CHECKLIST.md](CHECKLIST.md), committing and pushing after each task.
