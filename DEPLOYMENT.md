# Deployment Guide

This guide is for a Linux server (Ubuntu 22.04 or 24.04 is assumed). Development on Windows is covered in [README.md](README.md).

## 1. What runs where

| Part | Software | Notes |
|---|---|---|
| Web app | Gunicorn | Serves the Django app on a local port |
| HTTPS and static files | Nginx | Terminates HTTPS, serves `/static/` and `/media/`, forwards the rest to Gunicorn |
| Database | PostgreSQL 15+ | Required in production. SQLite is not allowed. |
| Background jobs | Celery worker + Redis | Runs roadmap generation |
| Secrets | `.env` file, owner-readable only | Never committed to git |

## 2. Before you start: decisions and checks

- [ ] Domain name chosen, with DNS pointing at the server.
- [ ] Privacy Policy and Terms reviewed by qualified counsel. The seeded text is marked **DRAFT**.
- [ ] Each AI provider's terms and billing reviewed. Keys are entered in admin after deployment.
- [ ] A plan for **backing up `FIELD_ENCRYPTION_KEY`**. If it is lost, saved AI provider keys cannot be decrypted and must be re-entered.

## 3. Server setup

```bash
sudo apt update
sudo apt install -y python3.12 python3.12-venv postgresql redis-server nginx
sudo useradd --system --create-home --shell /bin/bash dovix
sudo -u dovix -H bash
cd ~ && git clone <your-repo-url> dovix-idea-bank && cd dovix-idea-bank
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-prod.txt
```

Use the Python version you developed with where possible (3.14 on Windows). Check that `pip install -r requirements.txt` succeeds on the server first.

## 4. PostgreSQL

```bash
sudo -u postgres psql <<'SQL'
CREATE USER dovix WITH PASSWORD 'choose-a-long-random-password';
CREATE DATABASE dovix_idea_bank OWNER dovix;
SQL
```

## 5. Environment file

Create `/home/dovix/dovix-idea-bank/.env` and make it readable only by its owner (`chmod 600 .env`).

| Variable | Production value |
|---|---|
| `DJANGO_SECRET_KEY` | Long random string: `python -c "import secrets;print(secrets.token_urlsafe(50))"` |
| `DJANGO_DEBUG` | `0` |
| `DJANGO_ALLOWED_HOSTS` | Your domain, for example `dovix.example.com` |
| `SITE_BASE_URL` | `https://dovix.example.com` |
| `DJANGO_BEHIND_PROXY` | `1` (Nginx terminates HTTPS) |
| `DJANGO_SECURE_SSL_REDIRECT` | `1` (default) |
| `DJANGO_USE_SQLITE` | `0` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | From step 4; host `localhost`, port `5432` |
| `FIELD_ENCRYPTION_KEY` | `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`. Back it up. |
| `REDIS_URL` | `redis://localhost:6379/0` |
| `CELERY_TASK_ALWAYS_EAGER` | `0` (use the worker) |
| `EMAIL_BACKEND` | An SMTP backend (see section 9). The console backend only prints to the log. |
| `DEFAULT_FROM_EMAIL` | Your sending address |

Never put real API keys in `.env`. AI provider keys are entered in the admin, where they are stored encrypted.

## 6. First-time setup

Run from the project folder with the virtual environment active:

```bash
python manage.py check --deploy
python manage.py migrate
python manage.py seed_website_content
python manage.py seed_business_lookups
python manage.py seed_ai_defaults
python manage.py createsuperuser
python manage.py collectstatic --noinput
```

All seed commands are safe to run again. They keep records you have edited in admin.

`check --deploy` should report only one warning: HSTS preload is deliberately off. Enable it later only after the domain is confirmed for preload.

## 7. Gunicorn service

`/etc/systemd/system/dovix-web.service`:

```ini
[Unit]
Description=Dovix Idea Bank web app
After=network.target postgresql.service redis-server.service

[Service]
User=dovix
WorkingDirectory=/home/dovix/dovix-idea-bank
EnvironmentFile=/home/dovix/dovix-idea-bank/.env
ExecStart=/home/dovix/dovix-idea-bank/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3 --timeout 120
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`--timeout 120` is deliberate: some AI-backed requests run for longer than the default.

## 8. Celery worker service

`/etc/systemd/system/dovix-worker.service`:

```ini
[Unit]
Description=Dovix Idea Bank background worker
After=network.target redis-server.service

[Service]
User=dovix
WorkingDirectory=/home/dovix/dovix-idea-bank
EnvironmentFile=/home/dovix/dovix-idea-bank/.env
ExecStart=/home/dovix/dovix-idea-bank/.venv/bin/celery -A config worker -l info --concurrency=2
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Each roadmap phase is generated in this worker, so it must be running for roadmaps to finish.

Start the services:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now dovix-web dovix-worker
```

## 9. Nginx and HTTPS

`/etc/nginx/sites-available/dovix`:

```nginx
server {
    listen 80;
    server_name dovix.example.com;

    location /static/ {
        alias /home/dovix/dovix-idea-bank/staticfiles/;
        expires 7d;
    }
    location /media/ {
        alias /home/dovix/dovix-idea-bank/media/;
    }
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 5m;
        proxy_read_timeout 120s;
    }
}
```

Enable it, then add a certificate:

```bash
sudo ln -s /etc/nginx/sites-available/dovix /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d dovix.example.com
```

Email: password reset and the contact form need an SMTP account. Set in `.env`:

```
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.your-provider.com
EMAIL_PORT=587
EMAIL_HOST_USER=your-sending-account
EMAIL_HOST_PASSWORD=your-smtp-password
EMAIL_USE_TLS=1
DEFAULT_FROM_EMAIL=Dovix Idea Bank <no-reply@dovix.example.com>
```

Send a test password reset to yourself after setting this up.

## 10. Admin setup after deployment

Follow [ADMIN_GUIDE.md](ADMIN_GUIDE.md):
1. Website settings: name, contact details, SEO text, social links. Turn maintenance off.
2. Add each AI provider and test its connection.
3. Add models, then assign and enable the features (discovery, validation, five roadmap phases). Set a fallback model where you can.
4. Platform settings: set the daily request cap and the monthly spend cap before opening the site to the public.

## 11. Backups

```bash
# Daily database dump (add to cron as the dovix user)
pg_dump -U dovix dovix_idea_bank | gzip > ~/backups/db-$(date +%F).sql.gz
```

Keep copies of `.env` (especially `FIELD_ENCRYPTION_KEY`) in a password manager or secrets vault, separate from the server.

## 12. Updating the app

```bash
cd ~/dovix-idea-bank && git pull && source .venv/bin/activate
pip install -r requirements.txt -r requirements-prod.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed_ai_defaults --update-schemas --update-prompts   # only if the release notes say so
sudo systemctl restart dovix-web dovix-worker
```

Do not run `--update-prompts` or `--update-schemas` by default: they replace prompt and schema text you may have edited in admin. Read the release notes first.

## 13. Responsive and browser checks (manual)

Automated tests do not check layout. Before launch, check the public pages and the dashboard at these widths, in Chrome and Safari:

| Width | Check |
|---|---|
| 375 px (phone) | Navigation opens and closes; forms fill the width; buttons do not overflow; report tables scroll sideways rather than breaking the page |
| 768 px (tablet) | Option cards and dashboard panels stack correctly; header nav works |
| 1280 px (desktop) | Layout matches the reference; no excess whitespace |

Also check: the roadmap page prints cleanly (Print or save as PDF), and a failed phase shows its retry button.

## 14. Known limits before launch

- **Live AI output** has been tested with mocked responses. Run a full discovery, validation and roadmap with real keys before opening the site.
- **Usage limits** can be exceeded by one request when two requests arrive at the same moment.
- **Guest IP limits** are not implemented; only per-session limits apply.
- **Email** uses the console backend until SMTP is configured.
- **Legal pages** are drafts.
