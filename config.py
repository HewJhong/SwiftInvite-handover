"""
Configuration settings for SwiftInvite application
"""
import os
from pathlib import Path
from dotenv import load_dotenv
from urllib.parse import unquote, quote_plus, urlparse

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{BASE_DIR / 'roster.db'}"
)

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# Fix URL-encoded passwords for PostgreSQL connections
if DATABASE_URL.startswith("postgresql://") and "%" in DATABASE_URL:
    try:
        parsed = urlparse(DATABASE_URL)
        if parsed.username and parsed.password:
            # Decode the password and re-encode it properly
            decoded_password = unquote(parsed.password)
            encoded_password = quote_plus(decoded_password)
            # Reconstruct the URL with properly encoded password
            DATABASE_URL = f"postgresql://{parsed.username}:{encoded_password}@{parsed.hostname}:{parsed.port}{parsed.path}"
    except Exception as e:
        print(f"⚠️  Warning: Could not process DATABASE_URL: {e}")

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
REDIRECT_URI = os.getenv("REDIRECT_URI", "http://localhost:8000/auth/callback")

SESSION_SECRET_KEY = os.getenv("SESSION_SECRET_KEY")
if not SESSION_SECRET_KEY:
    import secrets
    SESSION_SECRET_KEY = secrets.token_urlsafe(32)
    print("⚠️  SESSION_SECRET_KEY not set, using temporary key (sessions will reset on restart)")

ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")
if not ENCRYPTION_KEY:
    from cryptography.fernet import Fernet
    ENCRYPTION_KEY = Fernet.generate_key().decode()
    print("⚠️  ENCRYPTION_KEY not set, using temporary key (tokens will reset on restart)")

SCOPES = [
    'https://www.googleapis.com/auth/calendar',
    'https://www.googleapis.com/auth/userinfo.email',
    'https://www.googleapis.com/auth/userinfo.profile',
    'openid'
]

APP_TITLE = "SwiftInvite"
APP_VERSION = "1.1.0"
DEBUG = os.getenv("DEBUG", "True").lower() == "true"

# Local development mode - bypasses OAuth for easier testing
LOCAL_DEV_MODE = os.getenv("LOCAL_DEV_MODE", "False").lower() == "true"

# Mock user for local development (only used when LOCAL_DEV_MODE=True)
DEV_USER_EMAIL = os.getenv("DEV_USER_EMAIL", "dev@test.local")
DEV_USER_NAME = os.getenv("DEV_USER_NAME", "Dev User")

if LOCAL_DEV_MODE:
    print("🔧 LOCAL_DEV_MODE enabled - OAuth bypassed for testing")
    print(f"   Using mock user: {DEV_USER_NAME} ({DEV_USER_EMAIL})")
    print("   ⚠️  DO NOT use in production!")
