# Email verification state, ported from the v0.9.0-era implementation.
# The address itself lives on auth.User.email; existing users default to
# unverified and are not locked out.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0014_approval_gates_and_checkpoints'),
    ]

    operations = [
        migrations.AddField(
            model_name='userprofile',
            name='email_verified',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='email_verified_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
