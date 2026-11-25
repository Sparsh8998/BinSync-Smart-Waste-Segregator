# BinSync Craft Overhaul, Multi-Item Audit Overlay & Netlify Live Parity Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a zero-slop, WCAG AA accessible, crisp Nordic Glacier website overhaul paired with a complete interactive Multi-Item Simultaneous Bin Audit (with 2D bounding-box overlays and persistent batch DB logging), live CO₂ gram parity, and a dynamic serverless Netlify Leaderboard.

**Spec Reference:** `docs/superpowers/specs/2026-11-25-website-craft-audit-overhaul-design.md`

---

## Tasks

### Task 1: Finalize Multi-Item Bin Audit Vision Engine (`netlify/functions/audit_bin.mjs`, `app.py`, `test_suite.py`)

**Files:**
- Modify: `netlify/functions/audit_bin.mjs`
- Modify: `app.py`
- Modify: `test_suite.py`

**What to Do:**
- [ ] Review and refine the uncommitted multi-item `audit_bin` edits in `app.py`, `netlify/functions/audit_bin.mjs`, and `test_suite.py`.
- [ ] In `netlify/functions/audit_bin.mjs`:
  - Try `gemini-2.5-flash` first when calling Google Gemini Vision (falling back cleanly to `gemini-1.5-flash` or scenario presets).
  - Add optional citizen authentication helper (same pattern as `classify.mjs`): when a valid token/cookie is sent, award `+25` audit bonus points and increment `total_recycled` in `lib/db.mjs`, returning `citizen_stats` in the JSON response (never failing on anonymous requests).
- [ ] Run a quick Node test via scratch runner `netlify/functions/test_audit_runner.mjs` covering `blue-cart`, `compost-cart`, `office-cart`, and authenticated bonus persistence; remove scratch runner afterward.
- [ ] Run `python test_suite.py` and confirm 19/19 OK.
- [ ] Commit:
  `git add netlify/functions/audit_bin.mjs app.py test_suite.py`
  `git commit -m "feat(audit): finalize multi-item container detection engine with 2d bounding boxes"`

---

### Task 2: Persistent Batch Logging, CO₂ Unit Fix & Live Netlify Leaderboard (`lib/db.mjs`, `classify.mjs`, `log_audit_items.mjs`, `leaderboard.mjs`, `app.py`, `netlify.toml`, `freeze_site.py`, `test_suite.py`)

**Files:**
- Modify: `netlify/functions/lib/db.mjs`
- Modify: `netlify/functions/classify.mjs`
- Modify: `netlify/functions/log_audit_items.mjs`
- Create: `netlify/functions/leaderboard.mjs`
- Modify: `netlify.toml`
- Modify: `freeze_site.py`
- Modify: `_redirects`
- Modify: `test_suite.py`

**What to Do:**
- [ ] **`netlify/functions/lib/db.mjs`**:
  - Add `active_event_code` column (`VARCHAR(50)`) to `users` table + `ALTER TABLE users ADD COLUMN IF NOT EXISTS active_event_code VARCHAR(50)`, normalize `active_event_code` in `normalizeUser`, and support `updates.active_event_code` in `updateUser`.
  - Add `list({ prefix })` helper on `LocalKVStore` and abstract `listAllKVKeys(prefix)` using `@netlify/blobs`'s `kv.list({ prefix })` with graceful fallback.
  - Export `listUsers(limit = 50)` returning sorted citizens (`points DESC`).
  - Export `getCampaigns()` and `joinCampaign(user_id, event_code)` seeded with `CLEAN-CAMPUS-26` (`Spring 2026 Campus Circularity Blitz`, target 100000, current 41200, participants 52) and `ZERO-WASTE-WEEK` (`Global Zero-Waste Week Challenge`, target 250000, current 158400, participants 194).
- [ ] **`netlify/functions/classify.mjs`**:
  - Fix line 291 unit mismatch: store `new_co2 = Number(((Number(user.total_co2_saved) || 0) + co2Grams).toFixed(1))` in GRAMS (matching `app.py`, `dashboard.mjs`, and `dashboard.html`).
- [ ] **`netlify/functions/log_audit_items.mjs`**:
  - Connect to `lib/db.mjs`, authenticate citizen via `Authorization: Bearer`, `x-citizen-token`, cookie `binsync_session`, or body `citizen_token`.
  - Persist all non-contaminant items (`is_contaminant !== true`) via `db.createScanLog(...)`, compute streak matching `classify.mjs`, add `+15` points and `co2_g` per logged item via `db.updateUser`, and return `{ ok: true, success: true, logged_count, points_earned, points_awarded, co2_saved_grams, new_points, new_total_points, citizen_stats }`.
- [ ] **`netlify/functions/leaderboard.mjs`**:
  - Handle `GET /api/leaderboard` (hub aggregates across `["Global Network", "University Campus", "Green Tech Park", "Downtown Metro", "Eco Neighborhood"]`, top citizens list, baseline + user scan brand circularity EPR index, city telemetry, active campaigns, and authenticated `user`).
  - Handle `POST /api/join_event` (authenticated citizen joins campaign `event_code`, updates `active_event_code` and increments `participants_count`, returning `{ status: "success", ... }`).
  - Export `config = { path: ["/api/leaderboard", "/api/leaderboard/*", "/api/join_event", "/.netlify/functions/leaderboard"] }`.
- [ ] **`netlify.toml`, `freeze_site.py`, `_redirects`**:
  - Add 200 redirect rules for `/api/leaderboard`, `/api/leaderboard/*`, and `/api/join_event` pointing to `/.netlify/functions/leaderboard`.
- [ ] **Verification**:
  - Test `log_audit_items.mjs`, `classify.mjs` (grams check), and `leaderboard.mjs` via scratch Node runner; clean up scratch file.
  - Add `/api/leaderboard` unit assertion or keep full `python test_suite.py` green.
  - Commit:
    `git add netlify/functions/lib/db.mjs netlify/functions/classify.mjs netlify/functions/log_audit_items.mjs netlify/functions/leaderboard.mjs netlify.toml freeze_site.py _redirects test_suite.py`
    `git commit -m "feat(backend): persistent audit batch logging, co2 grams parity, and serverless leaderboard"`

---

### Task 3: Interactive 2D Bounding Box Visual Overlay & Cart Presets (`static/samples/*`, `templates/classifier.html`)

**Files:**
- Create: `static/samples/cart-blue.svg`
- Create: `static/samples/cart-compost.svg`
- Create: `static/samples/cart-office.svg`
- Modify: `templates/classifier.html`

**What to Do:**
- [ ] **Create 3 high-craft SVG cart scene illustrations** in `static/samples/`:
  - `cart-blue.svg` (`viewBox="0 0 1000 1000"`): Draw recognizable geometric vector shapes aligning cleanly inside the exact normalized `blue-cart` `box_2d` bounds (`[120,160,480,420]` clear bottle, `[180,520,440,780]` soda can, `[460,140,880,520]` shipping box, `[520,500,920,880]` plastic bag, `[80,680,320,900]` lined coffee cup).
  - `cart-compost.svg` (`viewBox="0 0 1000 1000"`): Aligns with `compost-cart` bounds (`[120,140,540,580]` organic produce, `[460,180,880,680]` greasy pizza base, `[220,640,480,840]` polystyrene fork).
  - `cart-office.svg` (`viewBox="0 0 1000 1000"`): Aligns with `office-cart` bounds (`[120,120,580,520]` white paper stack, `[480,160,900,820]` flattened carton, `[180,560,460,880]` bubble wrap).
- [ ] **Upgrade `#bin-audit-view` in `templates/classifier.html`**:
  - Fix `<img id="bin-image-preview" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1'%3E%3C/svg%3E" ...>` so `impeccable detect` never flags `broken-image`.
  - Wrap preview inside `<div id="bin-viewport-wrapper" class="hidden relative inline-block mx-auto max-w-full rounded-xl overflow-hidden border border-border-subtle shadow-sm">` with `<div id="bin-bounding-box-overlay" class="absolute inset-0"></div>`.
  - Add 3 1-click preset buttons (*"Blue Cart (Wishcycled)"*, *"Green Compost Cart"*, *"Office Paper Bin"*) calling `loadSampleBinScenario(scenarioKey)`.
  - Add stream filter pills above the viewport: `All`, `Contaminants Only`, `Compliant Only`.
  - Implement `renderBinAudit(data)` + `renderBinBoxes(items, filter)`:
    - Draws positioned interactive box elements (`top/left/width/height` in percentages from `box_2d`) color-coded crimson for contaminants vs emerald/cobalt for compliant items, with compact accessible badge pill (`1. Bottle`, `4. Plastic Bag`).
    - Clicking or hovering a box spotlights it (`ring-2 z-20 scale-[1.02]`), dims siblings slightly, and scrolls/highlights the corresponding audit card in `#bin-items-container`, and vice versa.
  - Pass `scenario` (and citizen `Authorization` token!) inside `executeBinAudit()` so audit scans award `+25` pts to the citizen's DB profile and `logAuditCleanItems()` credits `+15` pts/item into `localStorage` & header points pill!
- [ ] Run `python test_suite.py` -> pass cleanly.
- [ ] Commit:
  `git add static/samples/cart-blue.svg static/samples/cart-compost.svg static/samples/cart-office.svg templates/classifier.html`
  `git commit -m "feat(ui): interactive 2d bounding-box bin audit visual overlay and cart scenarios"`

---

### Task 4: `impeccable` + `unslop` Craft Pass Across Core Shell, Home & System Docs (`templates/base.html`, `templates/index.html`, `DESIGN.md`, `.impeccable/surfaces/templates-index-html.md`)

**Files:**
- Modify: `templates/base.html`
- Modify: `templates/index.html`
- Modify: `DESIGN.md`
- Modify: `.impeccable/surfaces/templates-index-html.md`

**What to Do:**
- [ ] **`templates/base.html`**:
  - Fix CSS syntax bug (`pointer-events-none;` -> removed with `.progress-shimmer::after`).
  - Remove `.progress-shimmer::after` marquee animation (`marquee` detector fix); use clean smooth width transitions instead.
  - Fix `bg-white/98` -> `bg-white/[0.98]` on `#mobile-menu`.
  - Remove `#scroll-progress-bar` `shadow-[0_0_12px_rgba(37,99,235,0.6)]` colored glow (`dark-glow` fix); make scroll progress a crisp 2px cobalt top hairline `bg-primary`.
  - Fix `cramped-padding` on mobile camera FAB `w-14 h-14` (`p-3.5` inside rounded container, remove colored `shadow-primary/30`).
  - Fix contrast across buttons/links (`impeccable detect` `low-contrast` fix): ensure `.text-primary` interactive links/text use `#1D4ED8` (`>=6.5:1` on light grounds), explicit `color: #FFFFFF` on `.bg-primary` / `.btn-primary` (`>=5.1:1`), and zero `#000000` on `#2563EB` pairings.
  - Refine `.aurora-mesh-canvas` and `.glass-card`/`.taste-card` per `unslop` + `Nordic Glacier` direction: keep crisp ice-tinted horizon depth (`#F8FAFC` -> subtle `#F1F5F9`/`#EFF6FF` ambient horizon gradient without scattered blurred glowing blobs), clean translucent raised cards (`rgba(255, 255, 255, 0.94)` with `backdrop-filter: blur(12px)`, `1px solid #E2E8F0` hairline, neutral elevation shadow, zero white inner-highlight glare or colored glow).
  - Remove cursor `data-tilt` physics listener (`design-taste-frontend` rule compliance); retain subtle `translateY(-2px)` lift hover transitions.
  - Add browser surface craftsmanship: custom thin slate scrollbar styling, cobalt `:focus-visible` outlines (`2px solid #1D4ED8; outline-offset: 2px`), crisp underline offset (`text-underline-offset: 3px`), `font-variant-numeric: tabular-nums` utility rules.
- [ ] **`templates/index.html`**:
  - Remove eyebrow pill above hero H1 (including `animate-pulse` dot).
  - Remove `Chapter 02`, `Chapter 03`, `Chapter 04`, `Chapter 05` eyebrow pills and chapter numbers.
  - Remove `bg-gradient-to-r ... bg-clip-text text-transparent` gradient headings on H1 and H2; replace with solid `#0F172A` obsidian & crisp `#1D4ED8` accent.
  - Remove `data-tilt="true"` attributes and remaining `animate-pulse` dots on cards; retain clean hover elevation and smooth 3D exploded packaging sandbox + EPA WARM household carbon calculator.
- [ ] **`DESIGN.md` & `.impeccable/surfaces/templates-index-html.md`**:
  - Sync `DESIGN.md` typography & tokens to the actual Plus Jakarta Sans / Inter / JetBrains Mono + Nordic Glacier system.
  - Update `.impeccable/surfaces/templates-index-html.md` from old Ecosia green draft to the committed Nordic Glacier Craft system.
- [ ] Verify with `impeccable.cmd detect --json templates/base.html templates/index.html` and `python test_suite.py`.
- [ ] Commit:
  `git add templates/base.html templates/index.html DESIGN.md .impeccable/surfaces/templates-index-html.md`
  `git commit -m "style(craft): fix css bugs, eliminate slop patterns, and enforce wcag contrast on shell and home"`

---

### Task 5: Secondary Pages Polish, Zero-Warning Detector Gate & Live Leaderboard Hydration (`templates/leaderboard.html`, `templates/rules.html`, `templates/dashboard.html`, `templates/classifications.html`, `templates/login.html`, `templates/classifier.html`)

**Files:**
- Modify: `templates/leaderboard.html`
- Modify: `templates/rules.html`
- Modify: `templates/dashboard.html`
- Modify: `templates/classifications.html`
- Modify: `templates/login.html`
- Modify: `templates/classifier.html`

**What to Do:**
- [ ] **`templates/leaderboard.html`**:
  - Add dynamic client-side `hydrateLeaderboard()` fetching `/api/leaderboard` with optional `?hub=` filter and `Authorization: Bearer <token>`, updating Citizen You badge, City Pulse telemetry, Campus Hub cards, Top 3 Podium, Full Citizen Rankings table, EPR Brand Index, and Event Campaigns join states dynamically on Netlify!
  - Wire `joinEventCampaign()` to include `Authorization` header and `citizen_token`, handling live updates without breaking Flask fallback.
  - Remove `animate-pulse` dot on City Pulse strip and remove `data-tilt`.
- [ ] **`templates/rules.html`**:
  - Remove `Municipal Decontamination Guide` eyebrow pill above `The Wishcycling Encyclopedia` H2; remove `animate-ping` / `animate-pulse` slop on non-GPS status badges; ensure high contrast (`#1D4ED8` / `#0F172A`).
- [ ] **`templates/dashboard.html`, `templates/classifications.html`, `templates/login.html`, `templates/classifier.html`**:
  - Strip `data-tilt="true"` attributes so hover remains predictable.
  - Remove remaining `progress-shimmer` class usage (`templates/dashboard.html:113`) or replace with crisp progress bar transition.
  - Check for any low-contrast micro-text (`text-[10px]` light amber/red on white) -> upgrade contrast to `#B45309`, `#B91C1C`, `#1D4ED8`, `#0F766E` (`>=4.5:1`).
- [ ] **Mechanical Verification**:
  - Run `C:\Users\spars\.gemini\config\skills\impeccable\scripts\impeccable.cmd detect --json templates` and fix any remaining warnings until it outputs **0 findings** (`exit code 0`).
  - Run `python test_suite.py` -> confirm 100% pass.
- [ ] Commit:
  `git add templates/leaderboard.html templates/rules.html templates/dashboard.html templates/classifications.html templates/login.html templates/classifier.html`
  `git commit -m "feat(ui): hydrate netlify leaderboard dynamically and pass zero-warning impeccable craft check"`

---

### Task 6: Static Freeze, Real Browser Visual QA (`1440px` & `390px`), Deployment & Live Verification

**Files:**
- Modify: `public/*`

**What to Do:**
- [ ] Run `python test_suite.py` -> verify all unit tests pass.
- [ ] Run `python freeze_site.py` -> compile clean static build into `public/`.
- [ ] Run live browser QA via `browser` subagent against a locally launched server (outside or inside command per sandbox rule 8: remember on Windows `BypassSandbox: true` daemon if browser subagent accesses localhost! Or start server cleanly outside sandbox for browser subagent to test `1440px` desktop & `390px` mobile across `/`, `/classifier` (test Bin Audit 2D overlay & presets), `/leaderboard`, `/rules`), capture findings, fix any visual issues, re-freeze if needed, and stop background server afterward.
- [ ] Commit final `public/*` and `progress.md`, push to `origin/main` (`BypassSandbox: true`).
- [ ] Verify live production APIs on `https://binsyncc.netlify.app`:
  - `POST /api/audit_bin` (`blue-cart`, verify `box_2d`)
  - `POST /api/log_audit_items` (authenticated, verify DB persistence)
  - `GET /api/leaderboard` & `POST /api/join_event`
  - `GET /`, `/classifier`, `/leaderboard` HTTP 200 OK.
