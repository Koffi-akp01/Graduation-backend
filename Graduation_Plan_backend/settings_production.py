# =============================================================================
# Graduation_Plan_backend/settings_production.py
#
# Fichier de configuration pour l'environnement de PRODUCTION.
# Ne jamais committer ce fichier avec les vraies valeurs — utiliser
# des variables d'environnement ou un fichier .env (non versionné).
#
# Utilisation :
#   export DJANGO_SETTINGS_MODULE=Graduation_Plan_backend.settings_production
#   ou dans gunicorn.service :
#   ExecStart=... --env DJANGO_SETTINGS_MODULE=...settings_production
# =============================================================================

from pathlib import Path
from datetime import timedelta
import os

BASE_DIR = Path(__file__).resolve().parent.parent

# ── Sécurité ──────────────────────────────────────────────────────────────────
# SECRET_KEY doit être une valeur unique, longue, non prévisible.
# Générer avec : python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    raise RuntimeError(
        "DJANGO_SECRET_KEY non défini. "
        "Définir la variable d'environnement avant de lancer le serveur."
    )

# ── Mode production — jamais True en prod ────────────────────────────────────
DEBUG = False

# DJANGO_ALLOWED_HOSTS : liste séparée par des virgules (ex. "192.168.1.50,localhost").
# Permet de déployer sur une VM locale (IP LAN) sans modifier ce fichier.
_default_hosts = 'graduationplan.ipnet.edu,api.graduationplan.ipnet.edu,localhost,127.0.0.1'
ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get('DJANGO_ALLOWED_HOSTS', _default_hosts).split(',') if h.strip()
]

# ── Médias et fichiers statiques ─────────────────────────────────────────────
MEDIA_URL  = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

STATIC_URL  = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

# ── Applications installées (identiques au settings.py de dev) ───────────────
INSTALLED_APPS = [
    'Graduation_Plan_backend',
    'accounts',
    'academic',
    'documents',
    'finance',
    'scheduling',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'rest_framework_simplejwt',
    'drf_spectacular',
    'corsheaders',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF     = 'Graduation_Plan_backend.urls'
WSGI_APPLICATION = 'Graduation_Plan_backend.wsgi.application'
AUTH_USER_MODEL  = 'accounts.User'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# ── Base de données PostgreSQL ────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE'  : 'django.db.backends.postgresql',
        'NAME'    : os.environ.get('DB_NAME', 'graduation_plan_new_db'),
        'USER'    : os.environ.get('DB_USER', 'postgres'),
        'PASSWORD': os.environ.get('DB_PASSWORD', ''),
        'HOST'    : os.environ.get('DB_HOST', 'localhost'),
        'PORT'    : os.environ.get('DB_PORT', '5432'),
        'OPTIONS' : {'options': '-c client_encoding=utf8'},
    }
}

# ── CORS — restreindre au(x) domaine(s)/IP du frontend ───────────────────────
# DJANGO_CORS_ORIGINS : liste séparée par des virgules (ex. "http://192.168.1.50").
_default_cors = 'https://graduationplan.ipnet.edu'
CORS_ALLOW_ALL_ORIGINS = False          # JAMAIS True en production
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get('DJANGO_CORS_ORIGINS', _default_cors).split(',') if o.strip()
]

# ── HTTPS et cookies sécurisés ────────────────────────────────────────────────
# DJANGO_USE_HTTPS=false sur une VM locale sans certificat TLS (sinon redirection
# HTTPS en boucle infinie, puisqu'aucun serveur HTTPS n'écoute). Laisser à true
# (par défaut) dès qu'un vrai certificat/domaine est en place.
_use_https = os.environ.get('DJANGO_USE_HTTPS', 'true').lower() in ('1', 'true', 'yes')
SECURE_SSL_REDIRECT           = _use_https
SECURE_HSTS_SECONDS           = 31536000 if _use_https else 0   # 1 an — HSTS activé
SECURE_HSTS_INCLUDE_SUBDOMAINS = _use_https
SECURE_HSTS_PRELOAD           = _use_https
SECURE_BROWSER_XSS_FILTER     = True
SECURE_CONTENT_TYPE_NOSNIFF   = True
SESSION_COOKIE_SECURE         = _use_https  # Cookie session HTTPS uniquement
CSRF_COOKIE_SECURE            = _use_https  # Cookie CSRF HTTPS uniquement
X_FRAME_OPTIONS               = 'DENY'      # Protège contre le clickjacking

# ── Localisation — CORRECTION 7 ──────────────────────────────────────────────
LANGUAGE_CODE = 'fr-fr'
TIME_ZONE     = 'Africa/Lome'           # Lomé, Togo — UTC+0
USE_I18N      = True
USE_TZ        = True

# ── JWT ───────────────────────────────────────────────────────────────────────
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME' : timedelta(minutes=60),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=1),
    'AUTH_HEADER_TYPES'     : ('Bearer',),
    'ROTATE_REFRESH_TOKENS' : True,     # Rotation du refresh token à chaque usage
    'BLACKLIST_AFTER_ROTATION': True,   # Invalide l'ancien refresh token après rotation
}

# ── DRF — CORRECTION 8 : pagination ajoutée ──────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    # Pagination — évite les réponses trop lourdes sur les listes
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
}

# ── Logging production ────────────────────────────────────────────────────────
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'WARNING',
            'class': 'logging.FileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'django_production.log'),
            'formatter': 'verbose',
        },
        'console': {
            'level': 'WARNING',
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['file', 'console'],
        'level': 'WARNING',
    },
    'loggers': {
        'django': {
            'handlers': ['file', 'console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}

# Créer le dossier logs si absent
os.makedirs(os.path.join(BASE_DIR, 'logs'), exist_ok=True)
