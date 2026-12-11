import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
application = get_wsgi_application()

try:
    from apps.accounts.services import ensure_admin_from_env

    ensure_admin_from_env()
except Exception:
    pass
