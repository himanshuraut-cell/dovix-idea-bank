# Architecture

## 1. Shape

A single Django project with focused apps. Business logic lives in services and adapters, not in views. Views handle HTTP only.

```
DOVIX IDEA BANK/
├── config/                 Settings, root URLs, WSGI/ASGI, Celery app
├── apps/
│   ├── accounts/           Email-based User, UserProfile, auth views and forms
│   ├── core/               Website configuration (settings, sections, nav, FAQs, static pages),
│   │                       SEO helpers, maintenance middleware, sitemap, robots, contact form
│   ├── ai_engine/          (Step 2) providers, adapters, models, prompts, schemas, configs, logs, usage
│   ├── business/           (Step 3+) sectors, types, budgets, ideas, validations, roadmaps
│   └── guest/              (Step 2+) guest session ownership and limits
├── templates/              base.html, partials/, one folder per app
├── static/                 css/main.css, js/main.js, img/
├── docs/                   none; planning docs live at the project root
└── .ideabank/              Virtual environment (not committed)
```

Each app owns its models, admin, migrations, tests and management commands.

## 2. Request flow (public pages)

1. `SecurityMiddleware` and `SessionMiddleware` run.
2. `MaintenanceModeMiddleware` returns a 503 page for anonymous visitors when maintenance mode is on. Staff and `/admin/` are never blocked.
3. The view builds context using `seo_context()` for title, description and `noindex`.
4. The `site_context` context processor adds `website` (singleton settings), `header_nav`, `footer_nav` and `canonical_url`.
5. Templates render content. Admin-edited text is output with auto-escaping. HTML is never rendered from the database.

Note: the site-settings object is named `website` in templates. Django's auth views add a `site` variable to their context, which would overwrite a context processor named `site`.

## 3. Configuration

- Secrets and environment values come from `.env` (see `.env.example`). `DJANGO_SECRET_KEY` is required outside debug mode.
- Database is PostgreSQL by default. `DJANGO_USE_SQLITE=1` is a local development fallback only.
- Non-secret site content (name, nav, sections, FAQs, pages, SEO text, maintenance) lives in the database and is managed in Django Admin.
- Provider API keys are stored encrypted in the database (Step 2), using a Fernet key from `FIELD_ENCRYPTION_KEY`. Keys are never written to logs, templates or JavaScript.

## 4. Authentication

- Custom `accounts.User` with email as the login identifier. `AUTH_USER_MODEL` is set before the first migration.
- Passwords use Django's hashers and the configured validators (minimum 10 characters, common-password and similarity checks).
- Login, logout (POST only), registration, password change and password reset use Django's auth machinery with custom templates.
- Password reset responses do not reveal whether an email is registered.
- Session cookies are HttpOnly and SameSite=Lax. In production they are also Secure, and HSTS is enabled.

## 5. Security controls

| Concern | Control |
|---|---|
| CSRF | Django CSRF middleware. Fetch calls send `X-CSRFToken`. |
| XSS | Auto-escaping everywhere. No `|safe` on admin content. Structured AI output is rendered through templates only (Step 2+). |
| Clickjacking | `X_FRAME_OPTIONS = "DENY"` |
| Honeypot spam | Hidden `website` field on the contact form |
| Private pages | `noindex, nofollow` meta tag and `Disallow` in robots.txt. Excluded from sitemap. |
| Error detail | Email failures are logged server-side, and users see a generic message. |
| Object ownership | Querysets for saved content are filtered by the requesting user (Step 3+). Tests will cover cross-user access. |

## 6. Background work (Step 5)

Roadmap phases run as Celery tasks. Redis is the broker. `CELERY_TASK_ALWAYS_EAGER` lets tests run tasks inline. Each phase is a separate task that records its own `AIGenerationJob`. A failed phase can be retried without regenerating the others.

## 7. Extensibility

Future business-management features (tasks, finance, departments) will become new apps that depend on `business`. The existing apps do not need to change for them. Models for those features are not created in this release.

## 8. Deployment outline

- Gunicorn behind a reverse proxy serving `/static/` (collected with `collectstatic`) and `/media/`.
- PostgreSQL and Redis as managed services.
- Celery worker and beat as separate processes.
- Run `seed_website_content` and the AI seed commands once per environment. Both are idempotent.
- Details are finalised in Step 7.
