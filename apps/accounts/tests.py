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
