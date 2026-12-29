from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_IS_VERCEL = bool(os.getenv("VERCEL"))
_DEFAULT_DB_PATH = Path("/tmp/samadhanx.db") if _IS_VERCEL else (BASE_DIR / "samadhanx.db")
_RAW_UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
_RESOLVED_UPLOAD_DIR = (
    Path(_RAW_UPLOAD_DIR)
    if Path(_RAW_UPLOAD_DIR).is_absolute()
    else (Path("/tmp") / _RAW_UPLOAD_DIR if _IS_VERCEL else BASE_DIR / _RAW_UPLOAD_DIR)
)


class Settings:
    APP_NAME: str = os.getenv("APP_NAME", "SAMADHANX")
    APP_ENV: str = os.getenv("APP_ENV", "development")
    DEBUG: bool = os.getenv("DEBUG", "true").lower() in ("1", "true", "yes")
    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", "8000"))

    DATABASE_URL: str = os.getenv("DATABASE_URL") or f"sqlite:///{_DEFAULT_DB_PATH.as_posix()}"

    SECRET_KEY: str = os.getenv("SECRET_KEY", "samadhanx-dev-secret-change-in-production-9f4c2b7e1a8d5c3f")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")

    AI_ENABLED: bool = os.getenv("AI_ENABLED", "true").lower() in ("1", "true", "yes")
    AI_MODEL_NAME: str = os.getenv("AI_MODEL_NAME", "paraphrase-multilingual-MiniLM-L12-v2")
    AI_AUTO_DOWNLOAD_MODEL: bool = os.getenv("AI_AUTO_DOWNLOAD_MODEL", "true").lower() in ("1", "true", "yes")
    AI_CONFIDENCE_THRESHOLD: float = float(os.getenv("AI_CONFIDENCE_THRESHOLD", "0.42"))
    AI_DUPLICATE_THRESHOLD: float = float(os.getenv("AI_DUPLICATE_THRESHOLD", "0.72"))
    AI_RESOLUTION_RELEVANCE_THRESHOLD: float = float(os.getenv("AI_RESOLUTION_RELEVANCE_THRESHOLD", "0.32"))
    AI_PRELOAD_ON_STARTUP: bool = os.getenv("AI_PRELOAD_ON_STARTUP", "false").lower() in ("1", "true", "yes")

    UPLOAD_DIR: Path = _RESOLVED_UPLOAD_DIR
    MAX_UPLOAD_SIZE_MB: int = int(os.getenv("MAX_UPLOAD_SIZE_MB", "5"))
    MAX_UPLOAD_SIZE_BYTES: int = MAX_UPLOAD_SIZE_MB * 1024 * 1024
    ALLOWED_UPLOAD_EXTENSIONS: set[str] = {
        ext.strip().lower()
        for ext in os.getenv("ALLOWED_UPLOAD_EXTENSIONS", ".jpg,.jpeg,.png,.pdf,.webp,.txt").split(",")
        if ext.strip()
    }

    DEMO_MODE: bool = os.getenv("DEMO_MODE", "true").lower() in ("1", "true", "yes")
    DEFAULT_SLA_DAYS: int = int(os.getenv("DEFAULT_SLA_DAYS", "7"))

    # Configurable external translation API (falls back gracefully when unset/unavailable)
    TRANSLATION_PROVIDER: str = os.getenv("TRANSLATION_PROVIDER", "auto").lower()  # auto, none, libretranslate, mymemory
    TRANSLATION_API_URL: str = os.getenv("TRANSLATION_API_URL", "").strip()
    TRANSLATION_API_KEY: str = os.getenv("TRANSLATION_API_KEY", "").strip()
    TRANSLATION_TIMEOUT_SECONDS: int = int(os.getenv("TRANSLATION_TIMEOUT_SECONDS", "6"))

    # Configurable initial admin account (created only if no admin exists)
    INITIAL_ADMIN_EMAIL: str = os.getenv("INITIAL_ADMIN_EMAIL", "admin@samadhanx.demo").strip().lower()
    INITIAL_ADMIN_PASSWORD: str = os.getenv("INITIAL_ADMIN_PASSWORD", "Admin@123")
    INITIAL_ADMIN_NAME: str = os.getenv("INITIAL_ADMIN_NAME", "State Administrator")
    # Optional high-volume admin alert threshold per district
    DISTRICT_VOLUME_ALERT_THRESHOLD: int = int(os.getenv("DISTRICT_VOLUME_ALERT_THRESHOLD", "10"))
    DELAYED_ALERT_THRESHOLD: int = int(os.getenv("DELAYED_ALERT_THRESHOLD", "3"))

    # Real Gmail OTP / Verification Link delivery (never hardcode credentials)
    APP_BASE_URL: str = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    SMTP_HOST: str = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME: str = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
    SMTP_FROM_EMAIL: str = os.getenv("SMTP_FROM_EMAIL", "").strip()
    SMTP_FROM_NAME: str = os.getenv("SMTP_FROM_NAME", "SAMADHANX").strip()
    RESEND_API_KEY: str = os.getenv("RESEND_API_KEY", "").strip()
    GMAIL_VERIFICATION_REQUIRED: bool = os.getenv("GMAIL_VERIFICATION_REQUIRED", "true").lower() in ("1", "true", "yes")
    OTP_EXPIRE_MINUTES: int = int(os.getenv("OTP_EXPIRE_MINUTES", "10"))
    OTP_RESEND_COOLDOWN_SECONDS: int = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60"))
    OTP_MAX_ATTEMPTS: int = int(os.getenv("OTP_MAX_ATTEMPTS", "5"))
    OTP_MAX_RESENDS_PER_HOUR: int = int(os.getenv("OTP_MAX_RESENDS_PER_HOUR", "5"))


settings = Settings()
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
