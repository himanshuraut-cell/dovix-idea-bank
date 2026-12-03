# UI Guidelines

These rules apply to every page. Shared values live in `static/css/main.css` as CSS variables.

## 1. Palette

| Token | Hex | Use |
|---|---|---|
| `--bg` | `#F8FAFC` | Page background |
| `--card` | `#FFFFFF` | Cards, header, footer |
| `--brand` | `#2563EB` | Primary buttons, links, active states |
| `--accent` | `#38BDF8` | Sparing highlights only |
| `--text` | `#0F172A` | Headings and body text |
| `--text-muted` | `#64748B` | Secondary text |
| `--border` | `#E2E8F0` | Card and input borders |
| `--nav-active` | `#EFF6FF` | Selected navigation, icon backgrounds |
| `--success` | `#16A34A` | Success text and icons |
| `--error` | `#DC2626` | Error text and borders |

Use white and off-white as the dominant colours. Blue is used selectively for actions and state.

## 2. Typography and spacing

- Font: Inter, with a system sans-serif fallback.
- Body text 16px at 1.6 line height. Headings are bold with tight leading.
- Spacing uses multiples of 4px. Sections use 64px vertical padding (48px on mobile).
- Container maximum width is 1180px. Narrow pages use 880px.

## 3. Components

Reuse these classes instead of creating new styles:

- Buttons: `.btn` with `.btn-primary`, `.btn-outline`, `.btn-ghost`, `.btn-light`, plus `.btn-block` and `.btn-sm`.
- Cards: `.card` (plus `.card-muted`). Subtle border and small shadow.
- Forms: `.form-input`, `.form-group`, `.form-label`, `.form-help`, `.form-error` (rendered by `templates/partials/form_field.html`).
- Flash messages: `templates/partials/messages.html`, with `.flash-success`, `.flash-error`, `.flash-info`.
- Empty states: `.empty-state` with `.empty-icon`.
- Option cards: `.option-card`. Chips: `.chip`. Step and phase lists: `.step-list`, `.phase-list`.

Keep cards for real groupings only. Avoid nested cards and oversized icons. Icons are 16 to 20px in text and up to 22px in feature badges.

## 4. Icons

Use Font Awesome Free (`fa-solid`, `fa-regular`, `fa-brands`). Never use emoji as interface icons. Decorative icons get `aria-hidden="true"`. Icon-only buttons need an `aria-label` or visually hidden text.

## 5. Motion and effects

- Hover states use border colour and background changes. Shadows change only on option cards.
- No gradients, glows or decorative blobs.
- Respect `prefers-reduced-motion`.

## 6. Responsive behaviour

| Width | Behaviour |
|---|---|
| ≥ 1025px | Full header; three-column option grid |
| 861–1024px | Two-column option grid; last option spans both columns |
| ≤ 860px | Hamburger navigation; single-column stacks |
| ≤ 600px | Tighter padding; full-width buttons in navigation |

Test at 375px, 768px and 1280px before each step is marked complete.

## 7. States every feature must provide

- **Loading:** a labelled busy state on the button (`DIB.setBusy`). Long AI jobs show the real stage name, never a fake percentage.
- **Empty:** a short explanation and one next action.
- **Error:** a plain message without internal detail. Field errors appear next to the field.
- **Success:** a flash message or a confirmation near the action.

## 8. Accessibility

- Semantic landmarks: `header`, `nav`, `main`, `footer`. One `h1` per page.
- Visible focus outline on all interactive elements.
- Form labels are always present. Required fields are marked and announced.
- Skip link is the first focusable element.
- Colour is never the only signal (errors also have an icon and text).

## 9. Copy

- Plain, direct sentences. Avoid marketing claims about accuracy.
- AI-derived content is labelled as an estimate, assumption or verified fact.
- Legal and financial content carries a note to verify with official sources or a qualified professional.

## 10. Reference

The light dashboard reference shows: a left sidebar with a selected item in `--nav-active`, a welcome heading with a short subtitle, four action tiles, a "My Businesses" card with a progress bar, a five-phase roadmap strip with the active phase highlighted, and three summary stat cards. The sidebar and dashboard are built in Step 6. The public pages follow the same palette and spacing now.
