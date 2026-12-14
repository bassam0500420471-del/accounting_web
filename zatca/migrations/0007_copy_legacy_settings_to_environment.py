
from django.db import migrations


def copy_legacy_settings(apps, schema_editor):
    ZatcaSettings = apps.get_model("zatca", "ZatcaSettings")
    ZatcaEnvironmentSettings = apps.get_model(
        "zatca",
        "ZatcaEnvironmentSettings",
    )

    database = schema_editor.connection.alias

    fields_to_copy = [
        "status",
        "is_enabled",
        "device_uuid",
        "compliance_request_id",
        "binary_security_token",
        "secret",
        "compliance_binary_security_token",
        "compliance_secret",
        "production_request_id",
        "production_binary_security_token",
        "production_secret",
        "certificate",
        "private_key",
        "public_key",
        "csr",
        "private_key_path",
        "public_key_path",
        "csr_path",
    ]

    old_records = ZatcaSettings.objects.using(database).all()

    for old in old_records:
        new_record, created = (
            ZatcaEnvironmentSettings.objects.using(database).get_or_create(
                company_id=old.company_id,
                environment=old.environment,
                defaults={
                    field: getattr(old, field)
                    for field in fields_to_copy
                },
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ("zatca", "0006_zatcaenvironmentsettings"),
    ]

    operations = [
        migrations.RunPython(
            copy_legacy_settings,
            migrations.RunPython.noop,
        ),
    ]
