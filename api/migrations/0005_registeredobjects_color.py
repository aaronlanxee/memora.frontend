from django.db import migrations, models

from api.object_colors import choose_color


def assign_colors(apps, schema_editor):
    """Give every existing registered object a colour, per user, oldest first."""

    RegisteredObjects = apps.get_model("api", "RegisteredObjects")

    done = {}  # user_id -> [(name, color), ...]

    for obj in RegisteredObjects.objects.order_by("id"):

        siblings = done.setdefault(obj.user_id, [])

        obj.color = choose_color(obj.name, siblings)
        obj.save(update_fields=["color"])

        siblings.append((obj.name, obj.color))


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0004_registeredobjects_cropped_image"),
    ]

    operations = [
        migrations.AddField(
            model_name="registeredobjects",
            name="color",
            field=models.CharField(blank=True, default="", max_length=7),
        ),
        migrations.RunPython(assign_colors, migrations.RunPython.noop),
    ]
