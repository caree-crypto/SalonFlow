from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_alter_appointment_customer"),
    ]

    operations = [
        migrations.RenameField(
            model_name="service",
            old_name="duration_hours",
            new_name="duration",
        ),
        migrations.AddField(
            model_name="service",
            name="duration_unit",
            field=models.CharField(
                choices=[("minutes", "Minutes"), ("hours", "Hours")],
                default="hours",
                max_length=7,
            ),
        ),
    ]
