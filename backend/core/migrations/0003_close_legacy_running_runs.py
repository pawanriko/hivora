from django.db import migrations
from django.utils import timezone


def close_legacy_runs(apps, schema_editor):
    Run = apps.get_model("core", "Run")
    Task = apps.get_model("core", "Task")
    db = schema_editor.connection.alias
    now = timezone.now()
    # Phase 2 and earlier did not have leases. A running row cannot be resumed
    # safely, so retain its history and release the new queue.
    ids = list(Run.objects.using(db).filter(status="running", active_key__isnull=True).values_list("pk", flat=True))
    Run.objects.using(db).filter(pk__in=ids).update(
        status="failed", finished_at=now,
        final_result="Legacy run was interrupted during the Phase 3 upgrade. Start a new run to retry.",
    )
    Task.objects.using(db).filter(run_id__in=ids, status="working").update(status="failed", finished_at=now)
    Task.objects.using(db).filter(run_id__in=ids, status="pending").update(status="skipped", finished_at=now)


class Migration(migrations.Migration):
    dependencies = [("core", "0002_run_active_key_run_lease_expires_at_run_worker_token")]
    operations = [migrations.RunPython(close_legacy_runs, migrations.RunPython.noop)]
