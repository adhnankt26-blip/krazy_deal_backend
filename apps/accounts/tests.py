import pytest
from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, Role, User


@pytest.mark.django_db
def test_register_login_and_cookie_or_bearer_auth():
    client = APIClient()
    reg_res = client.post(
        reverse("auth-register"),
        {
            "email": "newbuyer@krazydeal.in",
            "full_name": "Kiran Mehta",
            "phone": "9811112222",
            "password": "StrongPassword!123",
        },
        format="json",
    )
    assert reg_res.status_code == 201
    assert "access" in reg_res.data
    assert "kd_access_token" in reg_res.cookies

    # Bearer token auth (mobile)
    mobile_client = APIClient()
    mobile_client.credentials(HTTP_AUTHORIZATION=f"Bearer {reg_res.data['access']}")
    me_res = mobile_client.get(reverse("auth-me"))
    assert me_res.status_code == 200
    assert me_res.data["email"] == "newbuyer@krazydeal.in"

    # Logout blacklists refresh token
    logout_res = mobile_client.post(
        reverse("auth-logout"), {"refresh": reg_res.data["refresh"]}, format="json"
    )
    assert logout_res.status_code == 200

    refresh_res = client.post(
        reverse("auth-token-refresh"), {"refresh": reg_res.data["refresh"]}, format="json"
    )
    assert refresh_res.status_code == 401


@pytest.mark.django_db
def test_login_lockout_after_five_failures():
    User.objects.create_user(
        email="lock@krazydeal.in", password="CorrectPassword!123", full_name="Lock Test"
    )
    client = APIClient()
    for _ in range(5):
        res = client.post(
            reverse("auth-login"),
            {"email": "lock@krazydeal.in", "password": "WrongPassword"},
            format="json",
        )
        assert res.status_code == 401

    # 6th attempt from another IP should still be blocked by account-level lockout (423)
    locked_res = client.post(
        reverse("auth-login"),
        {"email": "lock@krazydeal.in", "password": "CorrectPassword!123"},
        format="json",
        REMOTE_ADDR="10.0.0.2",
    )
    assert locked_res.status_code == 423


@pytest.mark.django_db
def test_password_reset_confirm_flow():
    user = User.objects.create_user(
        email="reset@krazydeal.in", password="OldPassword!123", full_name="Reset User"
    )
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)

    client = APIClient()
    res = client.post(
        reverse("auth-password-reset-confirm"),
        {"uid": uid, "token": token, "new_password": "NewStrongPassword!456"},
        format="json",
    )
    assert res.status_code == 200
    user.refresh_from_db()
    assert user.check_password("NewStrongPassword!456")


@pytest.mark.django_db
def test_rbac_role_permission_enforcement():
    customer = User.objects.create_user(
        email="cust@krazydeal.in", password="Password!123", full_name="Customer"
    )
    limited_role = Role.objects.create(
        name="Catalog Editor", slug="catalog-editor", permissions=["products.manage"]
    )
    staff = User.objects.create_user(
        email="staff@krazydeal.in",
        password="Password!123",
        full_name="Staff",
        user_type=User.UserType.ADMIN,
        is_staff=True,
    )
    AdminProfile.objects.create(user=staff, role=limited_role)

    super_admin = User.objects.create_superuser(
        email="super@krazydeal.in", password="Password!123", full_name="Super"
    )

    client = APIClient()
    client.force_authenticate(user=customer)
    assert client.get(reverse("admin-roles-list")).status_code == 403

    client.force_authenticate(user=staff)
    assert client.get(reverse("admin-roles-list")).status_code == 403

    client.force_authenticate(user=super_admin)
    assert client.get(reverse("admin-roles-list")).status_code == 200


@pytest.mark.django_db
def test_registration_normalization_duplicates_validation_and_login():
    from django.core.cache import cache

    cache.clear()
    client = APIClient()

    # 1. Successful registration with mixed-case email, spaces in phone, and whitespace in name
    res = client.post(
        reverse("auth-register"),
        {
            "email": "  MobileUser@KrazyDeal.in ",
            "full_name": "  Afsal   Khan  ",
            "phone": "98765-43210",
            "password": "StrongPassword!123",
        },
        format="json",
    )
    assert res.status_code == 201
    user = User.objects.get(email="mobileuser@krazydeal.in")
    assert user.full_name == "Afsal Khan"
    assert user.phone == "9876543210"
    assert user.password != "StrongPassword!123"
    assert user.password.startswith("pbkdf2_sha256$")
    assert User.objects.filter(email="mobileuser@krazydeal.in").count() == 1

    # 2. Immediate login works with normalized email
    login_res = client.post(
        reverse("auth-login"),
        {"email": "mobileuser@krazydeal.in", "password": "StrongPassword!123"},
        format="json",
    )
    assert login_res.status_code == 200
    assert "access" in login_res.data

    # 3. Duplicate email (case-insensitive) returns clear message
    dup_email = client.post(
        reverse("auth-register"),
        {
            "email": "MOBILEUSER@krazydeal.in",
            "full_name": "Another User",
            "password": "StrongPassword!123",
        },
        format="json",
    )
    assert dup_email.status_code == 400
    assert dup_email.data["email"][0] == "Email already registered."

    # 4. Duplicate phone (different formatting) returns clear message
    dup_phone = client.post(
        reverse("auth-register"),
        {
            "email": "other@krazydeal.in",
            "full_name": "Other User",
            "phone": "98765 43210",
            "password": "StrongPassword!123",
        },
        format="json",
    )
    assert dup_phone.status_code == 400
    assert dup_phone.data["phone"][0] == "Mobile number already registered."

    # 5. Multiple users with blank/whitespace phone register cleanly without IntegrityError
    u1 = client.post(
        reverse("auth-register"),
        {
            "email": "nophone1@krazydeal.in",
            "full_name": "No Phone One",
            "phone": "   ",
            "password": "StrongPassword!123",
        },
        format="json",
    )
    u2 = client.post(
        reverse("auth-register"),
        {
            "email": "nophone2@krazydeal.in",
            "full_name": "No Phone Two",
            "phone": "",
            "password": "StrongPassword!123",
        },
        format="json",
    )
    assert u1.status_code == 201
    assert u2.status_code == 201

    # 6. Invalid email and weak password
    bad_email = client.post(
        reverse("auth-register"),
        {"email": "not-an-email", "full_name": "Bad Email", "password": "StrongPassword!123"},
        format="json",
    )
    assert bad_email.status_code == 400
    assert bad_email.data["email"][0] == "Invalid email address."

    weak_pw = client.post(
        reverse("auth-register"),
        {"email": "weakpw@krazydeal.in", "full_name": "Weak PW", "password": "password"},
        format="json",
    )
    assert weak_pw.status_code == 400
    assert "password" in weak_pw.data


@pytest.mark.django_db
def test_password_reset_request_sends_clickable_link(mailoutbox):
    from django.core.cache import cache

    cache.clear()
    User.objects.create_user(
        email="forgot@krazydeal.in", password="OldPassword!123", full_name="Forgot User"
    )
    client = APIClient()
    res = client.post(
        reverse("auth-password-reset"),
        {"email": "forgot@krazydeal.in"},
        format="json",
    )
    assert res.status_code == 200
    assert len(mailoutbox) == 1
    assert "/forgot-password?uid=" in mailoutbox[0].body
    assert "&token=" in mailoutbox[0].body


@pytest.mark.django_db
def test_password_reset_request_does_not_block_on_slow_smtp(settings, monkeypatch):
    import time

    from django.core.cache import cache

    cache.clear()
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST = "smtp.gmail.com"
    settings.EMAIL_HOST_USER = "sender@krazydeal.in"

    def slow_send_mail(*args, **kwargs):
        time.sleep(5)
        return 1

    monkeypatch.setattr("apps.core.email.send_mail", slow_send_mail)

    User.objects.create_user(
        email="slowsmtp@krazydeal.in", password="OldPassword!123", full_name="Slow SMTP"
    )
    client = APIClient()
    start = time.monotonic()
    res = client.post(
        reverse("auth-password-reset"),
        {"email": "slowsmtp@krazydeal.in"},
        format="json",
    )
    elapsed = time.monotonic() - start
    assert res.status_code == 200
    assert elapsed < 1.0
