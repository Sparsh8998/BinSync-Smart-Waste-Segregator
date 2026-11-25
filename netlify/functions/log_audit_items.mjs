// Netlify Serverless Function for BinSync Multi-Item Clean Stream Batch Logging
// Persists compliant audited packaging items to citizen scan logs and updates eco-points, streaks, and CO2 savings in grams.

import db from './lib/db.mjs';

function getHeader(req, name) {
  try {
    if (!req?.headers) return '';
    if (typeof req.headers.get === 'function') {
      return req.headers.get(name) || '';
    }
    const target = name.toLowerCase();
    for (const [k, v] of Object.entries(req.headers)) {
      if (k.toLowerCase() === target) return v || '';
    }
  } catch {}
  return '';
}

function getCorsHeaders(req) {
  const origin = getHeader(req, 'origin');
  const headers = {
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization, x-citizen-token',
    'Content-Type': 'application/json'
  };
  if (origin) {
    headers['Access-Control-Allow-Origin'] = origin;
    headers['Access-Control-Allow-Credentials'] = 'true';
  } else {
    headers['Access-Control-Allow-Origin'] = '*';
  }
  return headers;
}

function parseCookies(cookieHeader) {
  const cookies = {};
  if (!cookieHeader || typeof cookieHeader !== 'string') return cookies;
  const pairs = cookieHeader.split(';');
  for (const pair of pairs) {
    const idx = pair.indexOf('=');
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
    const json = Buffer.from(token, 'base64url').toString('utf-8');
    return JSON.parse(json);
  } catch {
    try {
      const json = Buffer.from(token, 'base64').toString('utf-8');
      return JSON.parse(json);
    } catch {
      return null;
    }
  }
}

async function getAuthenticatedUser(req, body = {}) {
  let token = '';

  const authHeader = getHeader(req, 'authorization');
  if (authHeader && authHeader.toLowerCase().startsWith('bearer ')) {
    token = authHeader.slice(7).trim();
  }

  if (!token) {
    token = String(getHeader(req, 'x-citizen-token') || '').trim();
  }

  if (!token) {
    const cookies = parseCookies(getHeader(req, 'cookie'));
    token = cookies.binsync_session || '';
  }

  if (!token && body && typeof body === 'object') {
    token = body.citizen_token || body.token || body.user_id || body.citizen_id || '';
  }

  if (!token && req?.url) {
    try {
      const url = new URL(req.url, 'http://localhost');
      token = url.searchParams.get('token') || url.searchParams.get('user_id') || '';
    } catch {}
  }

  if (!token) {
    if (body?.username) {
      return await db.findUserByUsername(body.username);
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
  if (!user && typeof token === 'string' && (token.startsWith('user_') || /^\d+$/.test(token))) {
    user = await db.findUserById(token);
  }
  if (!user && typeof token === 'string' && !token.includes('{') && token.length < 50) {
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

async function parseRequestBody(req) {
  if (req.body && typeof req.body === 'object' && (typeof ReadableStream === 'undefined' || !(req.body instanceof ReadableStream))) {
    return req.body;
  }

  const contentType = String(getHeader(req, 'content-type') || '');
  if (contentType.includes('application/json')) {
    try {
      return await req.json();
    } catch {
      return {};
    }
  }

  if (typeof req.text === 'function') {
    try {
      const text = await req.text();
      if (!text) return {};
      try {
        return JSON.parse(text);
      } catch {
        return {};
      }
    } catch {
      return {};
    }
  }

  return {};
}

export default async (req, _context) => {
  const corsHeaders = getCorsHeaders(req);

  if (req.method === 'OPTIONS') {
    return new Response(null, { status: 204, headers: corsHeaders });
  }

  try {
    const body = await parseRequestBody(req);
    const rawItems = body?.items;

    if (!Array.isArray(rawItems) || rawItems.length === 0) {
      return new Response(
        JSON.stringify({
          ok: false,
          success: false,
          error: 'No items provided.'
        }),
        { status: 400, headers: corsHeaders }
      );
    }

    const user = await getAuthenticatedUser(req, body);

    const compliantItems = rawItems.filter(
      (item) => item && typeof item === 'object' && !item.is_contaminant && item.compliant !== false
    );

    let logged_count = 0;
    let co2_total = 0.0;

    for (const item of compliantItems) {
      const co2 =
        item.co2_g !== undefined &&
        item.co2_g !== null &&
        item.co2_g !== '' &&
        Number.isFinite(Number(item.co2_g))
          ? Number(item.co2_g)
          : 25.0;

      if (user) {
        const itemName = item.name || 'Audited Recyclable';
        await db.createScanLog({
          user_id: user.id,
          item_name: itemName,
          material: item.material || 'Audited Clean Material',
          category: item.stream || item.category || 'Recyclable',
          co2_saved: co2,
          points_earned: 15,
          disposal_steps: JSON.stringify([
            {
              part: itemName,
              destination: 'Blue Bin',
              action: item.action || 'Clean Sorted'
            }
          ]),
          brand_name: 'Curbside Multi-Item Audit',
          recyclability_grade: 'A',
          estimated_weight_g: Number(item.weight_g) || 22.0,
          scrap_value_usd: Number(item.scrap_usd) || 0.03
        });
      }

      co2_total += co2;
      logged_count += 1;
    }

    const pointsAwarded = logged_count * 15;
    let updatedUser = null;

    if (user && logged_count > 0) {
      const today = new Date().toISOString().slice(0, 10);
      const yesterday = new Date(Date.now() - 86400000).toISOString().slice(0, 10);

      let new_streak = 1;
      if (user.last_scan_date === today) {
        new_streak = user.current_streak || 1;
      } else if (user.last_scan_date === yesterday) {
        new_streak = (user.current_streak || 0) + 1;
      } else {
        new_streak = 1;
      }

      const new_points = (Number(user.points) || 0) + pointsAwarded;
      const new_recycled = (Number(user.total_recycled) || 0) + logged_count;
      const new_co2 = Number(((Number(user.total_co2_saved) || 0) + co2_total).toFixed(1));

      updatedUser = (await db.updateUser(user.id, {
        points: new_points,
        total_recycled: new_recycled,
        total_co2_saved: new_co2,
        current_streak: new_streak,
        last_scan_date: today
      })) || {
        ...user,
        points: new_points,
        total_recycled: new_recycled,
        total_co2_saved: new_co2,
        current_streak: new_streak,
        last_scan_date: today
      };

      if (user.active_event_code && co2_total > 0 && typeof db.incrementCampaignCo2 === 'function') {
        await db.incrementCampaignCo2(user.active_event_code, co2_total);
      }
    } else if (user) {
      updatedUser = user;
    }

    const responsePayload = {
      ok: true,
      success: true,
      logged_count,
      points_earned: pointsAwarded,
      points_awarded: pointsAwarded,
      co2_saved_grams: Number(co2_total.toFixed(1)),
      message: `Logged ${logged_count} compliant items into environmental diversion record.`
    };

    if (updatedUser) {
      responsePayload.new_points = updatedUser.points;
      responsePayload.new_total_points = updatedUser.points;
      responsePayload.citizen_stats = {
        user_id: updatedUser.id,
        username: updatedUser.username,
        points: updatedUser.points,
        total_recycled: updatedUser.total_recycled,
        total_co2_saved: updatedUser.total_co2_saved,
        current_streak: updatedUser.current_streak,
        last_scan_date: updatedUser.last_scan_date
      };
    }

    return new Response(JSON.stringify(responsePayload), {
      status: 200,
      headers: corsHeaders
    });
  } catch (err) {
    console.error('Batch audit item log error:', err);
    return new Response(
      JSON.stringify({
        ok: false,
        success: false,
        error: err.message || 'Failed to log audited items.'
      }),
      { status: 500, headers: corsHeaders }
    );
  }
};

export const config = {
  path: ['/api/log_audit_items', '/.netlify/functions/log_audit_items']
};
