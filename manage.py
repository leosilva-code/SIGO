#!/usr/bin/env python
"""Utilitário de linha de comando do Django."""
import os
import sys
from dotenv import load_dotenv
import sigo


def main():
    """Executa comandos administrativos do Django."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sigo.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
