# Database Design

PostgreSQL is the target database. Models use `BigAutoField` IDs, `created_at` and `updated_at` where records change, and JSONField for AI-generated structured content.

Status column: **Built** means the model exists and has a migration. **Planned** means it will be added in the step shown.

## 1. Accounts

| Model | Key fields | Constraints | Status |
|---|---|---|---|
| `User` | `email` (unique, lowercased), `first_name`, `last_name`, `is_active`, `is_staff`, `date_joined` | Login identifier is `email` | Built (Step 1) |
| `UserProfile` | `user` (1:1), `phone`, `country`, `state`, `city`, timestamps | One profile per user; created by signal | Built (Step 1) |

## 2. Website configuration

| Model | Key fields | Notes | Status |
|---|---|---|---|
| `WebsiteSettings` | branding, contact, footer, social links, SEO title/description, `maintenance_mode`, `maintenance_message` | Singleton (pk=1). Cannot be deleted. Cached 5 minutes; saving clears the cache. | Built |
| `WebsiteSection` | `section_key` (unique slug), `title`, `subtitle`, `body`, `icon_class`, `button_label`, `button_url`, `display_order`, `is_active` | Homepage blocks. Lists use one item per line in `body`. | Built |
| `NavigationItem` | `label`, `url`, `location` (header/footer), `open_in_new_tab`, `display_order`, `is_active` | Indexed by location and order | Built |
| `FAQ` | `question`, `answer`, `display_order`, `is_active` | | Built |
| `StaticPage` | `slug` (unique), `title`, `body`, `meta_description`, `last_reviewed_on`, `is_active` | About, Privacy, Terms, AI disclaimer | Built |
| `FeatureFlag` | `key` (unique), `is_enabled`, `description` | Per-feature on/off switch | Planned (Step 2) |
| `PlatformSettings` | guest/registered limits, daily request cap, guest expiry, timeout, spend cap | Singleton | Planned (Step 2) |

Maintenance mode currently lives on `WebsiteSettings`. It can move into `PlatformSettings` in Step 2 if that is cleaner for admins.

## 3. Business management

| Model | Purpose | Status |
|---|---|---|
| `BusinessSector` | Industries shown in discovery forms | Planned (Step 3) |
| `BusinessType` | Online, Offline, Hybrid | Planned (Step 3) |
| `Country`, `State` | Location choices | Planned (Step 3) |
| `Currency` | Budget currency | Planned (Step 3) |
| `BudgetRange` | Admin-managed budget bands | Planned (Step 3) |
| `ExperienceLevel` | Admin-managed experience choices | Planned (Step 3) |
| `Business` | Owner, name, status, sector, location, budget, team size, country and state | Planned (Step 3) |
| `BusinessIdea` | Owned idea entry (user-entered or AI-generated) linked to a `Business` | Planned (Step 3) |
| `IdeaDiscoveryResult` | Stored result set from one discovery run, with the JSON idea list | Planned (Step 3) |
| `BusinessValidation` | Input snapshot plus JSON report, recommendation and assumptions | Planned (Step 4) |
| `BusinessRoadmap` | Owner, business, status, overall JSON summary, version counter | Planned (Step 5) |
| `RoadmapPhaseTemplate` | Admin-managed phase title, description, ordering | Planned (Step 5) |
| `RoadmapPhase` | Roadmap FK, phase number (unique per roadmap), status, JSON content, error text, attempt count | Planned (Step 5) |
| `RoadmapVersion` | Snapshot of a roadmap when regenerated | Planned (Step 5) |

Global templates can change without affecting saved roadmaps. Saved phases store their own copy of structure and content, so existing roadmaps are preserved.

## 4. AI engine

| Model | Purpose | Status |
|---|---|---|
| `AIProvider` | Name, provider type, base URL, encrypted API key, auth type, timeout, retry limit, active flag | Planned (Step 2) |
| `AIModel` | Provider FK, display name, API model ID, description, temperature, max output tokens, context window, input/output cost per 1M tokens, JSON-mode support, active, default, priority | Planned (Step 2) |
| `PromptTemplate` | Name, unique identifier, feature category, system prompt, user template, supported variables, schema FK, current version, active | Planned (Step 2) |
| `PromptVersion` | Template FK, version number (unique per template), full text snapshot, author, created_at | Planned (Step 2) |
| `AIResponseSchema` | Identifier, JSON Schema document, version | Planned (Step 2) |
| `AIFeatureConfiguration` | Feature identifier (unique), name, primary model FK, fallback model FK, prompt FK, schema FK, guest limit, registered limit, max output tokens, timeout, retry limit, enabled | Planned (Step 2) |
| `AIGenerationJob` | Owner (user or guest session), feature, business FK, status, input snapshot, started/finished times, error | Planned (Step 2) |
| `AIRequestLog` | Job FK, provider, model, prompt version, request and response token counts, latency, status, error category, estimated cost. No prompt text or keys. | Planned (Step 2) |
| `AIUsageRecord` | Daily aggregate per user or guest session and feature, used to enforce limits | Planned (Step 2) |

Cost fields use decimal types. Input and output prices are stored per million tokens, with the currency and effective date.

## 5. Guest access

| Model | Purpose | Status |
|---|---|---|
| `GuestGeneration` | Session key hash, feature, JSON result, created_at, expires_at, claimed_by (user, nullable) | Planned (Step 2) |
| `GuestUsageRecord` | Session key hash, feature, date, count | Planned (Step 2) |

Guest session keys are stored hashed. Results expire on schedule and are removed by a management command.

## 6. Conventions

- Ownership is a foreign key to `User`, or to a guest session for `GuestGeneration`. Every saved-content query filters by owner.
- Indexes cover foreign keys and frequently filtered fields such as `(owner, created_at)`, `(feature, created_at)` and `(status)`.
- Unique constraints: `(roadmap, phase_number)`, `(template, version_number)`, `(section_key)`, `(slug)`.
- Structured AI output is stored in `JSONField`. The schema version is stored alongside it so old records can still be read.
