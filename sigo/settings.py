from pathlib import Path
import os
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured


BASE_DIR = Path(__file__).resolve().parent.parent

# As variáveis já definidas no ambiente têm prioridade sobre o arquivo .env.
load_dotenv(BASE_DIR / '.env')

# Chave usada pela integração com OpenRouter.
OPENROUTER_API_KEY = os.getenv('OPENROUTER_API_KEY')

# Converte uma variável de ambiente em booleano ou rejeita valores inválidos.
def environment_boolean(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {'1', 'true', 'yes', 'on'}:
        return True
    if normalized in {'0', 'false', 'no', 'off'}:
        return False
    raise ImproperlyConfigured(f'{name} deve ser um valor booleano válido.')


# Detecta o ambiente Render pela flag ou pelo hostname configurado.
RENDER_EXTERNAL_HOSTNAME = os.getenv('RENDER_EXTERNAL_HOSTNAME', '').strip()
IS_RENDER = (
    environment_boolean('RENDER', False)
    or bool(RENDER_EXTERNAL_HOSTNAME)
)

# DEBUG fica desativado no Render para não expor detalhes internos.
DEBUG = environment_boolean('DJANGO_DEBUG', not IS_RENDER)
if IS_RENDER and DEBUG:
    raise ImproperlyConfigured('DJANGO_DEBUG deve ser False no Render.')

# A chave de assinatura deve permanecer secreta e estável.
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    raise ImproperlyConfigured('Configure DJANGO_SECRET_KEY no ambiente.')

# Define os hosts aceitos a partir da variável de ambiente.
allowed_hosts = os.getenv('DJANGO_ALLOWED_HOSTS')
if allowed_hosts is None:
    allowed_hosts = (
        RENDER_EXTERNAL_HOSTNAME
        if IS_RENDER and RENDER_EXTERNAL_HOSTNAME
        else '127.0.0.1,localhost'
    )
ALLOWED_HOSTS = [host.strip() for host in allowed_hosts.split(',') if host.strip()]
if '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('DJANGO_ALLOWED_HOSTS não pode conter curingas.')
if not DEBUG and not ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        'Configure DJANGO_ALLOWED_HOSTS quando DJANGO_DEBUG estiver desativado.'
    )

# Proteções HTTPS e cookies seguros, obrigatórios no Render.
SECURE_SSL_REDIRECT = environment_boolean(
    'DJANGO_SECURE_SSL_REDIRECT',
    IS_RENDER,
)
SESSION_COOKIE_SECURE = environment_boolean(
    'DJANGO_SESSION_COOKIE_SECURE',
    IS_RENDER,
)
CSRF_COOKIE_SECURE = environment_boolean(
    'DJANGO_CSRF_COOKIE_SECURE',
    IS_RENDER,
)
if IS_RENDER and not all((
    SECURE_SSL_REDIRECT,
    SESSION_COOKIE_SECURE,
    CSRF_COOKIE_SECURE,
)):
    raise ImproperlyConfigured(
        'HTTPS e cookies seguros devem permanecer habilitados no Render.'
    )
# HSTS define por quanto tempo o navegador deve exigir HTTPS.
SECURE_HSTS_SECONDS = int(os.getenv('DJANGO_SECURE_HSTS_SECONDS', '0'))
if SECURE_HSTS_SECONDS < 0:
    raise ImproperlyConfigured('DJANGO_SECURE_HSTS_SECONDS não pode ser negativo.')
SECURE_HSTS_INCLUDE_SUBDOMAINS = environment_boolean(
    'DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS',
    False,
)
# A opção preload não cadastra o domínio automaticamente em listas de navegadores.
SECURE_HSTS_PRELOAD = environment_boolean('DJANGO_SECURE_HSTS_PRELOAD', False)
if IS_RENDER:
    # Considera o cabeçalho HTTPS encaminhado pelo proxy confiável do Render.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
]

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# A ordem dos middlewares importa; a sessão deve preceder a autenticação.
# O middleware local aplica regras de perfil e WhiteNoise serve arquivos estáticos no Render.
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    *(
        ['whitenoise.middleware.WhiteNoiseMiddleware']
        if IS_RENDER else []
    ),
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'core.middleware.AdminPerfilMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# No Render, os arquivos estáticos são comprimidos e recebem nomes com hash.
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': (
            'whitenoise.storage.CompressedManifestStaticFilesStorage'
            if IS_RENDER
            else 'django.contrib.staticfiles.storage.StaticFilesStorage'
        ),
    },
}

ROOT_URLCONF = 'sigo.urls'

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
# Origens confiáveis para validação CSRF; não substituem o token CSRF.
csrf_trusted_origins = os.getenv('DJANGO_CSRF_TRUSTED_ORIGINS')
if csrf_trusted_origins is None:
    csrf_trusted_origins = (
        f'https://{RENDER_EXTERNAL_HOSTNAME}'
        if IS_RENDER and RENDER_EXTERNAL_HOSTNAME
        else 'http://127.0.0.1:8000,http://localhost:8000'
    )
CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in csrf_trusted_origins.split(',') if origin.strip()
]

# Inclui templates do projeto e os context processors usados pelas páginas.
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.permissions.siga_permissoes',
            ],
        },
    },
]

WSGI_APPLICATION = 'sigo.wsgi.application'


# A conexão principal usa MySQL; TEST.NAME identifica o banco usado nos testes.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': os.getenv('DB_NAME', 'sigo_db'),
        'USER': os.getenv('DB_USER', 'tecmysql'),
        'PASSWORD': os.getenv('DB_PASSWORD', ''),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '3306'),
        'TEST': {
            'NAME': os.getenv('TEST_DB_NAME', 'test_sigo_db_novo'),
        },
    }
}

if IS_RENDER:
    # Exige um banco externo e credenciais definidas no Render.
    required_database_variables = (
        'DB_NAME',
        'DB_USER',
        'DB_PASSWORD',
        'DB_HOST',
    )
    missing_database_variables = [
        name for name in required_database_variables if not os.getenv(name)
    ]
    if missing_database_variables:
        raise ImproperlyConfigured(
            'Configure as variáveis de ambiente do MySQL externo no Render: '
            + ', '.join(missing_database_variables)
        )
    if DATABASES['default']['HOST'].lower() in {'localhost', '127.0.0.1', '::1'}:
        raise ImproperlyConfigured(
            'O Render exige um host MySQL externo persistente; localhost não é suportado.'
        )


# Validadores de senha usados pelos fluxos de autenticação do Django.
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True
DATE_INPUT_FORMATS = [
    '%d/%m/%Y',
    '%d-%m-%Y',
]


# Caminhos dos arquivos estáticos do projeto.
STATIC_URL = '/static/'
STATICFILES_DIRS = [
    BASE_DIR / 'core' / 'static',
]
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Armazenamento local dos arquivos enviados.
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Em desenvolvimento, e-mails são escritos no console.
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'sistema@sigo.com.br')
CONTACT_EMAIL = os.environ.get('CONTACT_EMAIL', 'contato@sigo.com.br')

# Logs da IA não incluem prompts nem credenciais.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'ia_console': {'class': 'logging.StreamHandler', 'level': 'INFO'},
    },
    'loggers': {
        'core.ia.diagnostico': {
            'handlers': ['ia_console'], 'level': 'INFO', 'propagate': False,
        },
    },
}
