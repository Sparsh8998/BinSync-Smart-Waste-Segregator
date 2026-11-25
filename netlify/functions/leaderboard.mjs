// Netlify Serverless Function for BinSync Community Leaderboard & Event Campaigns
// Handles GET /api/leaderboard and POST /api/join_event

import db from './lib/db.mjs';

const COMMUNITY_HUBS = [
  'Global Network',
  'University Campus',
  'Green Tech Park',
  'Downtown Metro',
  'Eco Neighborhood'
];

const BASELINE_BRANDS = {
  'Patagonia Provisions': { total: 42, clean: 41 },
  'Tetra Pak International': { total: 65, clean: 56 },
  'Coca-Cola Company': { total: 118, clean: 98 },
  'Nestlé Waters / PureLife': { total: 85, clean: 71 },
  'PepsiCo (Frito-Lay)': { total: 92, clean: 32 }
};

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
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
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

  if (!token && req?.url) {
    try {
      const url = new URL(req.url, 'http://localhost');
      token = url.searchParams.get('token') || url.searchParams.get('user_id') || '';
    } catch {}
  }

  if (!token && body && typeof body === 'object') {
    token = body.citizen_token || body.token || body.user_id || body.citizen_id || '';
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
  if (contentType.includes('application/x-www-form-urlencoded') || contentType.includes('multipart/form-data')) {
    try {
      const formData = await req.formData();
      return Object.fromEntries(formData.entries());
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
        const params = new URLSearchParams(text);
        return Object.fromEntries(params.entries());
      }
    } catch {
      return {};
    }
  }
  return {};
}

export function getLevelInfo(rawPoints) {
  const points = Number(rawPoints || 0);
  if (points < 100) {
    return {
      title: 'Seedling',
      next_tier: 100,
      progress_pct: Math.min(100, Math.max(0, Number(((points / 100) * 100).toFixed(1))))
    };
  } else if (points < 300) {
    return {
      title: 'Sprout',
      next_tier: 300,
      progress_pct: Math.min(100, Math.max(0, Number((((points - 100) / 200) * 100).toFixed(1))))
    };
  } else if (points < 1000) {
    return {
      title: 'Forest Guardian',
      next_tier: 1000,
      progress_pct: Math.min(100, Math.max(0, Number((((points - 300) / 700) * 100).toFixed(1))))
    };
  }
  return {
    title: 'Eco Legend',
    next_tier: points,
    progress_pct: 100
  };
}

function buildBrandRankings(scans) {
  const brandDict = {};

  for (const scan of scans) {
    const bName = scan?.brand_name || 'Generic / Unbranded';
    if (!brandDict[bName]) {
      brandDict[bName] = { total: 0, clean: 0 };
    }
    brandDict[bName].total += 1;
    if (scan.category === 'Recyclable' || scan.category === 'Compostable') {
      brandDict[bName].clean += 1;
    }
  }

  for (const [bName, base] of Object.entries(BASELINE_BRANDS)) {
    if (!brandDict[bName]) {
      brandDict[bName] = { total: base.total, clean: base.clean };
    } else {
      brandDict[bName].total += base.total;
      brandDict[bName].clean += base.clean;
    }
  }

  const rankings = Object.entries(brandDict).map(([name, val]) => {
    const tot = val.total;
    const cln = val.clean;
    const rate = Number(((cln / Math.max(1, tot)) * 100).toFixed(1));
    let grade = 'D';
    if (rate >= 90) grade = 'A+';
    else if (rate >= 75) grade = 'A';
    else if (rate >= 60) grade = 'B';
    else if (rate >= 40) grade = 'C';

    return {
      name,
      total_audited: tot,
      clean_stream_rate: rate,
      grade,
      is_circular_leader: rate >= 75
    };
  });

  rankings.sort((a, b) => (b.clean_stream_rate - a.clean_stream_rate) || (b.total_audited - a.total_audited));
  return rankings;
}

function buildCityPulse(scans) {
  const hasScans = Array.isArray(scans) && scans.length > 0;
  const cleanCount = hasScans
    ? scans.filter((s) => s.category === 'Recyclable' || s.category === 'Compostable').length
    : 0;
  const cleanStreamRatio = hasScans
    ? Number(((cleanCount / scans.length) * 100).toFixed(1))
    : 86.4;
  const rawWeightKg = hasScans
    ? Number((scans.reduce((sum, s) => sum + (Number(s.estimated_weight_g) || 15.0), 0) / 1000.0).toFixed(1))
    : 184.2;

  return {
    total_weight_kg: Math.max(152.0, rawWeightKg),
    clean_stream_ratio: cleanStreamRatio,
    total_audits: Math.max(480, hasScans ? scans.length : 0),
    top_wishcycled: 'Multi-layer snack chip pouches & single-use coffee cups'
  };
}

export default async (req, _context) => {
  const corsHeaders = getCorsHeaders(req);

  if (req.method === 'OPTIONS') {
    return new Response(null, { status: 204, headers: corsHeaders });
  }

  try {
    const url = new URL(req.url || 'http://localhost/api/leaderboard', 'http://localhost');
    const pathname = url.pathname.replace(/\/+$/, '') || '/';
    const segments = pathname.split('/').filter(Boolean);
    const lastSegment = segments[segments.length - 1] || '';

    let body = {};
    if (req.method === 'POST') {
      body = await parseRequestBody(req);
    }

    const isJoinEvent =
      pathname.includes('/join_event') ||
      lastSegment === 'join_event' ||
      body.action === 'join_event' ||
      (req.method === 'POST' && Boolean(body.event_code));

    if (isJoinEvent) {
      if (req.method !== 'POST') {
        return new Response(JSON.stringify({ ok: false, error: 'Method Not Allowed' }), {
          status: 405,
          headers: corsHeaders
        });
      }

      const authUser = await getAuthenticatedUser(req, body);
      if (!authUser) {
        return new Response(
          JSON.stringify({ ok: false, error: 'Sign in to join a community campaign.' }),
          { status: 401, headers: corsHeaders }
        );
      }

      const rawCode = body.event_code || url.searchParams.get('event_code') || '';
      const event_code = String(rawCode).trim().toUpperCase();
      if (!event_code) {
        return new Response(
          JSON.stringify({ ok: false, error: 'Event campaign code is required.' }),
          { status: 400, headers: corsHeaders }
        );
      }

      const result = await db.joinCampaign(authUser.id, event_code);
      if (!result || result.error) {
        const status = result?.error === 'Campaign not found' ? 404 : 400;
        const message =
          result?.error === 'Campaign not found'
            ? `Campaign code '${event_code}' not found.`
            : result?.error || 'Could not join campaign.';
        return new Response(JSON.stringify({ ok: false, error: message }), {
          status,
          headers: corsHeaders
        });
      }

      return new Response(
        JSON.stringify({
          ok: true,
          status: 'success',
          message: `Successfully joined ${result.title}!`,
          event_code: result.code,
          event_title: result.title,
          participants_count: result.participants_count,
          current_co2_grams: result.current_co2_grams,
          target_co2_grams: result.target_co2_grams,
          progress_pct: result.progress_pct
        }),
        { status: 200, headers: corsHeaders }
      );
    }

    if (req.method !== 'GET') {
      return new Response(JSON.stringify({ ok: false, error: 'Method Not Allowed' }), {
        status: 405,
        headers: corsHeaders
      });
    }

    const [allUsers, recentScans, activeCampaigns, authUser] = await Promise.all([
      db.listUsers(100),
      db.listRecentScans(200),
      db.getCampaigns(),
      getAuthenticatedUser(req)
    ]);

    const hubLeaderboard = COMMUNITY_HUBS.map((hub) => {
      const hUsers = allUsers.filter((u) => (u.community_hub || 'Downtown Metro') === hub);
      return {
        name: hub,
        member_count: hUsers.length,
        total_points: hUsers.reduce((sum, u) => sum + (Number(u.points) || 0), 0),
        total_co2: Number(hUsers.reduce((sum, u) => sum + (Number(u.total_co2_saved) || 0), 0).toFixed(1))
      };
    });
    hubLeaderboard.sort((a, b) => (b.total_points - a.total_points) || (b.total_co2 - a.total_co2));

    const requestedHub = (url.searchParams.get('hub') || 'all').trim();
    const selected_hub =
      requestedHub !== 'all' && COMMUNITY_HUBS.includes(requestedHub) ? requestedHub : 'all';

    const filteredUsers =
      selected_hub === 'all'
        ? allUsers
        : allUsers.filter((u) => (u.community_hub || 'Downtown Metro') === selected_hub);

    const top_users = filteredUsers
      .map((u) => ({
        id: u.id,
        username: u.username,
        points: Number(u.points || 0),
        total_recycled: Number(u.total_recycled || 0),
        total_co2_saved: Number(u.total_co2_saved || 0),
        current_streak: Number(u.current_streak || 0),
        community_hub: u.community_hub || 'Downtown Metro',
        active_event_code: u.active_event_code || null,
        level_info: getLevelInfo(u.points)
      }))
      .sort((a, b) => (b.points - a.points) || (b.total_co2_saved - a.total_co2_saved));

    const brand_rankings = buildBrandRankings(recentScans);
    const city_pulse = buildCityPulse(recentScans);
    const userPayload = authUser
      ? {
          ...authUser,
          level_info: getLevelInfo(authUser.points)
        }
      : null;

    return new Response(
      JSON.stringify({
        ok: true,
        user: userPayload,
        selected_hub,
        community_hubs: COMMUNITY_HUBS,
        hub_leaderboard: hubLeaderboard,
        top_users,
        brand_rankings,
        city_pulse,
        active_campaigns: activeCampaigns
      }),
      { status: 200, headers: corsHeaders }
    );
  } catch (err) {
    console.error('Serverless leaderboard error:', err);
    return new Response(
      JSON.stringify({ ok: false, error: err.message || 'Internal server error' }),
      { status: 500, headers: corsHeaders }
    );
  }
};

export const config = {
  path: [
    '/api/leaderboard',
    '/api/leaderboard/*',
    '/api/join_event',
    '/.netlify/functions/leaderboard'
  ]
};
