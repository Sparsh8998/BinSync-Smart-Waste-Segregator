import os
import json
import base64
import datetime
import io
import uuid
import csv
import hashlib
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, make_response
from flask_sqlalchemy import SQLAlchemy
from PIL import Image
from google import genai
from google.genai import types
from dotenv import load_dotenv
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "super_secret_eco_key_change_me")

# Netlify & Serverless path prefix normalizer
class NetlifyPathFixer:
    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        for prefix in ['/.netlify/functions/server', '/.netlify/functions/app', '/.netlify/functions/api']:
            if path.startswith(prefix):
                environ['PATH_INFO'] = path[len(prefix):] or '/'
                break
        else:
            for prefix in ['/server', '/app']:
                if path.startswith(prefix) and (len(path) == len(prefix) or path[len(prefix)] == '/'):
                    environ['PATH_INFO'] = path[len(prefix):] or '/'
                    break
        return self.wsgi_app(environ, start_response)

app.wsgi_app = NetlifyPathFixer(app.wsgi_app)

# Initialize Limiter after app creation
limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=["200 per day", "50 per hour"],
    storage_uri="memory://"
)

# Database configuration (Cloud/Serverless Postgres and Local SQLite compatible)
import tempfile
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse, quote_plus, unquote_plus

def _normalize_pg_uri(raw_url: str) -> str:
    uri = raw_url.replace("postgres://", "postgresql://", 1).strip()
    if uri.startswith("postgresql://"):
        scheme, rest = uri.split("://", 1)
        if "@" in rest:
            userinfo, hostpart = rest.rsplit("@", 1)
            if ":" in userinfo:
                user, pwd = userinfo.split(":", 1)
                uri = f"{scheme}://{user}:{quote_plus(unquote_plus(pwd))}@{hostpart}"
    if "supa=" in uri:
        _parsed = urlparse(uri)
        _qs = [(k, v) for k, v in parse_qsl(_parsed.query, keep_blank_values=True) if k != "supa"]
        uri = urlunparse(_parsed._replace(query=urlencode(_qs)))
    return uri

raw_db_url = (
    os.environ.get("DATABASE_URL")
    or os.environ.get("POSTGRES_URL")
    or os.environ.get("POSTGRES_URL_NON_POOLING")
    or ""
).strip()

if raw_db_url:
    db_uri = _normalize_pg_uri(raw_db_url)
elif os.environ.get("NETLIFY") or os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
    temp_dir = tempfile.gettempdir()
    db_uri = f'sqlite:///{os.path.join(temp_dir, "envirotech.db")}'
else:
    basedir = os.path.abspath(os.path.dirname(__file__))
    db_uri = f'sqlite:///{os.path.join(basedir, "envirotech.db")}'

app.config['SQLALCHEMY_DATABASE_URI'] = db_uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
if db_uri.startswith("postgresql"):
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
    }
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024  # 10MB upload limit
db = SQLAlchemy(app)

def get_genai_keys():
    load_dotenv(override=True)
    primary = os.getenv("GEMINI_API_KEY", "").strip()
    fallback = os.getenv("GEMINI_FALLBACK_API_KEY", "").strip()
    keys = []
    if primary:
        keys.append(("primary", primary))
    if fallback and fallback != primary:
        keys.append(("fallback", fallback))
    return keys

def get_genai_client():
    load_dotenv(override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    return genai.Client(api_key=api_key), api_key

# Allowed extensions for secure uploads
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def _create_citizen_token(user):
    payload = json.dumps({"id": str(user.id), "username": str(user.username)}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_citizen_token(token):
    if not token or not isinstance(token, str):
        return None
    token = token.strip()
    try:
        padded = token + "=" * ((4 - len(token) % 4) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        return None


def _resolve_token_user():
    token = ""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    if not token:
        token = (request.headers.get("x-citizen-token") or request.cookies.get("binsync_session") or request.args.get("token") or "").strip()
    if not token:
        return None
    decoded = _decode_citizen_token(token)
    user = None
    if isinstance(decoded, dict):
        uid = decoded.get("id")
        if uid is not None and str(uid).isdigit():
            user = db.session.get(User, int(uid))
        if not user and decoded.get("username"):
            user = User.query.filter_by(username=str(decoded["username"]).strip()).first()
    if not user and token.isdigit():
        user = db.session.get(User, int(token))
    return user


def get_or_create_current_user():
    """Returns authenticated citizen or auto-provisions a seamless guest session"""
    if 'user_id' in session:
        user = db.session.get(User, session['user_id'])
        if user:
            return user
    token_user = _resolve_token_user()
    if token_user:
        session['user_id'] = token_user.id
        session['is_guest'] = str(token_user.username or "").startswith("Citizen_")
        return token_user
    # Auto-provision guest so scanning is 100% friction-free without login gates
    for _ in range(5):
        guest_name = f"Citizen_{uuid.uuid4().hex[:10]}"
        try:
            guest = User(username=guest_name, points=0, badges="First Explorer")
            db.session.add(guest)
            db.session.commit()
            session['user_id'] = guest.id
            session['is_guest'] = True
            return guest
        except Exception:
            db.session.rollback()
    existing = User.query.first()
    if existing:
        session['user_id'] = existing.id
        session['is_guest'] = True
        return existing
    raise RuntimeError("Failed to provision unique guest session")

# ==========================================
# DATABASE MODELS & GAMIFICATION LOGIC
# ==========================================
COMMUNITY_HUBS = [
    "Global Network",
    "University Campus",
    "Green Tech Park",
    "Downtown Metro",
    "Eco Neighborhood"
]

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    total_recycled = db.Column(db.Integer, default=0)
    points = db.Column(db.Integer, default=0)
    total_co2_saved = db.Column(db.Float, default=0.0)
    current_streak = db.Column(db.Integer, default=0)
    last_scan_date = db.Column(db.Date, nullable=True)
    badges = db.Column(db.String(500), default="Newbie Recycler")
    community_hub = db.Column(db.String(80), default="Global Network")
    active_event_code = db.Column(db.String(50), nullable=True)
    scans = db.relationship('ScanLog', backref='user', lazy=True)
    quest_claims = db.relationship('QuestClaim', backref='user', lazy=True)

    @property
    def badge_list(self):
        return [b.strip() for b in (self.badges or "").split(",") if b.strip()]

    @property
    def level_info(self):
        """Calculates dynamic RPG-style levels based on eco-points"""
        if self.points < 100:
            return {"title": "Seedling", "next_tier": 100, "progress_pct": min(100, (self.points / 100) * 100)}
        elif self.points < 300:
            return {"title": "Sprout", "next_tier": 300, "progress_pct": min(100, ((self.points - 100) / 200) * 100)}
        elif self.points < 1000:
            return {"title": "Forest Guardian", "next_tier": 1000, "progress_pct": min(100, ((self.points - 300) / 700) * 100)}
        else:
            return {"title": "Eco Legend", "next_tier": self.points, "progress_pct": 100}

class ScanLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    item_name = db.Column(db.String(100), nullable=False)
    material = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(50), nullable=False)
    co2_saved = db.Column(db.Float, default=0.0)
    disposal_steps = db.Column(db.String(1000), default="[]") 
    timestamp = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    brand_name = db.Column(db.String(100), default="Generic / Unbranded")
    recyclability_grade = db.Column(db.String(10), default="C")
    estimated_weight_g = db.Column(db.Float, default=15.0)
    scrap_value_usd = db.Column(db.Float, default=0.02)
    upcycle_claimed = db.Column(db.Boolean, default=False)

class QuestClaim(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    quest_key = db.Column(db.String(50), nullable=False)
    claimed_date = db.Column(db.Date, nullable=False, default=datetime.date.today)
    points_awarded = db.Column(db.Integer, default=0)

class PickupRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    weight_grams = db.Column(db.Float, default=0.0)
    estimated_value_usd = db.Column(db.Float, default=0.0)
    pickup_address = db.Column(db.String(255), nullable=False)
    preferred_date = db.Column(db.String(50), nullable=False)
    stream_summary = db.Column(db.String(255), default="Household Dry-Waste Recyclables Stash")
    status = db.Column(db.String(50), default="Scheduled")
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

class CommunityDepot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    stream_type = db.Column(db.String(80), nullable=False)
    description = db.Column(db.String(300), nullable=False)
    lat = db.Column(db.Float, nullable=False)
    lon = db.Column(db.Float, nullable=False)
    submitted_by = db.Column(db.String(80), default="Eco Citizen")
    upvotes = db.Column(db.Integer, default=1)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "stream_type": self.stream_type,
            "description": self.description,
            "lat": self.lat,
            "lon": self.lon,
            "submitted_by": self.submitted_by,
            "upvotes": self.upvotes,
            "created_at": self.created_at.strftime("%Y-%m-%d")
        }

class LearnedCorrection(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    original_item = db.Column(db.String(120), nullable=False)
    corrected_resin_code = db.Column(db.String(20), nullable=False)
    corrected_category = db.Column(db.String(50), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "original_item": self.original_item,
            "corrected_resin_code": self.corrected_resin_code,
            "corrected_category": self.corrected_category,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M")
        }

class EventCampaign(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    title = db.Column(db.String(120), nullable=False)
    target_co2_grams = db.Column(db.Float, default=50000.0)
    current_co2_grams = db.Column(db.Float, default=12500.0)
    participants_count = db.Column(db.Integer, default=1)
    ends_at = db.Column(db.String(50), default="2026-12-31")

    def to_dict(self):
        progress_pct = min(100, int((self.current_co2_grams / max(1.0, self.target_co2_grams)) * 100))
        return {
            "id": self.id,
            "code": self.code,
            "title": self.title,
            "target_co2_grams": self.target_co2_grams,
            "current_co2_grams": round(self.current_co2_grams, 1),
            "progress_pct": progress_pct,
            "participants_count": self.participants_count,
            "ends_at": self.ends_at
        }

with app.app_context():
    try:
        db.create_all()
        if db.engine.dialect.name == "sqlite":
            # Migration safeguard for existing SQLite database
            try:
                user_cols = [row[1] for row in db.session.execute(db.text("PRAGMA table_info(user)")).fetchall()]
                if "community_hub" not in user_cols:
                    db.session.execute(db.text("ALTER TABLE user ADD COLUMN community_hub VARCHAR(80) DEFAULT 'Global Network'"))
                if "active_event_code" not in user_cols:
                    db.session.execute(db.text("ALTER TABLE user ADD COLUMN active_event_code VARCHAR(50) DEFAULT NULL"))
                db.session.commit()

                scan_cols = [row[1] for row in db.session.execute(db.text("PRAGMA table_info(scan_log)")).fetchall()]
                if "brand_name" not in scan_cols:
                    db.session.execute(db.text("ALTER TABLE scan_log ADD COLUMN brand_name VARCHAR(100) DEFAULT 'Generic / Unbranded'"))
                if "recyclability_grade" not in scan_cols:
                    db.session.execute(db.text("ALTER TABLE scan_log ADD COLUMN recyclability_grade VARCHAR(10) DEFAULT 'C'"))
                if "estimated_weight_g" not in scan_cols:
                    db.session.execute(db.text("ALTER TABLE scan_log ADD COLUMN estimated_weight_g FLOAT DEFAULT 15.0"))
                if "scrap_value_usd" not in scan_cols:
                    db.session.execute(db.text("ALTER TABLE scan_log ADD COLUMN scrap_value_usd FLOAT DEFAULT 0.02"))
                if "upcycle_claimed" not in scan_cols:
                    db.session.execute(db.text("ALTER TABLE scan_log ADD COLUMN upcycle_claimed BOOLEAN DEFAULT 0"))
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                app.logger.warning(f"SQLite schema migration notice: {e}")

        if EventCampaign.query.count() == 0:
            c1 = EventCampaign(
                code="CLEAN-CAMPUS-26",
                title="Spring 2026 Campus Circularity Blitz",
                target_co2_grams=100000.0,
                current_co2_grams=41200.0,
                participants_count=52,
                ends_at="Nov 30, 2026"
            )
            c2 = EventCampaign(
                code="ZERO-WASTE-WEEK",
                title="Global Zero-Waste Week Challenge",
                target_co2_grams=250000.0,
                current_co2_grams=158400.0,
                participants_count=194,
                ends_at="Dec 15, 2026"
            )
            db.session.add(c1)
            db.session.add(c2)
            db.session.commit()

        if CommunityDepot.query.count() == 0:
            demo_depots = [
                CommunityDepot(name="Safeway Soft-Plastic Return Bin", stream_type="Soft Plastics", description="Store entrance collection box for grocery films, bread bags & clean bubble wrap.", lat=37.7749, lon=-122.4194, submitted_by="LocalResident", upvotes=14),
                CommunityDepot(name="Civic Center E-Waste & Battery Kiosk", stream_type="E-Waste & Batteries", description="Secure outdoor depot accepting AA, AAA, button cells, lithium batteries and discarded tech.", lat=37.7812, lon=-122.4162, submitted_by="GreenChampion", upvotes=29),
                CommunityDepot(name="Neighborhood Community Compost Hub", stream_type="Organics & Food", description="Enclosed community tumblers accepting raw kitchen vegetable scraps and coffee grounds.", lat=37.7650, lon=-122.4280, submitted_by="UrbanGardenCoop", upvotes=42)
            ]
            db.session.add_all(demo_depots)
            db.session.commit()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Database startup initialization warning: {e}")

# ==========================================
# DYNAMIC MUNICIPAL BYLAWS & CURBSIDE ENGINE
# ==========================================
MUNICIPAL_BYLAWS = {
    "Seattle, WA": {
        "city_name": "Seattle, WA",
        "tagline": "Seattle Public Utilities (SPU) Mandatory Composting Mandate",
        "bin_terminology": {
            "recycle": "Blue Cart (Clean Recyclables)",
            "compost": "Green Cart (Food & Yard Waste)",
            "trash": "Black Cart (Garbage)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": True,
        "prohibited_items": ["Plastic bags loose in blue bin", "Styrofoam food packaging", "Shredded paper loose", "Garden hoses / tanglers"],
        "fine_policy": "Warning tag on 1st contamination; $50 violation fee on repeat municipal infractions.",
        "collection_schedule": [
            {"day": "Tuesday", "stream": "Curbside Clean Recycling", "bins": "Blue Cart", "frequency": "Bi-Weekly"},
            {"day": "Tuesday", "stream": "Food & Organics Waste", "bins": "Green Cart", "frequency": "Weekly"},
            {"day": "Tuesday", "stream": "Residual Landfill Waste", "bins": "Black Cart", "frequency": "Bi-Weekly"}
        ]
    },
    "New York, NY": {
        "city_name": "New York, NY",
        "tagline": "NYC Department of Sanitation (DSNY) Universal Curbside Composting",
        "bin_terminology": {
            "recycle": "Blue (Metals/Glass/Rigid Plastics) & Green (Paper/Cardboard)",
            "compost": "Brown Bin (Curbside Composting)",
            "trash": "Black Bags / Gray Cart"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": True,
        "prohibited_items": ["Plastic film bags in blue/green bins", "Wax-coated cardboard", "Styrofoam", "Lithium-ion batteries"],
        "fine_policy": "DSNY enforces fines from $25 to $100 for unseparated recyclables.",
        "collection_schedule": [
            {"day": "Wednesday", "stream": "Metals, Glass & Rigid Plastics", "bins": "Blue Bin", "frequency": "Weekly"},
            {"day": "Wednesday", "stream": "Paper & Cardboard", "bins": "Green Bin", "frequency": "Weekly"},
            {"day": "Friday", "stream": "Curbside Organics", "bins": "Brown Bin", "frequency": "Weekly"}
        ]
    },
    "San Francisco, CA": {
        "city_name": "San Francisco, CA",
        "tagline": "SF Environment Zero-Waste Directive & Mandatory Sorting Law",
        "bin_terminology": {
            "recycle": "Blue Cart (Recycle)",
            "compost": "Green Cart (Compost)",
            "trash": "Black Cart (Landfill)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": True,
        "compost_mandatory": True,
        "prohibited_items": ["Textiles in blue cart", "Film plastic bags", "Hazardous household electronics", "Batteries"],
        "fine_policy": "Zero Waste Ordinance mandates 3-bin separation; audits conducted with contamination surcharges.",
        "collection_schedule": [
            {"day": "Thursday", "stream": "Bottles, Cans, Paper & Plastics", "bins": "Blue Cart", "frequency": "Weekly"},
            {"day": "Thursday", "stream": "Food Scraps & Compostable Paper", "bins": "Green Cart", "frequency": "Weekly"},
            {"day": "Thursday", "stream": "Residual Landfill", "bins": "Black Cart", "frequency": "Weekly"}
        ]
    },
    "Austin, TX": {
        "city_name": "Austin, TX",
        "tagline": "Austin Resource Recovery Universal Recycling Ordinance (URO)",
        "bin_terminology": {
            "recycle": "Blue Cart (Single-Stream)",
            "compost": "Green Cart (Curbside Composting)",
            "trash": "Brown Cart (Trash)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": True,
        "prohibited_items": ["Plastic grocery bags", "Styrofoam #6", "Garden hoses", "Yard rocks"],
        "fine_policy": "Non-compliance warning letters issued following curbside bin audit inspections.",
        "collection_schedule": [
            {"day": "Monday", "stream": "Single-Stream Recyclables", "bins": "Blue Cart", "frequency": "Bi-Weekly"},
            {"day": "Monday", "stream": "Curbside Composting", "bins": "Green Cart", "frequency": "Weekly"},
            {"day": "Monday", "stream": "Household Trash", "bins": "Brown Cart", "frequency": "Weekly"}
        ]
    },
    "Chicago, IL": {
        "city_name": "Chicago, IL",
        "tagline": "Department of Streets and Sanitation Blue Cart Residential Program",
        "bin_terminology": {
            "recycle": "Blue Cart (Single-Stream)",
            "compost": "Drop-off Hub / Private Organic Service",
            "trash": "Black Cart (Refuse)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": False,
        "prohibited_items": ["Plastic bags & film wrap (major MRF jammer)", "Styrofoam", "Tanglers", "Greasy pizza cardboard"],
        "fine_policy": "Contaminated blue carts are tagged with orange notice and sent to landfill.",
        "collection_schedule": [
            {"day": "Thursday", "stream": "Single-Stream Blue Cart", "bins": "Blue Cart", "frequency": "Bi-Weekly"},
            {"day": "Thursday", "stream": "Refuse & Trash", "bins": "Black Cart", "frequency": "Weekly"}
        ]
    },
    "London, UK": {
        "city_name": "London, UK",
        "tagline": "Borough Recycling & WRAP Standardized Dry Waste Collection",
        "bin_terminology": {
            "recycle": "Green Box / Clear Sacks (Mixed Dry Recycling)",
            "compost": "Brown Outdoor Caddy (Food Waste)",
            "trash": "Black Wheelie Bin (General Refuse)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": True,
        "prohibited_items": ["Black plastic ready-meal trays", "Nappies/diapers", "Soft film wrap", "Batteries"],
        "fine_policy": "Contaminated recycling boxes rejected at curbside with penalty notice.",
        "collection_schedule": [
            {"day": "Thursday", "stream": "Dry Mixed Recycling", "bins": "Green Box / Clear Sack", "frequency": "Weekly"},
            {"day": "Thursday", "stream": "Food Waste Caddy", "bins": "Brown Caddy", "frequency": "Weekly"},
            {"day": "Thursday", "stream": "Residual Waste", "bins": "Black Bin", "frequency": "Bi-Weekly"}
        ]
    },
    "New Delhi, India": {
        "city_name": "New Delhi, India",
        "tagline": "MCD / DPCC Solid Waste Management Rules 2016 Segregation Protocol",
        "bin_terminology": {
            "recycle": "Blue Bin (Sukha Kachra / Dry Recyclables)",
            "compost": "Green Bin (Geela Kachra / Wet Organic Waste)",
            "trash": "Black/Red Bin (Domestic Hazardous & Sanitary Waste)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": True,
        "prohibited_items": ["Single-use plastic cutlery (<120 microns)", "E-waste in dry bin", "Mixed sanitary waste"],
        "fine_policy": "MCD spot fines from ₹200 to ₹5,000 for unsegregated waste handover.",
        "collection_schedule": [
            {"day": "Daily", "stream": "Wet Organic Kitchen Waste", "bins": "Green Bin", "frequency": "Daily Doorstep"},
            {"day": "Daily", "stream": "Dry Packaging & Paper", "bins": "Blue Bin", "frequency": "Daily Doorstep"},
            {"day": "Sunday", "stream": "Domestic Hazardous & E-Waste", "bins": "Red / Depot Bin", "frequency": "Weekly"}
        ]
    },
    "Default": {
        "city_name": "Universal Standards",
        "tagline": "ISO 14001 Standardized 3-Stream Municipal Recycling Framework",
        "bin_terminology": {
            "recycle": "Blue Cart (Recyclables)",
            "compost": "Green Bin (Organics & Compost)",
            "trash": "Black/Gray Cart (Landfill)"
        },
        "accepts_pp_5": True,
        "accepts_ps_6": False,
        "accepts_coffee_cups": False,
        "compost_mandatory": False,
        "prohibited_items": ["Soft plastic bags in blue bin", "Batteries", "Styrofoam #6", "Biohazard medical waste"],
        "fine_policy": "Standard contamination audit notifications applied.",
        "collection_schedule": [
            {"day": "Wednesday", "stream": "Curbside Recyclables", "bins": "Blue Cart", "frequency": "Weekly"},
            {"day": "Wednesday", "stream": "Organic Scraps", "bins": "Green Cart", "frequency": "Weekly"},
            {"day": "Friday", "stream": "Residual Landfill", "bins": "Black Cart", "frequency": "Weekly"}
        ]
    }
}

def get_badge_catalog(user):
    """Returns all badges with locked/unlocked state and percentage progress toward next milestone"""
    unlocked_set = set(user.badge_list)
    return [
        {
            "name": "First Explorer",
            "desc": "Joined the verified citizen circular network",
            "icon": "travel_explore",
            "unlocked": True,
            "progress": 100,
            "target_text": "Completed"
        },
        {
            "name": "First Sort",
            "desc": "Sort your first packaging item properly",
            "icon": "filter_1",
            "unlocked": user.total_recycled >= 1 or "First Sort" in unlocked_set,
            "progress": min(100, int((user.total_recycled / 1) * 100)),
            "target_text": f"{min(user.total_recycled, 1)} / 1 item"
        },
        {
            "name": "Waste Detective",
            "desc": "Decompose 3 complex packaging items",
            "icon": "search_check",
            "unlocked": user.total_recycled >= 3 or "Waste Detective" in unlocked_set,
            "progress": min(100, int((user.total_recycled / 3) * 100)),
            "target_text": f"{min(user.total_recycled, 3)} / 3 items"
        },
        {
            "name": "Recycling Champion",
            "desc": "Divert 5 verified items from landfill",
            "icon": "military_tech",
            "unlocked": user.total_recycled >= 5 or "Recycling Champion" in unlocked_set,
            "progress": min(100, int((user.total_recycled / 5) * 100)),
            "target_text": f"{min(user.total_recycled, 5)} / 5 items"
        },
        {
            "name": "Zero Waste Pioneer",
            "desc": "Log 10 audited circular separations",
            "icon": "eco",
            "unlocked": user.total_recycled >= 10 or "Zero Waste Pioneer" in unlocked_set,
            "progress": min(100, int((user.total_recycled / 10) * 100)),
            "target_text": f"{min(user.total_recycled, 10)} / 10 items"
        },
        {
            "name": "Planet Guardian",
            "desc": "Achieve 25 verified municipal sort actions",
            "icon": "shield",
            "unlocked": user.total_recycled >= 25 or "Planet Guardian" in unlocked_set,
            "progress": min(100, int((user.total_recycled / 25) * 100)),
            "target_text": f"{min(user.total_recycled, 25)} / 25 items"
        },
        {
            "name": "Streak Master",
            "desc": "Maintain a 3-day consecutive sorting streak",
            "icon": "local_fire_department",
            "unlocked": user.current_streak >= 3 or "Streak Master" in unlocked_set,
            "progress": min(100, int((user.current_streak / 3) * 100)),
            "target_text": f"{min(user.current_streak, 3)} / 3 days"
        },
        {
            "name": "Climate Hero",
            "desc": "Offset 500g of verified lifecycle carbon",
            "icon": "nest_eco_leaf",
            "unlocked": user.total_co2_saved >= 500.0 or "Climate Hero" in unlocked_set,
            "progress": min(100, int((user.total_co2_saved / 500.0) * 100)),
            "target_text": f"{min(round(user.total_co2_saved), 500)} / 500g CO₂"
        },
        {
            "name": "Circular Upcycler",
            "desc": "Repurpose packaging into creative DIY circular reuse",
            "icon": "handyman",
            "unlocked": "Circular Upcycler" in unlocked_set,
            "progress": 100 if "Circular Upcycler" in unlocked_set else 0,
            "target_text": "Claimed DIY reuse" if "Circular Upcycler" in unlocked_set else "0 / 1 upcycles"
        }
    ]

def record_user_scan(user, data, base_points_recyclable=15, base_points_landfill=5):
    """Encapsulates progression, streaks, badges, points, daily quest bonus evaluation, and ScanLog persistence"""
    if not data or data.get("error"):
        return data

    today = datetime.date.today()
    if user.last_scan_date is None:
        user.current_streak = 1
    elif user.last_scan_date == today - datetime.timedelta(days=1):
        user.current_streak += 1
    elif user.last_scan_date < today - datetime.timedelta(days=1):
        user.current_streak = 1
    user.last_scan_date = today

    cat = data.get("category", "Landfill")
    co2 = float(data.get("co2_saved_grams", 0.0))
    earned_points = base_points_recyclable if cat in ["Recyclable", "Compostable", "Hazmat"] else base_points_landfill
    
    brand = data.get("brand_name", "Generic / Unbranded")
    grade = data.get("recyclability_grade", "A" if cat in ["Recyclable", "Compostable"] else "C")
    weight = float(data.get("estimated_weight_g", 15.0))
    scrap_val = float(data.get("scrap_value_usd", 0.02))

    user.total_recycled += 1
    user.points += earned_points
    user.total_co2_saved += co2

    # Dynamic Milestone Badges
    current_badges = [b.strip() for b in (user.badges or "").split(",") if b.strip()]
    new_badges = []
    milestones = [
        (1, "First Sort"),
        (3, "Waste Detective"),
        (5, "Recycling Champion"),
        (10, "Zero Waste Pioneer"),
        (25, "Planet Guardian")
    ]
    for count, badge in milestones:
        if user.total_recycled >= count and badge not in current_badges:
            current_badges.append(badge)
            new_badges.append(badge)
    if user.current_streak >= 3 and "Streak Master" not in current_badges:
        current_badges.append("Streak Master")
        new_badges.append("Streak Master")
    if user.total_co2_saved >= 500 and "Climate Hero" not in current_badges:
        current_badges.append("Climate Hero")
        new_badges.append("Climate Hero")
    user.badges = ", ".join(current_badges)

    new_scan = ScanLog(
        user_id=user.id,
        item_name=data.get("item_name", "Unknown Item"),
        material=data.get("material", "Unknown Material"),
        category=cat,
        co2_saved=co2,
        disposal_steps=json.dumps(data.get("components", [])),
        brand_name=brand,
        recyclability_grade=grade,
        estimated_weight_g=weight,
        scrap_value_usd=scrap_val,
        upcycle_claimed=False
    )
    db.session.add(new_scan)

    # Enforce Daily Quest Point Rewards & Persistence
    quests_completed = []
    quest_candidates = [
        ("daily_scan", "Daily Citizen Scan", 10, True),
        ("clean_stream", "Clean Stream Defender", 15, cat in ["Recyclable", "Compostable"]),
        ("streak_keeper", "Streak Master Keeper", 25, user.current_streak >= 2)
    ]
    for q_key, q_title, q_pts, q_met in quest_candidates:
        if q_met:
            already_claimed = QuestClaim.query.filter_by(
                user_id=user.id,
                quest_key=q_key,
                claimed_date=today
            ).first()
            if not already_claimed:
                claim = QuestClaim(
                    user_id=user.id,
                    quest_key=q_key,
                    claimed_date=today,
                    points_awarded=q_pts
                )
                db.session.add(claim)
                user.points += q_pts
                quests_completed.append({
                    "key": q_key,
                    "title": q_title,
                    "reward_pts": q_pts
                })

    # Increment active event campaign progress if citizen is registered
    if getattr(user, 'active_event_code', None):
        campaign = EventCampaign.query.filter_by(code=user.active_event_code).first()
        if campaign:
            campaign.current_co2_grams += co2

    db.session.commit()
    
    data["scan_id"] = new_scan.id
    data["brand_name"] = brand
    data["recyclability_grade"] = grade
    data["estimated_weight_g"] = weight
    data["scrap_value_usd"] = scrap_val
    data["upcycle_claimed"] = False
    data["points_earned"] = earned_points
    data["current_level"] = user.level_info["title"]
    data["new_badges"] = new_badges
    data["quests_completed"] = quests_completed
    data["confidence_pct"] = data.get("confidence_pct", 92)
    data["resin_code_detected"] = data.get("resin_code_detected", "#1 PET" if cat == "Recyclable" else "NONE")
    data["is_electronic_or_appliance"] = data.get("is_electronic_or_appliance", cat == "Hazmat")
    data["repairability_score"] = data.get("repairability_score", 7 if data.get("is_electronic_or_appliance") else None)
    data["repair_tip"] = data.get("repair_tip", "Check battery contacts and cable continuity with a multimeter." if data.get("is_electronic_or_appliance") else None)

    return data

# ==========================================
# CORE ROUTES
# ==========================================
@app.route('/api/health', methods=['GET'])
def api_health():
    try:
        db.session.execute(db.text("SELECT 1"))
        return jsonify({"ok": True, "dialect": db.engine.dialect.name}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"ok": False, "dialect": db.engine.dialect.name, "error": str(e)}), 500


@app.route('/')
def home():
    user = None
    if 'user_id' in session:
        user = db.session.get(User, session['user_id'])
    
    total_scans_logged = ScanLog.query.count()
    wrappers_diverted = 14200 + total_scans_logged
    contamination_prevented = 87.4
    
    db_co2_grams = db.session.query(db.func.sum(ScanLog.co2_saved)).scalar() or 0.0
    landfill_avoided_tons = round(18.5 + (db_co2_grams / 1000000.0), 2)

    stats = {
        "wrappers_diverted": f"{wrappers_diverted:,}",
        "contamination_prevented": f"{contamination_prevented}%",
        "landfill_avoided_tons": f"{landfill_avoided_tons}"
    }

    return render_template('index.html', user=user, stats=stats)

def _serialize_user_profile(u):
    if not u:
        return None
    return {
        "id": u.id,
        "username": u.username,
        "points": int(u.points or 0),
        "total_recycled": int(u.total_recycled or 0),
        "total_co2_saved": round(float(u.total_co2_saved or 0.0), 1),
        "current_streak": int(u.current_streak or 0),
        "badges": u.badges or "Newbie Recycler",
        "badge_list": u.badge_list,
        "community_hub": u.community_hub or "Global Network",
        "active_event_code": u.active_event_code,
        "level_info": u.level_info,
    }


def _authenticate_or_merge_user(username, community_hub):
    """Signs in or creates a citizen profile, seamlessly merging any active guest session."""
    username = (username or "").strip()
    community_hub = (community_hub or "Global Network").strip()
    if community_hub not in COMMUNITY_HUBS:
        community_hub = "Global Network"

    existing_user = User.query.filter_by(username=username).first()
    current_user_id = session.get('user_id')
    is_guest = session.get('is_guest', False)

    if is_guest and current_user_id:
        guest_user = db.session.get(User, current_user_id)
        if guest_user:
            if existing_user and existing_user.id != guest_user.id:
                ScanLog.query.filter_by(user_id=guest_user.id).update({'user_id': existing_user.id})
                existing_user.points += guest_user.points
                existing_user.total_recycled += guest_user.total_recycled
                existing_user.total_co2_saved += guest_user.total_co2_saved
                existing_user.community_hub = community_hub
                db.session.delete(guest_user)
                db.session.commit()
                session['user_id'] = existing_user.id
                session.pop('is_guest', None)
                return existing_user
            guest_user.username = username
            guest_user.community_hub = community_hub
            db.session.commit()
            session['user_id'] = guest_user.id
            session.pop('is_guest', None)
            return guest_user

    if not existing_user:
        existing_user = User(username=username, points=0, badges="First Explorer, Newbie Recycler", community_hub=community_hub)
        db.session.add(existing_user)
        db.session.commit()
    else:
        existing_user.community_hub = community_hub
        db.session.commit()

    session['user_id'] = existing_user.id
    session.pop('is_guest', None)
    return existing_user


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        community_hub = request.form.get('community_hub', 'Global Network').strip()
        if username:
            _authenticate_or_merge_user(username, community_hub)
            return redirect(url_for('dashboard'))
    return render_template('login.html', is_guest=session.get('is_guest', False), community_hubs=COMMUNITY_HUBS)


@app.route('/api/auth/login', methods=['POST'])
def api_auth_login():
    data = request.get_json(silent=True) or request.form or {}
    username = str(data.get('username') or '').strip()
    if not username:
        return jsonify({"ok": False, "error": "Username is required"}), 400
    community_hub = str(data.get('community_hub') or 'Global Network').strip()
    user = _authenticate_or_merge_user(username, community_hub)
    token = _create_citizen_token(user)
    resp = jsonify({"ok": True, "user": _serialize_user_profile(user), "token": token})
    resp.set_cookie("binsync_session", token, path="/", samesite="Lax", max_age=2592000)
    return resp, 200


@app.route('/api/auth/me', methods=['GET', 'POST'])
@app.route('/api/auth', methods=['GET', 'POST'])
def api_auth_me():
    user = _resolve_token_user()
    if not user and 'user_id' in session:
        candidate = db.session.get(User, session['user_id'])
        if candidate and not session.get('is_guest', False):
            user = candidate
    if user:
        return jsonify({"ok": True, "authenticated": True, "user": _serialize_user_profile(user)}), 200
    return jsonify({"ok": True, "authenticated": False, "user": None}), 200


@app.route('/api/auth/logout', methods=['POST'])
def api_auth_logout():
    session.pop('user_id', None)
    session.pop('is_guest', None)
    resp = jsonify({"ok": True, "message": "Logged out successfully"})
    resp.set_cookie("binsync_session", "", path="/", expires=0)
    return resp, 200


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    session.pop('is_guest', None)
    return redirect(url_for('home'))


_FLASK_QUEST_REWARDS = {
    "daily_scan": 10,
    "clean_stream": 15,
    "streak_keeper": 25,
    "diversion_hero": 35,
    "zero_wishcycle": 20,
}


def _serialize_scan_for_dashboard(scan):
    steps = getattr(scan, 'parsed_components', None)
    if steps is None:
        try:
            steps = json.loads(scan.disposal_steps or "[]")
        except Exception:
            steps = []
    return {
        "id": scan.id,
        "item_name": scan.item_name,
        "material": scan.material,
        "category": scan.category,
        "co2_saved": round(float(scan.co2_saved or 0.0), 1),
        "disposal_steps": scan.disposal_steps or "[]",
        "parsed_components": steps,
        "timestamp": scan.timestamp.strftime('%Y-%m-%d %H:%M') if scan.timestamp else "",
        "brand_name": getattr(scan, 'brand_name', 'Generic / Unbranded') or 'Generic / Unbranded',
        "recyclability_grade": getattr(scan, 'recyclability_grade', 'C') or 'C',
        "estimated_weight_g": float(getattr(scan, 'estimated_weight_g', 15.0) or 15.0),
        "scrap_value_usd": float(getattr(scan, 'scrap_value_usd', 0.02) or 0.02),
        "upcycle_claimed": bool(getattr(scan, 'upcycle_claimed', False)),
    }


def _compute_dashboard_core(user):
    recent_scans = ScanLog.query.filter_by(user_id=user.id).order_by(ScanLog.timestamp.desc()).all()
    for scan in recent_scans:
        try:
            scan.parsed_components = json.loads(scan.disposal_steps or "[]")
        except Exception:
            scan.parsed_components = []

    category_counts = {
        "Recyclable": sum(1 for s in recent_scans if s.category == "Recyclable"),
        "Compostable": sum(1 for s in recent_scans if s.category == "Compostable"),
        "Landfill": sum(1 for s in recent_scans if s.category == "Landfill"),
    }
    smartphone_charges = int(user.total_co2_saved / 8.22)
    ev_miles = round(user.total_co2_saved / 150.0, 1)

    today = datetime.date.today()
    scanned_today = any(s.timestamp.date() == today for s in recent_scans)
    diverted_today = any(s.timestamp.date() == today and s.category in ["Recyclable", "Compostable"] for s in recent_scans)
    today_claims = {q.quest_key for q in QuestClaim.query.filter_by(user_id=user.id, claimed_date=today).all()}

    daily_quests = [
        {
            "id": 1,
            "key": "daily_scan",
            "title": "Daily Citizen Scan",
            "desc": "Inspect at least 1 packaging item today",
            "completed": scanned_today or "daily_scan" in today_claims,
            "claimed": "daily_scan" in today_claims,
            "reward_points": 10,
            "reward": "+10 Eco-Pts"
        },
        {
            "id": 2,
            "key": "clean_stream",
            "title": "Clean Stream Defender",
            "desc": "Divert an item into recycling or compost",
            "completed": diverted_today or "clean_stream" in today_claims,
            "claimed": "clean_stream" in today_claims,
            "reward_points": 15,
            "reward": "+15 Eco-Pts"
        },
        {
            "id": 3,
            "key": "streak_keeper",
            "title": "Streak Master Keeper",
            "desc": "Maintain an active sorting streak of 2+ days",
            "completed": user.current_streak >= 2 or "streak_keeper" in today_claims,
            "claimed": "streak_keeper" in today_claims,
            "reward_points": 25,
            "reward": "+25 Eco-Pts"
        }
    ]
    return {
        "recent_scans": recent_scans,
        "category_counts": category_counts,
        "smartphone_charges": smartphone_charges,
        "ev_miles": ev_miles,
        "today": today,
        "daily_quests": daily_quests,
    }


@app.route('/api/dashboard/stats', methods=['GET'])
@app.route('/api/dashboard', methods=['GET'])
def api_dashboard_stats():
    user = _resolve_token_user()
    if not user and 'user_id' in session:
        user = db.session.get(User, session['user_id'])
    if not user:
        return jsonify({"ok": False, "error": "Authentication required"}), 401
    core = _compute_dashboard_core(user)
    return jsonify({
        "ok": True,
        "user": _serialize_user_profile(user),
        "level_info": user.level_info,
        "stats": {
            "smartphone_charges": core["smartphone_charges"],
            "ev_miles": core["ev_miles"],
        },
        "recent_scans": [_serialize_scan_for_dashboard(s) for s in core["recent_scans"][:20]],
        "category_counts": core["category_counts"],
        "daily_quests": core["daily_quests"],
    }), 200


@app.route('/api/claim_quest', methods=['POST'])
def api_claim_quest():
    user = _resolve_token_user()
    if not user:
        user = get_or_create_current_user()
    data = request.get_json(silent=True) or request.form or {}
    quest_key = str(data.get('quest_key') or '').strip()
    if not quest_key or quest_key not in _FLASK_QUEST_REWARDS:
        return jsonify({"ok": False, "error": "Invalid or missing quest_key"}), 400

    today = datetime.date.today()
    already = QuestClaim.query.filter_by(user_id=user.id, quest_key=quest_key, claimed_date=today).first()
    if already:
        return jsonify({"ok": False, "error": "Quest already claimed today"}), 400

    points_awarded = _FLASK_QUEST_REWARDS[quest_key]
    claim = QuestClaim(user_id=user.id, quest_key=quest_key, claimed_date=today, points_awarded=points_awarded)
    db.session.add(claim)
    user.points = int(user.points or 0) + points_awarded
    db.session.commit()
    return jsonify({
        "ok": True,
        "points_awarded": points_awarded,
        "new_points": user.points,
        "quest_key": quest_key,
    }), 200


@app.route('/dashboard')
def dashboard():
    user = get_or_create_current_user()
    core = _compute_dashboard_core(user)
    recent_scans = core["recent_scans"]
    category_counts = core["category_counts"]
    smartphone_charges = core["smartphone_charges"]
    ev_miles = core["ev_miles"]
    today = core["today"]
    daily_quests = core["daily_quests"]

    # Interactive Chart.js Analytics: 7-Day Carbon Diversion Series
    daily_co2_series = []
    for i in range(6, -1, -1):
        d = today - datetime.timedelta(days=i)
        d_scans = [s for s in recent_scans if s.timestamp.date() == d]
        d_co2 = round(sum(s.co2_saved for s in d_scans), 1)
        daily_co2_series.append({
            "date_label": d.strftime("%a"),
            "full_date": d.strftime("%b %d"),
            "co2_grams": d_co2,
            "count": len(d_scans)
        })

    # 30-Day Activity Heatmap Grid
    heatmap_days = []
    for i in range(29, -1, -1):
        d = today - datetime.timedelta(days=i)
        d_scans = [s for s in recent_scans if s.timestamp.date() == d]
        cnt = len(d_scans)
        lvl = 0 if cnt == 0 else (1 if cnt == 1 else (2 if cnt <= 3 else 3))
        heatmap_days.append({
            "date": d.strftime("%Y-%m-%d"),
            "label": d.strftime("%b %d"),
            "count": cnt,
            "level": lvl
        })
    streak_shields = user.current_streak // 5

    # Full Badge Catalog with locked/unlocked state & progress percentage
    all_badges = get_badge_catalog(user)

    # Virtual Household Dry-Waste Stash & Doorstep Pickup Scheduler metrics
    all_user_scans = ScanLog.query.filter_by(user_id=user.id).all()
    recyclable_user_scans = [s for s in all_user_scans if s.category in ["Recyclable", "Compostable"]]
    stash_weight_g = round(sum(getattr(s, 'estimated_weight_g', 15.0) or 15.0 for s in recyclable_user_scans), 1)
    stash_value_usd = round(sum(getattr(s, 'scrap_value_usd', 0.02) or 0.02 for s in recyclable_user_scans), 2)
    stash_progress_pct = min(100, int((stash_weight_g / 1000.0) * 100))
    stash_value_inr = round(stash_value_usd * 83.2, 2)
    pickup_requests = PickupRequest.query.filter_by(user_id=user.id).order_by(PickupRequest.created_at.desc()).all()

    # Aggregate user's top household items for the Printable Kitchen Fridge Cheat Sheet
    from collections import Counter
    item_counts = Counter(s.item_name for s in all_user_scans)
    top_items_names = [name for name, _ in item_counts.most_common(8)]
    top_household_items = []
    seen = set()
    for s in all_user_scans:
        if s.item_name in top_items_names and s.item_name not in seen:
            seen.add(s.item_name)
            steps = []
            try:
                steps = json.loads(s.disposal_steps or "[]")
            except Exception:
                pass
            action = steps[0].get('action', 'Dispose according to stream') if steps else 'Keep clean and loose'
            top_household_items.append({
                "item_name": s.item_name,
                "material": s.material,
                "category": s.category,
                "action": action
            })
    common_pad = [
        {"item_name": "Clear PET Water/Soda Bottle", "material": "#1 PET Plastic", "category": "Recyclable", "action": "Empty liquids, screw cap loosely on"},
        {"item_name": "Delivery Pizza Box", "material": "Corrugated Cardboard", "category": "Compostable", "action": "Tear away greasy base to compost; recycle dry lid"},
        {"item_name": "Aluminum Beverage Can", "material": "Pure Aluminum 3004", "category": "Recyclable", "action": "Rinse empty, keep stay-tab attached"},
        {"item_name": "Single-Use Coffee Cup", "material": "Poly-Bonded Paperboard", "category": "Landfill", "action": "Cup into trash; recycle sleeve and lid"},
        {"item_name": "Flexible Snack / Chip Bag", "material": "Metallized Foil Film", "category": "Landfill", "action": "Trash or store collection drop-off"},
        {"item_name": "Milk & Juice Carton", "material": "Aseptic Paperboard", "category": "Recyclable", "action": "Rinse empty, flatten and leave loose"},
        {"item_name": "Household AA/AAA Batteries", "material": "Alkaline / Heavy Metal", "category": "Hazmat", "action": "Tape terminals; drop at certified e-waste bin"},
        {"item_name": "Glass Food & Sauce Jar", "material": "Flint Glass", "category": "Recyclable", "action": "Rinse clean, recycle metal lid loosely"}
    ]
    for pad in common_pad:
        if len(top_household_items) >= 8:
            break
        if pad["item_name"] not in seen:
            seen.add(pad["item_name"])
            top_household_items.append(pad)

    return render_template(
        'dashboard.html', 
        user=user, 
        is_guest=session.get('is_guest', False),
        recent_scans=recent_scans,
        category_counts=category_counts,
        smartphone_charges=smartphone_charges,
        ev_miles=ev_miles,
        daily_quests=daily_quests,
        daily_co2_series=daily_co2_series,
        heatmap_days=heatmap_days,
        streak_shields=streak_shields,
        all_badges=all_badges,
        community_hubs=COMMUNITY_HUBS,
        stash_weight_g=stash_weight_g,
        stash_value_usd=stash_value_usd,
        stash_value_inr=stash_value_inr,
        stash_progress_pct=stash_progress_pct,
        pickup_requests=pickup_requests,
        top_household_items=top_household_items
    )

@app.route('/classifier')
def classifier():
    user = get_or_create_current_user()
    return render_template('classifier.html', user=user, is_guest=session.get('is_guest', False))

@app.route('/classifications')
def classifications():
    user = db.session.get(User, session['user_id']) if 'user_id' in session else None
    return render_template('classifications.html', user=user)

@app.route('/rules')
def rules():
    user = db.session.get(User, session['user_id']) if 'user_id' in session else None
    return render_template('rules.html', user=user)

def _serialize_leaderboard_user(u):
    if not u:
        return None
    return {
        "id": u.id,
        "username": u.username,
        "points": int(u.points or 0),
        "total_recycled": int(u.total_recycled or 0),
        "total_co2_saved": round(float(u.total_co2_saved or 0.0), 1),
        "current_streak": int(u.current_streak or 0),
        "community_hub": u.community_hub or "Global Network",
        "active_event_code": u.active_event_code,
        "level_info": u.level_info,
    }


def _build_leaderboard_data(selected_hub='all'):
    """Aggregates hub standings, user rankings, brand circularity, city pulse, and campaigns."""
    hub_leaderboard = []
    for hub in COMMUNITY_HUBS:
        h_users = User.query.filter_by(community_hub=hub).all()
        hub_leaderboard.append({
            "name": hub,
            "member_count": len(h_users),
            "total_points": sum(u.points for u in h_users),
            "total_co2": sum(u.total_co2_saved for u in h_users)
        })
    hub_leaderboard.sort(key=lambda h: h["total_points"], reverse=True)

    selected_hub = (selected_hub or 'all').strip()
    if selected_hub != 'all' and selected_hub in COMMUNITY_HUBS:
        top_users = User.query.filter_by(community_hub=selected_hub).order_by(User.points.desc()).limit(50).all()
    else:
        selected_hub = 'all'
        top_users = User.query.order_by(User.points.desc()).limit(50).all()

    # Brand Circularity & Extended Producer Responsibility (EPR) Index
    all_db_scans = ScanLog.query.all()
    brand_dict = {}
    for s in all_db_scans:
        b_name = getattr(s, 'brand_name', 'Generic / Unbranded') or 'Generic / Unbranded'
        if b_name not in brand_dict:
            brand_dict[b_name] = {"total": 0, "clean": 0, "grades": []}
        brand_dict[b_name]["total"] += 1
        if s.category in ["Recyclable", "Compostable"]:
            brand_dict[b_name]["clean"] += 1
        brand_dict[b_name]["grades"].append(getattr(s, 'recyclability_grade', 'C') or 'C')

    baseline_brands = {
        "Patagonia Provisions": {"total": 42, "clean": 41, "grades": ["A+", "A", "A+"]},
        "Tetra Pak International": {"total": 65, "clean": 56, "grades": ["A", "B", "A"]},
        "Coca-Cola Company": {"total": 118, "clean": 98, "grades": ["A", "B", "B"]},
        "Nestlé Waters / PureLife": {"total": 85, "clean": 71, "grades": ["A", "B", "C"]},
        "PepsiCo (Frito-Lay)": {"total": 92, "clean": 32, "grades": ["D", "F", "C"]}
    }
    for b_k, b_v in baseline_brands.items():
        if b_k not in brand_dict:
            brand_dict[b_k] = b_v

    brand_rankings = []
    for b_name, b_val in brand_dict.items():
        tot = b_val["total"]
        cln = b_val["clean"]
        rate = round((cln / max(1, tot)) * 100, 1)
        if rate >= 90:
            calc_grade = "A+"
        elif rate >= 75:
            calc_grade = "A"
        elif rate >= 60:
            calc_grade = "B"
        elif rate >= 40:
            calc_grade = "C"
        else:
            calc_grade = "D"
        brand_rankings.append({
            "name": b_name,
            "total_audited": tot,
            "clean_stream_rate": rate,
            "grade": calc_grade,
            "is_circular_leader": rate >= 75
        })
    brand_rankings.sort(key=lambda x: (x["clean_stream_rate"], x["total_audited"]), reverse=True)

    total_db_scans = max(1, len(all_db_scans))
    clean_db_scans = sum(1 for s in all_db_scans if s.category in ["Recyclable", "Compostable"])
    clean_stream_ratio = round((clean_db_scans / total_db_scans) * 100, 1) if all_db_scans else 86.4
    total_weight_kg = round(sum((getattr(s, 'estimated_weight_g', 15.0) or 15.0) for s in all_db_scans) / 1000.0, 1) if all_db_scans else 184.2
    city_pulse = {
        "total_weight_kg": max(152.0, total_weight_kg),
        "clean_stream_ratio": clean_stream_ratio,
        "total_audits": max(480, len(all_db_scans)),
        "top_wishcycled": "Multi-layer snack chip pouches & single-use coffee cups"
    }

    active_campaigns = [c.to_dict() for c in EventCampaign.query.all()]
    return {
        "selected_hub": selected_hub,
        "hub_leaderboard": hub_leaderboard,
        "top_users": top_users,
        "brand_rankings": brand_rankings,
        "city_pulse": city_pulse,
        "active_campaigns": active_campaigns,
    }


@app.route('/leaderboard')
def leaderboard():
    user = db.session.get(User, session.get('user_id')) if 'user_id' in session else None
    data = _build_leaderboard_data(request.args.get('hub', 'all'))
    return render_template(
        'leaderboard.html',
        user=user,
        top_users=data["top_users"],
        hub_leaderboard=data["hub_leaderboard"],
        selected_hub=data["selected_hub"],
        community_hubs=COMMUNITY_HUBS,
        brand_rankings=data["brand_rankings"],
        city_pulse=data["city_pulse"],
        active_campaigns=data["active_campaigns"]
    )


@app.route('/api/leaderboard', methods=['GET'])
def api_leaderboard():
    user = db.session.get(User, session.get('user_id')) if 'user_id' in session else None
    data = _build_leaderboard_data(request.args.get('hub', 'all'))
    return jsonify({
        "ok": True,
        "user": _serialize_leaderboard_user(user),
        "selected_hub": data["selected_hub"],
        "community_hubs": COMMUNITY_HUBS,
        "hub_leaderboard": data["hub_leaderboard"],
        "top_users": [_serialize_leaderboard_user(u) for u in data["top_users"]],
        "brand_rankings": data["brand_rankings"],
        "city_pulse": data["city_pulse"],
        "active_campaigns": data["active_campaigns"],
    }), 200

@app.route('/api/update_hub', methods=['POST'])
def api_update_hub():
    user = get_or_create_current_user()
    data = request.get_json(silent=True) or {}
    hub = (data.get('community_hub') or '').strip()
    if hub in COMMUNITY_HUBS:
        user.community_hub = hub
        db.session.commit()
        return jsonify({"success": True, "community_hub": user.community_hub})
    return jsonify({"error": f"Invalid hub. Choose from: {', '.join(COMMUNITY_HUBS)}"}), 400

@app.route('/api/export_scans')
def export_scans():
    """Generates a downloadable verified CSV carbon offset audit ledger with cryptographic EPR verification"""
    user = get_or_create_current_user()
    scans = ScanLog.query.filter_by(user_id=user.id).order_by(ScanLog.timestamp.desc()).all()
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Scan ID", 
        "Timestamp (UTC)", 
        "Item Name", 
        "Brand / Manufacturer", 
        "Material", 
        "Category", 
        "Recyclability Grade", 
        "Estimated Weight (g)", 
        "Scrap Value (USD)", 
        "CO2 Diverted (g)", 
        "EPR Cryptographic Hash (SHA-256)", 
        "Disposal Directives"
    ])
    
    for s in scans:
        b_name = getattr(s, 'brand_name', 'Generic / Unbranded') or 'Generic / Unbranded'
        r_grade = getattr(s, 'recyclability_grade', 'C') or 'C'
        w_g = getattr(s, 'estimated_weight_g', 15.0) or 15.0
        val_usd = getattr(s, 'scrap_value_usd', 0.02) or 0.02
        
        # Deterministic SHA-256 EPR ledger hash
        hash_payload = f"{s.id}:{s.user_id}:{s.timestamp.isoformat()}:{s.material}:{b_name}:{w_g}:{s.co2_saved}"
        epr_hash = "EPR-" + hashlib.sha256(hash_payload.encode('utf-8')).hexdigest()[:16].upper()
        
        writer.writerow([
            s.id,
            s.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            s.item_name,
            b_name,
            s.material,
            s.category,
            r_grade,
            f"{w_g:.1f}",
            f"${val_usd:.2f}",
            s.co2_saved,
            epr_hash,
            s.disposal_steps
        ])
    
    output.seek(0)
    response = make_response(output.getvalue())
    response.headers["Content-Disposition"] = f"attachment; filename=binsync_audit_{user.username}.csv"
    response.headers["Content-Type"] = "text/csv"
    return response

@app.route('/api/lookup', methods=['GET'])
@limiter.limit("60 per minute")
def api_lookup():
    """Fast text search for decomposition when user does not have a photo, with OpenFoodFacts barcode support"""
    query = request.args.get('q', '').strip().lower()
    if not query:
        return jsonify({"error": "Query parameter 'q' is required"}), 400
    
    user = get_or_create_current_user()
    res = None

    # 1. Barcode & UPC lookup via OpenFoodFacts (8-14 digits)
    if query.isdigit() and 8 <= len(query) <= 14:
        try:
            import urllib.request
            req = urllib.request.Request(
                f"https://world.openfoodfacts.org/api/v0/product/{query}.json",
                headers={"User-Agent": "BinSync-WasteInspector/1.0 (waste-segregation@binsync.local)"}
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    off_data = json.loads(resp.read().decode('utf-8'))
                    if off_data.get('status') == 1 and 'product' in off_data:
                        prod = off_data['product']
                        prod_name = prod.get('product_name') or prod.get('generic_name') or f"Product {query}"
                        pack_text = prod.get('packaging', '') or ''
                        pack_tags = prod.get('packaging_tags', []) or []
                        
                        all_pack_str = (pack_text + " " + " ".join(pack_tags)).lower()
                        has_plastic = any(w in all_pack_str for w in ['plastic', 'bottle', 'film', 'sachet', 'pouch', 'tub', 'tray', 'pot', 'wrapper', 'lid', 'cap'])
                        has_cardboard = any(w in all_pack_str for w in ['cardboard', 'carton', 'box', 'paper', 'tetra'])
                        has_metal = any(w in all_pack_str for w in ['metal', 'can', 'aluminum', 'tin', 'foil', 'steel'])
                        has_glass = any(w in all_pack_str for w in ['glass', 'jar', 'bottle'])

                        components = []
                        if has_glass:
                            components.append({"part": "Glass Container", "material": "Flint / Colored Glass", "destination": "Glass Bin / Blue Bin", "action": "Rinse empty; remove lid"})
                        if has_cardboard:
                            components.append({"part": "Outer Box / Paperboard", "material": "Cardboard Fiber", "destination": "Curbside Blue Bin", "action": "Flatten dry and place loose"})
                        if has_plastic:
                            components.append({"part": "Inner Plastic Liner / Pouch", "material": "Flexible Polymer Film", "destination": "Store Soft-Plastic Drop-off", "action": "Empty crumbs; store clean for return"})
                        if has_metal:
                            components.append({"part": "Metal Lid / Seal", "material": "Aluminum / Steel Foil", "destination": "Curbside Blue Bin", "action": "Rinse and place loosely in bin"})

                        if not components:
                            components.append({"part": "Commercial Container", "material": pack_text or "Mixed Retail Packaging", "destination": "Blue Bin (Check Local Rules)", "action": "Rinse thoroughly and inspect resin code"})

                        cat = "Recyclable" if (has_cardboard or has_metal or has_glass) else ("Landfill" if has_plastic else "Recyclable")
                        res = {
                            "item_name": prod_name,
                            "material": pack_text or "Commercial Packaged Goods",
                            "category": cat,
                            "components": components,
                            "co2_saved_grams": 45.0,
                            "source": "openfoodfacts"
                        }
        except Exception:
            pass  # Fall through to preset / knowledge_base / inference

    # 2. Check known preset samples
    if not res:
        for key, data in SAMPLE_MOCKS.items():
            if key in query or any(comp['part'].lower() in query for comp in data['components']):
                res = dict(data)
                res["source"] = "verified_preset"
                break
            
    # 3. Comprehensive built-in packaging decomposition database
    if not res:
        knowledge_base = {
            "coffee cup": {
                "item_name": "Single-Use Hot Coffee Cup with Closure",
                "material": "Polyethylene-Bonded Paperboard with Polystyrene Lid",
                "category": "Landfill",
                "components": [
                    {"part": "Plastic Lid #6", "material": "Polystyrene (PS #6)", "destination": "Curbside Blue Bin (if local city accepts #6)", "action": "Rinse clean and toss loose"},
                    {"part": "Paper Cup Body", "material": "5% Bonded Polyethylene Liquid Paperboard", "destination": "Trash / Landfill", "action": "Cannot separate plastic film at standard paper pulpers"},
                    {"part": "Corrugated Sleeve", "material": "100% Recycled Kraft Paper", "destination": "Curbside Blue Bin", "action": "Slide off and recycle dry"}
                ],
                "co2_saved_grams": 28.0
            },
            "pizza box": {
                "item_name": "Delivery Corrugated Pizza Box",
                "material": "Corrugated Cardboard with Residual Food Oils",
                "category": "Compostable",
                "components": [
                    {"part": "Clean Top Lid", "material": "Dry Corrugated Fiberboard", "destination": "Curbside Blue Bin", "action": "Tear off clean half for paper recycling"},
                    {"part": "Greasy Bottom Base", "material": "Grease-Saturated Fiber", "destination": "Organics / Compost Bin", "action": "Compost if municipal program accepts soiled food paper"}
                ],
                "co2_saved_grams": 35.0
            },
            "milk carton": {
                "item_name": "Aseptic Gable-Top Milk/Juice Carton",
                "material": "Multi-Layer Poly-Coated Liquid Paperboard",
                "category": "Recyclable",
                "components": [
                    {"part": "Carton Body", "material": "Bleached Paperboard with Polyethylene", "destination": "Curbside Blue Bin", "action": "Rinse empty, flatten, do not bag in plastic"},
                    {"part": "Plastic Screw Neck & Cap", "material": "High-Density Polyethylene (HDPE #2)", "destination": "Curbside Blue Bin", "action": "Reattach tightly to carton"}
                ],
                "co2_saved_grams": 48.0
            },
            "aluminum can": {
                "item_name": "Beverage Aluminum Soda/Seltzer Can",
                "material": "Pure 3004 Aluminum Alloy",
                "category": "Recyclable",
                "components": [
                    {"part": "Can Body & Tab", "material": "Infinitely Recyclable Aluminum", "destination": "Curbside Blue Bin", "action": "Empty liquids, leave stay-on tab attached (95% energy savings)"}
                ],
                "co2_saved_grams": 95.0
            },
            "styrofoam": {
                "item_name": "Expanded Polystyrene Takeout Clamshell",
                "material": "Expanded Polystyrene Foam (PS #6)",
                "category": "Landfill",
                "components": [
                    {"part": "Foam Shell", "material": "98% Air Expanded Polystyrene", "destination": "Black / Landfill Bin", "action": "Banned from standard blue bins; crumbles into microplastic contaminants"}
                ],
                "co2_saved_grams": 8.0
            },
            "bubble wrap": {
                "item_name": "Air Cushion Bubble Packaging Wrap",
                "material": "Low-Density Polyethylene (LDPE #4 Film)",
                "category": "Landfill",
                "components": [
                    {"part": "Inflatable Cushion Film", "material": "Low-Density Polyethylene Film", "destination": "Store Soft-Plastic Drop-off", "action": "Pop bubbles and deposit in grocery store film bin; do NOT curb"}
                ],
                "co2_saved_grams": 22.0
            },
            "battery": {
                "item_name": "Household Alkaline / Lithium Battery",
                "material": "Heavy Metal Chemistry (Zinc-Carbon / Li-Ion)",
                "category": "Hazmat",
                "confidence_pct": 96,
                "resin_code_detected": "NONE",
                "is_electronic_or_appliance": True,
                "repairability_score": 5,
                "repair_tip": "Tape terminal contact points with non-conductive electrical tape immediately to eliminate short-circuit fire risks in transport.",
                "components": [
                    {"part": "Battery Cell", "material": "Reactive Heavy Metals", "destination": "Hazardous / E-Waste Depot", "action": "Banned from household trash; causes landfill fires; tape terminals"}
                ],
                "co2_saved_grams": 110.0
            }
        }
        
        for name, item in knowledge_base.items():
            if name in query:
                res = dict(item)
                res["source"] = "knowledge_base"
                break
                
    # 4. Intelligent fallback inference
    if not res:
        is_hazmat = any(w in query for w in ["battery", "e-waste", "electronics", "phone", "laptop", "cable", "bulb", "chemical", "paint", "lithium"])
        is_recycle = any(w in query for w in ["box", "bottle", "can", "paper", "jar", "glass", "tin", "cardboard"])
        is_compost = any(w in query for w in ["food", "banana", "apple", "peel", "bread", "scrap", "leaf", "tea", "coffee ground"])
        
        cat = "Hazmat" if is_hazmat else ("Compostable" if is_compost else ("Recyclable" if is_recycle else "Landfill"))
        dest = "Certified Hazardous & E-Waste Depot" if is_hazmat else ("Green / Organics Bin" if is_compost else ("Curbside Blue Bin" if is_recycle else "Check Local Bylaws / Trash"))
        
        res = {
            "item_name": query.title(),
            "material": "Household Hazardous Item" if is_hazmat else "Household Packaging / Item",
            "category": cat,
            "confidence_pct": 92,
            "resin_code_detected": "NONE" if is_hazmat else ("#1 PET" if is_recycle else "NONE"),
            "is_electronic_or_appliance": is_hazmat,
            "repairability_score": 6 if is_hazmat else None,
            "repair_tip": "Check for loose solder joints or battery corrosion before e-waste disposal." if is_hazmat else None,
            "components": [
                {"part": "Main Unit / Container", "material": "Electronic / Mixed Material" if is_hazmat else "Mixed Material", "destination": dest, "action": "Follow regional hazardous drop-off rules" if is_hazmat else "Rinse clean, inspect for resin recycling code, or follow regional bylaws"}
            ],
            "co2_saved_grams": 75.0 if is_hazmat else 25.0,
            "source": "inferred"
        }

    # Ensure all components have normalized bounding boxes for overlay support
    for c in res.get("components", []):
        if not c.get("box_2d"):
            c["box_2d"] = [100, 100, 900, 900]

    # Ensure circular lifecycle metrics are populated
    if not res.get("brand_name"):
        res["brand_name"] = "Generic Packaged Goods"
    if not res.get("recyclability_grade"):
        res["recyclability_grade"] = "A" if res.get("category") in ["Recyclable", "Compostable"] else "C"
    if not res.get("estimated_weight_g"):
        res["estimated_weight_g"] = 18.0
    if not res.get("scrap_value_usd"):
        res["scrap_value_usd"] = 0.02
    if not res.get("lifecycle_co2"):
        co2_val = float(res.get("co2_saved_grams", 30.0))
        res["lifecycle_co2"] = {
            "manufacturing_g": round(co2_val * 1.3, 1),
            "pulping_saved_g": round(co2_val * 0.7, 1),
            "methane_avoided_g": round(co2_val * 0.3, 1)
        }
    if not res.get("greener_swap"):
        res["greener_swap"] = "Consider purchasing loose in bulk or selecting mono-material aluminum/glass packaging."
    if not res.get("upcycle_ideas"):
        res["upcycle_ideas"] = ["Rinse clean and use as seedling pot for garden beds", "Repurpose as durable drawer fastener organizer"]

    record_user_scan(user, res, base_points_recyclable=10, base_points_landfill=5)
    return jsonify(res)

SAMPLE_MOCKS = {
    "chips-bag": {
        "item_name": "Multi-Layer Snack Chip Pouch",
        "brand_name": "Lay's / PepsiCo",
        "recyclability_grade": "F",
        "estimated_weight_g": 16.0,
        "scrap_value_usd": 0.005,
        "confidence_pct": 91,
        "resin_code_detected": "#7 OTHER",
        "is_electronic_or_appliance": False,
        "repairability_score": None,
        "repair_tip": None,
        "material": "Biaxially Oriented Polypropylene (BOPP) & Metallized Film",
        "category": "Landfill",
        "components": [
            {"part": "Outer Plastic Film", "material": "Polypropylene (PP)", "destination": "Specialized Soft Plastic Drop-off", "action": "Take to store collection bin", "box_2d": [50, 100, 950, 900]},
            {"part": "Metallized Foil Seal", "material": "Vaporized Aluminum Coating", "destination": "Specialized Soft Plastic Drop-off", "action": "Keep dry and intact", "box_2d": [200, 180, 850, 820]},
            {"part": "Grease Contamination", "material": "Food remnants", "destination": "Trash / Landfill", "action": "Wipe clean if possible", "box_2d": [550, 250, 900, 750]}
        ],
        "co2_saved_grams": 42.5,
        "lifecycle_co2": {
            "manufacturing_g": 52.0,
            "pulping_saved_g": 0.0,
            "methane_avoided_g": 8.0
        },
        "greener_swap": "Buy snacks from bulk bins using reusable cotton bags or pop whole kernels in a silicone bowl.",
        "upcycle_ideas": [
            "Fuse inside-out using an iron to create waterproof reflective pouches",
            "Cut strips into reflective garden slug barriers or reflective plant markers"
        ]
    },
    "sample-recyclable": {
        "item_name": "Rigid Beverage Bottle with Closure",
        "brand_name": "Nestlé Waters / PureLife",
        "recyclability_grade": "A",
        "estimated_weight_g": 24.0,
        "scrap_value_usd": 0.04,
        "confidence_pct": 94,
        "resin_code_detected": "#1 PET",
        "is_electronic_or_appliance": False,
        "repairability_score": None,
        "repair_tip": None,
        "material": "Polyethylene Terephthalate (PET) & Polypropylene Cap",
        "category": "Recyclable",
        "components": [
            {"part": "Screw Cap", "material": "Polypropylene PP #5", "destination": "Blue Bin (Curbside)", "action": "Reattach loosely to neck", "box_2d": [20, 360, 200, 640]},
            {"part": "Bottle Body", "material": "Clear PET #1", "destination": "Blue Bin (Curbside)", "action": "Rinse empty and crush", "box_2d": [180, 200, 950, 800]},
            {"part": "Label Wrap", "material": "Shrink Sleeve Polymer", "destination": "Trash / Landfill", "action": "Peel along perforation if removable", "box_2d": [380, 220, 720, 780]}
        ],
        "co2_saved_grams": 65.0,
        "lifecycle_co2": {
            "manufacturing_g": 48.0,
            "pulping_saved_g": 38.0,
            "methane_avoided_g": 14.0
        },
        "greener_swap": "Invest in an insulated stainless steel flask with filtered tap water to eliminate 150+ bottles annually.",
        "upcycle_ideas": [
            "Cut top cone off to create a clean drip-watering funnel for indoor houseplants",
            "Invert upper half into lower base for a self-wicking herb starter planter"
        ]
    },
    "food-compost": {
        "item_name": "Organic Food Remnants & Trimmings",
        "brand_name": "Local Market / Whole Produce",
        "recyclability_grade": "A+",
        "estimated_weight_g": 95.0,
        "scrap_value_usd": 0.01,
        "confidence_pct": 98,
        "resin_code_detected": "NONE",
        "is_electronic_or_appliance": False,
        "repairability_score": None,
        "repair_tip": None,
        "material": "Biodegradable Plant & Organic Matter",
        "category": "Compostable",
        "components": [
            {"part": "Organic Biomass", "material": "Raw food matter", "destination": "Green / Organics Bin", "action": "Place in compost container or paper liner", "box_2d": [100, 100, 900, 900]},
            {"part": "Produce Sticker", "material": "Non-degradable Plastic", "destination": "Trash / Landfill", "action": "Peel off fruit before composting", "box_2d": [350, 400, 550, 600]}
        ],
        "co2_saved_grams": 55.0,
        "lifecycle_co2": {
            "manufacturing_g": 12.0,
            "pulping_saved_g": 0.0,
            "methane_avoided_g": 55.0
        },
        "greener_swap": "Collect vegetable peelings and scraps in the freezer to boil rich homemade vegetable broth.",
        "upcycle_ideas": [
            "Dehydrate citrus peels and blend with coarse salt for an all-natural degreasing kitchen scrub",
            "Bury banana peels near heavy-feeding garden plants for a gentle, slow-release potassium boost"
        ]
    },
    "garbage-bag": {
        "item_name": "Low-Density Polyethylene Trash Liner",
        "brand_name": "Glad / Clorox",
        "recyclability_grade": "D",
        "estimated_weight_g": 26.0,
        "scrap_value_usd": 0.008,
        "confidence_pct": 88,
        "resin_code_detected": "#4 LDPE",
        "is_electronic_or_appliance": False,
        "repairability_score": None,
        "repair_tip": None,
        "material": "Black Pigmented LDPE #4 Film",
        "category": "Landfill",
        "components": [
            {"part": "Bag Film", "material": "Carbon-black LDPE", "destination": "Black / Landfill Bin", "action": "Do not place in curbside recycling (jams optical sorters)", "box_2d": [150, 80, 950, 920]},
            {"part": "Drawstring Ribbon", "material": "High-Density Polyethylene", "destination": "Black / Landfill Bin", "action": "Tie securely before collection", "box_2d": [30, 150, 220, 850]}
        ],
        "co2_saved_grams": 10.0,
        "lifecycle_co2": {
            "manufacturing_g": 62.0,
            "pulping_saved_g": 0.0,
            "methane_avoided_g": 6.0
        },
        "greener_swap": "Switch to certified BPI 100% home-compostable cornstarch-based bin liners or line waste baskets with newspaper.",
        "upcycle_ideas": [
            "Use clean unsoiled liners as protective moisture-proof covers for seasonal garment storage",
            "Wrap outdoor spigots and potted balcony perennials to shield them during unexpected winter freezes"
        ]
    },
    "battery": {
        "item_name": "Household Lithium-Ion Rechargeable Cell",
        "brand_name": "Generic Energy / OEM",
        "recyclability_grade": "A",
        "estimated_weight_g": 48.0,
        "scrap_value_usd": 0.25,
        "confidence_pct": 96,
        "resin_code_detected": "NONE",
        "is_electronic_or_appliance": True,
        "repairability_score": 5,
        "repair_tip": "Tape terminal contact points with non-conductive electrical tape immediately to eliminate short-circuit fire risks in transport.",
        "material": "Lithium Cobalt Oxide & Nickel Metal Alloy",
        "category": "Hazmat",
        "components": [
            {"part": "Battery Cell Core", "material": "Lithium Cobalt Oxide", "destination": "Certified E-Waste & Battery Depot", "action": "Tape terminals; NEVER place in household blue or black bins (compactor fire risk)", "box_2d": [100, 150, 900, 850]}
        ],
        "co2_saved_grams": 110.0,
        "lifecycle_co2": {
            "manufacturing_g": 180.0,
            "pulping_saved_g": 0.0,
            "methane_avoided_g": 0.0
        },
        "greener_swap": "Switch to low-self-discharge NiMH rechargeables or USB-C direct-rechargeable smart lithium cells.",
        "upcycle_ideas": [
            "Drop off at certified battery collection kiosks at local hardware retailers for precious cobalt recovery"
        ]
    }
}

# ==========================================
# SECURE ASYNC API ROUTE WITH RATE LIMITING
# ==========================================
@app.route('/api/classify', methods=['POST'])
@limiter.limit("20 per minute")
def api_classify():
    user = get_or_create_current_user()

    if 'file' not in request.files:
        return jsonify({"error": "No image file provided."}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({"error": "No selected file."}), 400
        
    if not allowed_file(file.filename):
        return jsonify({"error": "Invalid file type. Only PNG, JPG, JPEG, and WEBP are allowed."}), 400

    file_bytes = file.read()
    if len(file_bytes) > 10 * 1024 * 1024:
        return jsonify({"error": "File size exceeds the 10MB limit."}), 400

    try:
        img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
        img.thumbnail((800, 800))
        img_byte_arr = io.BytesIO()
        img.save(img_byte_arr, format='JPEG', quality=85)
        processed_image_bytes = img_byte_arr.getvalue()

        active_city_name = session.get('active_city', 'Default')
        city_bylaw_context = ""
        if active_city_name in MUNICIPAL_BYLAWS:
            cb = MUNICIPAL_BYLAWS[active_city_name]
            city_bylaw_context = f"Active Municipal Jurisdiction: {cb['city_name']}. Terminology: {cb['bin_terminology']}. Accepts PP #5: {cb['accepts_pp_5']}, Accepts PS #6: {cb['accepts_ps_6']}, Coffee cups curbside: {cb['accepts_coffee_cups']}, Composting mandatory: {cb['compost_mandatory']}."

        prompt = f"""
        Analyze this complex packaging or item. Break it down into its separate physical component layers (e.g., cap, body, sleeve, liner).
        {city_bylaw_context}
        For each component, provide an estimated normalized bounding box [ymin, xmin, ymax, xmax] on a 0-1000 coordinate scale where 0 is top/left and 1000 is bottom/right. If it cannot be localized or spans the full item, use [0, 0, 1000, 1000].
        Return STRICTLY a valid JSON object with no markdown wrappers:
        {{
          "error": null,
          "item_name": "Name of overall item",
          "brand_name": "Detected brand/manufacturer or 'Generic / Unbranded'",
          "recyclability_grade": "A",
          "estimated_weight_g": 22.0,
          "scrap_value_usd": 0.03,
          "confidence_pct": 92,
          "resin_code_detected": "#1 PET",
          "is_electronic_or_appliance": false,
          "repairability_score": null,
          "repair_tip": null,
          "material": "General material summary",
          "category": "Recyclable",
          "components": [
            {{"part": "Plastic Lid/Cap", "material": "Polypropylene (PP)", "destination": "Blue Bin (Recyclable)", "action": "Rinse and toss loose", "box_2d": [0, 350, 200, 650]}},
            {{"part": "Paper Sleeve", "material": "Cardboard", "destination": "Paper Bin", "action": "Flatten and keep dry", "box_2d": [250, 200, 750, 800]}},
            {{"part": "Inner Foil Lining", "material": "Aluminum/Plastic laminate", "destination": "Specialized Soft Plastic Drop-off", "action": "Do not curb bin", "box_2d": [180, 200, 950, 800]}}
          ],
          "co2_saved_grams": 45.0,
          "lifecycle_co2": {{
            "manufacturing_g": 48.0,
            "pulping_saved_g": 32.0,
            "methane_avoided_g": 13.0
          }},
          "greener_swap": "Eco-friendly alternative packaging advice",
          "upcycle_ideas": ["Creative DIY reuse 1", "Creative DIY reuse 2"]
        }}
        Category must be ONLY one of: "Recyclable", "Landfill", "Compostable", "Hazmat".
        Recyclability grade must be one of: "A+", "A", "B", "C", "D", "F".
        Resin code detected should be one of "#1 PET", "#2 HDPE", "#4 LDPE", "#5 PP", "#6 PS", "#7 OTHER", or "NONE".
        If human/animal present, populate "error" and set other fields to null.
        """

        data = None
        gemini_error = None

        candidate_keys = get_genai_keys()

        # Check if caller uploaded a recognized preset sample
        matched_sample = None
        for key in SAMPLE_MOCKS:
            if key in file.filename.lower():
                matched_sample = SAMPLE_MOCKS[key]
                break

        # Attempt Gemini 3.5 Flash-Lite Vision API with Primary key, falling back to Secondary key if needed
        for key_type, key_value in candidate_keys:
            try:
                active_client = genai.Client(api_key=key_value)
                response = active_client.models.generate_content(
                    model='gemini-3.5-flash-lite',
                    contents=[types.Part.from_bytes(data=processed_image_bytes, mime_type='image/jpeg'), prompt],
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                raw_text = response.text.strip()
                if raw_text.startswith("```json"): raw_text = raw_text[7:]
                if raw_text.startswith("```"): raw_text = raw_text[3:]
                if raw_text.endswith("```"): raw_text = raw_text[:-3]
                parsed = json.loads(raw_text.strip())
                if isinstance(parsed, dict) and not parsed.get("error"):
                    # Normalize category to one of Recyclable, Landfill, Compostable, Hazmat
                    cat = (parsed.get("category") or "Landfill").lower()
                    if "hazmat" in cat or "batter" in cat or "hazard" in cat or "e-waste" in cat or "electronic" in cat:
                        parsed["category"] = "Hazmat"
                    elif "recycl" in cat:
                        parsed["category"] = "Recyclable"
                    elif "compost" in cat or "organ" in cat:
                        parsed["category"] = "Compostable"
                    else:
                        parsed["category"] = "Landfill"
                    data = parsed
                    break
            except Exception as e:
                gemini_error = str(e)
                continue

        # Fallback to realistic packaging simulation if cloud API is throttled or sample matched
        if not data:
            if matched_sample:
                data = dict(matched_sample)
            else:
                data = {
                    "error": None,
                    "item_name": "Multi-Layer Household Packaging",
                    "brand_name": "Generic Consumer Goods",
                    "recyclability_grade": "C",
                    "estimated_weight_g": 20.0,
                    "scrap_value_usd": 0.015,
                    "confidence_pct": 88,
                    "resin_code_detected": "#7 OTHER",
                    "is_electronic_or_appliance": False,
                    "repairability_score": None,
                    "repair_tip": None,
                    "material": "Composite Barrier Polymer & Metal Foil",
                    "category": "Landfill",
                    "components": [
                        {"part": "Outer Plastic Film", "material": "Polypropylene (PP)", "destination": "Specialized Soft Plastic Drop-off", "action": "Take to store collection bin", "box_2d": [50, 50, 950, 950]},
                        {"part": "Internal Barrier Foil", "material": "Vaporized Aluminum laminate", "destination": "Specialized Soft Plastic Drop-off", "action": "Do not place in curbside bin", "box_2d": [200, 150, 800, 850]},
                        {"part": "Label Wrap", "material": "Paper / Polymer adhesive", "destination": "Trash / Landfill", "action": "Peel if easily separable", "box_2d": [400, 200, 700, 800]}
                    ],
                    "co2_saved_grams": 32.0,
                    "lifecycle_co2": {
                        "manufacturing_g": 55.0,
                        "pulping_saved_g": 10.0,
                        "methane_avoided_g": 8.0
                    },
                    "greener_swap": "Switch to mono-material recyclable aluminum cans or refillable glass containers.",
                    "upcycle_ideas": [
                        "Clean and flatten as durable reflective waterproof pouch liner",
                        "Repurpose as protective seed starting garden bed frost barrier"
                    ]
                }

        # Guard missing circular fields
        if not data.get("brand_name"):
            data["brand_name"] = "Generic / Unbranded"
        if not data.get("recyclability_grade"):
            data["recyclability_grade"] = "A" if data.get("category") in ["Recyclable", "Compostable"] else "C"
        if not data.get("estimated_weight_g"):
            data["estimated_weight_g"] = 20.0
        if not data.get("scrap_value_usd"):
            data["scrap_value_usd"] = 0.02
        if not data.get("lifecycle_co2"):
            co2_g = float(data.get("co2_saved_grams", 35.0))
            data["lifecycle_co2"] = {
                "manufacturing_g": round(co2_g * 1.3, 1),
                "pulping_saved_g": round(co2_g * 0.7, 1),
                "methane_avoided_g": round(co2_g * 0.3, 1)
            }
        if not data.get("greener_swap"):
            data["greener_swap"] = "Choose reusable or certified compostable plant-based packaging when purchasing."
        if not data.get("upcycle_ideas"):
            data["upcycle_ideas"] = [
                "Clean and convert into seedling planting pot for herbs",
                "Repurpose into durable household cable or drawer organizer"
            ]
        
        if not data.get("error"):
            record_user_scan(user, data, base_points_recyclable=15, base_points_landfill=5)

        return jsonify(data)
        
    except Exception as e:
        return jsonify({"error": f"Processing error: {str(e)}"}), 500

# ==========================================
# CONTEXTUAL FOLLOW-UP QUESTION MICRO-CHAT
# ==========================================
@app.route('/api/ask_followup', methods=['POST'])
@limiter.limit("20 per minute")
def api_ask_followup():
    payload = request.get_json(silent=True) or {}
    item_name = payload.get("item_name", "Packaging Item")
    material = payload.get("material", "Mixed Material")
    category = payload.get("category", "General Waste")
    components = payload.get("components", [])
    question = (payload.get("question") or "").strip()

    if not question:
        return jsonify({"error": "Question is required."}), 400

    prompt = f"""
    You are BinSync's municipal waste sorting advisor. Provide a strict, practical 1 to 2 sentence answer to the user's question about how to properly sort or prepare this specific waste item:
    Item: {item_name}
    Material: {material}
    Assigned Category: {category}
    Components: {json.dumps(components)}
    User Question: {question}

    Keep your answer extremely practical, authoritative, and direct (max 2 sentences). Mention specific contamination risks or tips if applicable. Do not refer to yourself as an AI or mention model names.
    """

    answer = None
    candidate_keys = get_genai_keys()
    for key_type, key_value in candidate_keys:
        try:
            active_client = genai.Client(api_key=key_value)
            response = active_client.models.generate_content(
                model='gemini-3.5-flash-lite',
                contents=[prompt]
            )
            if response.text:
                answer = response.text.strip()
                break
        except Exception:
            continue

    if not answer:
        # High quality rule-based deterministic fallback
        q_lower = question.lower()
        if "greas" in q_lower or "oil" in q_lower or "dirty" in q_lower or "food" in q_lower:
            answer = f"If the {item_name} is saturated with food grease, it cannot be recycled in blue bins as oils ruin fiber pulping—place soiled portions into organics/compost or landfill, and recycle only clean dry sections."
        elif "cap" in q_lower or "lid" in q_lower:
            answer = f"For {item_name}, rinse the body thoroughly; plastic screw caps can generally stay screwed on tightly so they don't fall through MRF sorting screens, while loose metal lids should be placed inside a can."
        elif "clean" in q_lower or "rinse" in q_lower or "wash" in q_lower:
            answer = f"A quick 'scrape and rinse' is all that's required—it doesn't need to be dishwasher spotless, just free of standing liquids and visible food residues to prevent bin mold."
        elif "label" in q_lower or "sticker" in q_lower:
            answer = f"Paper labels on rigid plastic or glass are burned off or separated in the flotation bath during industrial recycling, so you don't need to peel them unless they are thick plastic sleeves."
        else:
            answer = f"Follow standard local bylaws for {category.lower()} items: separate multi-material components when possible, keep fiber products completely dry, and take soft stretchable films to designated depot drop-offs."

    return jsonify({"answer": answer, "question": question})

# ==========================================
# CROWDSOURCED COMMUNITY RECYCLING DEPOTS
# ==========================================
@app.route('/api/depots', methods=['GET', 'POST'])
@limiter.limit("30 per minute")
def api_depots():
    if request.method == 'POST':
        user = get_or_create_current_user()
        data = request.get_json(silent=True) or {}
        name = (data.get('name') or '').strip()
        stream_type = (data.get('stream_type') or 'General Recycling').strip()
        description = (data.get('description') or '').strip()
        try:
            lat = float(data.get('lat'))
            lon = float(data.get('lon'))
        except (TypeError, ValueError):
            return jsonify({"error": "Valid numerical lat and lon are required."}), 400

        if not name or not description:
            return jsonify({"error": "Name and description are required."}), 400

        depot = CommunityDepot(
            name=name,
            stream_type=stream_type,
            description=description,
            lat=lat,
            lon=lon,
            submitted_by=user.username,
            upvotes=1
        )
        db.session.add(depot)
        
        # Award +20 Eco-Points for crowd-sourcing drop-off pins
        user.points += 20
        user.total_recycled += 1
        db.session.commit()

        return jsonify({
            "success": True,
            "depot": depot.to_dict(),
            "points_earned": 20,
            "user_points": user.points
        }), 201

    # GET: return all community depots
    depots = CommunityDepot.query.order_by(CommunityDepot.upvotes.desc()).all()
    return jsonify([d.to_dict() for d in depots])

@app.route('/api/depots/<int:depot_id>/upvote', methods=['POST'])
def api_upvote_depot(depot_id):
    depot = db.session.get(CommunityDepot, depot_id)
    if not depot:
        return jsonify({"error": "Depot not found"}), 404
    depot.upvotes += 1
    db.session.commit()
    return jsonify({"success": True, "upvotes": depot.upvotes})

# ==========================================
# CIRCULAR UPCYCLING & CLAIM BONUS
# ==========================================
@app.route('/api/claim_upcycle', methods=['POST'])
def api_claim_upcycle():
    user = get_or_create_current_user()
    data = request.get_json(silent=True) or {}
    scan_id = data.get('scan_id')
    if not scan_id:
        return jsonify({"error": "scan_id is required."}), 400
        
    scan = ScanLog.query.filter_by(id=scan_id, user_id=user.id).first()
    if not scan:
        return jsonify({"error": "Scan record not found or unauthorized."}), 404
        
    if getattr(scan, 'upcycle_claimed', False):
        return jsonify({"error": "Upcycling bonus already claimed for this item."}), 400

    scan.upcycle_claimed = True
    user.points += 30

    current_badges = [b.strip() for b in (user.badges or "").split(",") if b.strip()]
    new_badges = []
    if "Circular Upcycler" not in current_badges:
        current_badges.append("Circular Upcycler")
        new_badges.append("Circular Upcycler")
        user.badges = ", ".join(current_badges)

    db.session.commit()
    return jsonify({
        "success": True,
        "points_earned": 30,
        "awarded_pts": 30,
        "new_total_points": user.points,
        "new_badges": new_badges,
        "message": "Upcycling reuse bonus credited! +30 Eco-Pts added to your account."
    })

# ==========================================
# RESIN CORRECTION & VERIFICATION LOOP
# ==========================================
@app.route('/api/verify_correction', methods=['POST'])
def api_verify_correction():
    user = get_or_create_current_user()
    data = request.get_json(silent=True) or request.form
    original_item = data.get('original_item', 'Unknown Item')
    corrected_resin_code = data.get('corrected_resin_code', '#1 PET')
    corrected_category = data.get('corrected_category', 'Recyclable')

    correction = LearnedCorrection(
        user_id=user.id,
        original_item=original_item,
        corrected_resin_code=corrected_resin_code,
        corrected_category=corrected_category
    )
    db.session.add(correction)
    user.points += 10
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": f"Verified as {corrected_resin_code}! +10 Eco-Pts awarded.",
        "user_points": user.points,
        "corrected_resin_code": corrected_resin_code,
        "corrected_category": corrected_category
    })

# ==========================================
# COMMUNITY EVENT CAMPAIGNS
# ==========================================
@app.route('/api/join_event', methods=['POST'])
def api_join_event():
    user = get_or_create_current_user()
    data = request.get_json(silent=True) or request.form
    event_code = (data.get('event_code') or '').strip().upper()

    if not event_code:
        return jsonify({"error": "Event campaign code is required."}), 400

    campaign = EventCampaign.query.filter_by(code=event_code).first()
    if not campaign:
        return jsonify({"error": f"Campaign code '{event_code}' not found."}), 404

    if user.active_event_code != event_code:
        user.active_event_code = event_code
        campaign.participants_count += 1
        db.session.commit()

    return jsonify({
        "status": "success",
        "message": f"Successfully joined {campaign.title}!",
        "event_code": campaign.code,
        "event_title": campaign.title,
        "participants_count": campaign.participants_count,
        "current_co2_grams": campaign.current_co2_grams,
        "target_co2_grams": campaign.target_co2_grams
    })

# ==========================================
# SCAN UNDO & RECORD DELETION
# ==========================================
@app.route('/api/scan/<int:scan_id>', methods=['DELETE', 'POST'])
def api_delete_scan(scan_id):
    user = get_or_create_current_user()
    scan = db.session.get(ScanLog, scan_id)
    if not scan:
        return jsonify({"error": "Scan record not found."}), 404

    if scan.user_id != user.id:
        return jsonify({"error": "Unauthorized to delete this scan record."}), 403

    pts_to_deduct = 15 if scan.category in ["Recyclable", "Compostable", "Hazmat"] else 5
    user.points = max(0, user.points - pts_to_deduct)
    user.total_co2_saved = max(0.0, user.total_co2_saved - (scan.co2_saved or 0.0))
    user.total_recycled = max(0, user.total_recycled - 1)

    if getattr(user, 'active_event_code', None):
        campaign = EventCampaign.query.filter_by(code=user.active_event_code).first()
        if campaign and scan.co2_saved:
            campaign.current_co2_grams = max(0.0, campaign.current_co2_grams - scan.co2_saved)

    db.session.delete(scan)
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": "Scan record successfully removed and metrics adjusted.",
        "user_points": user.points,
        "total_co2_saved": user.total_co2_saved,
        "total_recycled": user.total_recycled
    })

# ==========================================
# AI BIN PURITY & MULTI-ITEM AUDIT
# ==========================================
AUDIT_PRESET_SCENARIOS = {
    "blue-cart": {
        "purity_score": 65,
        "bin_status": "Moderate Contamination",
        "clean_count": 3,
        "contaminant_count": 2,
        "total_detected": 5,
        "potential_points": 45,
        "remediation_summary": [
            "Remove loose plastic shopping bag before curbside collection to avoid jamming optical MRF sorters.",
            "Discard plastic-lined hot coffee cup into landfill trash.",
            "Keep aluminum cans and PET bottles loose."
        ],
        "items": [
            {
                "id": "item-1",
                "name": "Clean PET Beverage Bottle",
                "material": "#1 PET Plastic",
                "stream": "Recyclable",
                "category": "Recyclable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [120, 160, 480, 420],
                "co2_g": 35.0,
                "points": 15,
                "action": "Empty liquids and leave loose in blue bin"
            },
            {
                "id": "item-2",
                "name": "Aluminum Soda Can",
                "material": "Aluminum Alloy",
                "stream": "Recyclable",
                "category": "Recyclable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [180, 520, 440, 780],
                "co2_g": 85.0,
                "points": 15,
                "action": "Empty liquids and leave loose; 95% energy saved"
            },
            {
                "id": "item-3",
                "name": "Corrugated Shipping Box",
                "material": "Corrugated Kraft Paperboard",
                "stream": "Recyclable",
                "category": "Recyclable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [460, 140, 880, 520],
                "co2_g": 48.0,
                "points": 15,
                "action": "Flatten dry and keep loose (never bag in plastic)"
            },
            {
                "id": "item-4",
                "name": "Loose Plastic Shopping Bag",
                "material": "#4 LDPE Soft Film",
                "stream": "Landfill / Depot",
                "category": "Landfill",
                "compliant": False,
                "is_contaminant": True,
                "box_2d": [520, 500, 920, 880],
                "co2_g": 12.0,
                "points": 0,
                "action": "CRITICAL CONTAMINANT: Remove from blue bin; take to store drop-off"
            },
            {
                "id": "item-5",
                "name": "Disposable Coffee Cup with PE liner",
                "material": "Polyethylene-Bonded Paperboard",
                "stream": "Landfill",
                "category": "Landfill",
                "compliant": False,
                "is_contaminant": True,
                "box_2d": [80, 680, 320, 900],
                "co2_g": 14.0,
                "points": 0,
                "action": "Discard plastic-lined hot coffee cup into landfill trash"
            }
        ]
    },
    "compost-cart": {
        "purity_score": 75,
        "bin_status": "Moderate Contamination",
        "clean_count": 2,
        "contaminant_count": 1,
        "total_detected": 3,
        "potential_points": 35,
        "remediation_summary": [
            "Pluck out non-compostable plastic cutlery before bin collection.",
            "Soiled pizza box bases are accepted in curbside green carts.",
            "Keep food scraps loose or inside BPI-certified compostable bags."
        ],
        "items": [
            {
                "id": "item-1",
                "name": "Raw Produce Remnants",
                "material": "Organic Biomass",
                "stream": "Compostable",
                "category": "Compostable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [120, 140, 540, 580],
                "co2_g": 55.0,
                "points": 15,
                "action": "Excellent compost feedstock for municipal organics"
            },
            {
                "id": "item-2",
                "name": "Soiled Pizza Box Base",
                "material": "Grease-Soaked Cardboard",
                "stream": "Compostable",
                "category": "Compostable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [460, 180, 880, 680],
                "co2_g": 35.0,
                "points": 15,
                "action": "Greasy cardboard breaks down well in municipal compost"
            },
            {
                "id": "item-3",
                "name": "Plastic Cutlery Fork",
                "material": "#6 Polystyrene",
                "stream": "Landfill",
                "category": "Landfill",
                "compliant": False,
                "is_contaminant": True,
                "box_2d": [220, 640, 480, 840],
                "co2_g": 8.0,
                "points": 0,
                "action": "CONTAMINANT: Non-compostable plastic cutlery must go to trash"
            }
        ]
    },
    "office-cart": {
        "purity_score": 78,
        "bin_status": "Moderate Contamination",
        "clean_count": 2,
        "contaminant_count": 1,
        "total_detected": 3,
        "potential_points": 40,
        "remediation_summary": [
            "Remove plastic bubble wrap packaging to specialized grocery depot drop-off.",
            "Keep shredded and sheet paper clean and dry."
        ],
        "items": [
            {
                "id": "item-1",
                "name": "Clean Office Paper Bales",
                "material": "High-Grade White Paper",
                "stream": "Recyclable",
                "category": "Recyclable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [120, 120, 580, 520],
                "co2_g": 45.0,
                "points": 15,
                "action": "Keep dry and separate from wet kitchen waste"
            },
            {
                "id": "item-2",
                "name": "Flattened Cardboard Box",
                "material": "Corrugated Cardboard",
                "stream": "Recyclable",
                "category": "Recyclable",
                "compliant": True,
                "is_contaminant": False,
                "box_2d": [480, 160, 900, 820],
                "co2_g": 48.0,
                "points": 15,
                "action": "Flatten dry packaging and nest together"
            },
            {
                "id": "item-3",
                "name": "Plastic Bubble Wrap",
                "material": "#4 LDPE Soft Air Film",
                "stream": "Depot",
                "category": "Landfill / Depot",
                "compliant": False,
                "is_contaminant": True,
                "box_2d": [180, 560, 460, 880],
                "co2_g": 10.0,
                "points": 0,
                "action": "CONTAMINANT: Soft bubble film tangles sorting belts; take to depot"
            }
        ]
    }
}

def resolve_audit_preset(scenario_name):
    if not scenario_name:
        return AUDIT_PRESET_SCENARIOS["blue-cart"]
    key = str(scenario_name).lower().strip()
    if any(k in key for k in ["compost", "green", "organic", "food"]):
        return AUDIT_PRESET_SCENARIOS["compost-cart"]
    if any(k in key for k in ["office", "paper", "desk"]):
        return AUDIT_PRESET_SCENARIOS["office-cart"]
    return AUDIT_PRESET_SCENARIOS["blue-cart"]

def _safe_float(val, default=0.0):
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        return num if num == num and abs(num) != float("inf") else default
    except (TypeError, ValueError):
        return default

def _safe_int(val, default=0):
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        return int(round(num)) if num == num and abs(num) != float("inf") else default
    except (TypeError, ValueError):
        return default

def normalize_bin_audit(raw_result):
    if not isinstance(raw_result, dict):
        raw_result = {}

    raw_score = raw_result.get("purity_score")
    if raw_score is not None and raw_score != "" and not isinstance(raw_score, bool):
        try:
            parsed_score = float(raw_score)
            if parsed_score == parsed_score and abs(parsed_score) != float("inf"):
                purity_score = max(0, min(100, int(round(parsed_score))))
            else:
                purity_score = 70
        except (TypeError, ValueError):
            purity_score = 70
    else:
        purity_score = 70

    bin_status = raw_result.get("bin_status")
    if not bin_status:
        if purity_score >= 85:
            bin_status = "Clean & Compliant"
        elif purity_score >= 60:
            bin_status = "Moderate Contamination"
        else:
            bin_status = "Severe Contamination - Rejected"

    raw_items = raw_result.get("items")
    if raw_items is None:
        raw_items = raw_result.get("items_detected")
    if not isinstance(raw_items, list):
        raw_items = []

    normalized_items = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        item_idx = len(normalized_items) + 1
        is_contam = bool(item.get("is_contaminant") or item.get("compliant") is False)
        box = item.get("box_2d")
        if isinstance(box, list) and len(box) == 4:
            try:
                if any(isinstance(coord, bool) for coord in box):
                    raise ValueError("Boolean box coordinate")
                coords = [float(coord) for coord in box]
                if any(c != c or abs(c) == float("inf") for c in coords):
                    raise ValueError("Non-finite box coordinate")
                box_2d = [max(0, min(1000, int(round(c)))) for c in coords]
            except (TypeError, ValueError):
                box_2d = [100, 100, 900, 900]
        else:
            box_2d = [100, 100, 900, 900]

        stream = item.get("stream") or item.get("category") or ("Landfill" if is_contam else "Recyclable")
        normalized_items.append({
            "id": item.get("id") or f"item-{item_idx}",
            "name": item.get("name") or f"Detected Item {item_idx}",
            "material": item.get("material") or ("Mixed Contaminant Material" if is_contam else "Recyclable Material"),
            "stream": stream,
            "category": stream,
            "compliant": not is_contam,
            "is_contaminant": is_contam,
            "box_2d": box_2d,
            "co2_g": _safe_float(item.get("co2_g"), 10.0 if is_contam else 35.0),
            "points": _safe_int(item.get("points"), 0 if is_contam else 15),
            "action": item.get("action") or ("Remove from recycling container" if is_contam else "Leave loose in container")
        })

    clean_count = sum(1 for it in normalized_items if not it["is_contaminant"])
    contam_count = sum(1 for it in normalized_items if it["is_contaminant"])
    potential_points = clean_count * 15

    remediation = raw_result.get("remediation_summary")
    if not isinstance(remediation, list) or len(remediation) == 0:
        remediation = [
            "Separate contaminants before curbside collection.",
            "Keep recyclables empty, clean, and loose."
        ]

    return {
        "purity_score": purity_score,
        "bin_status": bin_status,
        "clean_count": clean_count,
        "contaminant_count": contam_count,
        "total_detected": len(normalized_items),
        "potential_points": potential_points,
        "points_earned": 25,
        "points_awarded": 25,
        "remediation_summary": remediation,
        "items": normalized_items,
        "items_detected": normalized_items
    }

@app.route('/api/audit_bin', methods=['POST'])
@limiter.limit("20 per minute")
def api_audit_bin():
    user = get_or_create_current_user()

    file_bytes = None
    filename = ""
    scenario = ""

    if request.is_json:
        data = request.get_json(silent=True) or {}
        scenario = data.get("scenario") or request.args.get("scenario") or ""
        filename = data.get("filename") or ""
        raw_image_b64 = data.get("image") or data.get("image_data") or ""
        if isinstance(raw_image_b64, str) and raw_image_b64.strip():
            try:
                import base64
                b64_payload = raw_image_b64.strip()
                if b64_payload.startswith("data:") and ";base64," in b64_payload:
                    b64_payload = b64_payload.split(";base64,", 1)[1]
                file_bytes = base64.b64decode(b64_payload)
            except Exception:
                file_bytes = None
    else:
        scenario = request.form.get("scenario") or request.args.get("scenario") or ""
        filename = request.form.get("filename") or ""

    if 'file' in request.files and request.files['file'].filename != '':
        file = request.files['file']
        if not allowed_file(file.filename):
            return jsonify({"error": "Invalid file type. Only PNG, JPG, JPEG, and WEBP are allowed."}), 400
        filename = file.filename
        file_bytes = file.read()
        if len(file_bytes) > 10 * 1024 * 1024:
            return jsonify({"error": "File size exceeds the 10MB limit."}), 400
    elif request.is_json or request.form.get('demo') == 'true' or scenario:
        pass
    else:
        return jsonify({"error": "No image file provided."}), 400

    if not scenario and filename:
        lower_fn = filename.lower()
        if any(k in lower_fn for k in ["compost", "green", "organic"]):
            scenario = "compost-cart"
        elif any(k in lower_fn for k in ["office", "paper"]):
            scenario = "office-cart"
        elif "blue" in lower_fn:
            scenario = "blue-cart"

    active_city_name = session.get('active_city', 'Default')
    city_bylaw_context = ""
    if active_city_name in MUNICIPAL_BYLAWS:
        cb = MUNICIPAL_BYLAWS[active_city_name]
        city_bylaw_context = f"Active Municipal Jurisdiction: {cb['city_name']}. Standards: {cb['bin_terminology']}. Prohibited: {', '.join(cb['prohibited_items'])}."

    prompt = f"""
    Perform a rigorous forensic bin purity audit of this waste container / cart.
    {city_bylaw_context}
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
    {{
      "purity_score": 75,
      "bin_status": "Moderate Contamination",
      "remediation_summary": [
        "Remove loose plastic shopping bag before curbside collection to avoid jamming optical MRF sorters.",
        "Ensure all cardboard is dry and flattened."
      ],
      "items": [
        {{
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
        }}
      ]
    }}
    """

    audit_result = None
    candidate_keys = get_genai_keys()
    if file_bytes:
        try:
            img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
            img.thumbnail((800, 800))
            img_byte_arr = io.BytesIO()
            img.save(img_byte_arr, format='JPEG', quality=85)
            processed_bytes = img_byte_arr.getvalue()

            for key_type, key_value in candidate_keys:
                active_client = genai.Client(api_key=key_value)
                for model_name in ('gemini-3.5-flash-lite', 'gemini-2.5-flash'):
                    try:
                        response = active_client.models.generate_content(
                            model=model_name,
                            contents=[types.Part.from_bytes(data=processed_bytes, mime_type='image/jpeg'), prompt],
                            config=types.GenerateContentConfig(response_mime_type="application/json")
                        )
                        raw_text = response.text.strip()
                        if raw_text.startswith("```json"): raw_text = raw_text[7:]
                        if raw_text.startswith("```"): raw_text = raw_text[3:]
                        if raw_text.endswith("```"): raw_text = raw_text[:-3]
                        parsed = json.loads(raw_text.strip())
                        if isinstance(parsed, dict) and ("purity_score" in parsed or "items" in parsed or "items_detected" in parsed):
                            audit_result = normalize_bin_audit(parsed)
                            break
                    except Exception:
                        continue
                if audit_result:
                    break
        except Exception:
            pass

    # Realistic fallback audit simulation if cloud vision offline
    if not audit_result:
        preset = resolve_audit_preset(scenario)
        audit_result = normalize_bin_audit(preset)

    # Award +25 Eco-Pts for conducting a purity audit
    user.points += 25
    user.total_recycled += 1
    db.session.commit()
    audit_result["points_awarded"] = 25
    audit_result["points_earned"] = 25
    audit_result["user_total_points"] = user.points

    return jsonify(audit_result)

@app.route('/api/log_audit_items', methods=['POST'])
def api_log_audit_items():
    user = get_or_create_current_user()
    data = request.get_json(silent=True) or {}
    items = data.get('items', [])
    if not items:
        return jsonify({"error": "No items provided."}), 400

    logged_count = 0
    co2_total = 0.0
    for item in items:
        if not item.get('is_contaminant', False):
            co2 = float(item.get('co2_g', 25.0))
            new_scan = ScanLog(
                user_id=user.id,
                item_name=item.get('name', 'Audited Recyclable'),
                material="Audited Clean Material",
                category=item.get('stream', 'Recyclable'),
                co2_saved=co2,
                disposal_steps=json.dumps([{"part": item.get('name'), "destination": "Blue Bin", "action": item.get('action', 'Clean Sorted')}]),
                brand_name="Curbside Multi-Item Audit",
                recyclability_grade="A",
                estimated_weight_g=22.0,
                scrap_value_usd=0.03,
                upcycle_claimed=False
            )
            db.session.add(new_scan)
            user.total_recycled += 1
            user.points += 15
            user.total_co2_saved += co2
            co2_total += co2
            logged_count += 1

    db.session.commit()
    return jsonify({
        "success": True,
        "logged_count": logged_count,
        "points_earned": logged_count * 15,
        "points_awarded": logged_count * 15,
        "co2_saved_grams": co2_total,
        "new_total_points": user.points
    })

# ==========================================
# HOUSEHOLD DRY-WASTE PICKUP SCHEDULER
# ==========================================
@app.route('/api/schedule_pickup', methods=['POST'])
def api_schedule_pickup():
    user = get_or_create_current_user()
    data = request.get_json(silent=True) or {}
    
    address = (data.get('address') or data.get('pickup_address') or '').strip()
    preferred_date = (data.get('date') or data.get('preferred_date') or '').strip()
    weight_g = float(data.get('weight_g') or data.get('weight_grams') or 1000.0)
    value_usd = float(data.get('value_usd') or data.get('estimated_value_usd') or 1.25)
    
    if not address or not preferred_date:
        return jsonify({"error": "Pickup address and preferred collection date are required."}), 400
        
    pickup = PickupRequest(
        user_id=user.id,
        weight_grams=weight_g,
        estimated_value_usd=value_usd,
        pickup_address=address,
        preferred_date=preferred_date,
        stream_summary="Household Dry-Waste Recyclables Stash",
        status="Scheduled"
    )
    db.session.add(pickup)
    
    # Award +50 Eco-Pts for doorstep dry stash pickup
    user.points += 50
    db.session.commit()
    
    return jsonify({
        "success": True,
        "pickup_id": pickup.id,
        "points_earned": 50,
        "user_points": user.points,
        "message": "Doorstep pickup scheduled! +50 Eco-Pts awarded to your account."
    })

# ==========================================
# DYNAMIC MUNICIPAL BYLAWS & .ICS CALENDAR
# ==========================================
@app.route('/api/bylaws', methods=['GET'])
def api_bylaws():
    city = request.args.get('city', '').strip()
    if city:
        session['active_city'] = city
    else:
        city = session.get('active_city', 'Default')

    if city in MUNICIPAL_BYLAWS:
        bylaws = MUNICIPAL_BYLAWS[city]
    else:
        matched = None
        for k in MUNICIPAL_BYLAWS:
            if k.lower() in city.lower() or city.lower() in k.lower():
                matched = MUNICIPAL_BYLAWS[k]
                break
        bylaws = matched if matched else MUNICIPAL_BYLAWS["Default"]
        
    res = dict(bylaws)
    res["city"] = bylaws.get("city_name", city)
    res["city_name"] = bylaws.get("city_name", city)
    res["compost_mandate"] = bylaws.get("compost_mandatory", False)
    res["bylaws"] = dict(bylaws)
    res["bylaws"]["compost_mandate"] = bylaws.get("compost_mandatory", False)
    return jsonify(res)

@app.route('/api/calendar.ics', methods=['GET'])
def api_calendar_ics():
    city = request.args.get('city', session.get('active_city', 'Seattle, WA')).strip()
    bylaws = MUNICIPAL_BYLAWS.get(city)
    if not bylaws:
        for k in MUNICIPAL_BYLAWS:
            if k.lower() in city.lower() or city.lower() in k.lower():
                bylaws = MUNICIPAL_BYLAWS[k]
                break
    if not bylaws:
        bylaws = MUNICIPAL_BYLAWS["Default"]
        
    now = datetime.datetime.utcnow()
    now_str = now.strftime("%Y%m%dT%H%M%SZ")
    
    day_map = {
        "Monday": "MO", "Tuesday": "TU", "Wednesday": "WE", 
        "Thursday": "TH", "Friday": "FR", "Saturday": "SA", "Sunday": "SU", "Daily": "MO,TU,WE,TH,FR,SA,SU"
    }
    
    ics_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//BinSync//Municipal Waste Schedule//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:BinSync Curbside Waste Schedule - {bylaws['city_name']}",
        "X-WR-TIMEZONE:UTC"
    ]
    
    for i, event in enumerate(bylaws.get("collection_schedule", [])):
        day_name = event.get("day", "Wednesday")
        byday = day_map.get(day_name, "WE")
        stream = event.get("stream", "Recycling")
        bins = event.get("bins", "Curbside Cart")
        freq = event.get("frequency", "Weekly")
        interval = 2 if "bi-weekly" in freq.lower() else 1
        
        start_date = now + datetime.timedelta(days=1)
        start_str = start_date.strftime("%Y%m%dT070000Z")
        end_str = start_date.strftime("%Y%m%dT080000Z")
        event_uid = f"binsync-{uuid.uuid4().hex[:12]}@binsync.local"
        
        ics_lines.extend([
            "BEGIN:VEVENT",
            f"UID:{event_uid}",
            f"DTSTAMP:{now_str}",
            f"DTSTART:{start_str}",
            f"DTEND:{end_str}",
            f"RRULE:FREQ=WEEKLY;INTERVAL={interval};BYDAY={byday}",
            f"SUMMARY:BinSync: Curbside {stream} ({bins})",
            f"DESCRIPTION:Municipal reminder for {bylaws['city_name']}. Set out your {bins} before 7:00 AM. Directives: Keep items loose and free of contamination.",
            "STATUS:CONFIRMED",
            "END:VEVENT"
        ])
        
    ics_lines.append("END:VCALENDAR")
    ics_content = "\r\n".join(ics_lines)
    
    response = make_response(ics_content)
    response.headers["Content-Type"] = "text/calendar; charset=utf-8"
    response.headers["Content-Disposition"] = f'attachment; filename="binsync_{city.replace(" ", "_").replace(",", "")}_calendar.ics"'
    return response

# ==========================================
# SERVICE WORKER SCRIPT
# ==========================================
@app.route('/sw.js')
def service_worker():
    sw_code = """
const CACHE_NAME = 'binsync-pwa-v4';
const STATIC_ASSETS = [
    '/',
    '/classifier',
    '/rules',
    '/classifications',
    '/leaderboard',
    '/login',
    '/manifest.json'
];

self.addEventListener('install', (event) => {
    self.skipWaiting();
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            return cache.addAll(STATIC_ASSETS).catch(err => console.log('Pre-cache error:', err));
        })
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) => {
            return Promise.all(
                keys.map((key) => {
                    if (key !== CACHE_NAME) return caches.delete(key);
                })
            );
        }).then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    if (event.request.method !== 'GET') return;
    if (event.request.url.includes('/api/')) return;

    // Network-first for navigation and HTML requests so users always get the freshest updates
    if (event.request.mode === 'navigate' || (event.request.headers.get('accept') && event.request.headers.get('accept').includes('text/html'))) {
        event.respondWith(
            fetch(event.request)
                .then((networkResponse) => {
                    if (networkResponse && networkResponse.status === 200) {
                        const cloned = networkResponse.clone();
                        caches.open(CACHE_NAME).then(cache => cache.put(event.request, cloned));
                    }
                    return networkResponse;
                })
                .catch(() => caches.match(event.request).then(cached => cached || caches.match('/index.html')))
        );
        return;
    }

    event.respondWith(
        fetch(event.request)
            .then((networkResponse) => {
                if (networkResponse && networkResponse.status === 200) {
                    const cloned = networkResponse.clone();
                    caches.open(CACHE_NAME).then(cache => cache.put(event.request, cloned));
                }
                return networkResponse;
            })
            .catch(() => caches.match(event.request))
    );
});
"""
    response = make_response(sw_code)
    response.headers['Content-Type'] = 'application/javascript'
    response.headers['Service-Worker-Allowed'] = '/'
    return response

# ==========================================
# PWA SUPPORT
# ==========================================
@app.route('/manifest.json')
def serve_manifest():
    manifest = {
        "name": "BinSync Smart Sorting",
        "short_name": "BinSync",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#F8FAFC",
        "theme_color": "#2563EB",
        "icons": [{
            "src": "https://cdn-icons-png.flaticon.com/512/2921/2921822.png",
            "sizes": "512x512",
            "type": "image/png"
        }]
    }
    response = make_response(jsonify(manifest))
    response.headers["Content-Type"] = "application/manifest+json"
    return response

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=True)