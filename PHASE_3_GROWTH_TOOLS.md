# Phase 3: Growth Tools (plan and status)

Status: **In progress.** Steps 1, 2 and 3 are built and tested. Step 4 (quality and documentation) is next.
Last reviewed: 2026-12-02

## 1. Inspection

| Area | Existing | Decision |
|---|---|---|
| Business workspace | `BusinessExecution` (1:1 `Roadmap`) is the business. Every page is owner-only. | Reuse. Every new record hangs off `BusinessExecution`, so each business keeps its own data. |
| Money | `FinancialTransaction` records what was actually spent or earned. The AI's estimates live on the roadmap. | Simulator stores its own scenarios. It never writes to `FinancialTransaction`. |
| AI engine | `run_feature()`, prompts and schemas seeded per feature, feature configs, usage logs. | Reuse. Each AI feature added here is a feature id, a seed file and a service. |
| Feature flags | `FeatureFlag` plus `require_feature()`; 404 when off. | Add one flag per tool. |
| Charts | Chart.js from CDN, data passed with `json_script`. | Reuse. |
| Admin | Editable for staff; business data read-only for superusers. | Same rules. |

## 2. Decisions (defaults, to change if you disagree)

1. **Simulator maths** is plain Python with `Decimal`. No float rounding. Money is rounded to cents only for display.
2. **Scenarios** are presets of multipliers on the base assumptions (customers, growth, price, variable cost). Conservative, expected and optimistic are editable in Django Admin.
3. **ROI** = net profit over the horizon divided by the initial investment, as a percentage. No investment means ROI is not shown.
4. **AI** gives recommendations from the calculated summary. It does not do the arithmetic.
5. **Competitor data (Step 2)**: only public pages of websites that the user gives us, fetched politely (robots.txt respected, rate limited, identifiable user agent). AI-suggested competitors are marked *unverified* until their website is fetched. Every fact shows its source URL and the date it was seen. Nothing is invented.
6. **Virtual departments (Step 3)**: each department is an AI feature with its own prompt, sharing one context builder. Chat history is kept per business and department. Recommendations become tasks only after the user approves them.

## 3. Steps

| Step | Scope | Status |
|---|---|---|
| 1. Financial simulator | Assumptions, monthly projection, break-even, cash flow, ROI, payback, three scenarios, charts, save and compare, AI recommendations, admin presets, flag | Built, tested |
| 2. Competitor monitoring | Add competitors, AI discovery (verified by reading), snapshots, change detection, comparison, AI review, Celery schedule, notifications | Built, tested. Live read and AI discovery checked |
| 3. Virtual departments | Six assistants, chat history, business context, suggested questions, approve-to-task, departments work on tasks and write reports, admin configuration | Built, tested. Live chat and task report checked |
| 4. Quality and documentation | Permission matrix, admin checks, README, admin guide | Not started |

## 4. Step 1 acceptance

| Brief requirement | Where |
|---|---|
| Enter investment, pricing, customers, fixed and variable costs, growth | Simulator form |
| Revenue, expenses, profitability, break-even, cash flow, ROI, payback | `apps/business/simulator.py` |
| Conservative, expected, optimistic scenarios | `ScenarioPreset` (admin), applied in `simulator.py` |
| Interactive charts and monthly projections | Simulator page (Chart.js, monthly table) |
| Python for calculation, AI for recommendations | `simulator.py`, `simulator_ai.py` |
| Save and compare scenarios per business | `FinancialScenario`, compare page |
| Authentication, business separation, admin management, flag | `@login_required`, `_owned()`, `FINANCIAL_SIMULATOR`, admin |
