# Multi-Item Simultaneous Bin Audit with 2D Bounding Box Visual Overlay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a comprehensive multi-item container audit engine that detects multiple discarded packaging items simultaneously, projects an interactive 2D bounding box visual overlay (spotlighting clean items vs contaminants), synchronizes bidirectional hover interactions, and batch-logs verified items to the persistent database.

**Architecture:**
- **Vision & Detection Engine**:
  - `netlify/functions/audit_bin.mjs`: Serverless endpoint with Gemini Vision detection and high-fidelity multi-item fallback scenarios returning normalized `box_2d: [ymin, xmin, ymax, xmax]`, contamination status, and remediation actions.
  - `app.py`: Flask route `/api/audit_bin` aligned with the same schema for local development and test suite.
- **Batch Persistence & Eco-Points**:
  - `netlify/functions/log_audit_items.mjs`: Serverless endpoint integrating with `netlify/functions/lib/db.mjs` to authenticate citizen, write batch records to `scan_logs`, increment `points` and `total_recycled`, and update streak.
  - `app.py`: Flask route `/api/log_audit_items` writing to SQLAlchemy `ScanLog` and `User`.
- **Augmented Frontend UI (`templates/classifier.html`)**:
  - Responsive relative container wrapping image preview with an absolute SVG/DOM overlay of color-coded bounding boxes (Red = Contaminant, Green = Compliant, Amber = Needs Attention).
  - Stream visibility filters (*"All"*, *"Contaminants Only"*, *"Compliant Only"*).
  - Bi-directional hover highlighting between photo bounding boxes and forensic report item cards.
  - 3 instant preset scenarios with rich samples (*"Curbside Mixed Blue Cart"*, *"Cafeteria Compost Cart"*, *"Office Paper Bin"*).
  - 1-click *"Log Compliant Items"* action awarding batch eco-points and updating global navigation points pill.
- **Verification & Deployment**:
  - Update `test_suite.py` with multi-item audit assertions.
  - Run `python freeze_site.py` to compile static HTML.
  - Push to `origin/main` and verify live Netlify deployment with `curl`.

---

## Tasks

### Task 1: Backend Multi-Item Vision Engine (`netlify/functions/audit_bin.mjs` & `app.py`)

**Files:**
- Modify: `netlify/functions/audit_bin.mjs`
- Modify: `app.py`
- Modify: `test_suite.py`

**Interfaces:**
- `POST /api/audit_bin`: Accepts multipart image or JSON `{ demo: true, scenario: "..." }`.
- Returns JSON schema:
  ```json
  {
    "purity_score": 75,
    "bin_status": "Moderate Contamination",
    "clean_count": 3,
    "contaminant_count": 1,
    "potential_points": 45,
    "remediation_summary": ["..."],
    "items": [
      {
        "id": "item-1",
        "name": "Clear PET Beverage Bottle",
        "material": "#1 PET Plastic",
        "stream": "Recyclable",
        "compliant": true,
        "is_contaminant": false,
        "box_2d": [180, 220, 680, 480],
        "co2_g": 35.0,
        "points": 15,
        "action": "Empty liquids and leave loose in blue bin"
      }
    ]
  }
  ```

- [ ] **Step 1: Upgrade `netlify/functions/audit_bin.mjs`**
  Add Gemini Vision prompt for multi-item packaging detection with 2D bounding boxes `[ymin, xmin, ymax, xmax]`.
  Add 3 preset scenarios for fallback/demo (`blue-cart`, `compost-cart`, `office-cart`).
  Add CORS headers with credential support.

- [ ] **Step 2: Upgrade `app.py` `/api/audit_bin`**
  Update Flask route to produce the exact same schema with `box_2d` and `items` array.

- [ ] **Step 3: Update `test_suite.py`**
  Verify `/api/audit_bin` returns `box_2d` on detected items, `purity_score`, and `items` list.
  Run `python test_suite.py` to confirm tests pass.

- [ ] **Step 4: Commit**
  `git add netlify/functions/audit_bin.mjs app.py test_suite.py`
  `git commit -m "feat(audit): implement multi-item container detection with 2d bounding boxes"`

---

### Task 2: Batch Point Logging & Persistent Database Sync (`netlify/functions/log_audit_items.mjs` & `app.py`)

**Files:**
- Modify: `netlify/functions/log_audit_items.mjs`
- Modify: `app.py`
- Modify: `test_suite.py`

**Interfaces:**
- `POST /api/log_audit_items`:
  - Request body: `{ items: [...] }`
  - Headers: `Authorization: Bearer <token>` or cookie `binsync_session`
  - Authenticates user.
  - Inserts each compliant item into `scan_logs`.
  - Increments user points and `total_recycled`, updates streak.
  - Returns `{ ok: true, points_awarded, total_points, items_logged: count }`.

- [ ] **Step 1: Upgrade `netlify/functions/log_audit_items.mjs`**
  Connect to `netlify/functions/lib/db.mjs`.
  Extract citizen session from Bearer token, header, or cookie.
  Insert items via `db.createScanLog` and call `db.updateUser`.
  Return updated citizen stats and awarded points.

- [ ] **Step 2: Upgrade `app.py` `/api/log_audit_items`**
  Ensure Flask route accepts array of items, writes to `ScanLog`, updates user points, and commits to db.

- [ ] **Step 3: Update `test_suite.py`**
  Add test asserting `/api/log_audit_items` awards points and persists scan records.
  Run `python test_suite.py` to verify.

- [ ] **Step 4: Commit**
  `git add netlify/functions/log_audit_items.mjs app.py test_suite.py`
  `git commit -m "feat(audit): implement persistent batch point logging for audited bin items"`

---

### Task 3: Interactive 2D Bounding Box Visual Overlay & Cart Presets (`templates/classifier.html`)

**Files:**
- Create: Sample scenario images in `static/samples/`
- Modify: `templates/classifier.html`

- [ ] **Step 1: Add curated cart scenario images / SVGs**
  Add `curbside-blue-cart.svg` (or jpg), `cafeteria-compost-cart.svg`, and `office-paper-station.svg` into `static/samples/`.

- [ ] **Step 2: Implement Responsive Bounding Box Overlay Layer in `templates/classifier.html`**
  Wrap preview image in relative container `#bin-viewport-wrapper`.
  Add overlay layer `#bin-bounding-box-overlay` positioned over the image.
  Render color-coded interactive SVG/HTML boxes:
  - Red pulsing border for contaminants with warning pill.
  - Green border for compliant recyclables with checkmark pill.
  - Amber border for items requiring preparation.

- [ ] **Step 3: Implement Bi-directional Hover Synchronization**
  Hovering on an item card spotlights the corresponding bounding box with glow and scale.
  Clicking a bounding box on the image scrolls and highlights the forensic item card.

- [ ] **Step 4: Add Stream Visibility Filter Chips**
  Add toggles: *"All Items"*, *"Contaminants Only"*, *"Compliant Stream"*.

- [ ] **Step 5: Add 3 Instant Scenario Presets**
  Add 3 quick buttons to test without uploading personal dumpster photos.

- [ ] **Step 6: Wire Batch Point Logging Action**
  Connect button to `/api/log_audit_items` passing token, update points pill, trigger haptic audio and confetti toast.

- [ ] **Step 7: Verify unit tests pass**
  Run `python test_suite.py` -> 100% OK.

- [ ] **Step 8: Commit**
  `git add templates/classifier.html static/samples/*`
  `git commit -m "feat(ui): add interactive 2d bounding box visual overlay and scenario presets for bin audit"`

---

### Task 4: Static Freeze, Verification & Production Netlify Deployment

**Files:**
- Modify: `public/*`

- [ ] **Step 1: Run full unit test suite**
  Run `python test_suite.py` -> verify all tests PASS.

- [ ] **Step 2: Compile static site**
  Run `python freeze_site.py` to compile static HTML to `public/`.

- [ ] **Step 3: Commit and push to GitHub `origin/main`**
  Commit static build and push to trigger automated Netlify deployment.

- [ ] **Step 4: Live production verification**
  Run HTTP status checks and verify live `/api/audit_bin` and `/api/log_audit_items` on `https://binsyncc.netlify.app`.
