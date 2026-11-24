# Design Document: Multi-Item Simultaneous Bin Audit with 2D Bounding Box Visual Overlay

**Date:** 2026-11-24  
**Topic:** Multi-Item Waste Container Audit, Computer Vision Bounding Box Overlay & Batch Circularity Logging  
**Status:** In Review  
**Author:** Antigravity Engineering

---

## 1. Intent & The Why

Curbside recycling contamination ("wishcycling") is the primary cause of municipal sorting facility shutdowns, fires, and entire truckloads being diverted to landfills. While single-item scanning helps citizens when holding one piece of packaging, real-world sorting happens at the container level: citizens look into an open curbside cart, kitchen sorting station, or office recycling bin filled with 5–10 mixed items.

The goal of this feature is to deliver an **Augmented Visual Multi-Item Bin Audit**:
1. Citizens take or upload a single photo of an entire open waste bin or cart.
2. The vision engine detects, separates, and evaluates all visible discarded packaging items simultaneously.
3. An interactive SVG/Canvas overlay renders color-coded 2D bounding boxes directly over the uploaded container photo, immediately spotting contaminants (red) and compliant items (green).
4. Citizens can remove contaminants before the morning collection truck arrives, and log compliant items in a single click to earn verified eco-points in the persistent database.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Simultaneous Multi-Item Detection**: Detect 4–10 packaging items concurrently in a single bin photo using Google Gemini Vision (with realistic local/serverless fallback scenarios).
- **Interactive 2D Bounding Box Overlay**: Render normalized bounding boxes `[ymin, xmin, ymax, xmax]` directly on top of the container image:
  - 🔴 **Red highlight / pulse**: Contaminants that must be removed immediately (e.g. soft plastic film, lithium battery, greasy food).
  - 🟢 **Green highlight**: Clean compliant stream items (e.g. PET bottle, clean aluminum can, dry cardboard).
  - 🟡 **Amber highlight**: Needs preparation/attention (e.g. liquid beverage carton with cap on, un-rinsed jar).
- **Bi-Directional Hover & Click Synchronization**:
  - Hovering or clicking an item in the forensic audit list highlights and spotlights its corresponding bounding box on the image.
  - Clicking a bounding box on the photo focuses and scrolls to its diagnostic card in the remediation drawer.
- **Visual Stream Filters**: Quick toggle buttons on the image overlay: *"Show All"*, *"Contaminants Only"*, *"Compliant Only"*.
- **1-Click Curbside Cart Scenarios**: Instant presets for demo testing without requiring personal dumpster photos:
  1. *Curbside Blue Cart (Wishcycled)*: PET bottles + aluminum can + loose plastic grocery bag + coffee cup.
  2. *Organics Green Bin*: Raw produce + pizza box + plastic cutlery contaminant.
  3. *Office Paper Station*: Dry shipping boxes + confidential paper + bubble wrap contaminant.
- **Batch Point Logging with Persistent Database Sync**: A 1-click *"Log Compliant Items"* action calling `/api/log_audit_items`, persisting scans into `scan_logs` via `netlify/functions/lib/db.mjs`, incrementing citizen eco-points, streak days, and updating header points.
- **Full Backward Compatibility**: 100% passing tests on `test_suite.py` and seamless static compilation via `python freeze_site.py`.

### Non-Goals
- Training a custom YOLO or CoreML offline model for this milestone; the browser and serverless edge will utilize the Google Gemini Vision structured detection pipeline with high-fidelity fallback mocks.

### Anti-Goals
- Unanchored text lists where citizens have to guess which bottle or bag the AI is referring to in a cluttered bin.
- Broken responsive scaling where bounding boxes drift away from the image during window resize.

---

## 3. Technical Architecture & Data Model

### 3.1 Detection Payload Schema (`/api/audit_bin`)

```json
{
  "purity_score": 75,
  "bin_status": "Moderate Contamination",
  "clean_count": 3,
  "contaminant_count": 1,
  "potential_points": 45,
  "remediation_summary": [
    "Remove loose plastic shopping bag before curbside collection to avoid jamming optical MRF sorters.",
    "Ensure all cardboard is dry and flattened."
  ],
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
    },
    {
      "id": "item-2",
      "name": "Plastic Shopping Bag",
      "material": "#4 LDPE Soft Film",
      "stream": "Landfill / Depot",
      "compliant": false,
      "is_contaminant": true,
      "box_2d": [520, 310, 890, 710],
      "co2_g": 12.0,
      "points": 0,
      "action": "CRITICAL CONTAMINANT: Remove from blue bin; take to store drop-off"
    }
  ]
}
```

### 3.2 Responsive Overlay Coordinate Transformation
The vision engine outputs normalized coordinates on a `0–1000` scale `[ymin, xmin, ymax, xmax]`.
The client-side rendering calculates exact CSS percentage positions:
```javascript
const top = (box[0] / 1000) * 100;
const left = (box[1] / 1000) * 100;
const height = ((box[2] - box[0]) / 1000) * 100;
const width = ((box[3] - box[1]) / 1000) * 100;
```
Bounding boxes sit within an `absolute inset-0 pointer-events-none` container synchronized directly over the responsive `<img>` element.

---

## 4. Component Changes

### 1. Backend AI Serverless Engine (`netlify/functions/audit_bin.mjs`)
- Supports multipart image upload and JSON demo triggers.
- Injects Gemini 1.5/2.5 Vision with bounding box instructions.
- Provides 3 rich multi-item fallback scenarios when cloud API is offline.
- Returns comprehensive purity score, contaminant count, items array with `box_2d`, and remediation directives.

### 2. Batch Point Logging Function (`netlify/functions/log_audit_items.mjs`)
- Authenticates citizen session via Bearer token, cookie, or header.
- Loops through audited compliant items and batch-writes to `db.createScanLog(...)`.
- Atomically increments user `points`, `total_recycled`, and updates streak logic.
- Returns `{ ok: true, points_awarded, total_points, items_logged }`.

### 3. Local Flask Backend (`app.py`)
- Upgrades `/api/audit_bin` to output the exact bounding box schema matching Netlify functions.
- Upgrades `/api/log_audit_items` to record batch items to SQLAlchemy `ScanLog` and update user points.

### 4. Interactive Frontend UI (`templates/classifier.html`)
- **Viewport Container**: Relative container wrapping the bin photo and the dynamic SVG/DOM bounding box layer.
- **Bounding Box Badges**: Interactive pill tags on top of bounding boxes showing item name and status icon (`check_circle` vs `warning`).
- **Stream Filter Controls**: Buttons to filter visibility (`All`, `Contaminants`, `Compliant`).
- **Interactive Preset Scenarios**: 3 one-click sample buttons with rich photos.
- **Batch Logging Action**: Button that sends compliant items to `/api/log_audit_items` with haptic audio feedback.

---

## 5. Verification Plan

1. **Unit Testing (`test_suite.py`)**:
   - Verify `/api/audit_bin` returns valid JSON with `purity_score`, `items`, and `box_2d` coordinate arrays.
   - Verify `/api/log_audit_items` records items to the database and increments citizen points.
2. **Local Browser Testing**:
   - Test loading each of the 3 presets and verifying that bounding boxes align over the image.
   - Test hovering over item cards and verifying corresponding bounding box glow.
   - Test filter buttons (*"Contaminants Only"* hides green boxes).
   - Test batch logging compliant items and verify points pill updates.
3. **Static Freeze & Netlify Deployment**:
   - Run `python freeze_site.py`.
   - Push to `origin/main` and verify live production endpoints on Netlify.
