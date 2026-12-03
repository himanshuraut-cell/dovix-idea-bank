# Phase 2 — Business Execution: Plan

Status: **Built, pending live verification.** All seven steps are implemented and the full suite passes (391 tests). Remaining: live AI runs and browser layout checks. Decisions in section 4 were accepted at their default values on 2026-12-01.
Last reviewed: 2026-12-01

## 1. Phase 1 review (prerequisites)

| Area | Status | Evidence | Gap before Phase 2 |
|---|---|---|---|
| Accounts (auth, profile, reset) | Complete | 185 tests across apps | None |
| Website admin, SEO, maintenance | Complete | `apps/core` tests | None |
| AI engine (providers, models, prompts, schemas, feature config, limits, logs, dashboard) | Complete in code | `apps/ai_engine` tests | **Live provider calls not verified.** All tests mock HTTP. Phase 2 depends on structured output from real models. |
| Idea discovery | Complete in code | `apps/business` tests | Live run pending |
| Idea validation | Complete in code | `test_validation.py` | Live run pending |
| Roadmap (five phases, Celery, retry, finance) | Complete in code | `test_roadmap.py` | Live run pending; Redis worker not yet run |
| User dashboard (Step 6) | Complete | `test_dashboard.py` | Dashboard edited on disk after build; re-test before extending |
| Deployment (Step 7) | Documented | `DEPLOYMENT.md` | Server not deployed; browser layout checks pending |
| FeatureFlag model | **Not built** | Deferred in Step 2 | Required by Phase 2 section 43 |
| PlatformSettings | Built | `apps/core` | Extend only |

**Recommendation:** before Step 2, run one live discovery, one validation and one full roadmap with a real provider key. Phase 2 generates tasks from roadmap content; if the roadmap is unreliable in live use, Phase 2 inherits that.

## 2. Reuse map (no duplicates)

| Brief asks for | Existing | Decision |
|---|---|---|
| Business | No `Business` model. A saved `Roadmap` is the business (owner, title, inputs, status, phases). | **Reuse `Roadmap` as the business.** Add `BusinessExecution` (one-to-one with `Roadmap`) for execution state. |
| BusinessRoadmap / RoadmapPhase | `Roadmap`, `RoadmapPhase` | Reuse as-is |
| User, AIProvider, AIModel, PromptTemplate, PromptVersion, AIFeatureConfiguration, AIRequestLog, AIUsageRecord, PlatformSettings | Built | Reuse. Add feature identifiers only. |
| FeatureFlag | Not built | Build in `apps/core` (Step 2) |
| Ownership | `subject_key` plus `owner` on jobs and roadmaps | Use `owner` for execution records; `owned_*` helpers in `apps/business/ownership.py` |
| Notifications | Not built | Build small `Notification` model (Step 7) |
| Email | Console or SMTP via env | Reuse `send_mail` |
| Chart.js | Not present | Add via CDN on dashboard pages only |
| Task / dependency engine | Not present | Build |

## 3. Proposed design

### 3.1 Data model (new)

- `BusinessExecution` — roadmap (1:1), status (`setup`, `active`, `archived`), launch date, business start date, currency, created/updated.
- `BusinessExecutionVersion` — snapshot of plan approvals, for audit.
- `DepartmentTemplate` — admin-managed default departments (name, icon, description, category, sectors, order, active).
- `BusinessDepartment` — per execution; from template or custom; status (active/archived); objectives; estimated budget.
- `Task` — execution FK, phase number (1–5), department FK, title, description, priority, status, progress %, start/due dates, estimated duration, estimated/actual cost, resources, completion criteria, expected outcome, notes, source roadmap phase FK, `ai_generated` flag, `draft` / approval fields, completed_at, archived.
- `TaskDependency` — task, prerequisite, type (`mandatory`, `recommended`), description, created. Unique (task, prerequisite). Constraint: same execution.
- `TaskNote`, `TaskAttachment`, `TaskActivity` (history).
- `TaskGenerationJob` — per phase, links to `AIGenerationJob`, status, draft output, approval state.
- `BusinessAudit`, `BusinessGap`, `BusinessGapActivity`, `GapTaskLink`.
- `DailyActionPlan`, `DailyActionItem`, `BusinessExecutionPreferences` (working hours, days, timezone, auto-generation flag, time).
- `FinancialTransaction`, `FinancialCategory`.
- `Notification`, `BusinessActivity`.
- `FeatureFlag` (core).

### 3.2 Progress logic (deterministic, no AI)

- Weight by priority: Low 1, Medium 2, High 3, Critical 4 (admin-configurable `TaskPriorityWeight`).
- Applicable tasks exclude Not Applicable and Draft/Archived.
- Readiness = sum(weight of Completed) / sum(weight of applicable) × 100. No applicable tasks → "Not started".
- Phase and department progress use the same formula over their own tasks.
- Recalculated inside the same transaction as any task status change, with `select_for_update` on the execution row to prevent races.

### 3.3 Dependency engine (Django-enforced)

- Graph checks in Python: DFS for cycles before any add; reject self-links and cross-execution links.
- Blocking: a task is `blocked` when any mandatory prerequisite is not Completed (or Not Applicable). Recomputed for dependents when a prerequisite changes state.
- Reopening a completed prerequisite re-blocks dependents that are not yet started.
- Removing a mandatory dependency needs explicit confirmation; every change writes `TaskActivity`.
- AI may propose dependencies; they are stored as drafts and only become active after approval.

### 3.4 AI features (new, configured in admin)

| Identifier | Purpose | Output |
|---|---|---|
| `BUSINESS_DEPARTMENT_GENERATION` | Recommend departments | Departments list |
| `TASK_GENERATION_PHASE_1` … `_5` | Tasks per roadmap phase | Task list with stable `ref` ids |
| `TASK_DEPENDENCY_ANALYSIS` | Suggest dependencies | Pairs by `ref` |
| `BUSINESS_GAP_DETECTION` | Audit gaps | Gap list |
| `DAILY_ACTION_PLAN` | Today's actions | Items referencing task ids |

Each uses existing `run_feature`, the existing limits, logs and fallback. Each needs a model assigned in admin before it works; features stay disabled until then.

Validation after every AI response: schema check (existing), then Django checks: every `ref` resolves within this phase or earlier, every task id belongs to this execution, every department id belongs to this execution, no cycles, no unknown statuses. Invalid references are rejected or marked for review; they are never silently dropped.

### 3.5 Background jobs

- Task generation: one Celery task per phase; idempotent by `(execution, phase, input_hash)`; retry per phase.
- Scheduled audits and daily plans: **one periodic task every 10 minutes** scans for due businesses (`next_run_at <= now`, row-locked) and enqueues per-business tasks. Idempotent: a business gets at most one default daily plan per local date.
- Celery Beat schedule lives in `settings.py`; no `django-celery-beat` dependency (see decision 4).

### 3.6 Security

- Every execution view resolves the business through `owned_roadmap`-style checks; cross-user access is 404.
- Attachments: stored outside the public media path; allowed types and size limits; served only through a view that checks ownership. **The nginx `/media/` alias in `DEPLOYMENT.md` must be removed or restricted when this lands.**
- Feature flags checked in each view and each service, not only in navigation.
- AI inputs: only the fields listed in the brief; no keys, no user emails.

## 4. Decisions needed from you

1. **Business = saved roadmap.** Execution attaches to a `Roadmap` (one business per roadmap). OK?
2. **Scheduling.** A single 10-minute scanner task (my default, no extra dependency), or `django-celery-beat` so admins can edit schedules in the UI?
3. **Currency.** One currency per business, taken from the budget range (INR today). Multi-currency is out of scope unless you want it.
4. **Attachments.** Allowed types PDF, PNG, JPG, DOCX, XLSX; 10 MB each; stored in a private directory. OK?
5. **Nine new AI features.** Each needs a model assigned before it runs. Would you like me to reuse the same primary model across them by default?
6. **Live testing first.** Confirm you can run one live roadmap before I start Step 2, so the task generator is built on real output.

## 5. Implementation steps

Each step: migrations, relevant tests, full suite, `DEVELOPMENT_PROGRESS.md` update.

| Step | Scope | Exit criteria |
|---|---|---|
| 1 | Review and this plan | Approved decisions in section 4 |
| 2 | Foundation: `FeatureFlag`, `BusinessExecution`, `DepartmentTemplate`, `BusinessDepartment`, `TaskPriorityWeight`, ownership, admin, seeds (departments, priority weights, flags). **AI prompts, schemas and features move to the steps that use them** (3, 5, 6), so no untested prompt text is seeded. | Create execution from roadmap; ownership tests; flags enforced in backend |
| 3 | Tasks and dependencies: models, dependency engine, status transitions, progress services, AI generation per phase with draft review and approval, task pages (list, kanban, filters, pagination) | Tasks generated as drafts, approved, edited, completed; cycles rejected; blocking verified |
| 4 | Dashboard: summary, five phases, departments, task statistics, financial records, deadlines, activity, business switcher, Chart.js | Dashboard numbers equal database counts |
| 5 | Gap detection: audits, gaps, duplicate prevention, gap-to-task, dismissal rules, optional scheduled audits | No duplicates on re-audit; dismissed gaps stay dismissed without new evidence |
| 6 | Daily action plan: eligibility logic, AI plan, plan page, completion integration, preferences, scheduled generation | One plan per business per local day; blocked tasks never recommended as executable |
| 7 | Notifications, activity history, query optimisation, permission and AI integration tests, responsive checks, documentation | Full suite green; `PHASE_2_BUSINESS_EXECUTION.md` complete |

## 5a. Step 2 decisions and record (2026-12-01)

- Execution attaches to `Roadmap` (`BusinessExecution` is one-to-one with a roadmap). Starting requires a completed or partially completed roadmap.
- Starting shows a confirmation page, locks the roadmap row, and creates the workspace once. Repeated submissions return the same workspace.
- Departments are copied from active templates whose sector list is empty or includes the business's sector. AI department recommendation (BUSINESS_DEPARTMENT_GENERATION) is Step 3.
- Feature flags fail closed. A disabled feature returns 404 from the view, so direct URLs cannot reach it.
- Business execution data is visible to superusers in admin only.
- Deferred to later steps: scheduler choice is implemented in Step 6; attachments in Step 3; currency stays one per business (INR default).

## 6. Risks

- **Model output quality.** Task quality depends on live models; mitigated by draft review and strict reference checks.
- **Cost.** Nine AI features, plus scheduled audits and daily plans, can spend quickly. Mitigated by per-feature limits, the monthly spend cap, and scheduled jobs that skip unchanged businesses.
- **Scope.** The brief is large. Each step ends in a working, tested state so the product stays usable if work pauses.
- **Attachments.** File handling is a security surface. Strict validation and private storage from the start.

## 6a. Acceptance check (brief section 'Final acceptance criteria')

| # | Criterion | Status |
|---|---|---|
| 1 | Registered users can convert roadmaps into execution workspaces | Done (`start_execution`, confirmation page) |
| 2 | AI generates departments and actionable tasks | Done: tasks per phase (drafts); departments from sector templates, plus AI suggestions the user chooses from |
| 3 | Users review and approve generated tasks | Done (drafts page, approve, reject) |
| 4 | Users create, edit and complete tasks manually | Done |
| 5 | Dependencies block and unblock tasks | Done |
| 6 | Circular dependencies are prevented | Done (DFS cycle check, tested) |
| 7 | Readiness updates from real completion | Done (weighted, tested) |
| 8 | Phase-wise progress calculated correctly | Done |
| 9 | Department-wise progress calculated correctly | Done |
| 10 | Dashboard statistics reflect database records | Done (tested against counts) |
| 11 | Users record investment, expenses and revenue | Done (Decimal amounts, category rules) |
| 12 | AI identifies business gaps | Done (audit; live run pending) |
| 13 | Gaps convert into tasks | Done |
| 14 | Repeated audits do not duplicate gaps | Done (tested) |
| 15 | AI generates personalised daily plans | Done (live run pending) |
| 16 | Daily plans respect dependencies and working hours | Done (blocked excluded; time capped; tested) |
| 17 | Users switch between businesses | Done (dashboard switcher, My Businesses) |
| 18 | Admins configure new AI models and prompts | Done (features, prompts, schemas seeded and editable) |
| 19 | Admins enable or disable Phase 2 features | Done (feature flags, enforced at the view) |
| 20 | Phase 1 keeps working | Done (full suite passes) |
| 21 | Features implemented and tested | Done (391 tests); documentation updated |
| 22 | UI consistent with the theme | Done in code; browser checks pending |

Attachments on tasks and financial records are built: private storage, PDF, PNG, JPG, CSV, XLSX, DOCX or TXT, 5 MB, 10 per record.

## 7. Out of scope (per the brief)

Advanced financial simulator, competitor monitoring, AI CEO/CTO/CFO/CMO, legal assistant, sales manager, third-party and payment integrations, subscriptions, advanced accounting, team management.
