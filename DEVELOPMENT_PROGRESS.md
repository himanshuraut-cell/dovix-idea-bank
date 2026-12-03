# Development Progress

Last updated: 2026-12-01

## Summary

| Step | Status | Verified by |
|---|---|---|
| 0. Planning documents | Done | Files at project root |
| 1. Project foundation | Done (SQLite); PostgreSQL run pending | `manage.py test apps` |
| 2. Dynamic AI engine | Done (no live provider calls yet) | `manage.py test apps`: 90 tests pass |
| 3. AI Idea Discovery | Done (mocked AI calls; live run pending your key) | `manage.py test apps`: 115 tests pass |
| 4. Business Idea Validation | Done (mocked AI calls; live run pending) | `manage.py test apps`: 138 tests pass |
| 5. AI Business Roadmap | Done (mocked AI calls; Redis worker needed for background mode) | `manage.py test apps`: 157 tests pass |
| 6. User dashboard | Done | `manage.py test apps`: 178 tests pass |
| 7. Testing and deployment | Done, except manual browser checks and live AI runs | `manage.py test apps`: see Step 7 section |

## Step 1 — Project foundation (done)
- Django 5.2 project, settings from `.env`, PostgreSQL default with `DJANGO_USE_SQLITE=1` for local development.
- Custom email-based `accounts.User` and `UserProfile`.
- Registration, login, logout (POST), profile, password change and reset.
- Website settings, homepage sections, navigation, FAQs and static pages, managed in admin.
- Public pages, base templates, light theme, responsive layout, SEO, `robots.txt`, `sitemap.xml`, maintenance mode.
- `seed_website_content` (idempotent).

## Step 2 — Dynamic AI engine (done)

### Built
- **Providers** (`AIProvider`): five provider types, encrypted API key (Fernet, `FIELD_ENCRYPTION_KEY`), masked key display, HTTPS enforced except localhost, timeout and retry settings, active flag, stored last connection test result.
- **Adapters**: OpenAI, OpenRouter, OpenAI-compatible (Chat Completions format), Anthropic (Messages), Google Gemini (generateContent). Keys go in headers only. Errors are classified as auth, rate_limited, timeout, server, bad_request, content_filtered, validation or unknown, and key values are redacted from provider messages.
- **Models** (`AIModel`): parameters, token limits, prices per million tokens, JSON-mode flag, active, default (only one), priority. Cost estimates are computed from token usage.
- **Prompts** (`PromptTemplate`, `PromptVersion`): placeholders limited to an allowed list, declared per prompt. Every content change creates a version. Restore creates a new version. Preview renders with sample values. Test runs a feature with sample inputs.
- **Placeholder safety**: values wrapped in `<user_input name="...">` blocks, control characters removed, closing-tag injection neutralised, nothing evaluated.
- **Response schemas** (`AIResponseSchema`): JSON Schema 2020-12. Responses are parsed (fenced JSON accepted), validated, and sanitised (markup removed, sizes capped) before saving.
- **Feature configuration** (`AIFeatureConfiguration`): seven identifiers; primary and fallback model; prompt; schema; guest and registered daily limits; output tokens; timeout; retry limit; enabled flag. Enabling requires a primary model.
- **Workflow** (`run_feature`): feature check, limits, prompt render, duplicate in-flight check, attempts with retry on the same model, fallback only for retryable errors or validation failures, per-attempt logs, usage recorded on success only.
- **Limits**: platform master switch, daily request cap, monthly spend cap (estimates), per-subject daily feature limits.
- **Guest handling**: guest subject is a keyed hash of the session key; guest jobs get an expiry time.
- **Admin**: provider test action; model sample test; prompt preview, test and version restore; feature test; read-only request logs with usage dashboard (last 30 days); job and usage views; jobs visible to superusers only.
- **Settings**: `PlatformSettings` singleton in `core` (AI switch, daily and spend caps, guest expiry, default timeout, idea count).
- **Seeds**: `seed_ai_defaults` creates 7 schemas, 7 prompts and 7 disabled feature configurations. No providers, keys or models.

### Tests (90, all passing)
- Encryption and key handling; HTTPS rule; single default model; cost arithmetic.
- Prompt versioning, restore, placeholder declaration rules.
- Templating escape and rejection rules; schema validation; markup stripping.
- Each adapter's request and response shape (mocked HTTP); status code classification; timeout and connection errors.
- Generation: success, retry then success, fallback, no fallback on auth errors, validation retry, user-safe failure message, disabled feature, guest and daily limits, failed attempts not counted, platform switch, spend cap, daily cap, in-flight duplicate, no prompt text in logs, wrapped inputs sent.
- Provider connection test (success, failure, no model).
- Seed idempotency and allowed-variable check; feature validation rules.
- Admin pages render for staff; job admin hidden from non-superusers.

### Deviations from the brief (decided in this step)
- **No separate `GuestGeneration` model.** Guest results are `AIGenerationJob` rows with `expires_at`. Fewer tables, same behaviour. Step 3 may still add a dedicated model if it needs one.
- **No `FeatureFlag` model.** Each feature's enabled flag is on `AIFeatureConfiguration`, which covers "enable or disable each feature independently".
- **Response schema lives on the feature**, not the prompt. A prompt can be reused, and the schema is what makes the output valid.
- **Platform settings in `core`**, next to website settings.
- **Admin tests are not rate-limited.** They are staff-only and each click runs one request. Add a limit before opening admin to more staff.
- **Adapters are tested with mocked HTTP only.** No live provider has been called. Request shapes follow each provider's documented format, but they should be checked with a real key before relying on them.
- **Concurrency.** Usage limits are checked before a request and recorded after success. Two simultaneous requests could both pass a limit by one. Acceptable for now; revisit with row locking if needed.
- **No IP-based guest backstop.** The brief mentions it. Only the per-session limit is implemented.
- **Phase 2 projections** are described in the prompt, but the deterministic Python calculations are planned for Step 5.

## Step 3 — AI Idea Discovery (done)

### Built (`apps/business`)
- **Admin-managed lookups:** business sectors (16 seeded), business types (Online, Offline, Hybrid), countries (8 seeded), experience levels, budget ranges (INR bands). Each has order and active controls. Seed with `python manage.py seed_business_lookups`.
- **Discovery form:** simple section (sector, country, budget, skills, interests, experience, business type). Advanced options (collapsed): state, city, customer type, individual or team, additional requirements. Only active lookup items are offered.
- **Generation:** runs the `IDEA_DISCOVERY` feature through the AI engine. Number of ideas comes from Platform settings. A progress note shows while the request runs. The request is synchronous for now; roadmap generation moves to Celery in Step 5.
- **Results page:** one card per idea with investment, competition, difficulty and launch time. Actions: View details, Validate this idea, Generate roadmap, Save idea.
- **Idea detail page:** every field the brief asks for, with estimates marked and assumptions listed.
- **Saving:** registered users save to `BusinessIdea`. The idea is copied, so it survives if the generation job is removed. Saving twice does not duplicate.
- **Guest to account:** guests can see results for their session. Saving prompts a login. On login, that session's results are claimed by the user without another AI request. Results of other users are never claimed.
- **Ownership:** results and saved ideas return 404 to anyone else. Guest results expire on the platform setting.
- **Handoff:** "Validate this idea" and "Generate roadmap" store the idea and its inputs in the session (`apps/business/handoff.py`, `read_handoff()`). Steps 4 and 5 read this to pre-fill their forms. The validation and roadmap pages are still placeholders.
- **Saved ideas pages:** `/saved-ideas/` and detail. Header link for logged-in users.

### Tests (115 total, all passing)
Lookup seeding and inactive items; form-to-prompt mapping; required skills; advanced options; guest generation and session ownership; results and detail access; expired results; limits; disabled feature; failed generation message; guest save, login claim with no AI call, no duplicate saves, no stealing of another user's results; saved-idea ownership; handoff for validation and roadmap.

### Deviations and gaps
- **Country and state:** the brief asks for country and state managed in admin. Country is a lookup. State and city are free text, not a managed list. State lookups can be added later.
- **Currency:** budget ranges carry a currency code, but the form shows labels only and does not convert.
- **Business model:** no `Business` table yet. The brief's "create and manage multiple businesses" belongs to Step 6.
- **Saved ideas cannot be deleted or edited** yet. That belongs to Step 6.
- **Live AI output is untested.** Tests use mocked responses that follow the schema. Run one real discovery after adding your provider key.

## Step 4 — Business Idea Validation (done)

### Built
- **Form** (`/validate-business-idea/`): business name, description (min 20 characters), industry, country, budget, target customers, business model (online, offline or hybrid). Advanced: state, city, team size, additional information.
- **Pre-fill:** from a discovered idea (handoff from Discovery or Saved ideas), from an earlier report ("Refine idea"), or blank ("Start with a blank form instead").
- **Report page:** final assessment first (recommendation, reasoning, assumptions, next steps, improvements), then the eight sections from the brief, then sources when the AI gives any. Always marked as a preliminary AI assessment. Section list and lists are built by `apps/business/report.py`.
- **Actions on a report:** Save (registered users; guests are asked to log in and their results carry over), Refine, Regenerate (new report from the same inputs), Generate roadmap (passes the validation summary to Step 5).
- **Saved reports:** `/saved-validations/` and detail, private to the owner. Header link for logged-in users.
- **Shared access rule:** `apps/business/ownership.py`. Discovery and validation results use the same check.
- **Schema:** the validation schema now has an optional `sources` list. The prompt asks for sources only when they are reliable.
- **Seed flags:** `seed_ai_defaults --update-prompts --update-schemas` updates existing prompts and schemas. Prompts are saved as new versions.

### Tests (138 total, all passing)
Form rules and mapping; pre-fill from handoff and from a previous report; blank start; generation with the preliminary banner and sources; privacy of reports; disabled feature and failure messages; regenerate; guest save with login claim and no duplicate saves; saved reports ownership; roadmap handoff carrying the validation summary.

### Gaps
- **Live AI output untested.** Tests use a schema-valid response. Run one real validation after enabling the feature.
- **Market data is not live.** The report says so. Figures are AI estimates.
- **Roadmap page is still a placeholder.** Step 5 reads `read_handoff()`, which now includes `validation_summary`.
- **Saved reports cannot be edited or deleted yet.** That belongs to Step 6.

## Step 5 — AI Business Roadmap (done)

### Built
- **Form** (`/generate-business-roadmap/`): business name, description, sector, country, budget, target audience, business model, launch timeline, skills. Advanced: state, city, team size, additional requirements. Pre-filled from a discovered idea or a validation report (the validation summary is passed to Phase 1 onwards).
- **Background generation (Celery):** `apps/business/tasks.py`. Phases run in order, because each uses the summaries of earlier ones. Each phase is saved as soon as it finishes. A failed phase does not stop the others.
- **Live progress:** the page polls `/roadmaps/<id>/status/` and shows real stages (Analysing business requirements, Generating Phase N, Preparing final roadmap). No fake percentages.
- **Per-phase storage:** `Roadmap` and `RoadmapPhase` tables. Each phase keeps its content, its AI job and any error.
- **Retry and regenerate:** a failed phase is retried without regenerating the others and without using a limit. A finished phase can be regenerated; that counts against its daily limit.
- **Usage limits:** a full roadmap counts as one use of the Phase 1 feature, so a guest can generate all five phases within the guest limit.
- **Phase 2 finance:** the AI supplies price, costs, initial investment and volumes as assumptions. `apps/business/finance.py` calculates break-even, monthly and annual revenue and profit for each scenario, and payback. The AI does not do the arithmetic.
- **Result page:** summary (investment, timeline, phases ready), phase navigation, each phase with objectives, expandable sections, cost table, checklist (marked as planning only), risks, sources. Phase-specific tables for financial projections, legal requirements (classified as mandatory, conditional, optional or requires verification), build setup, and KPIs.
- **Print / PDF:** the Print button opens the browser print dialog. A print stylesheet hides navigation and controls. Choose "Save as PDF" in the dialog.
- **Ownership and claims:** guest roadmaps are private to the session and move to the account on login (no new AI request). Saved roadmaps list at `/saved-roadmaps/`.
- **Admin:** roadmaps are visible to superusers only.

### Tests (157 total, all passing)
Finance maths and error cases; numeric text accepted; full generation with Phase 2 calculations; detail page; earlier-phase context; partial success; single-phase retry; limited regeneration; status endpoint; setup message when a phase is not enabled; guest roadmap limit; worker unavailable; privacy of roadmaps; login claim; saved roadmap list; validation handoff into Phase 1.

### Running it
- **Local, no Redis:** `.env` has `CELERY_TASK_ALWAYS_EAGER=1`. Generation runs inside the web request, so the page waits (several minutes for five phases). Fine for testing.
- **With Redis:** set `CELERY_TASK_ALWAYS_EAGER=0`, run Redis, then run the worker from the project folder: `celery -A config worker -l info --pool=solo` (on Windows `--pool=solo` is required).
- **Admin setup:** all five ROADMAP_PHASE features need a primary model and must be enabled, or the form refuses to start a roadmap and explains why.

### Gaps and decisions
- **Browser PDF, not a server PDF.** Print to PDF is built in. A server-generated PDF can be added later.
- **Roadmap versions and phase templates** (from the brief's model list) are not built. Phase content is stored with each roadmap, so changing prompts never alters saved roadmaps.
- **Regenerating Phase 1 does not update later phases.** The later phases keep their earlier text. Regenerate them if needed.
- **Daily platform cap counts roadmaps, not individual phases.**
- **Checklists are not tracked** (per the brief, planning information only).
- **Live AI output untested.** Run one real roadmap after enabling the five phases.

## Step 6 — User dashboard (done)

### Built
- **Dashboard** at `/dashboard/` (login required): quick actions (Create new business, Discover ideas, Validate idea, Generate roadmap); counts; lists of saved ideas, validation reports and roadmaps (five most recent each); recent AI generations, each linked to its result where one exists.
- **Rename and delete** saved ideas, reports and roadmaps from the dashboard. Owner only; other users get a 404. Delete requires a POST and a confirmation prompt.
- **"Create new business"** opens the validation form blank.

### Tests
`apps/business/test_dashboard.py`: login required; only own items and counts shown; quick actions present; generation links; rename for each kind; blank names rejected; ownership on rename and delete; roadmap delete removes its phases; delete requires POST; unknown kinds return 404.

### Not built (per the brief)
Progress tracking, department tracking, tasks and financial tracking.

## Step 7 — Testing and deployment

### Done
- **Deployment check:** `manage.py check --deploy` with production-style settings reports one warning, HSTS preload, which is off on purpose.
- **Production settings:** HSTS includes subdomains; WhiteNoise serves static files; `DJANGO_BEHIND_PROXY` trusts Nginx's HTTPS header; SMTP settings are read from `.env`.
- **Security review:** scanned for unsafe HTML output, `eval`, CSRF exemptions and GET-based changes. Findings: no CSRF exemptions; all state-changing actions require POST; `format_html` is used correctly. Two GET links (handoff to Validate and Roadmap) only write to the visitor's own session.
- **Security tests** (`apps/core/test_security.py`): missing CSRF token rejected; login redirect cannot leave the site; API keys never appear on admin pages; stored AI output is escaped; admin requires staff; saved pages are `noindex`.
- **Error pages:** friendly 404 and 500 pages. The 500 page does not touch the database.
- **Deployment guide:** `DEPLOYMENT.md` covers the server, PostgreSQL, environment variables, seeding, Gunicorn, Celery worker, Nginx with HTTPS, SMTP, admin setup, backups, updates, and launch checks.

### Not done here (need you)
- **Responsive browser checks** at 375, 768 and 1280 px. The checklist is in `DEPLOYMENT.md` section 13. I cannot open a browser to check layout.
- **Live AI runs** for discovery, validation and each roadmap phase, with real keys.
- **Production deployment** on a server, and legal review of the Privacy and Terms drafts.

### Known limits (recorded in DEPLOYMENT.md section 14)
Live AI output, usage limits under simultaneous requests, no IP-based guest limit, console email until SMTP is set, draft legal text.

## Phase 2 — Business Execution

| Step | Status |
|---|---|
| 1. Review and plan | Done. See `PHASE_2_BUSINESS_EXECUTION.md`. Defaults accepted. |
| 2. Foundation (flags, execution, departments) | Done. 29 execution tests; see Phase 2 Step 2 notes below |
| 3. Tasks and dependencies | Done. Tasks, drafts and approval, dependency rules, progress maths, task pages |
| 4. Dashboard | Done. Business dashboard, five-phase progress, money recording, business switcher |
| 5. Gap detection | Done. Audits, duplicate-safe gaps, gap-to-task, review on completion, scheduled audits (see notes) |
| 6. Daily action plan | Done. Eligibility, AI ordering, plan items, preferences, scheduled plans |
| 7. Notifications, activity, tests, documentation | Done. Live AI checks and browser layout checks still to do |

Step 2 notes (done):
- `core.FeatureFlag` (checked by `core/flags.py`); nine Phase 2 flags seeded. Disabled features return 404 at the view.
- `business`: `BusinessExecution` (one per roadmap, owner-checked), `BusinessDepartment`, `DepartmentTemplate` (admin, sector-restricted), `TaskPriorityWeight` (admin, seeded 1/2/3/4).
- Pages: confirm and start (`/roadmaps/<id>/execution/`), workspace (`/execution/<id>/`), department add, edit and archive. "Start business execution" button on completed roadmaps.
- AI prompts for the new features are not seeded yet. They move to Steps 3, 5 and 6 with the code that uses them.
- Not yet run live: nothing in Step 2 calls AI.

Blocked: live AI runs of Phase 1 (recommended before Step 3, since tasks are generated from roadmap content).

### Phase 2 notes: Steps 3 to 5

**Step 3, tasks and dependencies**
- Task, TaskDependency, TaskActivity and TaskGenerationJob models. Priorities, statuses and task references are validated in `task_rules.py`.
- AI generates draft tasks per roadmap phase (TASK_GENERATION_PHASE_1 to 5). Django checks every department, prerequisite reference and cycle before saving. Unknown references are noted on the draft, not dropped.
- Dependencies block tasks automatically. Cycles, self-links and cross-business links are refused. Removing a required dependency needs confirmation.
- Progress is weighted by priority from TaskPriorityWeight. Drafts, archived and not-applicable tasks are excluded. No applicable tasks shows "not started".
- Pages: task list (filters, sort, pagination, board view), task detail, drafts review.
- Gaps: regeneration never deletes completed or edited tasks. Duplicate titles are skipped.

**Step 4, business dashboard**
- The workspace page is the business dashboard: summary, five-phase progress, departments, deadlines, a deterministic "suggested for today" list (not AI), recent activity, and a business switcher.
- Estimated investment (AI, roadmap phase 2) is shown separately from actual investment recorded by the user.
- Financial categories and transactions (investment, expense, revenue). Decimal amounts. Category must match the type.
- Charts use Chart.js from a CDN.

**Step 5, gap detection**
- BUSINESS_GAP_DETECTION AI feature with the prompt from the brief. Admin-managed gap categories.
- Each audit saves gaps without duplicates (key from category and normalised title). User notes and decisions survive re-audits. Dismissed gaps return only with new evidence. Resolved gaps are not reopened.
- A gap can be converted into a task, or linked to an existing task in the same business. Completing a linked task flags the gap for review; it is never closed automatically.
- Scheduled audits: a Celery Beat task runs every 10 minutes. It queues only businesses that are due and changed since the last audit, so unchanged businesses do not use AI.

**Known gaps in Phase 2 so far**
- Attachments on tasks and financial records are built (private storage, 5 MB, 10 per record). AI department suggestions are built; the user chooses which to add.
- Gap-detection and scheduled audits have not been run live.
- Scheduled daily plans (Step 6) will use the same 10-minute scanner.

### Phase 2 notes: Step 6 (daily action plan)
- Eligibility is decided in Django (`daily_plan.candidates`). Blocked tasks are never offered. Their open prerequisites are offered with the reason they unblock a task.
- The AI only orders and explains the offered candidates. Any task reference it invents is rejected. Time is capped at the working hours in the business's preferences.
- Suggested new tasks are shown for approval. Accepting one creates a pending task; declining changes nothing.
- Done completes the task through the normal task rules, so a blocked task refuses with the reason.
- One automatic plan per business per local day, created by a 10-minute scheduled task. Manual refreshes are limited per day (platform setting).

### Phase 2 notes: Step 7 (notifications, activity, quality)
- In-app notifications for: plan ready or failed, audit completed or failed, critical gap found, task unblocked, phase completed, task generation failed, task due tomorrow or overdue. Each event notifies once (dedupe key). Unread count shows in the header.
- Activity history per business: task, dependency, gap and money changes, newest first.
- Quality checks: notifications; activity; a permission matrix that checks every owner-only page answers 404 to another user; AI prompt and schema contracts (every prompt uses only allowed variables and renders; every schema is valid); repeat-safe background jobs; a query budget that stops the workspace getting slower as tasks grow.
- Real defects found by these checks and fixed: the activity page sorted dictionaries as if they were objects; a blocked task's completion message did not name the open prerequisites.
- Documentation: `PHASE_2_BUSINESS_EXECUTION.md`, `ADMIN_GUIDE.md` (Phase 2 section), `README.md`.

**Known gaps at the end of Phase 2**
- Live AI runs for gap detection, the daily plan and scheduled audits have not been run against a real provider.
- Browser layout checks at 375, 768 and 1280 px are still to do.
- Attachments on tasks and financial records are built (private storage, 5 MB, 10 per record). AI department suggestions are built; the user chooses which to add.
- Notifications are in-app only; email is sent only where the user has opted in (daily plan ready).

## Pending

### Step 1 follow-ups
- [ ] Install PostgreSQL, set `DJANGO_USE_SQLITE=0` and `DB_*` in `.env`, run `migrate` and the tests there.
- [ ] Browser check of responsive layouts at 375px, 768px and 1280px.
- [ ] Legal review of Privacy Policy and Terms drafts.

### Step 2 follow-ups
- [ ] Run a real connection test against each provider you use, and a sample model test.
- [ ] Add admin rate limiting for model and feature tests.

### Steps 3–7
See [PROJECT_PLAN.md](PROJECT_PLAN.md) section 3.

## Blocked
- **PostgreSQL verification.** Not installed on the development machine yet.
- **Redis.** Needed from Step 5 (background roadmap jobs).
- **Live AI calls.** Need a real API key from you, entered in the admin. None is stored in the repository.


## Phase 3: Growth tools

- Step 1, financial simulator: built and tested. Plan in PHASE_3_GROWTH_TOOLS.md. Calculations in pps/business/simulator.py (Decimal, no database). Saved scenarios, comparison, AI recommendations (live-checked on Gemini), admin presets and flag.
- Step 2, competitor monitoring: built and tested. Public pages only, robots.txt obeyed, private addresses refused, snapshots, change detection with notifications, AI discovery (unverified until read), AI review, scheduled checks. Live read and AI discovery checked on 2026-12-02.
- Step 3, AI virtual departments: built and tested. Six departments with a chat each, business context limited per department, recommended tasks created only on approval, departments write task reports (drafts, criteria check), reports page, admin configuration. Live CFO chat and task report checked on 2026-12-02.
- Step 4, quality and documentation: not started.
- Browser layout and chart rendering for the simulator are not checked yet (no browser in the build session).
\n