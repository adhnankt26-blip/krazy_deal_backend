import os

from django.core.management.base import BaseCommand

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Create or update an initial superuser from ADMIN_EMAIL / ADMIN_PASSWORD env vars."

    def handle(self, *args, **options):
        email = (os.environ.get("ADMIN_EMAIL") or os.environ.get("DJANGO_SUPERUSER_EMAIL") or "").strip()
        password = os.environ.get("ADMIN_PASSWORD") or os.environ.get("DJANGO_SUPERUSER_PASSWORD") or ""
        full_name = os.environ.get("ADMIN_NAME", "KrazyDeal Admin").strip() or "KrazyDeal Admin"

        if not email or not password:
            self.stdout.write("ADMIN_EMAIL or ADMIN_PASSWORD not set; skipping superuser creation.")
            return

        user = User.objects.filter(email__iexact=email).first()
        if user:
            user.is_staff = True
            user.is_superuser = True
            user.is_active = True
            user.user_type = User.UserType.ADMIN
            user.failed_login_attempts = 0
            user.locked_until = None
            user.set_password(password)
            user.save()
            self.stdout.write(self.style.SUCCESS(f"Updated superuser: {email}"))
        else:
            User.objects.create_superuser(email=email, password=password, full_name=full_name)
            self.stdout.write(self.style.SUCCESS(f"Created superuser: {email}"))
