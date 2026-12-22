from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0007_connector_userprofile_providerconnection")]

    operations = [
        migrations.AddField(
            model_name="automation",
            name="run_time",
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="automation",
            name="idempotency_key",
            field=models.CharField(
                blank=True, editable=False, max_length=64, null=True, unique=True
            ),
        ),
    ]
