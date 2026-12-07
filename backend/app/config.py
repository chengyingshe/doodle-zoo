"""Startup requirements and environment-backed tuning defaults."""
import os

REQUIRED_ENV = ("DATABASE_URL", "LLM_BASE_URL", "LLM_API_KEY", "LLM_CHAT_MODEL", "LLM_VISION_MODEL", "IMAGE_BASE_URL", "IMAGE_API_KEY", "IMAGE_MODEL", "REDIS_URL", "MINIO_ENDPOINT", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY", "MINIO_BUCKET", "JWT_SECRET", "ADMIN_EMAIL", "ADMIN_PASSWORD", "ADMIN_USERNAME", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND")
RELATIONSHIP_MAJOR_EVENTS = {"chase_caught", "chase_escape", "conflict", "befriend", "predation", "捕食", "结交", "冲突"}


def validate_environment():
    missing = [x for x in REQUIRED_ENV if not os.getenv(x)]
    if missing: raise RuntimeError("Missing required environment variables: " + ", ".join(missing))


def dynamics_slow_band() -> float:
    return float(os.getenv("DYNAMICS_SLOW_BAND", "2"))


def dynamics_daily_drift_cap() -> float:
    return float(os.getenv("DYNAMICS_DAILY_DRIFT_CAP", "0.3"))


def dynamics_regression_rate() -> float:
    return float(os.getenv("DYNAMICS_REGRESSION_RATE", "0.1"))


def relationship_summary_threshold() -> float:
    return float(os.getenv("RELATIONSHIP_SUMMARY_THRESHOLD", "0.15"))
