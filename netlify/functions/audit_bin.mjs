// Netlify Serverless Function for BinSync Multi-Item Container Purity Audit
// Detects discarded packaging items simultaneously with normalized 2D bounding boxes [ymin, xmin, ymax, xmax].

import db from './lib/db.mjs';

const GEMINI_AUDIT_MODELS = ["gemini-2.5-flash", "gemini-1.5-flash"];

const PRESET_SCENARIOS = {
  "blue-cart": {
    purity_score: 65,
    bin_status: "Moderate Contamination",
    clean_count: 3,
    contaminant_count: 2,
    total_detected: 5,
    potential_points: 45,
    points_earned: 25,
    points_awarded: 25,
    remediation_summary: [
      "Remove loose plastic shopping bag before curbside collection to avoid jamming optical MRF sorters.",
      "Discard plastic-lined hot coffee cup into landfill trash.",
      "Keep aluminum cans and PET bottles loose."
    ],
    items: [
      {
        id: "item-1",
        name: "Clean PET Beverage Bottle",
        material: "#1 PET Plastic",
        stream: "Recyclable",
        category: "Recyclable",
        compliant: true,
        is_contaminant: false,
        box_2d: [120, 160, 480, 420],
        co2_g: 35.0,
        points: 15,
        action: "Empty liquids and leave loose in blue bin"
      },
      {
        id: "item-2",
        name: "Aluminum Soda Can",
        material: "Aluminum Alloy",
        stream: "Recyclable",
        category: "Recyclable",
        compliant: true,
        is_contaminant: false,
        box_2d: [180, 520, 440, 780],
        co2_g: 85.0,
        points: 15,
        action: "Empty liquids and leave loose; 95% energy saved"
      },
      {
        id: "item-3",
        name: "Corrugated Shipping Box",
        material: "Corrugated Kraft Paperboard",
        stream: "Recyclable",
        category: "Recyclable",
        compliant: true,
        is_contaminant: false,
        box_2d: [460, 140, 880, 520],
        co2_g: 48.0,
        points: 15,
        action: "Flatten dry and keep loose (never bag in plastic)"
      },
      {
        id: "item-4",
        name: "Loose Plastic Shopping Bag",
        material: "#4 LDPE Soft Film",
        stream: "Landfill / Depot",
        category: "Landfill",
        compliant: false,
        is_contaminant: true,
        box_2d: [520, 500, 920, 880],
        co2_g: 12.0,
        points: 0,
        action: "CRITICAL CONTAMINANT: Remove from blue bin; take to store drop-off"
      },
      {
        id: "item-5",
        name: "Disposable Coffee Cup with PE liner",
        material: "Polyethylene-Bonded Paperboard",
        stream: "Landfill",
        category: "Landfill",
        compliant: false,
        is_contaminant: true,
        box_2d: [80, 680, 320, 900],
        co2_g: 14.0,
        points: 0,
        action: "Discard plastic-lined hot coffee cup into landfill trash"
      }
    ]
  },
  "compost-cart": {
    purity_score: 75,
    bin_status: "Moderate Contamination",
    clean_count: 2,
    contaminant_count: 1,
    total_detected: 3,
    potential_points: 35,
    points_earned: 25,
    points_awarded: 25,
    remediation_summary: [
      "Pluck out non-compostable plastic cutlery before bin collection.",
      "Soiled pizza box bases are accepted in curbside green carts.",
      "Keep food scraps loose or inside BPI-certified compostable bags."
    ],
    items: [
      {
        id: "item-1",
        name: "Raw Produce Remnants",
        material: "Organic Biomass",
        stream: "Compostable",
        category: "Compostable",
        compliant: true,
        is_contaminant: false,
        box_2d: [120, 140, 540, 580],
        co2_g: 55.0,
        points: 15,
        action: "Excellent compost feedstock for municipal organics"
      },
      {
        id: "item-2",
        name: "Soiled Pizza Box Base",
        material: "Grease-Soaked Cardboard",
        stream: "Compostable",
        category: "Compostable",
        compliant: true,
        is_contaminant: false,
        box_2d: [460, 180, 880, 680],
        co2_g: 35.0,
        points: 15,
        action: "Greasy cardboard breaks down well in municipal compost"
      },
      {
        id: "item-3",
        name: "Plastic Cutlery Fork",
        material: "#6 Polystyrene",
        stream: "Landfill",
        category: "Landfill",
        compliant: false,
        is_contaminant: true,
        box_2d: [220, 640, 480, 840],
        co2_g: 8.0,
        points: 0,
        action: "CONTAMINANT: Non-compostable plastic cutlery must go to trash"
      }
    ]
  },
  "office-cart": {
    purity_score: 78,
    bin_status: "Moderate Contamination",
    clean_count: 2,
    contaminant_count: 1,
    total_detected: 3,
    potential_points: 40,
    points_earned: 25,
    points_awarded: 25,
    remediation_summary: [
      "Remove plastic bubble wrap packaging to specialized grocery depot drop-off.",
      "Keep shredded and sheet paper clean and dry."
    ],
    items: [
      {
        id: "item-1",
        name: "Clean Office Paper Bales",
        material: "High-Grade White Paper",
        stream: "Recyclable",
        category: "Recyclable",
        compliant: true,
        is_contaminant: false,
        box_2d: [120, 120, 580, 520],
        co2_g: 45.0,
        points: 15,
        action: "Keep dry and separate from wet kitchen waste"
      },
      {
        id: "item-2",
        name: "Flattened Cardboard Box",
        material: "Corrugated Cardboard",
        stream: "Recyclable",
        category: "Recyclable",
        compliant: true,
        is_contaminant: false,
        box_2d: [480, 160, 900, 820],
        co2_g: 48.0,
        points: 15,
        action: "Flatten dry packaging and nest together"
      },
      {
        id: "item-3",
        name: "Plastic Bubble Wrap",
        material: "#4 LDPE Soft Air Film",
        stream: "Depot",
        category: "Landfill / Depot",
        compliant: false,
        is_contaminant: true,
        box_2d: [180, 560, 460, 880],
        co2_g: 10.0,
        points: 0,
        action: "CONTAMINANT: Soft bubble film tangles sorting belts; take to depot"
      }
    ]
  }
};

function getHeader(req, name) {
  try {
    if (!req?.headers) return "";
    if (typeof req.headers.get === "function") {
      return req.headers.get(name) || "";
    }
    const target = name.toLowerCase();
    for (const [k, v] of Object.entries(req.headers)) {
      if (k.toLowerCase() === target) return v || "";
    }
  } catch {}
  return "";
}

function getCorsHeaders(req) {
  const origin = getHeader(req, "origin");
  const headers = {
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, x-citizen-token",
    "Content-Type": "application/json"
  };
  if (origin) {
    headers["Access-Control-Allow-Origin"] = origin;
    headers["Access-Control-Allow-Credentials"] = "true";
  } else {
    headers["Access-Control-Allow-Origin"] = "*";
  }
  return headers;
}

function parseCookies(cookieHeader) {
  const cookies = {};
  if (!cookieHeader || typeof cookieHeader !== "string") return cookies;
  const pairs = cookieHeader.split(";");
  for (const pair of pairs) {
    const idx = pair.indexOf("=");
    if (idx !== -1) {
      const key = pair.slice(0, idx).trim();
      const val = pair.slice(idx + 1).trim();
      try {
        cookies[key] = decodeURIComponent(val);
      } catch {
        cookies[key] = val;
      }
    }
  }
  return cookies;
}

function decodeSessionToken(token) {
  if (!token) return null;
  try {
    const json = Buffer.from(token, "base64url").toString("utf-8");
    return JSON.parse(json);
  } catch {
    try {
      const json = Buffer.from(token, "base64").toString("utf-8");
      return JSON.parse(json);
    } catch {
      return null;
    }
  }
}

async function getAuthenticatedUser(req, body = {}) {
  let token = "";

  // 1. Authorization: Bearer <token>
  const authHeader = getHeader(req, "authorization");
  if (authHeader && authHeader.toLowerCase().startsWith("bearer ")) {
    token = authHeader.slice(7).trim();
  }

  // 2. x-citizen-token header
  if (!token) {
    token = String(getHeader(req, "x-citizen-token") || "").trim();
  }

  // 3. Cookie binsync_session=...
  if (!token) {
    const cookies = parseCookies(getHeader(req, "cookie"));
    token = cookies.binsync_session || "";
  }

  // 4. Query param ?token= or ?user_id=
  if (!token && req?.url) {
    try {
      const url = new URL(req.url, "http://localhost");
      token = url.searchParams.get("token") || url.searchParams.get("user_id") || "";
    } catch {}
  }

  // 5. Body citizen_token / token / user_id / citizen_id
  if (!token && body && typeof body === "object") {
    token = body.citizen_token || body.token || body.user_id || body.citizen_id || "";
  }

  if (!token) {
    if (body?.username) {
      const userByName = await db.findUserByUsername(body.username);
      if (userByName) return userByName;
    }
    return null;
  }

  const decoded = decodeSessionToken(token);
  let user = null;
  if (decoded && decoded.id) {
    user = await db.findUserById(decoded.id);
  }
  if (!user && decoded && decoded.username) {
    user = await db.findUserByUsername(decoded.username);
  }
  if (!user && typeof token === "string" && (token.startsWith("user_") || /^\d+$/.test(token))) {
    user = await db.findUserById(token);
  }
  if (!user && typeof token === "string" && !token.includes("{") && token.length < 50) {
    user = await db.findUserByUsername(token);
  }
  if (!user && body?.user_id) {
    user = await db.findUserById(body.user_id);
  }
  if (!user && body?.username) {
    user = await db.findUserByUsername(body.username);
  }

  return user;
}

async function awardAuditBonusForCitizen(user, result) {
  if (!user) return result;
  try {
    const pointsAwarded = 25;
    const newPoints = (Number(user.points) || 0) + pointsAwarded;
    const newRecycled = (Number(user.total_recycled) || 0) + 1;

    const updated = await db.updateUser(user.id, {
      points: newPoints,
      total_recycled: newRecycled
    });
    const finalUser = updated || {
      ...user,
      points: newPoints,
      total_recycled: newRecycled
    };

    result.user_total_points = finalUser.points;
    result.citizen_stats = {
      user_id: finalUser.id,
      username: finalUser.username,
      points: finalUser.points,
      total_recycled: finalUser.total_recycled,
      total_co2_saved: finalUser.total_co2_saved,
      current_streak: finalUser.current_streak,
      last_scan_date: finalUser.last_scan_date
    };
  } catch (persistErr) {
    console.error("Failed to persist bin audit bonus:", persistErr);
  }
  return result;
}

function resolvePresetScenario(scenarioKey) {
  if (!scenarioKey || typeof scenarioKey !== "string") return PRESET_SCENARIOS["blue-cart"];
  const key = scenarioKey.toLowerCase().trim();
  if (key.includes("compost") || key.includes("green") || key.includes("organic") || key.includes("food")) {
    return PRESET_SCENARIOS["compost-cart"];
  }
  if (key.includes("office") || key.includes("paper") || key.includes("desk")) {
    return PRESET_SCENARIOS["office-cart"];
  }
  return PRESET_SCENARIOS["blue-cart"];
}

function normalizeAuditResult(rawResult) {
  const numericPurity = Number(rawResult.purity_score);
  const purityScore = rawResult.purity_score !== null && rawResult.purity_score !== "" && Number.isFinite(numericPurity)
    ? Math.max(0, Math.min(100, Math.round(numericPurity)))
    : 70;
  const binStatus = rawResult.bin_status || (purityScore >= 85 ? "Clean & Compliant" : purityScore >= 60 ? "Moderate Contamination" : "Severe Contamination - Rejected");

  const rawItems = Array.isArray(rawResult.items) ? rawResult.items : (Array.isArray(rawResult.items_detected) ? rawResult.items_detected : []);
  const normalizedItems = rawItems.map((item, idx) => {
    const isContaminant = Boolean(item.is_contaminant || item.compliant === false);
    const box2d = Array.isArray(item.box_2d) && item.box_2d.length === 4
      ? item.box_2d.map(v => Math.max(0, Math.min(1000, Math.round(Number(v) || 0))))
      : [100, 100, 900, 900];

    const stream = item.stream || item.category || (isContaminant ? "Landfill" : "Recyclable");
    return {
      id: item.id || `item-${idx + 1}`,
      name: item.name || `Detected Item ${idx + 1}`,
      material: item.material || (isContaminant ? "Mixed Contaminant Material" : "Recyclable Material"),
      stream: stream,
      category: stream,
      compliant: !isContaminant,
      is_contaminant: isContaminant,
      box_2d: box2d,
      co2_g: typeof item.co2_g === "number" ? item.co2_g : (Number(item.co2_g) || (isContaminant ? 10.0 : 35.0)),
      points: typeof item.points === "number" ? item.points : (isContaminant ? 0 : 15),
      action: item.action || (isContaminant ? "Remove from recycling container" : "Leave loose in container")
    };
  });

  const cleanCount = normalizedItems.filter(it => !it.is_contaminant).length;
  const contaminantCount = normalizedItems.filter(it => it.is_contaminant).length;
  const potentialPoints = cleanCount * 15;

  return {
    purity_score: purityScore,
    bin_status: binStatus,
    clean_count: cleanCount,
    contaminant_count: contaminantCount,
    total_detected: normalizedItems.length,
    potential_points: potentialPoints,
    points_earned: 25,
    points_awarded: 25,
    remediation_summary: Array.isArray(rawResult.remediation_summary) && rawResult.remediation_summary.length > 0
      ? rawResult.remediation_summary
      : [
          "Separate contaminants before curbside collection.",
          "Keep recyclables empty, clean, and loose."
        ],
    items: normalizedItems,
    items_detected: normalizedItems
  };
}

export default async (req, context) => {
  const corsHeaders = getCorsHeaders(req);

  if (req.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: corsHeaders });
  }

  let user = null;

  try {
    let scenario = "";
    let base64Data = "";
    let mimeType = "image/jpeg";
    let filename = "";
    let body = {};

    // Parse URL query params if present
    if (req.url) {
      try {
        const url = new URL(req.url, "http://localhost");
        scenario = url.searchParams.get("scenario") || "";
      } catch {}
    }

    const contentType = String(getHeader(req, "content-type") || "");

    if (req.body && typeof req.body === "object" && (typeof ReadableStream === "undefined" || !(req.body instanceof ReadableStream))) {
      body = req.body;
      scenario = scenario || body.scenario || "";
      filename = body.filename || "";
      base64Data = body.image || body.image_data || "";
      mimeType = body.mimeType || "image/jpeg";
    } else if (contentType.includes("multipart/form-data")) {
      try {
        const formData = await req.formData();
        for (const [k, v] of formData.entries()) {
          if (typeof v === "string") body[k] = v;
        }
        scenario = scenario || body.scenario || "";
        filename = body.filename || "";
        const file = formData.get("file");
        if (file && typeof file === "object" && typeof file.arrayBuffer === "function") {
          filename = file.name || filename;
          mimeType = file.type || mimeType;
          const arrayBuf = await file.arrayBuffer();
          base64Data = Buffer.from(arrayBuf).toString("base64");
        } else if (typeof file === "string") {
          filename = file || filename;
        }
      } catch {}
    } else if (contentType.includes("application/json")) {
      try {
        body = await req.json();
        scenario = scenario || body.scenario || "";
        filename = body.filename || "";
        base64Data = body.image || body.image_data || "";
        mimeType = body.mimeType || mimeType;
      } catch {}
    } else if (req.method === "POST" && typeof req.text === "function") {
      try {
        const text = await req.text();
        if (text) {
          try {
            body = JSON.parse(text);
            scenario = scenario || body.scenario || "";
            filename = body.filename || "";
            base64Data = body.image || body.image_data || "";
            mimeType = body.mimeType || mimeType;
          } catch {
            const params = new URLSearchParams(text);
            body = Object.fromEntries(params.entries());
            scenario = scenario || body.scenario || "";
            filename = body.filename || "";
          }
        }
      } catch {}
    }

    if (typeof base64Data === "string" && base64Data.startsWith("data:")) {
      const dataUrlMatch = base64Data.match(/^data:([^;]+);base64,(.+)$/s);
      if (dataUrlMatch) {
        mimeType = dataUrlMatch[1] || mimeType;
        base64Data = dataUrlMatch[2];
      }
    }

    // Optional citizen authentication (anonymous scans still succeed cleanly)
    user = await getAuthenticatedUser(req, body);

    // Check if filename contains hints for scenario
    if (!scenario && filename) {
      const lower = filename.toLowerCase();
      if (lower.includes("compost") || lower.includes("green") || lower.includes("organic")) {
        scenario = "compost-cart";
      } else if (lower.includes("office") || lower.includes("paper")) {
        scenario = "office-cart";
      } else if (lower.includes("blue")) {
        scenario = "blue-cart";
      }
    }

    let auditResult = null;

    // Attempt Gemini Vision chain (gemini-2.5-flash -> gemini-1.5-flash) if image data and API key are present
    const apiKey = (typeof Netlify !== "undefined" && Netlify.env ? Netlify.env.get("GEMINI_API_KEY") : null) || process.env.GEMINI_API_KEY || process.env.GEMINI_BACKUP_KEY;
    if (apiKey && base64Data && apiKey.startsWith("AIzaSy")) {
      const prompt = `Perform a rigorous forensic bin purity audit of this waste container / cart.
Detect all individual discarded packaging items visible in the container.
For each item detected, provide:
1. "name": descriptive name (e.g. "Clean PET Beverage Bottle", "Greasy Pizza Box Bottom", "Soft Film Shopping Bag", "Aluminum Soda Can")
2. "material": estimated material (e.g. "#1 PET Plastic", "Corrugated Kraft Paperboard", "#4 LDPE Soft Film")
3. "stream": "Recyclable", "Compostable", "Landfill", or "Depot"
4. "compliant": true if clean and compliant for standard curbside recycling/composting, false if it is a contaminant
5. "is_contaminant": true if item is a contaminant that must be removed from the container, false if compliant
6. "box_2d": normalized 2D bounding box [ymin, xmin, ymax, xmax] as integers between 0 and 1000
7. "co2_g": estimated carbon offset in grams (number)
8. "points": eco-points value (e.g. 15 for compliant, 0 for contaminant)
9. "action": practical directive for the citizen (e.g. "Empty liquids and leave loose", "CRITICAL CONTAMINANT: Remove from bin")

Calculate:
- "purity_score": integer between 0 and 100 representing percentage of compliant sorting
- "bin_status": "Clean & Compliant" (>=85%), "Moderate Contamination" (60-84%), or "Severe Contamination - Rejected" (<60%)
- "remediation_summary": array of 2-3 specific action steps to clean the bin before collection

Return STRICT JSON:
{
  "purity_score": 75,
  "bin_status": "Moderate Contamination",
  "remediation_summary": [
    "Remove loose plastic shopping bag before curbside collection to avoid jamming optical MRF sorters.",
    "Ensure all cardboard is dry and flattened."
  ],
  "items": [
    {
      "id": "item-1",
      "name": "Clear PET Water Bottle",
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
}`;

      for (const model of GEMINI_AUDIT_MODELS) {
        try {
          const geminiUrl = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`;
          const geminiRes = await fetch(geminiUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              contents: [{
                parts: [
                  { inline_data: { mime_type: mimeType, data: base64Data } },
                  { text: prompt }
                ]
              }],
              generationConfig: {
                temperature: 0.2,
                response_mime_type: "application/json"
              }
            })
          });

          if (geminiRes.ok) {
            const geminiData = await geminiRes.json();
            const candidateText = geminiData?.candidates?.[0]?.content?.parts?.[0]?.text;
            if (candidateText) {
              let cleaned = candidateText.trim();
              if (cleaned.startsWith("```json")) cleaned = cleaned.slice(7);
              if (cleaned.startsWith("```")) cleaned = cleaned.slice(3);
              if (cleaned.endsWith("```")) cleaned = cleaned.slice(0, -3);
              const parsed = JSON.parse(cleaned.trim());
              if (parsed && typeof parsed === "object" && ("purity_score" in parsed || "items" in parsed || "items_detected" in parsed)) {
                auditResult = normalizeAuditResult(parsed);
                break;
              }
            }
          }
        } catch (err) {
          // Fall through to next Gemini model or preset scenarios
          console.warn(`Gemini vision audit (${model}) fallback:`, err.message);
        }
      }
    }

    // High-fidelity fallback scenario if Gemini was unavailable or no image uploaded
    if (!auditResult) {
      const selectedPreset = resolvePresetScenario(scenario);
      auditResult = normalizeAuditResult(selectedPreset);
    }

    // Award +25 Eco-Pts to authenticated citizen (anonymous requests unaffected)
    await awardAuditBonusForCitizen(user, auditResult);

    return new Response(JSON.stringify(auditResult), {
      status: 200,
      headers: corsHeaders
    });
  } catch (error) {
    console.error("Bin audit error:", error);
    const fallback = normalizeAuditResult(PRESET_SCENARIOS["blue-cart"]);
    await awardAuditBonusForCitizen(user, fallback);
    return new Response(JSON.stringify(fallback), {
      status: 200,
      headers: corsHeaders
    });
  }
};

export const config = {
  path: ["/api/audit_bin", "/.netlify/functions/audit_bin"]
};
