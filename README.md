# Dovix Idea Bank

AI-powered business planning: discover business ideas, validate them and generate a five-phase roadmap.

Status: foundation in progress. See [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).

## Requirements

- Python 3.14 (the project was set up with 3.14.4)
- PostgreSQL 15 or newer
- Redis (from Step 5)

## Setup

```powershell
# 1. Virtual environment (already created as .ideabank in this project)
python -m venv .ideabank
.ideabank\Scripts\activate

# 2. Dependencies
python -m pip install -r requirements.txt

# 3. Environment file
copy .env.example .env
# Edit .env: set DJANGO_SECRET_KEY, DB_PASSWORD, FIELD_ENCRYPTION_KEY

# 4. Database
python manage.py migrate

# 5. Default website content (safe to run again)
python manage.py seed_website_content

# 6. Admin account
python manage.py createsuperuser

# 7. Run
python manage.py runserver
```

Then open http://localhost:8000/ for the site and http://localhost:8000/admin/ for administration.

### Generating the encryption key

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put the output in `FIELD_ENCRYPTION_KEY` in `.env`. Keep it safe: losing it means stored API keys cannot be decrypted.

### Local development without PostgreSQL

Set `DJANGO_USE_SQLITE=1` in `.env`. This is for local experiments only. Production and staging must use PostgreSQL.

## Background worker (roadmap generation)

Roadmaps are generated in the background with Celery and Redis.

- Local, no Redis: set `CELERY_TASK_ALWAYS_EAGER=1` in `.env`. Generation runs inside the web request.
- With Redis: set `CELERY_TASK_ALWAYS_EAGER=0`, start Redis (`REDIS_URL` in `.env`), then in a second terminal from the project folder run:

```powershell
celery -A config worker -l info --pool=solo
```

## Tests

```powershell
python manage.py test apps
```

## Project layout

See [ARCHITECTURE.md](ARCHITECTURE.md). Planning documents:

- [PROJECT_PLAN.md](PROJECT_PLAN.md)
- [ARCHITECTURE.md](ARCHITECTURE.md)
- [DATABASE_DESIGN.md](DATABASE_DESIGN.md)
- [AI_ENGINE_DESIGN.md](AI_ENGINE_DESIGN.md)
- [UI_GUIDELINES.md](UI_GUIDELINES.md)
- [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md)
- [ADMIN_GUIDE.md](ADMIN_GUIDE.md)

## Security

- No API keys or secrets are stored in the repository. `.env` is git-ignored.
- Do not run with `DJANGO_DEBUG=1` in production.
- Report security issues to the maintainers privately.

## Licence

To be decided by the project owner.

## Scheduled tasks

Audits, daily plans, deadline notices and competitor checks run on a schedule. Start Celery Beat next to the worker:

    celery -A config worker -l info
    celery -A config beat -l info

Without beat nothing runs on a schedule. Buttons that run work now (audit, plan, competitor check) still work.
