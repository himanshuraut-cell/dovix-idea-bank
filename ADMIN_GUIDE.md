# Admin Guide

Open the admin at `/admin/` and log in with a staff account. Create one with:

```
python manage.py createsuperuser
```

Sections marked *(coming in Step 2)* are not available yet.

## 1. Website management

**Website settings** (single record, opened directly from the menu)
- Site name, tagline, logo and favicon.
- Contact email, phone and address. The contact form sends messages to the contact email.
- Footer text and short AI disclaimer.
- Social links. Leave blank to hide.
- SEO title and description used when a page has no description of its own.
- Maintenance mode. When on, anonymous visitors see the maintenance message. Staff and `/admin/` still work. Turn it off here when finished.

**Navigation items**
- Header and footer menus. Set `location`, `label`, `url` (for example `/about/`) and `display_order`.
- Untick `is_active` to hide an item without deleting it.

**Website sections** (homepage content)
- Each section has a fixed `section_key`. Do not rename keys; the homepage template looks for them.
- Keys used: `hero`, `option_discover`, `option_validate`, `option_roadmap`, `sectors`, `how_it_works`, `roadmap_overview`, `benefits`, `example_ideas`, `cta`.
- For list-style sections (`sectors`, `how_it_works`, `roadmap_overview`, `benefits`, `example_ideas`), put one item per line in **Body**.
- `icon_class` takes a Font Awesome class such as `fa-solid fa-lightbulb`.
- Use `display_order` to reorder and `is_active` to hide.

**FAQs**
- Question, answer, order and active flag. Answers are plain text; line breaks are kept.

**Static pages**
- About, Privacy Policy, Terms, AI Disclaimer. The slug determines the URL (`/pages/<slug>/`) and the footer and header links.
- Body text is plain text. Leave a blank line between paragraphs.
- The Privacy Policy and Terms are seeded as **DRAFT**. Replace the text after legal review and remove the draft line.

**Users**
- Create users, set staff or superuser flags, and see profile details.
- Passwords are never shown. Use the admin password change link to reset a user's password.

## 2. Resetting seeded content

`python manage.py seed_website_content` adds any missing default content and leaves existing records alone. Records you have edited are counted as "kept".

`python manage.py seed_website_content --force-update` overwrites seeded records with the defaults. **This discards admin edits to those records.** Use it only on a fresh environment.

## 3. AI configuration

Setup order:

1. **Set the encryption key.** `FIELD_ENCRYPTION_KEY` in `.env` must be set before you save any API key.
2. **AI providers → Add.** Choose the provider type, enter the base URL (for example `https://api.openai.com/v1`), choose the auth type, and paste the API key. The key is stored encrypted and is never shown again. Saving with the key box empty keeps the stored key.
3. **Run connection test.** Select the provider in the list, choose *Test connection for selected providers* from the action menu, and go. The result is saved on the provider. It uses the provider's first active model.
4. **AI models → Add.** Choose the provider, paste the exact model ID the provider uses, set the price per million tokens (USD), and tick *Active*. Use *Run sample prompt* on the list to check a model. Tick *Default* on at most one model.
5. **Prompt templates.** Edit the system and user text. Placeholders look like `{{industry}}`. A placeholder must also appear in *Supported variables*, or saving is refused. Use *Preview* to see the final text with sample values, and *Restore* in the history section to roll back. Every saved change becomes a new version.
6. **AI feature configurations.** For each feature, set the primary model, an optional fallback model (must be different), limits, retry count, and tick *Is enabled* once the primary model is set. The *Run with sample inputs* link tests the feature even while it is disabled.
7. **Platform settings.** Set the AI on/off switch, daily request cap, monthly spend cap (0 means no cap), guest result expiry, default timeout, and how many ideas Discovery generates.
8. **Usage.** *AI request logs → Usage dashboard* shows totals for the last 30 days. Costs are estimates from the prices you entered.

Notes:
- Each feature and roadmap phase can use a different model. Nothing is sent to every model.
- Fallback is used only after the primary model fails with a temporary error (timeout, rate limit, server error) or returns invalid output. Authentication and bad-request errors are not retried on the fallback.
- AI job records contain the business details users entered. Only superusers can see them.
- Request logs never contain prompt text or API keys.

## 3a. Roadmap setup

The roadmap needs all five phase features configured:

1. Assign a primary model to **ROADMAP_PHASE_1** to **ROADMAP_PHASE_5** (and a fallback if you have one).
2. Tick **Is enabled** on each one. Until all five are enabled, the roadmap form explains what is missing.
3. Check **Max output tokens** (seeded at 8000). Long phases can be cut off if this is lower.
4. Limits: the guest and registered limits on **ROADMAP_PHASE_1** control how many roadmaps a visitor can start per day. The other phases control regeneration of single phases.
5. Saved roadmaps are visible to superusers only, under *Business roadmaps*.

## 3b. Phase 2 administration

Run once per environment: `python manage.py seed_phase2_defaults` (idempotent; keeps your edits).

- **Website > Feature flags:** turn business features on or off without a redeploy. A disabled feature answers 404 even when the address is typed directly. Key flags: BUSINESS_EXECUTION, DEPARTMENT_PROGRESS, TASK_MANAGEMENT, TASK_DEPENDENCIES, BUSINESS_GAP_DETECTION, DAILY_ACTION_PLAN, AUTOMATIC_BUSINESS_AUDITS, AUTOMATIC_DAILY_PLANS, BASIC_FINANCIAL_TRACKING.
- **Website > Platform settings:** daily action count, maximum daily actions, manual plan refreshes per day, and the other platform caps.
- **Business > Department templates:** the default departments, their icons, objectives and which sectors they apply to.
- **Business > Task priority weights:** the weight of Low, Medium, High and Critical in readiness and progress.
- **Business > Financial categories:** categories for investment, expenses and revenue.
- **Business > Gap categories:** the categories gaps are sorted into. Keys are stable; change names, not keys.
- **AI > AI feature configurations:** assign a primary model, an optional fallback, limits and enable each feature. Phase 2 features: TASK_GENERATION_PHASE_1 to 5, BUSINESS_GAP_DETECTION, DAILY_ACTION_PLAN, DEPARTMENT_SUGGESTION. Each stays off until it has a primary model.
- **AI > Prompt templates:** the prompts for these features are editable and versioned. Use Preview and Test as for Phase 1 prompts.
- **Business data** (tasks, gaps, audits, plans, financial records, saved ideas): superusers only, read-only in admin. Users manage their own data through the site.

To turn on scheduled audits and plans, enable AUTOMATIC_BUSINESS_AUDITS and AUTOMATIC_DAILY_PLANS, then set the schedule on each business. The scheduler runs every 10 minutes through Celery Beat, which means a worker and beat must be running (see README).

## 4. Security notes for administrators

- Use a strong password and enable a second factor at the hosting level when available.
- Do not paste API keys into chat tools or tickets. Enter them only in the provider form.
- Give staff access only to the sections they need. Business data permissions are added in Step 6.

## 3c. Phase 3 administration (financial simulator)

Run once per environment: python manage.py seed_phase3_defaults (idempotent; keeps your edits). Then run seed_ai_defaults for the recommendation prompt.

- **Website > Feature flags:** FINANCIAL_SIMULATOR turns the simulator on or off. Off answers 404.
- **Business > Scenario presets:** the multipliers for Conservative, Expected and Optimistic. Each multiplies one base assumption: customers in month 1, monthly growth, selling price, or variable cost. Fixed expenses are never changed by a preset. Keep Expected at 1 for all four.
- **AI > AI feature configurations:** FINANCIAL_RECOMMENDATION. Assign a primary model and enable it to get AI recommendations on saved scenarios.
- **Business > Financial scenarios:** saved scenarios from all users, read-only for superusers.
\n


## 3d. Phase 3 administration (competitor monitoring)

- **Website > Feature flags:** COMPETITOR_MONITORING. Off by default, because it makes outbound requests to websites. Turn it on deliberately.
- **Business > Competitor monitoring settings:** one row. Sets how often a new competitor is checked, the shortest gap between two reads of the same site, competitors per business, websites read per scheduled run, timeout and page size limits.
- **AI > AI feature configurations:** COMPETITOR_DISCOVERY and COMPETITOR_ANALYSIS. Each needs a primary model and must be enabled. These are the research providers: the AI provider that suggests and reviews competitors.
- **Business > Competitors, Competitor snapshots, Competitor changes, Competitor analyses:** user data, read-only for superusers.

How reads work: only public pages are read. robots.txt is obeyed (a 4xx answer means allowed; a 5xx answer means not read). Addresses that resolve to private or local networks are refused, including after redirects. A competitor suggested by the AI stays unverified until its website is read.

Scheduled checks need Celery Beat running with the worker (see README). Checks run every 10 minutes and read only the competitors that are due.

## 3e. Phase 3 administration (AI virtual departments)

- **Website > Feature flags:** VIRTUAL_DEPARTMENTS turns the six departments on or off. Off answers 404.
- **Business > AI virtual departments:** the six roles (AI CEO, CTO, CFO, CMO, Legal, Sales). For each you can edit the responsibilities (this shapes the AI's role), the business information it may read (roadmap, tasks, department progress, financials, competitors), the suggested questions, and whether it is enabled.
- **AI > AI feature configurations:** VIRTUAL_DEPARTMENT_CHAT (chat replies and task recommendations) and VIRTUAL_DEPARTMENT_TASK (task reports). Each needs a primary model and must be enabled.
- **Business > Department conversations, messages and work reports:** user data, read-only for superusers.

What departments can and cannot do: a department reads only the sections you allow for it. Its chat suggestions become tasks only when the user approves them. A department's task report is a set of drafts with a check of each completion criterion. Nothing it writes marks a task completed; the user does that, with the normal task rules.

