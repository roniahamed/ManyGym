from datetime import timedelta

from django.db import migrations
from django.db.models import F
from django.utils import timezone


def extend_active_sessions(apps, schema_editor):
    sessions = apps.get_model("messaging", "UserPinSession").objects.using(schema_editor.connection.alias)
    active = sessions.filter(is_active=True, expires_at__gt=timezone.now())
    # Older versions also created token aliases when verifying an identified device.
    active.filter(session_key__startswith="token:").exclude(device_id="").update(is_active=False)
    active.exclude(session_key="default").update(expires_at=F("activated_at") + timedelta(days=30))


class Migration(migrations.Migration):
    dependencies = [("messaging", "0004_usermessageblock_userpinsession_and_more")]
    operations = [migrations.RunPython(extend_active_sessions, migrations.RunPython.noop)]
