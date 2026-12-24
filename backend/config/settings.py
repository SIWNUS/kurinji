"""Settings. Everything deployment-specific comes from environment variables (see .env.example)."""
import base64
import hashlib
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # the text reader is many times slower when several scans share the processors

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def flag(name, default=False):
    return str(env(name, "1" if default else "0")).lower() in ("1", "true", "yes", "on")


DEBUG = flag("DEBUG", False)
DEMO_MODE = flag("DEMO_MODE")  # anyone who opens the website can sign in as any demo account. Never on a server with real people
SECRET_KEY = env("SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set SECRET_KEY (see .env.example) or DEBUG=1 for local development.")
    SECRET_KEY = "development-only-key-never-use-in-production-000000"

# Field encryption keys, comma separated, newest first. Older keys still decrypt, which allows rotation.
FIELD_ENCRYPTION_KEYS = [k.strip().replace("+", "-").replace("/", "_") for k in env("FIELD_ENCRYPTION_KEYS", "").split(",") if k.strip()]  # both ways of writing base64
if not FIELD_ENCRYPTION_KEYS:
    if not DEBUG:
        raise ImproperlyConfigured("Set FIELD_ENCRYPTION_KEYS (see .env.example).")
    FIELD_ENCRYPTION_KEYS = [base64.urlsafe_b64encode(hashlib.sha256(SECRET_KEY.encode()).digest()).decode()]

PRODUCT_NAME = "Kurinji"
SITE_URL = env("SITE_URL", "http://localhost:8080").rstrip("/")
ALLOWED_HOSTS = env("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver,backend").split(",")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS", "http://localhost:8080,http://localhost:5173,http://127.0.0.1:5173").split(",")

DOMAIN_APPS = [
    "core", "org", "people", "talent", "workforce", "contractors", "payroll", "performance",
    "engagement", "relations", "separation", "policies", "analytics", "ai",
]
INSTALLED_APPS = [
    "django.contrib.contenttypes", "django.contrib.auth", "django.contrib.sessions", "django.contrib.messages",
    "django.contrib.staticfiles", "django.contrib.postgres", "rest_framework", "drf_spectacular", *DOMAIN_APPS,
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
    "core.middleware.Sessions",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.RequestContextMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]


def _db(name):
    return {
        "ENGINE": "django.db.backends.postgresql", "NAME": name,
        "USER": env("POSTGRES_USER", "hrms"), "PASSWORD": env("POSTGRES_PASSWORD", "hrms"),
        "HOST": env("POSTGRES_HOST", "localhost"), "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 0 if DEBUG else 60, "CONN_HEALTH_CHECKS": True,
    }


# Practice mode uses a second database, so nothing done there can reach live records.
DATABASES = {"default": _db(env("POSTGRES_DB", "hrms")), "practice": _db(env("POSTGRES_PRACTICE_DB", "hrms_practice"))}
DATABASE_ROUTERS = ["core.db.PracticeRouter"]

REDIS_URL = env("REDIS_URL", "")
CACHES = {"default": (
    {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
    if REDIS_URL else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
)}
CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_TASK_ALWAYS_EAGER = flag("CELERY_EAGER", not REDIS_URL)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_IGNORE_RESULT = True
CELERY_TIMEZONE = "Asia/Kolkata"
CELERY_BEAT_SCHEDULE_FILENAME = env("CELERY_BEAT_FILE", "/tmp/celerybeat-schedule")

AUTH_USER_MODEL = "core.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher", "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{n}", **({"OPTIONS": {"min_length": 10}} if "Minimum" in n else {})}
    for n in ("UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")
]

HTTPS = flag("HTTPS", False)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = False  # the reverse proxy redirects
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if HTTPS else None
SECURE_HSTS_SECONDS = 31536000 if HTTPS else 0
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
TRUSTED_PROXY_COUNT = int(env("TRUSTED_PROXY_COUNT", "0"))

LANGUAGE_CODE = "en-in"
# "Today" is the date in India. The database still stores every time in UTC, and attendance uses the time zone of the site.
TIME_ZONE = os.environ.get("TIME_ZONE", "Asia/Kolkata")
DEFAULT_SITE_TZ = "Asia/Kolkata"
USE_TZ = True
USE_I18N = True

STATIC_URL = "/static/"
STATIC_ROOT = env("STATIC_ROOT", str(BASE_DIR / "staticfiles"))
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
MEDIA_ROOT = env("MEDIA_ROOT", str(BASE_DIR / "private_media"))  # never exposed by a URL; see core.api.files
MAX_UPLOAD_MB = int(env("MAX_UPLOAD_MB", "10"))
DATA_UPLOAD_MAX_MEMORY_SIZE = 15 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000

MAILERS = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend", "OPTIONS": {
    "host": env("EMAIL_HOST"), "port": int(env("EMAIL_PORT", "587")), "username": env("EMAIL_HOST_USER", ""), "password": env("EMAIL_HOST_PASSWORD", ""),
    "use_tls": flag("EMAIL_USE_TLS", True), "timeout": 15}} if env("EMAIL_HOST") else {"BACKEND": f"django.core.mail.backends.{'console' if DEBUG else 'dummy'}.EmailBackend"}}  # links to reset a password must not reach a live log
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "hr@localhost")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", "")

OIDC_ISSUER = env("OIDC_ISSUER", "")
OIDC_CLIENT_ID = env("OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET = env("OIDC_CLIENT_SECRET", "")

AI_ALLOW_PRIVATE_ENDPOINTS = flag("AI_ALLOW_PRIVATE_ENDPOINTS", False)
INTEGRATIONS_ALLOW_PRIVATE = flag("INTEGRATIONS_ALLOW_PRIVATE", False)
CAMERAS_ALLOW_LOCAL = flag("CAMERAS_ALLOW_LOCAL", False)  # a camera stream served by this same computer, for trying it out
FACE_ADAPTER = env("FACE_ADAPTER", "dlib")
FACE_MODEL_DIR = env("FACE_MODEL_DIR", str(BASE_DIR / "models_onnx"))

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.auth.SessionAuth"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.errors.handler",
    "DEFAULT_THROTTLE_RATES": {},
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Kurinji HRMS API", "VERSION": "1.0.0", "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"], "ENUM_GENERATE_CHOICE_DESCRIPTION": False,
}
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {"httpx": {"level": "WARNING"}, "fontTools": {"level": "ERROR"}, "weasyprint": {"level": "ERROR"}},
}
