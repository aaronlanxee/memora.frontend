from django.db import models
from django.contrib.auth import get_user_model

from .object_colors import choose_color

User = get_user_model()

class BubbleMessage(models.Model):
    content   = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    # optional: who sent the message
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)

    # optional: mark AI vs. user (True = AI, False = user)
    is_ai = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

class RegisteredObjects(models.Model):
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='registered_objects'
    )
    image = models.ImageField(upload_to='registered_objects/')
    name = models.CharField(max_length=255)
    cropped_image = models.ImageField(
        upload_to='registered_objects/cropped/', null=True, blank=True
        )

    # Bounding-box colour ("#RRGGBB") for the CCTV window and the
    # "My items" card. Chosen automatically on first save.
    color = models.CharField(max_length=7, blank=True, default="")

    def save(self, *args, **kwargs):
        if not self.color:
            siblings = (
                RegisteredObjects.objects
                .filter(user_id=self.user_id)
                .exclude(pk=self.pk)
                .values_list("name", "color")
            )
            self.color = choose_color(self.name, siblings)

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} - {self.user.username}"


class LastSeen(models.Model):
    """
    Where and when a registered object was last seen.
    One row per registered object; it is replaced (and the old image
    file deleted) each time that object is saved as "last seen" again.
    """

    id = models.AutoField(primary_key=True)

    registered_object = models.OneToOneField(
        RegisteredObjects,
        on_delete=models.CASCADE,
        related_name='last_seen'
    )

    # Full frame from the last YOLO detection, with the object boxed
    image = models.ImageField(upload_to='last_seen/')

    # Date and time the object was last detected
    seen_at = models.DateTimeField()

    # "cctv" or "camera"
    source = models.CharField(max_length=20, blank=True)

    # How closely it matched the registered photo (0..1)
    similarity = models.FloatField(default=0.0)

    # Other objects in the same picture, for the recall cards:
    # [{"name": "phone", "registered": true}, {"name": "cup", ...}]
    companions = models.JSONField(default=list, blank=True)

    def __str__(self):
        return f"{self.registered_object.name} last seen {self.seen_at}"