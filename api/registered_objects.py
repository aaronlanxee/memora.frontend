"""
Django-side helpers that connect Memora's detector to the
RegisteredObjects / LastSeen models.

Put this file next to models.py (e.g. api/registered_objects.py)
and adjust the two imports below if your layout differs.

Call install_last_seen_hook() once at startup, before the detector
runs (for example in your AppConfig.ready()):

    from .registered_objects import install_last_seen_hook
    install_last_seen_hook()

Registered photos are cropped with YOLOE, so only the object itself is
compared. The crop is stored in RegisteredObjects.cropped_image (add that
field to the model, see below) and call prepare_registered_object() right
after a photo is registered.
"""

import os
import threading
from datetime import datetime, timezone as dt_timezone

import cv2
import numpy as np
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import connection

from . import detector_service as memora
from .models import RegisteredObjects, LastSeen


# ======================================================
# SETTINGS
# ======================================================

# Learn extra CCTV views of a registered object from confident matches.
# OFF by default: with only one registered object of a class there is no
# second object to compare against, so a wrong match could teach Memora
# the wrong object. Turn on only after the matching is reliable.
# Learned views are kept in memory only.
LEARN_FROM_LAST_SEEN = False

LEARN_MIN_SIMILARITY = 0.75
LEARN_MIN_MARGIN = 0.10
LEARN_VIEW_MIN = 0.50
LEARN_VIEW_DUPLICATE = 0.92
LEARN_VIEWS_PER_EVENT = 2
MAX_LEARNED_VIEWS = 6

# Shown to the user when registering a photo goes wrong
_WARNINGS = {
    "service_not_ready": (
        "The detector is still starting, so the object will be cropped "
        "from the photo the first time you search for it."
    ),
    "unknown_class": (
        "\"{name}\" is not a kind of object Memora can track yet."
    ),
    "not_found": (
        "I couldn't find \"{name}\" in that photo. Please upload a clearer "
        "photo where the object is fully visible."
    ),
    "no_image": "I couldn't read that photo. Please upload it again.",
}


# ======================================================
# REFERENCE EMBEDDINGS
# ======================================================

# (registered id, name, image file) -> embedding of the cropped photo
_embedding_cache = {}

# registered id -> {"key": cache key, "views": [learned CCTV embeddings]}
_learned_views = {}

_embedding_lock = threading.Lock()

# Only one thread crops a photo at a time
_crop_lock = threading.Lock()


def _reference_key(registered):

    try:
        return (registered.id, registered.name, registered.image.name)
    except ValueError:
        return None


def _read_saved_crop(registered):
    """The stored crop as an image, or None."""

    cropped = getattr(registered, "cropped_image", None)

    if not cropped:
        return None

    try:
        path = cropped.path
    except ValueError:
        return None

    if not os.path.exists(path):
        return None

    return cv2.imread(path)


def _load_reference_image(registered):
    """
    The image Memora compares against: the object CROPPED out of the
    registered photo by YOLOE. It is made once and saved to
    registered.cropped_image (if the model has that field).

    Returns (image or None, status). status is "ok", "no_image",
    "unknown_class", "not_found" or "service_not_ready".
    """

    if memora.yolo_model is None or memora.embedder is None:
        return None, "service_not_ready"

    if memora.detector_class(registered.name) is None:
        return None, "unknown_class"

    has_field = hasattr(registered, "cropped_image")

    # 1. already cropped
    if has_field:

        image = _read_saved_crop(registered)

        if image is not None:
            return image, "ok"

    # 2. crop it now from the original photo
    with _crop_lock:

        if has_field:

            # another thread may have just finished it
            if hasattr(registered, "refresh_from_db"):
                registered.refresh_from_db(fields=["cropped_image"])

            image = _read_saved_crop(registered)

            if image is not None:
                return image, "ok"

        try:
            path = registered.image.path
        except ValueError:
            return None, "no_image"

        photo = cv2.imread(path)

        if photo is None:
            print(f"[REGISTERED] Could not read image: {path}")
            return None, "no_image"

        result = memora.crop_registered_photo(photo, registered.name)

        if result["status"] != "ok":

            print(
                f"[REGISTERED] Could not crop '{registered.name}' "
                f"(registered ID:{registered.id}): {result['status']}"
            )

            return None, result["status"]

        crop = result["image"]

        if has_field:

            ok, buffer = cv2.imencode(".jpg", crop)

            if ok:

                registered.cropped_image.save(
                    f"object_{registered.id}_crop.jpg",
                    ContentFile(buffer.tobytes()),
                    save=False
                )

                registered.save(update_fields=["cropped_image"])

                print(
                    f"[REGISTERED] Cropped '{registered.name}' "
                    f"(registered ID:{registered.id}) -> "
                    f"{registered.cropped_image.name}"
                )

        return crop, "ok"


def get_reference_embedding(registered):
    """
    Appearance embedding of the registered object (the CROP of its
    photo), cached until the name or image changes. Returns None if it
    can't be computed (detector not ready, unreadable image, a name
    Memora doesn't track, or the object isn't in the photo).
    """

    key = _reference_key(registered)

    if key is None:
        return None

    with _embedding_lock:
        cached = _embedding_cache.get(key)

    if cached is not None and memora.is_current_embedding(cached):
        return cached

    image, _ = _load_reference_image(registered)

    if image is None:
        return None

    embedding = memora.compute_reference_embedding(
        image,
        registered.name,
        already_cropped=True
    )

    if embedding is not None:
        with _embedding_lock:
            _embedding_cache[key] = embedding

    return embedding


def prepare_registered_object(registered):
    """
    Call right after a photo is registered. Crops the object out of the
    photo with YOLOE (saved as registered.cropped_image) and embeds it.

    Returns {"status", "cropped_url", "warning"}: warning is a message
    for the user (or None) when the photo can't be used yet.
    """

    image, status = _load_reference_image(registered)

    cropped_url = None

    if image is not None:

        get_reference_embedding(registered)

        cropped = getattr(registered, "cropped_image", None)

        if cropped:

            try:
                cropped_url = cropped.url
            except ValueError:
                pass

    warning = None

    if status != "ok":

        warning = _WARNINGS.get(status, "").format(name=registered.name) or None

    return {
        "status": status,
        "cropped_url": cropped_url,
        "warning": warning
    }


def get_reference_views(registered):
    """
    Everything Memora knows about how this registered object looks:
    the cropped registered photo plus any learned CCTV views.
    A 2-D array (views x vector length), or None.
    """

    photo = get_reference_embedding(registered)

    if photo is None:
        return None

    key = _reference_key(registered)

    with _embedding_lock:

        entry = _learned_views.get(registered.id)

        learned = (
            list(entry["views"])
            if entry is not None and entry["key"] == key
            else []
        )

    return np.vstack([photo] + learned).astype(np.float32)


def _learn_views(registered, views):
    """
    Remember up to LEARN_VIEWS_PER_EVENT new CCTV views of a registered
    object (from a tracked object that was confidently matched to it).
    """

    key = _reference_key(registered)

    if key is None or not views:
        return

    added = 0

    with _embedding_lock:

        photo = _embedding_cache.get(key)

        if photo is None:
            return

        entry = _learned_views.get(registered.id)

        if entry is None or entry["key"] != key:

            entry = {"key": key, "views": []}

            _learned_views[registered.id] = entry

        known = [photo] + entry["views"]

        for vector in views:

            if added >= LEARN_VIEWS_PER_EVENT:
                break

            if vector.shape != photo.shape:
                continue

            closest = memora.appearance_similarity(vector, known)

            if closest < LEARN_VIEW_MIN or closest >= LEARN_VIEW_DUPLICATE:
                continue

            entry["views"].append(vector)
            known.append(vector)
            added += 1

        del entry["views"][:-MAX_LEARNED_VIEWS]

    if added:

        print(
            f"[REGISTERED] Learned {added} new view(s) of "
            f"'{registered.name}' (registered ID:{registered.id})"
        )


# ======================================================
# REFERENCES FOR A QUERY
# ======================================================

def build_references(user):
    """
    The user's registered objects in the format
    memora.search_object() expects. "embedding" holds all known views
    of the object (the cropped photo plus learned CCTV views).
    """

    references = []

    for registered in RegisteredObjects.objects.filter(user=user):

        reference = {
            "id": registered.id,
            "name": registered.name,
            "embedding": get_reference_views(registered),
            "last_seen": None
        }

        record = LastSeen.objects.filter(
            registered_object=registered
        ).first()

        if record and record.image:

            try:
                reference["last_seen"] = {
                    "image_path": record.image.path,
                    "seen_at": record.seen_at
                }
            except ValueError:
                pass

        references.append(reference)

    return references


# ======================================================
# SAVING LAST SEEN TO THE DATABASE
# ======================================================

def _event_datetime(timestamp):

    if settings.USE_TZ:
        return datetime.fromtimestamp(timestamp, tz=dt_timezone.utc)

    return datetime.fromtimestamp(timestamp)


def name_companions(registered, companions):
    """
    Name the other objects that were in the last-seen picture, for the
    recall cards. A companion is credited to one of the user's OTHER
    registered objects when it clearly looks like it ("your phone");
    otherwise it keeps its detector word ("a cup").

    Returns [{"name": str, "registered": bool}], without duplicates.
    """

    if not companions:
        return []

    others = [
        other for other in RegisteredObjects.objects
        .filter(user_id=registered.user_id)
        .exclude(pk=registered.pk)
    ]

    named = []
    used = set()

    for companion in companions:

        class_id = companion.get("class_id")
        views = companion.get("views") or []

        best_similarity, best = 0.0, None

        for other in others:

            if memora.detector_class(other.name) != class_id:
                continue

            other_views = get_reference_views(other)

            if other_views is None or not views:
                continue

            similarity = memora.appearance_similarity(other_views, views)

            if similarity > best_similarity:
                best_similarity, best = similarity, other

        if best is not None and best_similarity >= memora.REGISTERED_MATCH_THRESHOLD:
            entry = {"name": best.name, "registered": True}
        else:
            entry = {"name": str(class_id), "registered": False}

        key = entry["name"].lower()

        if key in used:
            continue

        used.add(key)
        named.append(entry)

    return named


def save_last_seen(registered, event, similarity):
    """
    Create or replace the LastSeen row of a registered object.
    The previous image file is deleted.
    """

    ok, buffer = cv2.imencode(".jpg", event["image"])

    if not ok:
        return

    record = LastSeen.objects.filter(
        registered_object=registered
    ).first()

    if record is None:
        record = LastSeen(registered_object=registered)

    elif record.image:
        record.image.delete(save=False)

    source = event.get("source")

    record.seen_at = _event_datetime(event["seen_at"])
    record.source = (
        "cctv" if source == "RTSP"
        else "camera" if source == "WEBCAM"
        else ""
    )
    record.similarity = float(similarity)

    try:
        record.companions = name_companions(
            registered, event.get("companions")
        )
    except Exception as e:
        print(f"[LAST SEEN DB] Could not name companions: {e}")
        record.companions = []

    record.image.save(
        f"object_{registered.id}_{int(event['seen_at'])}.jpg",
        ContentFile(buffer.tobytes()),
        save=False
    )

    record.save()

    print(
        f"[LAST SEEN DB] Saved '{registered.name}' "
        f"(registered ID:{registered.id}) at {record.seen_at}"
    )


def handle_last_seen(event):
    """
    Called by the detector (in a worker thread) when a tracked
    object disappears.

    The last-seen picture shows what the object looked like at the end,
    so it is compared by its NEWEST views (event["recent"]), not by
    everything it ever looked like. For each user it is compared with
    ALL of that user's registered objects of the same class and credited
    to the one it looks MOST like. If two look almost equally like it,
    the match is too close to call and nothing is saved.
    """

    try:

        current_views = event.get("recent") or event["gallery"]

        scored_by_user = {}

        for registered in RegisteredObjects.objects.all():

            # e.g. a registered "mug" is tracked as YOLOE class "cup"
            if memora.detector_class(registered.name) != event["class_id"]:
                continue

            views = get_reference_views(registered)

            if views is None:
                continue

            similarity = memora.appearance_similarity(
                views,
                current_views
            )

            scored_by_user.setdefault(registered.user_id, []).append(
                (similarity, registered)
            )

        for user_id, scored in scored_by_user.items():

            scored.sort(key=lambda item: item[0], reverse=True)

            best_similarity, best = scored[0]

            if best_similarity < memora.REGISTERED_MATCH_THRESHOLD:
                continue

            runner_up = scored[1][0] if len(scored) > 1 else 0.0

            margin = best_similarity - runner_up

            if len(scored) > 1 and margin < memora.REGISTERED_MARGIN:

                print(
                    f"[LAST SEEN DB] Object ID:{event['object_id']} looks "
                    f"almost equally like '{best.name}' "
                    f"({best_similarity:.2f}) and '{scored[1][1].name}' "
                    f"({runner_up:.2f}). Too close to call; not saved."
                )

                continue

            # Was another object of the same class seen in the SAME
            # frame (so certainly a different physical object) that
            # looks clearly more like this registered object? Then the
            # lost object is the look-alike, not the user's object, and
            # it must not overwrite the registered object's last-seen.
            sibling_similarity = max(
                (
                    memora.appearance_similarity(
                        get_reference_views(best),
                        sibling_views
                    )
                    for sibling_views in event.get("siblings") or ()
                ),
                default=0.0
            )

            if sibling_similarity > best_similarity + memora.REGISTERED_MARGIN:

                print(
                    f"[LAST SEEN DB] Object ID:{event['object_id']} "
                    f"({best_similarity:.2f}) is not '{best.name}': an "
                    f"object seen at the same time looks more like it "
                    f"({sibling_similarity:.2f}). Not saved."
                )

                continue

            save_last_seen(best, event, best_similarity)

            if (
                LEARN_FROM_LAST_SEEN
                and best_similarity >= LEARN_MIN_SIMILARITY
                and margin >= LEARN_MIN_MARGIN
            ):
                _learn_views(best, current_views)

    except Exception as e:

        print(f"[LAST SEEN DB] Error: {e}")

    finally:

        # This runs in its own thread, so release its DB connection
        connection.close()


def install_last_seen_hook():
    """Connect the detector's last-seen events to the database."""

    memora.set_last_seen_callback(handle_last_seen)