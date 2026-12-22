"""
Clears everything Memora has stored as "last seen":

  1. every LastSeen database row, plus its image file
  2. leftover images in MEDIA_ROOT/last_seen/
  3. the detector's own last_seen/ folder (the working directory
     where `python manage.py runserver` is run)

Put this file next to models.py (e.g. api/last_seen_cleanup.py)
and call clear_last_seen() from manage.py (see below).
"""

from pathlib import Path

from django.conf import settings
from django.db import DatabaseError

from .models import LastSeen

# Must match LAST_SEEN_DIR in detector_service.py.
# (Not imported from there on purpose: that module loads torch and
# the YOLO model, which is slow and not needed just to delete files.)
DETECTOR_LAST_SEEN_DIR = "last_seen"

# Matches the upload_to="last_seen/" folder of the LastSeen model
MEDIA_LAST_SEEN_SUBDIR = "last_seen"


def _remove_images(folder):
    """Delete the .jpg files directly inside a folder."""

    if not folder.is_dir():
        return 0

    removed = 0

    for image_path in folder.glob("*.jpg"):

        try:
            image_path.unlink()
            removed += 1
        except OSError as e:
            print(f"[RESET] Could not delete {image_path}: {e}")

    return removed


def clear_last_seen():
    """
    Reset all last-seen data. Safe to call when nothing exists yet
    or when the LastSeen table hasn't been migrated.
    """

    rows_deleted = 0

    # ---------- 1. Database rows + their image files ----------
    try:

        for record in LastSeen.objects.all():

            if record.image:
                record.image.delete(save=False)

            record.delete()

            rows_deleted += 1

    except DatabaseError as e:

        print(
            "[RESET] Could not clear LastSeen rows "
            f"(have you run migrate?): {e}"
        )

    # ---------- 2 + 3. Image folders (orphans too) ----------
    folders = {Path(DETECTOR_LAST_SEEN_DIR).resolve()}

    if settings.MEDIA_ROOT:

        folders.add(
            (Path(settings.MEDIA_ROOT) / MEDIA_LAST_SEEN_SUBDIR).resolve()
        )

    files_deleted = sum(_remove_images(folder) for folder in folders)

    print(
        f"[RESET] Cleared last-seen data: {rows_deleted} database "
        f"record(s), {files_deleted} image file(s) removed."
    )