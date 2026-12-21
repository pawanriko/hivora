from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0005_auditentry")]

    operations = [
        migrations.CreateModel(
            name="Automation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("goal", models.TextField(max_length=4000)),
                ("steps", models.JSONField(blank=True, default=list)),
                ("model", models.CharField(blank=True, default="", max_length=80)),
                ("trigger", models.CharField(choices=[("manual", "Manual only"), ("hourly", "Every hour"), ("daily", "Every day"), ("weekly", "Every week")], default="manual", max_length=10)),
                ("enabled", models.BooleanField(default=True)),
                ("next_run_at", models.DateTimeField(blank=True, null=True)),
                ("last_run_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ("-updated_at", "-pk")},
        ),
        migrations.AddField(
            model_name="run",
            name="automation",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="runs", to="core.automation"),
        ),
        migrations.AddField(
            model_name="run",
            name="steps_snapshot",
            field=models.JSONField(blank=True, default=list, editable=False),
        ),
        migrations.AddField(
            model_name="run",
            name="provider_model",
            field=models.CharField(blank=True, default="", editable=False, max_length=80),
        ),
        migrations.AlterField(
            model_name="auditentry",
            name="event",
            field=models.CharField(choices=[("login", "Login"), ("run_created", "Run created"), ("run_finished", "Run finished"), ("approval_decided", "Approval decided"), ("agent_created", "Agent created"), ("agent_edited", "Agent edited"), ("automation_created", "Automation created"), ("automation_edited", "Automation edited"), ("automation_deleted", "Automation deleted"), ("automation_run", "Automation run")], editable=False, max_length=24),
        ),
    ]
