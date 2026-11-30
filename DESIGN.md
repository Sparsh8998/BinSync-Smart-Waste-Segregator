# DESIGN.md — BinSync Design System

## Visual World: Nordic Glacier Climate Tech
BinSync adopts a high-precision **Nordic Glacier Climate Tech** visual identity inspired by modern carbon accounting and environmental intelligence systems (Watershed, Normative, and Scandinavian clean technology). It replaces conventional green aesthetics with crystalline ice-whites, deep obsidian slate, precision electric cobalt, and warm solar amber accents.

### Core Philosophy
1. **Precision & Objectivity**: Modern, clean, and free of greenwashing or heavy visual sludge. High legibility and crisp geometry communicate trustworthy, verified circular metrics.
2. **Direct Action First Viewport**: An immediate central AI scanner and dropzone inspired by clean utility search interfaces, complete with one-click demo presets.
3. **No Kicker/Eyebrow Pollution**: Headings carry their own typographic authority without decorative uppercase eyebrow pill badges floating above them.
4. **Crisp Glacier Elevation & Atmospheric Horizon**: An atmospheric ice-sky ground (`linear-gradient(180deg, #EFF6FF 0%, #F8FAFC 38%, #F1F5F9 100%)`) paired with a fade-masked architectural dot grid (`28px` pitch) and hairline cards (`1px solid #E2E8F0` with neutral layered shadows `0 2px 8px -2px rgba(15, 23, 42, 0.05), 0 12px 24px -8px rgba(15, 23, 42, 0.04)`) replace blurred neon blobs, white inset glare, and colored glow halos.

---

## Color Palette Tokens

### Brand Core
- **Electric Precision Cobalt (`#2563EB`)**:
  - RGB: `37, 99, 235`
  - Role: Primary button fill (`.btn-primary`, 5.17:1 with `#FFFFFF`), focus indicators, progress bars.
- **Deep Royal Cobalt (`#1D4ED8`)**:
  - RGB: `29, 78, 216`
  - Role: High-contrast primary ink (`.text-primary`, 6.7:1 on white / 6.1:1 on `#EFF6FF`), active solid containers (`.bg-primary` with `#FFFFFF` text), primary button hover states, accessible focus outlines (`2px solid #1D4ED8`).
- **Ice Blue Tint (`#EFF6FF`)**:
  - RGB: `239, 246, 255`
  - Role: Subtle pill backgrounds, active tab highlights, crystalline icon containers, horizon top wash.
- **Solar Amber Gold (`#F59E0B` / `#D97706`)**:
  - RGB: `245, 158, 11`
  - Role: Streaks, milestone badges, secondary CTA (`.btn-solar` paired with high-contrast `#0F172A` obsidian slate ink for 9.2:1 WCAG AAA contrast).

### Surfaces & Grounds
- **Glacier Ice-White Canvas (`#F8FAFC` / Slate-50)**:
  - Role: Clean, airy page ground with subtle cool crystalline horizon wash (`#EFF6FF` -> `#F8FAFC` -> `#F1F5F9`).
- **Pristine Card White (`#FFFFFF` / `rgba(255, 255, 255, 0.94)`)**:
  - Role: Floating card surfaces (`.eco-card`, `.glass-card`, `.taste-card`), workstation panels, inputs.
- **Ice Slate Inset (`#F1F5F9` / Slate-100)**:
  - Role: Demo presets, table headers, secondary surfaces, scrollbar track.
- **Glacier Border Line (`#E2E8F0` / Slate-200 & `#CBD5E1` / Slate-300)**:
  - Role: Crisp `1px` hairline card outlines (`#E2E8F0`), hover border emphasis (`#CBD5E1` or `#93C5FD` on links), input borders.
- **Obsidian Slate Footer (`#0B1120` / `#0F172A`)**:
  - Role: Deep high-contrast dark footer and dark status badges.

### Typography Colors
- **Obsidian Graphite (`#0F172A` / Slate-900)**:
  - Role: Headlines, titles, `.btn-solar` ink, and high-impact numerals. 15:1+ contrast against `#F8FAFC`.
- **Cool Charcoal Slate (`#334155` / Slate-700)**:
  - Role: Body paragraphs, secondary descriptions.
- **Glacier Muted Slate (`#64748B` / Slate-500)**:
  - Role: Captions, helper text, timestamps (using `#94A3B8` Slate-400 on dark `#0B1120` surfaces for >7:1 contrast).

### Municipal Waste Streams
- **Recyclable (Curbside Blue)**: Text `#0284C7` / `#1D4ED8` · Ground `#F0F9FF` · Border `#BAE6FD`
- **Compost (Glacier Teal)**: Text `#0F766E` / `#0D9488` · Ground `#F0FDFA` · Border `#99F6E4`
- **Landfill (Managed Slate)**: Text `#334155` / `#475569` · Ground `#F8FAFC` · Border `#E2E8F0`
- **Specialty / Drop-off (Solar Amber)**: Text `#92400E` / `#B45309` · Ground `#FFFBEB` · Border `#FDE68A`

---

## Typography Hierarchy
- **Primary Stack**: `Plus Jakarta Sans`, `Inter`, `-apple-system`, `BlinkMacSystemFont`, `sans-serif`
- **Headlines**: Semibold and bold weights (`font-semibold` / `font-bold`, 600–700), tight tracking (`-0.03em`), leading `1.12` to `1.2`.
- **Body**: Regular and medium weights (`font-normal`, `font-medium`), comfortable leading for fast scanning.
- **Monospace**: `JetBrains Mono`, `ui-monospace`, `SFMono-Regular`, `Menlo`, `monospace` with `tabular-nums` for grams of CO₂, percentages, and citizen points.

---

## Browser Surfaces & Reusable Utility Classes
- **Browser Surfaces**: Thin custom slate scrollbar (`#CBD5E1` thumb on `#F1F5F9` track), accessible `:focus-visible` outline (`2px solid #1D4ED8`, `2px` offset), `3px` underline offset on links, `#1D4ED8` input caret, and `tabular-nums` numerals.
- `.eco-card`: Clean white container with `#E2E8F0` hairline border, `rounded-2xl` or `rounded-3xl`, and neutral elevation shadow.
- `.glass-card`, `.taste-card`: Translucent white surface (`rgba(255, 255, 255, 0.94)` + `12px` blur), `1px solid #E2E8F0` hairline, neutral layered shadow, subtle `-2px` hover lift with `#CBD5E1` border (`#93C5FD` on interactive anchor cards).
- `.btn-primary`: Precision Cobalt (`#2563EB` -> `#1D4ED8` hover) rounded button with `#FFFFFF` ink and soft neutral lift.
- `.btn-secondary`: Crisp white button with `#CBD5E1` border and `#1D4ED8` hover state on `#EFF6FF`.
- `.btn-solar`: Solar Amber (`#F59E0B` -> `#D97706` hover) button with `#0F172A` high-contrast ink (9.2:1).


---

## Polar Night Glacier (Dark & System Mode)

BinSync supports **Light**, **Dark**, and **System** (`prefers-color-scheme`) appearance modes via `darkMode: 'class'` on `<html>` (`html.dark`), persisted in `localStorage` under `binsync_theme` and applied synchronously in `<head>` to avoid FOUC.

- **Surfaces**: Page Canvas `#0B1120` (`--bs-surface-rgb`), Elevated Card `#0F172A` (`--bs-card-rgb`), Inset / Pill `#1E293B` (`--bs-inset-rgb`), Footer plinth `#070B14`.
- **Borders & Hairlines**: Subtle `#1E293B` (`--bs-border-subtle-rgb`), Medium `#334155` (`--bs-border-medium-rgb`).
- **Ink**: Primary `#F8FAFC`, Secondary `#CBD5E1`, Muted `#94A3B8` (all maintaining `>= 4.5:1` WCAG AA contrast on `#0B1120` / `#0F172A` / `#1E293B`).
- **Accents**: Primary Glacier Blue `#3B82F6` / ink `#60A5FA` (`--bs-primary-light-rgb: 23 37 84`), Solar Amber `#F59E0B` (`text-slate-900` dark ink preserved on solid fills; `#FCD34D` ink on translucent dark amber tints).
- **Protected Surfaces**: Camera viewfinder (`#drop-zone` / `#preview-wrapper`), `#cta-banner a.bg-white`, and printable `#kitchen-fridge-sheet` (`.force-light-sheet`) preserve their functional high-contrast palettes regardless of active theme.
- **Interactive Widgets**: Chart.js instances (`streamShareChart`, `co2TrendChart`) and Leaflet map tiles/popups (`#leaflet-map`) react live via the `binsync-theme-change` custom event and `html.dark` styles.
