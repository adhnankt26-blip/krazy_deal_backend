from django.core.management.base import BaseCommand

from apps.accounts.services import ensure_admin_from_env


class Command(BaseCommand):
    help = "Create or update an initial superuser from ADMIN_EMAIL / ADMIN_PASSWORD env vars."

    def handle(self, *args, **options):
        result = ensure_admin_from_env()
        if result:
            self.stdout.write(self.style.SUCCESS(result))
        else:
            self.stdout.write("ADMIN_EMAIL or ADMIN_PASSWORD not set; skipping superuser creation.")
