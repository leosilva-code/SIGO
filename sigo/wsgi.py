"""Ponto de entrada WSGI do SIGO."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sigo.settings')

application = get_wsgi_application()
