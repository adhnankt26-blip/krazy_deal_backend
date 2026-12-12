from django.db import migrations


def seed_policies(apps, schema_editor):
    from apps.core.policy_seed import ensure_default_policy_pages

    PolicyPage = apps.get_model("core", "PolicyPage")
    ensure_default_policy_pages(PolicyPage)


def unseed_policies(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0005_policypage_policyattachment"),
    ]

    operations = [
        migrations.RunPython(seed_policies, reverse_code=unseed_policies),
    ]
