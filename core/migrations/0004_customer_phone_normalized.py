import re

from django.db import migrations, models


def populate_normalized_phones(apps, schema_editor):
    Customer = apps.get_model("core", "customer")
    for customer_record in Customer.objects.all().iterator():
        customer_record.phone_normalized = re.sub(r"\D", "", customer_record.phone)
        customer_record.save(update_fields=["phone_normalized"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_service_duration_and_unit"),
    ]

    operations = [
        migrations.AddField(
            model_name="customer",
            name="phone_normalized",
            field=models.CharField(blank=True, db_index=True, max_length=20),
        ),
        migrations.RunPython(
            populate_normalized_phones,
            migrations.RunPython.noop,
        ),
    ]
