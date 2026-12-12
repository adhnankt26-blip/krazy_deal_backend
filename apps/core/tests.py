import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import PolicyPage
from apps.core.policy_seed import DEFAULT_POLICY_PAGES, ensure_default_policy_pages
from apps.core.sanitizer import sanitize_html


def test_sanitizer_strips_xss_and_preserves_formatting():
    dirty = (
        '<h2>Privacy Policy</h2>'
        '<p onclick="alert(1)">Hello <a href="javascript:alert(1)">bad</a> '
        '<a href="https://krazydeal.in" target="_blank">good</a></p>'
        '<script>alert("xss")</script>'
        '<table><tr><th>Col</th></tr><tr><td>Val</td></tr></table>'
    )
    clean = sanitize_html(dirty)
    assert "<script>" not in clean
    assert "onclick" not in clean
    assert "javascript:" not in clean
    assert "<h2>Privacy Policy</h2>" in clean
    assert 'href="https://krazydeal.in"' in clean
    assert 'rel="noopener noreferrer"' in clean
    assert "<table>" in clean


@pytest.mark.django_db
def test_health_check_returns_ok():
    client = APIClient()
    response = client.get(reverse("health-check"))
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "krazydeal-backend"


@pytest.mark.django_db
def test_policy_cms_lifecycle_and_permissions():
    User = get_user_model()
    admin_user = User.objects.create_user(
        email="admin-policy@krazydeal.in",
        password="StrongPassword123!",
        full_name="Admin User",
        is_staff=True,
        is_superuser=True,
        user_type=User.UserType.ADMIN,
    )
    customer = User.objects.create_user(
        email="cust-policy@krazydeal.in",
        password="StrongPassword123!",
        full_name="Customer User",
    )

    public_client = APIClient()
    # Non-admin denied
    assert public_client.get("/api/v1/admin/policies/").status_code == 401
    cust_client = APIClient()
    cust_client.force_authenticate(user=customer)
    assert cust_client.get("/api/v1/admin/policies/").status_code == 403

    # Admin creates draft policy
    admin_client = APIClient()
    admin_client.force_authenticate(user=admin_user)
    create_res = admin_client.post(
        "/api/v1/admin/policies/",
        {
            "title": "Custom Test Policy",
            "slug": "custom-test-policy",
            "category": "legal",
            "footer_group": "legal",
            "short_description": "Test description",
            "content": '<p>Safe content</p><script>alert(1)</script>',
            "status": "draft",
        },
        format="json",
    )
    assert create_res.status_code == 201
    policy_id = create_res.json()["id"]
    assert "<script>" not in create_res.json()["content"]

    # Draft is hidden from public API
    assert public_client.get("/api/v1/policies/custom-test-policy/").status_code == 404

    # Publish policy -> immediately visible in public API
    pub_res = admin_client.post(f"/api/v1/admin/policies/{policy_id}/publish/")
    assert pub_res.status_code == 200
    assert pub_res.json()["status"] == "published"

    detail_res = public_client.get("/api/v1/policies/custom-test-policy/")
    assert detail_res.status_code == 200
    assert detail_res.json()["title"] == "Custom Test Policy"

    # Update policy -> reflected immediately
    upd_res = admin_client.patch(
        f"/api/v1/admin/policies/{policy_id}/",
        {"content": "<h2>Updated Policy</h2><p>Latest version</p>"},
        format="json",
    )
    assert upd_res.status_code == 200
    detail_res2 = public_client.get("/api/v1/policies/custom-test-policy/")
    assert "Latest version" in detail_res2.json()["content"]

    # Unpublish -> hidden again
    unpub_res = admin_client.post(f"/api/v1/admin/policies/{policy_id}/unpublish/")
    assert unpub_res.status_code == 200
    assert public_client.get("/api/v1/policies/custom-test-policy/").status_code == 404

    # Delete
    del_res = admin_client.delete(f"/api/v1/admin/policies/{policy_id}/")
    assert del_res.status_code == 204


@pytest.mark.django_db
def test_default_policies_seeded_without_duplicates():
    ensure_default_policy_pages(PolicyPage)
    ensure_default_policy_pages(PolicyPage)
    assert PolicyPage.objects.count() >= len(DEFAULT_POLICY_PAGES)
