"""Ponto de entrada ASGI do SIGO."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sigo.settings')

application = get_asgi_application()
