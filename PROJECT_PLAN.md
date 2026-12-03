# Dovix Idea Bank — Project Plan

Status legend: **Done**, **In progress**, **Pending**, **Blocked**. Live status is in [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).

## 1. Goal

An AI-powered business planning platform with three core features:

1. AI Idea Discovery
2. Business Idea Validation
3. AI Business Roadmap (five phases)

All AI providers, keys, models, prompts and feature assignments are managed from Django Admin. No business-management features (progress tracking, tasks, finance, departments, team, subscriptions) are built in this release.

## 2. Technology

| Area | Choice |
|---|---|
| Backend | Python 3.14, Django 5.2 (monolith) |
| Database | PostgreSQL (SQLite allowed only for local development via `DJANGO_USE_SQLITE=1`) |
| Frontend | Django templates, HTML5, CSS3, vanilla JavaScript, Fetch API |
| Icons | Font Awesome Free 6 |
| Background jobs | Celery + Redis (from Development Step 5) |
| Config | `.env` via python-dotenv |
| Virtual environment | `.ideabank/` in the project root |

No React, Next.js, Vue or other frontend framework.

## 3. Development steps

Steps run in order. Each step is tested before the next starts. `DEVELOPMENT_PROGRESS.md` is updated at the end of each step.

| Step | Scope | Status |
|---|---|---|
| 0 | Planning documents | Done |
| 1 | Project foundation: settings, PostgreSQL config, apps, base templates, theme, public landing page, authentication, dynamic website administration | Done (tests pass on SQLite; PostgreSQL run pending local install) |
| 2 | Dynamic AI engine: providers, adapters, models, prompts, versioning, feature configuration, response validation, admin test actions, request logging, usage limits | Pending |
| 3 | AI Idea Discovery | Pending |
| 4 | Business Idea Validation | Pending |
| 5 | AI Business Roadmap (Celery, five phases, retry per phase, PDF export) | Pending |
| 6 | User dashboard | Pending |
| 7 | Testing, security review, responsive testing, production config, deployment docs | Pending |

## 4. Requirements traceability

Requirement numbers refer to the Phase 1 development prompt.

| Section | Requirement | Step | Notes |
|---|---|---|---|
| 3 | Light theme, palette, Font Awesome, responsive | 1 | See [UI_GUIDELINES.md](UI_GUIDELINES.md) |
| 4 | Public landing page with three options and extra sections | 1 | Content comes from `WebsiteSection`, `FAQ` |
| 4 | Header: Home, Discover Ideas, Validate Idea, Business Roadmap, About Us, Login, Sign Up | 1 | Nav items are admin-managed |
| 5 | Registration, login, logout, password reset, profile | 1 | Email-based login |
| 5 | Guest usage limits, guest session ownership | 2 | |
| 6–8 | The three AI features | 3–5 | |
| 9 | Dynamic AI engine | 2 | See [AI_ENGINE_DESIGN.md](AI_ENGINE_DESIGN.md) |
| 10 | Prompt templates, versions, variables, preview | 2 | |
| 11 | Feature configuration per feature and roadmap phase | 2 | |
| 12 | Generation workflow | 2–5 | |
| 13 | Structured response schemas and validation | 2 | |
| 14 | Admin sections A–F | 1, 2, 6 | A is done in Step 1 |
| 15 | Database models | Each step | See [DATABASE_DESIGN.md](DATABASE_DESIGN.md) |
| 16 | Security and performance | Throughout, reviewed in 7 | See [ARCHITECTURE.md](ARCHITECTURE.md) |
| 17 | SEO: meta, canonical, OG, sitemap, robots | 1 | Private pages are `noindex` |
| 19 | Planning documents and seed commands | 0, 1 | `seed_website_content` is done |

## 5. Acceptance criteria (from the release brief)

- A guest can discover ideas, validate an idea and generate a five-phase roadmap without logging in.
- Users move between the three features without re-entering information.
- Registered users can save and revisit results.
- Administrators can configure providers and credentials, add/enable/disable models, and edit and test prompts without code changes.
- Each AI feature and roadmap phase can use a different configured model.
- AI responses are validated and displayed in structured form.
- Failed roadmap phases can be retried independently.
- Usage limits and API cost controls work.
- All public website content is editable in Django Admin.
- The UI follows the light-theme reference.
- All functionality is tested. No fake AI responses, hard-coded statistics or non-functional buttons at release.

## 6. Out of scope for this release

Business progress tracking, department tracking, task management and dependencies, gap detection, financial transactions and simulator, competitor monitoring, AI virtual departments, daily AI action plans, third-party integrations, team management, subscription payments.

The architecture leaves room for these (see [ARCHITECTURE.md](ARCHITECTURE.md)) without building them now.

## 7. Open decisions

- **Legal content.** Privacy Policy and Terms text is seeded as a DRAFT. It must be reviewed by qualified counsel before launch.
- **Font and icon delivery.** Inter and Font Awesome load from public CDNs. Self-hosting can be considered in Step 7.
- **Guest result storage.** Guest results will use session-scoped records with an expiry period (Step 2 decides the default).
