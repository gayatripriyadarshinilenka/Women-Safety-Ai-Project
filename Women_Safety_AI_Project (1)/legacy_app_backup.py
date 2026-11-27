from datetime import datetime
from functools import wraps
from pathlib import Path
import shutil
import os
import uuid

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from geopy.exc import GeocoderServiceError
from geopy.geocoders import Nominatim
import joblib
import pandas as pd
from sqlalchemy import inspect, text
from twilio.base.exceptions import TwilioException
from twilio.rest import Client
from werkzeug.security import check_password_hash, generate_password_hash


ROOT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ROOT_DIR / "Women_Safety_AI_Project"
if not PROJECT_DIR.exists():
    PROJECT_DIR = ROOT_DIR

ROOT_INSTANCE_DIR = PROJECT_DIR / "instance"
BACKEND_INSTANCE_DIR = PROJECT_DIR / "backend" / "instance"
ROOT_INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
MODEL_PATH = PROJECT_DIR / "saved_models" / "road_model.pkl"
CRIME_DATA_PATH = PROJECT_DIR / "datasets" / "processed_crime_data.csv"
FRONTEND_DIR = PROJECT_DIR / "frontend"
TEMPLATES_DIR = FRONTEND_DIR / "templates"

app = Flask(__name__, instance_path=str(ROOT_INSTANCE_DIR), instance_relative_config=False)
CORS(app)

app.config["SECRET_KEY"] = os.environ.get("APP_SECRET_KEY", "women-safety-dev-key")
ROOT_DB_PATH = ROOT_INSTANCE_DIR / "safety.db"
BACKEND_DB_PATH = BACKEND_INSTANCE_DIR / "safety.db"
if not ROOT_DB_PATH.exists() and BACKEND_DB_PATH.exists():
    shutil.copy2(BACKEND_DB_PATH, ROOT_DB_PATH)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{ROOT_DB_PATH}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(30), nullable=True)
    emergency_contact = db.Column(db.String(30), nullable=True)
    token = db.Column(db.String(64), unique=True, nullable=True)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def issue_token(self):
        self.token = uuid.uuid4().hex
        return self.token


class SafetyLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    state = db.Column(db.String(120), nullable=True)
    district = db.Column(db.String(120), nullable=True)
    road_risk = db.Column(db.Integer, nullable=False, default=1)
    crime_risk = db.Column(db.Integer, nullable=False, default=1)
    risk = db.Column(db.Integer, nullable=False)
    source = db.Column(db.String(40), nullable=False, default="check_safety")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class EmergencyAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    message = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(40), nullable=False, default="simulated")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


def normalize_text(value):
    if value is None:
        return ""
    return " ".join(str(value).strip().upper().split())


def load_road_model():
    if MODEL_PATH.exists():
        try:
            return joblib.load(MODEL_PATH)
        except Exception as exc:
            print(f"Warning: could not load road model from {MODEL_PATH}: {exc}")
            return None
    return None


def load_crime_lookup():
    if not CRIME_DATA_PATH.exists():
        return {}

    crime_df = pd.read_csv(CRIME_DATA_PATH)
    crime_df["STATE_KEY"] = crime_df["STATE/UT"].map(normalize_text)
    crime_df["DISTRICT_KEY"] = crime_df["DISTRICT"].map(normalize_text)
    crime_df["crime_score"] = pd.to_numeric(crime_df["crime_score"], errors="coerce").fillna(1).astype(int)

    if "YEAR" in crime_df.columns:
        crime_df["YEAR"] = pd.to_numeric(crime_df["YEAR"], errors="coerce").fillna(0).astype(int)
        crime_df = crime_df.sort_values(["STATE_KEY", "DISTRICT_KEY", "YEAR"], ascending=[True, True, False])

    lookup = {}
    for _, row in crime_df.drop_duplicates(["STATE_KEY", "DISTRICT_KEY"]).iterrows():
        lookup[(row["STATE_KEY"], row["DISTRICT_KEY"])] = int(row["crime_score"])
    return lookup


road_model = load_road_model()
crime_lookup = load_crime_lookup()
geolocator = Nominatim(user_agent="women_safety_app")

account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
twilio_from = os.environ.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
twilio_to = os.environ.get("TWILIO_WHATSAPP_TO")
twilio_client = Client(account_sid, auth_token) if account_sid and auth_token else None


def bootstrap_admin():
    admin_email = "admin@womensafety.local"
    if User.query.filter_by(email=admin_email).first():
        return

    admin = User(
        full_name="System Admin",
        email=admin_email,
        phone="0000000000",
        emergency_contact="0000000000",
        is_admin=True,
    )
    admin.set_password("admin123")
    admin.issue_token()
    db.session.add(admin)
    db.session.commit()


def migrate_legacy_tables():
    inspector = inspect(db.engine)
    if "safety_log" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("safety_log")}
    statements = []

    if "user_id" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN user_id INTEGER")
    if "state" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN state VARCHAR(120)")
    if "district" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN district VARCHAR(120)")
    if "road_risk" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN road_risk INTEGER DEFAULT 1")
    if "crime_risk" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN crime_risk INTEGER DEFAULT 1")
    if "source" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN source VARCHAR(40) DEFAULT 'check_safety'")
    if "created_at" not in existing_columns:
        statements.append("ALTER TABLE safety_log ADD COLUMN created_at DATETIME")

    if not statements:
        return

    with db.engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))

        connection.execute(
            text(
                """
                UPDATE safety_log
                SET created_at = COALESCE(created_at, timestamp)
                WHERE created_at IS NULL
                """
            )
        )


with app.app_context():
    db.create_all()
    migrate_legacy_tables()
    bootstrap_admin()


def current_user(optional=False):
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "").strip()
    if not token:
        token = request.args.get("token", "").strip()
    if not token and request.is_json:
        token = str((request.get_json(silent=True) or {}).get("token", "")).strip()

    user = User.query.filter_by(token=token).first() if token else None
    if user or optional:
        return user
    return None


def auth_required(admin_only=False):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                return jsonify({"error": "Authentication required"}), 401
            if admin_only and not user.is_admin:
                return jsonify({"error": "Admin access required"}), 403
            return func(user, *args, **kwargs)

        return wrapper

    return decorator


def parse_location_payload(data):
    latitude = data.get("latitude", data.get("lat"))
    longitude = data.get("longitude", data.get("lon"))
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return None, None
    return latitude, longitude


def build_road_features(latitude, longitude):
    hour = datetime.now().hour
    visibility = 800 if 6 <= hour <= 18 else 350
    lighting = 0 if 6 <= hour <= 18 else 2
    road_condition = 1 if abs(latitude + longitude) % 2 > 1 else 0
    speed_limit = 40 + int(abs(latitude * longitude)) % 30
    casualties = 0 if lighting == 0 else 1

    return pd.DataFrame(
        [[casualties, visibility, speed_limit, hour, lighting, road_condition]],
        columns=[
            "Num_Casualties",
            "Visibility",
            "Speed_Limit",
            "hour",
            "lighting",
            "road_condition",
        ],
    )


def infer_road_risk(latitude, longitude):
    features = build_road_features(latitude, longitude)
    hour = datetime.now().hour

    if road_model is not None:
        try:
            prediction = int(road_model.predict(features)[0])
            if prediction in (0, 1, 2):
                return prediction
            if prediction == 1:
                return 2 if int(features.iloc[0]["lighting"]) == 2 else 1
            return 0
        except Exception:
            pass

    if 18 <= hour < 22:
        return 1
    if hour >= 22 or hour < 6:
        return 2

    row = features.iloc[0]
    if row["lighting"] == 2 and row["Visibility"] <= 400:
        return 2
    if row["Visibility"] < 700 or row["road_condition"] == 1:
        return 1
    return 0


def reverse_geocode(latitude, longitude):
    try:
        location = geolocator.reverse(f"{latitude},{longitude}", exactly_one=True, language="en")
    except (GeocoderServiceError, ValueError):
        return "Unknown", "Unknown"

    if not location:
        return "Unknown", "Unknown"

    address = location.raw.get("address", {})
    state = (
        address.get("state")
        or address.get("region")
        or address.get("state_district")
        or "Unknown"
    )
    district = (
        address.get("county")
        or address.get("city_district")
        or address.get("state_district")
        or address.get("city")
        or "Unknown"
    )
    return state, district


def lookup_crime_risk(state, district):
    state_key = normalize_text(state)
    district_key = normalize_text(district)
    if (state_key, district_key) in crime_lookup:
        return int(crime_lookup[(state_key, district_key)])

    state_matches = [score for (stored_state, _), score in crime_lookup.items() if stored_state == state_key]
    if state_matches:
        return int(round(sum(state_matches) / len(state_matches)))
    return 1


def send_whatsapp_alert(message):
    if not twilio_client or not twilio_to:
        return "simulated"

    try:
        twilio_client.messages.create(from_=twilio_from, body=message, to=twilio_to)
        return "sent"
    except TwilioException:
        return "failed"


def serialize_user(user):
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "emergency_contact": user.emergency_contact,
        "is_admin": user.is_admin,
        "token": user.token,
    }


def safety_response(latitude, longitude, user=None, test_mode=False, source="check_safety"):
    state, district = reverse_geocode(latitude, longitude)
    road_risk = 2 if test_mode else infer_road_risk(latitude, longitude)
    crime_risk = lookup_crime_risk(state, district)
    final_risk = max(road_risk, crime_risk)

    log = SafetyLog(
        user_id=user.id if user else None,
        latitude=latitude,
        longitude=longitude,
        state=state,
        district=district,
        road_risk=road_risk,
        crime_risk=crime_risk,
        risk=final_risk,
        source=source,
    )
    db.session.add(log)

    alert_status = None
    if final_risk == 2:
        message = f"Unsafe area detected. Location: {latitude}, {longitude}"
        alert_status = send_whatsapp_alert(message)
        db.session.add(
            EmergencyAlert(
                user_id=user.id if user else None,
                latitude=latitude,
                longitude=longitude,
                message=message,
                status=alert_status,
            )
        )

    db.session.commit()

    return {
        "state": state,
        "district": district,
        "road_risk": road_risk,
        "crime_risk": crime_risk,
        "risk": final_risk,
        "alert_status": alert_status,
    }


def serve_frontend_file(filename):
    return send_from_directory(TEMPLATES_DIR, filename)


@app.route("/")
def home():
    return serve_frontend_file("index.html")


@app.route("/index.html")
def home_page():
    return serve_frontend_file("index.html")


@app.route("/login.html")
def login_page():
    return serve_frontend_file("login.html")


@app.route("/register.html")
def register_page():
    return serve_frontend_file("register.html")


@app.route("/admin.html")
def admin_page():
    return serve_frontend_file("admin.html")


@app.route("/dashboard.html")
def dashboard_page():
    return serve_frontend_file("dashboard.html")


@app.route("/safety.html")
def safety_page():
    return serve_frontend_file("safety.html")


@app.route("/sos.html")
def sos_page():
    return serve_frontend_file("sos.html")


@app.route("/verify.html")
def verify_page():
    return serve_frontend_file("verify.html")


@app.route("/style.css")
def style_css():
    return send_from_directory(FRONTEND_DIR / "style", "common.css")


@app.route("/style/<path:filename>")
def style_file(filename):
    return send_from_directory(FRONTEND_DIR / "style", filename)


@app.route("/script.js")
def script_js():
    return send_from_directory(FRONTEND_DIR, "script.js")


@app.route("/background-doodles.svg")
def background_svg():
    return send_from_directory(FRONTEND_DIR, "background-doodles.svg")


@app.route("/api/status")
def api_status():
    return jsonify(
        {
            "message": "Women Safety backend running",
            "default_admin_email": "admin@womensafety.local",
            "default_admin_password": "admin123",
        }
    )


@app.route("/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    full_name = str(data.get("full_name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", "")).strip()
    phone = str(data.get("phone", "")).strip()
    emergency_contact = str(data.get("emergency_contact", "")).strip()

    if not full_name or not email or not password:
        return jsonify({"error": "Full name, email, and password are required"}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": "User already exists"}), 409

    user = User(
        full_name=full_name,
        email=email,
        phone=phone,
        emergency_contact=emergency_contact,
    )
    user.set_password(password)
    user.issue_token()
    db.session.add(user)
    db.session.commit()

    return jsonify({"message": "Registration successful", "user": serialize_user(user)}), 201


@app.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", "")).strip()

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid email or password"}), 401

    user.issue_token()
    db.session.commit()
    return jsonify({"message": "Login successful", "user": serialize_user(user)})


@app.route("/auth/me", methods=["GET"])
@auth_required()
def me(user):
    return jsonify({"user": serialize_user(user)})


@app.route("/auth/logout", methods=["POST"])
@auth_required()
def logout(user):
    user.issue_token()
    db.session.commit()
    return jsonify({"message": "Logged out successfully"})


@app.route("/check_safety", methods=["POST"])
def check_safety():
    data = request.get_json(silent=True) or {}
    latitude, longitude = parse_location_payload(data)
    if latitude is None or longitude is None:
        return jsonify({"error": "Valid latitude and longitude are required"}), 400

    user = current_user(optional=True)
    result = safety_response(
        latitude,
        longitude,
        user=user,
        test_mode=bool(data.get("test_mode")),
        source="check_safety",
    )
    return jsonify(result)


@app.route("/predict", methods=["POST"])
def predict():
    data = request.get_json(silent=True) or {}
    latitude, longitude = parse_location_payload(data)
    if latitude is None or longitude is None:
        return jsonify({"error": "Valid latitude and longitude are required"}), 400

    user = current_user(optional=True)
    result = safety_response(
        latitude,
        longitude,
        user=user,
        test_mode=bool(data.get("test_mode")),
        source="predict",
    )
    return jsonify(result)


@app.route("/emergency", methods=["POST"])
def emergency():
    data = request.get_json(silent=True) or {}
    latitude, longitude = parse_location_payload(data)
    if latitude is None or longitude is None:
        return jsonify({"error": "Valid latitude and longitude are required"}), 400

    user = current_user(optional=True)
    message = f"SOS triggered. Immediate help requested at {latitude}, {longitude}"
    status = send_whatsapp_alert(message)
    db.session.add(
        EmergencyAlert(
            user_id=user.id if user else None,
            latitude=latitude,
            longitude=longitude,
            message=message,
            status=status,
        )
    )
    db.session.add(
        SafetyLog(
            user_id=user.id if user else None,
            latitude=latitude,
            longitude=longitude,
            state="Unknown",
            district="Unknown",
            road_risk=2,
            crime_risk=2,
            risk=2,
            source="emergency",
        )
    )
    db.session.commit()
    return jsonify({"message": "SOS processed", "risk": 2, "alert_status": status})


@app.route("/dashboard/summary", methods=["GET"])
@auth_required()
def dashboard_summary(user):
    log_count = SafetyLog.query.filter_by(user_id=user.id).count()
    latest_log = (
        SafetyLog.query.filter_by(user_id=user.id)
        .order_by(SafetyLog.created_at.desc())
        .first()
    )
    alert_count = EmergencyAlert.query.filter_by(user_id=user.id).count()

    return jsonify(
        {
            "user": serialize_user(user),
            "summary": {
                "checks": log_count,
                "alerts": alert_count,
                "latest_risk": latest_log.risk if latest_log else None,
                "latest_location": (
                    {"state": latest_log.state, "district": latest_log.district}
                    if latest_log
                    else None
                ),
            },
        }
    )


@app.route("/dashboard/history", methods=["GET"])
@auth_required()
def dashboard_history(user):
    logs = (
        SafetyLog.query.filter_by(user_id=user.id)
        .order_by(SafetyLog.created_at.desc())
        .limit(20)
        .all()
    )
    history = [
        {
            "id": log.id,
            "latitude": log.latitude,
            "longitude": log.longitude,
            "state": log.state,
            "district": log.district,
            "road_risk": log.road_risk,
            "crime_risk": log.crime_risk,
            "risk": log.risk,
            "source": log.source,
            "created_at": log.created_at.isoformat(),
        }
        for log in logs
    ]
    return jsonify({"history": history})


@app.route("/dashboard/history", methods=["DELETE"])
@auth_required()
def clear_dashboard_history(user):
    SafetyLog.query.filter_by(user_id=user.id).delete()
    EmergencyAlert.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    return jsonify({"message": "History cleared"})


@app.route("/admin/overview", methods=["GET"])
@auth_required(admin_only=True)
def admin_overview(user):
    latest_logs = SafetyLog.query.order_by(SafetyLog.created_at.desc()).limit(10).all()
    latest_alerts = EmergencyAlert.query.order_by(EmergencyAlert.created_at.desc()).limit(10).all()

    return jsonify(
        {
            "admin": serialize_user(user),
            "stats": {
                "users": User.query.count(),
                "safety_checks": SafetyLog.query.count(),
                "high_risk_checks": SafetyLog.query.filter_by(risk=2).count(),
                "alerts": EmergencyAlert.query.count(),
            },
            "recent_checks": [
                {
                    "id": log.id,
                    "state": log.state,
                    "district": log.district,
                    "risk": log.risk,
                    "source": log.source,
                    "created_at": log.created_at.isoformat(),
                }
                for log in latest_logs
            ],
            "recent_alerts": [
                {
                    "id": alert.id,
                    "message": alert.message,
                    "status": alert.status,
                    "created_at": alert.created_at.isoformat(),
                }
                for alert in latest_alerts
            ],
        }
    )


if __name__ == "__main__":
    app.run(debug=True)
