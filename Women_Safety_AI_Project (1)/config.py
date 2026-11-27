from pathlib import Path
import os


class Config:
    BASE_DIR = Path(__file__).resolve().parent
    INSTANCE_PATH = BASE_DIR / "instance"
    DB_PATH = INSTANCE_PATH / "safety.db"
    LEGACY_DB_PATH = BASE_DIR / "Women_Safety_AI_Project" / "instance" / "safety.db"
    MODEL_PATH = BASE_DIR / "saved_models" / "road_model.pkl"
    CRIME_DATA_PATH = BASE_DIR / "datasets" / "processed_crime_data.csv"
    PROFILE_UPLOAD_DIR = BASE_DIR / "app" / "static" / "images" / "profiles"

    SECRET_KEY = os.environ.get("APP_SECRET_KEY", "women-safety-dev-key")
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{DB_PATH}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024

    DEFAULT_POLICE_NUMBER = os.environ.get("DEFAULT_POLICE_NUMBER", "112")
    DEFAULT_COUNTRY_CODE = os.environ.get("DEFAULT_COUNTRY_CODE", "+91")

    TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")
    TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")
    TWILIO_WHATSAPP_FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
    TWILIO_WHATSAPP_TO = os.environ.get("TWILIO_WHATSAPP_TO")
    TWILIO_SMS_FROM = os.environ.get("TWILIO_SMS_FROM")
    TWILIO_SMS_TO = os.environ.get("TWILIO_SMS_TO")

    SEND_WELCOME_NOTIFICATIONS = os.environ.get("SEND_WELCOME_NOTIFICATIONS", "0") in {"1", "true", "True"}
    SEND_SMS_ON_ALERT = os.environ.get("SEND_SMS_ON_ALERT", "0") in {"1", "true", "True"}

    SMTP_HOST = os.environ.get("SMTP_HOST")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD")
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "1") in {"1", "true", "True"}
    SMTP_USE_SSL = os.environ.get("SMTP_USE_SSL", "0") in {"1", "true", "True"}
    EMAIL_FROM = os.environ.get("EMAIL_FROM", SMTP_USERNAME or "no-reply@womensafety.local")
