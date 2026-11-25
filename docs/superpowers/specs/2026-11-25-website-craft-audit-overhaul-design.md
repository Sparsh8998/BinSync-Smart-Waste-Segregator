# Design Document: BinSync Full-Stack Craft Overhaul, Multi-Item Audit Overlay & Netlify Live Parity

**Date:** 2026-11-25  
**Topic:** Visual Craft (`impeccable` + `unslop`), Multi-Item Bin Audit Visual Overlay, Dynamic Netlify Leaderboard & Browser Verification  
**Status:** In Review  
**Author:** Antigravity Engineering

---

## 1. Intent & The Why

BinSync has strong core AI recycling mechanics and a newly built serverless authentication + dashboard persistence backend, yet inspection using `impeccable`, `unslop`, and codebase tracing exposed three interconnected quality gaps:
1. **Unfinished Multi-Item Container Audit**: Task 1 backend vision changes (`box_2d` item coordinates and 3 cart presets) sit uncommitted while batch item logging (`log_audit_items.mjs`) and the interactive 2D visual bounding-box overlay in `templates/classifier.html` remain incomplete.
2. **Design Craft & Accessibility Slop**: Automated scanning (`impeccable detect`) and `unslop` / `craft-floor` audits found concrete CSS bugs (`pointer-events-none;` inside `<style>`, transparent `bg-white/98` mobile drawer, empty `<img src="">`), WCAG contrast edge cases (`4.1:1`), cramped icon button padding (`w-14`), marquee shimmer animations, colored glow halos, pill kickers with section numbers (`Chapter 02`), clipped gradient headings, and `data-tilt` card jitter.
3. **Leaderboard Serverless Gap & Metric Unit Mismatch**: `classify.mjs` stores `total_co2_saved` in kilograms (`co2Grams / 1000`) while `dashboard.mjs`, `dashboard.html`, and `app.py` consume and display grams (`g`), deflating smartphone/EV equivalencies. Meanwhile `/leaderboard` and `/api/join_event` remain frozen on Netlify without a serverless data handler.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Complete Multi-Item Container Audit Experience**:
  - Finalize and commit `/api/audit_bin` (2D bounding box coordinates + 3 cart presets across `app.py` and `netlify/functions/audit_bin.mjs`).
  - Connect `netlify/functions/log_audit_items.mjs` to `netlify/functions/lib/db.mjs` for persistent citizen scan logging, point awards, and streak updates (consistent in grams).
  - Build the responsive interactive **2D Bounding Box Visual Overlay** on `#bin-image-preview` in `templates/classifier.html` with color-coded bounding boxes (Red = Contaminant, Green = Compliant), bi-directional hover spotlighting, stream filters (`All`, `Contaminants Only`, `Compliant Only`), and 3 illustrated SVG cart scenarios.
- **Pass Zero-Warning Craft, Accessibility & `Unslop` Standards**:
  - Fix every CSS & HTML defect (`pointer-events: none;`, `bg-white/[0.98]`, SVG empty-placeholder data URIs on all dynamic preview `<img>` elements, generous `p-3.5` padding inside action icons).
  - Achieve `>=4.5:1` contrast everywhere (`#1D4ED8` for interactive text/small badges on light surfaces and crisp contrast on dark/colored actions).
  - Remove prohibited patterns: delete pill kickers/eyebrows (`Chapter 02–05`, hero eyebrow pill) and gradient text headings, remove `progress-shimmer` marquee and `dark-glow` halos, replace `data-tilt` jitter with crisp `2px` elevation hover, and refine the background/cards to clean **Nordic Glacier** surfaces (`bg-white/92` hairline borders `#E2E8F0`, neutral layered elevation, atmospheric subtle ice canvas without messy AI blobs).
  - Style browser surfaces (custom scrollbars, focus-visible cobalt rings, tabular numerals, link underline offsets).
  - Synchronize `DESIGN.md` and `.impeccable/surfaces/templates-index-html.md` to eliminate design-doc drift.
- **Fix Netlify Leaderboard & CO₂ Unit Consistency**:
  - Fix `classify.mjs` CO₂ calculation to persist grams (`total_co2_saved` in grams matching `app.py` and `dashboard.mjs`).
  - Create `netlify/functions/leaderboard.mjs` (handling `GET /api/leaderboard` and `POST /api/join_event`) querying `lib/db.mjs` and hydrating `templates/leaderboard.html` dynamically on Netlify.
- **Browser QA Verification**:
  - Run `impeccable detect --json templates` targeting **0 warnings/errors** and inspect live rendered pages at desktop (`1440px`) and mobile (`390px`) widths.

### Non-Goals
- Changing the overall navigation taxonomy or brand palette away from **Nordic Glacier Climate Tech** (`#2563EB` / `#1D4ED8` / `#F8FAFC` / `#F59E0B`).
- Requiring complex WebGL 3D scenes or email/password auth gates.

### Anti-Goals
- Leaving partial uncommitted changes in working tree.
- Returning decorative fake feedback or mismatched CO₂ units between Flask and Netlify.

---

## 3. Architecture & Changes Map

### 3.1 Backend & Serverless Fixes
1. **`netlify/functions/audit_bin.mjs` & `app.py`**:
   - Finalize the existing multi-item `box_2d` implementation; use active supported Gemini models (`gemini-2.5-flash` with fallback to `gemini-1.5-flash` and preset scenarios) and record audit bonus points when citizen token is present.
2. **`netlify/functions/log_audit_items.mjs` & `app.py`**:
   - Authenticate citizen via Bearer token / `x-citizen-token` / `binsync_session` cookie.
   - Persist compliant items via `db.createScanLog(...)`, accumulate grams `co2_g` and points (`+15` per compliant item), update streak and `total_recycled`, and return updated totals (`new_points`, `logged_count`, `points_awarded`, `citizen_stats`).
3. **`netlify/functions/classify.mjs`**:
   - Fix line 291 to accumulate `total_co2_saved` in grams (`co2Grams`) consistently with `app.py` and `dashboard.mjs`.
4. **`netlify/functions/leaderboard.mjs`, `netlify.toml`, `freeze_site.py`**:
   - Serve `GET /api/leaderboard?hub=...` computing hub aggregates, sorted citizens, brand index, city telemetry, and campaign data from `lib/db.mjs` + seed baselines.
   - Serve `POST /api/join_event` saving `active_event_code` on citizen record.

### 3.2 Frontend Craft, `Unslop` & Interactive Features
1. **`templates/base.html`**:
   - Fix `pointer-events: none;`, fix `bg-white/[0.98]`, fix `w-14` cramped padding (`p-3.5`), remove `.progress-shimmer::after` marquee, remove `#scroll-progress-bar` glow halo, remove `data-tilt` physics listener, refine `.eco-card`/`.glass-card`/`.taste-card` into unified crisp surfaces (`rgba(255,255,255,0.92)` + subtle backdrop blur + hairline `#E2E8F0` + neutral depth shadows), tighten ambient aurora wash to subtle horizon tint, add browser-surface styling (custom scrollbars, crisp focus-visible outline, tabular numerals).
2. **`templates/index.html`**:
   - Remove hero pill eyebrow and `Chapter 02/03/04/05` kickers; remove `animate-pulse` dots and gradient `bg-clip-text` spans; use decisive typographic contrast (`text-text-primary` + `text-blue-700`); replace `data-tilt` with tactile card lift; preserve interactive 3D packaging disassembly sandbox and household carbon calculator.
3. **`templates/classifier.html`**:
   - Fix `broken-image` empty `<img src="">` on `#bin-image-preview`.
   - Upgrade **Bin Purity & Contamination Forensics** view with:
     - Relative container `#bin-viewport-wrapper` and synchronized `#bin-bounding-box-overlay`.
     - Color-coded clickable/hoverable overlays (Red dashed/solid for contaminants, Green for clean stream, Amber for attention) with bi-directional highlight sync with `#bin-items-container`.
     - Stream filter bar (`All`, `Contaminants Only`, `Compliant Stream`).
     - 3 illustrated vector sample cart scenes (`static/samples/cart-blue.svg`, `cart-compost.svg`, `cart-office.svg`) wired to instant 1-click preset buttons.
4. **`templates/leaderboard.html` & `templates/rules.html` & `templates/dashboard.html`**:
   - Remove non-live pulsing/ping dots and eyebrow pill on `rules.html`; ensure WCAG contrast (`text-blue-700` `#1D4ED8` on light surfaces).
   - Add client-side `hydrateLeaderboard()` script to `leaderboard.html` so `/leaderboard` and `joinEventCampaign` update live on Netlify.
5. **`DESIGN.md` & `.impeccable/surfaces/templates-index-html.md`**:
   - Align typography (`Plus Jakarta Sans`, `Inter`, `JetBrains Mono`) and surface brief to Nordic Glacier Climate Tech.

---

## 4. Verification Plan
1. `python test_suite.py`: All existing + new unit tests pass (100% OK).
2. Serverless integration checks in Node verifying `audit_bin.mjs`, `log_audit_items.mjs`, `classify.mjs` (grams CO₂ fix), and `leaderboard.mjs`.
3. `impeccable.cmd detect --json templates`: **0 warnings/errors**.
4. `python freeze_site.py`: Compiles clean `public/` static artifacts & `_redirects`.
5. Live browser UI check at `1440px` desktop and `390px` mobile via local server inspection.
6. Push to `origin/main` and verify live Netlify APIs & pages.
