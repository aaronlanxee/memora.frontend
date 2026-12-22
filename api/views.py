import base64
import hashlib
import json
import os
import re
import threading
import time
import traceback

import cv2
import requests
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_http_methods

from api.detector_service import search_object
from api.registered_objects import build_references, get_reference_embedding, prepare_registered_object
from .models import BubbleMessage, RegisteredObjects
from . import recall_cards
from . import tts_service
from .tts_service import generate_audio

# ==========================================================
# CONFIG
# ==========================================================
# Set this in your environment:  export OPENROUTER_API_KEY="sk-or-..."
# (the old key was hardcoded in source -- rotate it)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

LIVE_STATUSES = ("live in cctv", "live in camera")

# The registered object wasn't found, but a DIFFERENT object of the same
# class is visible right now / was seen before (image of that object)
DIFFERENT_OBJECT_STATUSES = ("different_object_live", "different_object_seen")


# ==========================================================
# SIMPLE VIEWS
# ==========================================================
def home(request):
    return JsonResponse({"message": "Welcome to the Memora API!"})


# ==========================================================
# STREAMING HELPERS (NDJSON: one JSON object per line)
# Event order: meta -> image -> text -> audio -> done
# ==========================================================
def _ev(**data):
    """Serialize one NDJSON event line."""
    return json.dumps(data) + "\n"


def _text_then_audio(user, text, speak=True, spoken=None):
    """
    Yield the text first, then the audio. speak=False: text only, no
    TTS and no "audio" event (the "meta" event already said audio=False).
    spoken: words to read aloud when they differ from the text shown.
    """
    BubbleMessage.objects.create(
        content=text,
        user=user,
        is_ai=True
    )

    yield _ev(type="text", response=text)

    if not speak:
        return

    try:
        audio_b64 = generate_audio(spoken or text)
    except Exception:
        traceback.print_exc()
        audio_b64 = None

    yield _ev(
        type="audio",
        audio=audio_b64,
        audio_type="audio/wav" if audio_b64 else None
    )


def _stream_talk_ai(user, query, speak=True):
    # "audio" tells the app up front whether a voice reply will follow
    yield _ev(type="meta", intent="talk_AI", audio=speak)

    text_en = str(NLP_model([
        {"role": "user", "content": query}
    ]))

    yield from _text_then_audio(user, text_en, speak=speak)
    yield _ev(type="done")


def _stream_find_object(user, query):
    print("Starting object search:", query)

    # FAST PHASE: find the object + image (no VLM yet)
    located = locate_object(query, user)

    # --------------------------------------------------
    # DETECTION FAILED
    # --------------------------------------------------
    if not located.get("success"):
        yield _ev(
            type="meta",
            intent="find_object",
            count=0,
            error=True,
            audio=True
        )

        yield from _text_then_audio(
            user,
            located.get("message")
            or located.get("response")
            or "Object detection failed."
        )

        yield _ev(type="done")
        return

    found = located.get("image") is not None

    # 1) META (immediate)
    yield _ev(
        type="meta",
        intent="find_object",
        status=located["status"],
        registered_name=located.get("registered_name"),
        seen_at=located.get("seen_at"),
        other_live=located.get("other_live", False),
        class_name=located.get("class_name"),
        count=1 if found else 0,
        # Finding an object always gets a voice reply
        audio=True
    )

    # Keep the user's own last-seen picture in memory (not on disk), so
    # "I still can't find it" can show it on the recall cards
    if found and located["status"] == "last_seen":
        recall_cards.remember_answer(
            user.id,
            located.get("registered_name"),
            located["image_b64"],
            located.get("seen_at_raw"),
            "camera" if located.get("source_name") == "camera" else "cctv",
        )

    # 2) IMAGE (immediate, before the slow VLM call)
    if found:
        yield _ev(
            type="image",
            image=located["image_b64"],
            image_type="image/jpeg"
        )

    if found and not located.get("response"):
        # SLOW PHASE: VLM location description of the user's object
        response_en = describe_location(located)
    elif found:
        # The image shows a DIFFERENT object of the same class: the
        # answer is fixed, no location description
        response_en = located["response"]
    else:
        response_en = located.get("response") or (
            "I haven't seen that object yet, so I don't know where it is."
        )

    # 3) TEXT, 4) AUDIO
    yield from _text_then_audio(user, response_en)
    yield _ev(type="done")


def _stream_recall_cards(user, registered, speak=True):
    """
    The user still can't find their object: send the guided-recall
    cards (see api/recall_cards.py). Event order:
    meta -> cards -> text -> audio -> done
    """

    yield _ev(type="meta", intent="recall_cards", audio=speak)

    if registered is None:
        yield from _text_then_audio(
            user,
            "Which object are you still looking for? "
            "Tell me its name and I'll help you remember.",
            speak=speak
        )
        yield _ev(type="done")
        return

    data = recall_cards.build_cards(registered)

    # Every card has its own saved audio; make the missing ones now
    recall_cards.prepare_card_audio(data["cards"])

    yield _ev(type="cards", **data)

    # The reply audio reads the intro AND the first card, so the first
    # card is spoken right away; the app plays the others on swipe.
    intro = recall_cards.intro_text(registered)

    yield from _text_then_audio(
        user,
        intro,
        speak=speak,
        spoken=f"{intro} {recall_cards.card_speech(data['cards'][0])}",
    )
    yield _ev(type="done")


# ==========================================================
# MAIN ENDPOINT
# ==========================================================
@csrf_exempt
def user_prompt(request):

    # ------------------------------------------------------
    # CORS PREFLIGHT
    # ------------------------------------------------------
    if request.method == "OPTIONS":
        resp = JsonResponse({})
        resp["Access-Control-Allow-Origin"] = "*"
        resp["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        resp["Access-Control-Allow-Headers"] = "Content-Type"
        return resp

    # ------------------------------------------------------
    # CHECK REQUEST METHOD
    # ------------------------------------------------------
    if request.method != "POST":
        return JsonResponse(
            {"error": "POST lamang ang pinapayagan"},
            status=405
        )

    # ------------------------------------------------------
    # GET PAYLOAD (JSON or form data)
    # ------------------------------------------------------
    try:
        if request.content_type in (
            "multipart/form-data",
            "application/x-www-form-urlencoded",
        ):
            payload = request.POST
        else:
            payload = json.loads(request.body)

        query = str(payload.get("query") or "").strip()

        # Where the question came from: "chat" (typed in the Ask screen)
        # or "voice" (Speak screen). Older apps send nothing -> voice.
        source = str(payload.get("source") or "voice").strip().lower()

    except (ValueError, AttributeError) as e:
        print("BAD PAYLOAD:", request.content_type, repr(e))
        print("RAW BODY:", request.body[:300])
        return JsonResponse(
            {"error": "Hindi wastong JSON"},
            status=400
        )

    if not query:
        print("EMPTY QUERY. PAYLOAD:", payload)
        return JsonResponse(
            {"error": "Hindi maaaring walang laman ang tanong"},
            status=400
        )

    # ------------------------------------------------------
    # GET USER (read the session NOW, not inside the generator)
    # ------------------------------------------------------
    user = User.objects.filter(id=request.session.get("user_id")).first()

    if not user:
        return JsonResponse(
            {"error": "Hindi naka-log in ang user"},
            status=401
        )

    # ------------------------------------------------------
    # SAVE ORIGINAL USER MESSAGE
    # ------------------------------------------------------
    BubbleMessage.objects.create(
        content=query,
        user=user,
        is_ai=False
    )

    # ------------------------------------------------------
    # DETECT INTENT (before streaming starts so
    # real HTTP error codes can still be returned)
    # ------------------------------------------------------
    try:
        print("QUERY:", query)

        intent = extract_intent(query)["intent"].lower()

        print("DETECTED INTENT:", intent)

    except Exception as e:
        print("AI ERROR:", str(e))
        return JsonResponse(
            {"error": "Nagkaroon ng error habang pinoproseso ang iyong kahilingan."},
            status=500
        )

    if intent == "talk_ai":
        # Typed small talk is answered with text only (no TTS);
        # spoken questions still get a voice reply.
        stream = _stream_talk_ai(user, query, speak=(source != "chat"))

    elif intent == "find_object":
        # Remember what was searched, so "I still can't find it" knows
        # which object it is about. Set before streaming starts, so the
        # session is saved with this response.
        request.session["last_find_query"] = query
        stream = _stream_find_object(user, query)

    elif intent == "still_cant_find":
        registered = recall_cards.resolve_object(
            user, query, request.session.get("last_find_query")
        )
        # Like finding an object, the recall cards are always spoken
        # (typed or said): every card is read aloud
        stream = _stream_recall_cards(user, registered, speak=True)

    else:
        return JsonResponse(
            {"error": "I could not understand your request."},
            status=400
        )

    # ------------------------------------------------------
    # STREAM THE RESPONSE
    # ------------------------------------------------------
    def safe_stream():
        # Status code is already sent once streaming starts,
        # so errors are reported as events.
        try:
            yield from stream
        except Exception:
            traceback.print_exc()
            yield _ev(
                type="error",
                error="Nagkaroon ng error habang pinoproseso ang iyong kahilingan."
            )

    resp = StreamingHttpResponse(
        safe_stream(),
        content_type="application/x-ndjson"
    )
    resp["Cache-Control"] = "no-cache"
    resp["X-Accel-Buffering"] = "no"  # stop nginx from buffering the stream
    resp["Access-Control-Allow-Origin"] = "*"
    return resp

# ==========================================================
# AUTH
# ==========================================================
@csrf_exempt
def login_user(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    username = data.get("username")
    password = data.get("password")

    user = authenticate(
        request,
        username=username,
        password=password
    )

    if user is None:
        return JsonResponse({
            "error": "Invalid username or password"
        }, status=401)

    request.session["user_id"] = user.id
    request.session.set_expiry(60 * 60 * 24 * 7)  # 7 days

    return JsonResponse({
        "message": "Login successful",
        "user_id": user.id,
        "username": user.username
    })


@csrf_exempt
def register_user(request):
    if request.method == "POST":
        data = json.loads(request.body)

        username = data["username"]
        password = data["password"]
        confirm_password = data["confirm_password"]
        email = data["email"]

        if password != confirm_password:
            return JsonResponse({
                "error": "Passwords do not match"
            }, status=400)

        user = User.objects.create_user(
            username=username,
            password=password,
            email=email
        )

        return JsonResponse({
            "message": "User created",
            "user_id": user.id,
            "username": user.username
        })


@csrf_exempt
@require_POST
def logout_user(request):
    request.session.flush()

    return JsonResponse({
        "message": "Logged out successfully"
    })


def check_session(request):

    user_id = request.session.get("user_id")
    print(f"Checking session for user_id: {user_id}")

    if not user_id:
        return JsonResponse({
            "logged_in": False
        }, status=401)

    user = User.objects.filter(id=user_id).first()

    if user is None:
        request.session.flush()
        return JsonResponse({"logged_in": False}, status=401)

    return JsonResponse({
        "logged_in": True,
        "user_id": user.id,
        "username": user.username
    })


# ==========================================================
# MESSAGES
# ==========================================================
def get_user_messages(request):
    # Fetch the logged-in user's messages, oldest -> newest
    qs = BubbleMessage.objects.filter(user=request.user) \
                              .order_by("created_at")

    data = [
        {
            "id": m.id,
            "content": m.content,
            "is_ai": m.is_ai,
            "created_at": m.created_at.isoformat(),
        }
        for m in qs
    ]

    return JsonResponse({"messages": data})


@require_http_methods(["GET"])  # only GET is allowed
def message_list(request):
    # Fetch the logged-in user's messages, oldest -> newest
    user = User.objects.filter(id=request.session.get("user_id")).first()
    qs = BubbleMessage.objects.filter(user=user) \
                              .order_by("created_at")

    data = [
        {
            "id": m.id,
            "content": m.content,
            "is_ai": m.is_ai,
            "created_at": m.created_at.isoformat(),
        }
        for m in qs
    ]

    return JsonResponse({"messages": data})


# ==========================================================
# REGISTERED OBJECTS
# ==========================================================
def get_registered_objects(request):
    user_id = request.session.get("user_id")
    user = User.objects.filter(id=user_id).first()

    if not user:
        return JsonResponse({"error": "User not found"}, status=404)

    registered_objects = user.registered_objects.all()

    data = []

    for obj in registered_objects:
        image_base64 = None

        if obj.image:
            with obj.image.open("rb") as image_file:
                image_base64 = base64.b64encode(
                    image_file.read()
                ).decode("utf-8")

        data.append({
            "id": obj.id,
            "name": obj.name,
            "color": obj.color,
            "image": image_base64,
        })

    return JsonResponse({"registered_objects": data})


def get_recall_cards(request):
    """
    GET /api/recall_cards/?object_id=<id>
    The guided-recall cards for one registered object, for a
    "Still can't find it" button in the app.
    """
    user = User.objects.filter(id=request.session.get("user_id")).first()

    if not user:
        return JsonResponse({"error": "Hindi naka-log in ang user"}, status=401)

    registered = RegisteredObjects.objects.filter(
        user=user, id=request.GET.get("object_id") or 0
    ).first()

    if registered is None:
        return JsonResponse({"error": "Object not found"}, status=404)

    data = recall_cards.build_cards(registered)
    data["intro"] = recall_cards.intro_text(registered)

    recall_cards.prepare_card_audio(data["cards"])

    return JsonResponse(data)


def get_card_audio(request):
    """
    GET /api/card_audio/?id=<audio_id>
    The spoken audio of one recall card: {"audio_id", "audio" (base64),
    "audio_type"}. Made once and saved, then reused.
    """
    user = User.objects.filter(id=request.session.get("user_id")).first()

    if not user:
        return JsonResponse({"error": "Hindi naka-log in ang user"}, status=401)

    audio_id = str(request.GET.get("id") or "")

    try:
        audio = recall_cards.get_card_audio(audio_id)
    except Exception:
        traceback.print_exc()
        audio = None

    if audio is None:
        return JsonResponse(
            {"error": "The card audio is not available."}, status=404
        )

    return JsonResponse({
        "audio_id": audio_id,
        "audio": base64.b64encode(audio).decode("ascii"),
        "audio_type": tts_service.AUDIO_MIME,
    })


@csrf_exempt
def register_object(request):
    if request.method == "POST":
        user_id = request.session.get("user_id")
        user = User.objects.filter(id=user_id).first()
        print(request.POST.get("name"))

        if not user:
            return JsonResponse({"error": "User not found"}, status=404)

        name = request.POST.get("name")
        image = request.FILES.get("image")

        if not name or not image:
            return JsonResponse({"error": "Name and image are required"}, status=400)

        registered_object = RegisteredObjects.objects.create(
            user=user,
            name=name,
            image=image
        )
        prepared = prepare_registered_object(registered_object)
        try:
            get_reference_embedding(registered_object)
        except Exception as e:
            print("Reference embedding failed:", e)

        return JsonResponse({
            "message": "Object registered successfully",
            "object_id": registered_object.id,
            "name": registered_object.name,
            "color": registered_object.color,
            "image_url": registered_object.image.url,
            "cropped_image_url": prepared["cropped_url"],
            "warning": prepared["warning"],
        })

    return JsonResponse({"error": "POST method required"}, status=405)


# ==========================================================
# MODELS
# ==========================================================
def NLP_model(prompt):

    URL = "https://openrouter.ai/api/v1/chat/completions"
    MODEL = "nvidia/nemotron-3.5-lightning:free"
    # MODEL = "nvidia/nemotron-3.5-super-vl:free"
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    })

    response = session.post(
        URL,
        json={
            "model": MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Reply in English with ONE short, accurate sentence "
                        "(max 20 words). The user may write in Tagalog, "
                        "English, or Taglish. No reasoning, lists, or extra "
                        "detail; give only the answer."
                    ),
                },
                *prompt,
            ],
            # One sentence fits easily; a low cap keeps replies short and fast
            "max_tokens": 60,
            "temperature": 0,
            "reasoning": {"effort": "none"},
        },
        timeout=120,
    )

    data = response.json()
    print(data)
    if not response.ok or "choices" not in data:
        raise RuntimeError(f"API error: {data}")
    data = data["choices"][0]["message"]["content"]
    return data


def locate_object(query, user=None):
    """
    FAST PHASE: find the object and return the image.
    No VLM call here, so the image can be sent to the user immediately.
    """

    # ======================================================
    # ASK MEMORA WHERE THE USER'S REGISTERED OBJECT IS
    # 1. Is it registered?  2. Is the SAME object live?
    # 3. Otherwise check every last-seen image.
    # ======================================================
    references = build_references(user) if user is not None else None

    found = search_object(query, references)

    status = found["status"]
    image = found["image"]
    name = found["name"]
    seen_at = found["seen_at"]

    if status == "service_not_running":
        return _message_only(
            query, status,
            "The CCTV detection service isn't running yet.",
            success=False
        )

    if status == "unknown_object":
        return _message_only(
            query, status,
            "I couldn't tell which object you're looking for.",
            success=False
        )

    if status == "not_registered":
        return _message_only(
            query, status,
            "I couldn't find that in your registered objects. "
            "Please register it first so I can look for it."
        )

    if status == "not_trackable":
        return _message_only(
            query, status,
            f"\"{name}\" is registered, but I can't track that "
            "kind of object yet."
        )

    if status == "reference_unavailable":
        return _message_only(
            query, status,
            f"I couldn't read the photo you registered for "
            f"\"{name}\". Please upload it again."
        )

    label = f"\"{name}\"" if name else "your object"
    class_name = found.get("class_name") or "object"
    source_name = "camera" if found.get("source") == "WEBCAM" else "CCTV"

    if status == "not_found":

        if found["other_objects_seen"]:
            message = (
                f"I couldn't find {label}. I saw similar objects, "
                "but none of them look like the one you registered."
            )
        else:
            message = (
                f"I haven't seen {label} yet, so I don't "
                "know where it is."
            )

        return _message_only(query, status, message)

    # Same class, but not the registered object: show that object and say
    # clearly that it isn't theirs (no VLM location description)
    if status == "different_object_live":
        message = (
            f"I can't find {label} right now. I can see a {class_name} "
            f"on the {source_name}, but it isn't the one you registered."
        )

    elif status == "different_object_seen":
        when = _format_time(seen_at)
        message = (
            f"I haven't seen {label}. I saw a {class_name}"
            + (f" on {when}" if when else " before")
            + ", but it isn't the one you registered."
        )

    else:
        message = None

    if status not in LIVE_STATUSES + ("last_seen",) + DIFFERENT_OBJECT_STATUSES or image is None:
        return {
            "success": False,
            "message": "No image returned by detector."
        }

    # ======================================================
    # CONVERT OPENCV IMAGE TO JPEG + BASE64 (ONCE)
    # ======================================================
    ok, buffer = cv2.imencode(".jpg", image)

    if not ok:
        return {
            "success": False,
            "message": "Failed to encode CCTV image."
        }

    located = {
        "success": True,
        "query": query,
        "status": status,
        "live": status in LIVE_STATUSES,
        "registered_name": name,
        "seen_at": seen_at.isoformat() if seen_at else None,
        "seen_at_raw": seen_at,
        "similarity": found["similarity"],
        "class_name": class_name,
        "source_name": source_name,
        # a different object of the same class is visible right now
        "other_live": bool(found.get("other_live")),
        "image": image,
        "image_b64": base64.b64encode(buffer.tobytes()).decode("utf-8"),
    }

    if message:
        located["response"] = message

    return located


def describe_location(located):
    """
    SLOW PHASE: ask the VLM where the object is.
    Returns the English description (with the live/last-seen prefix).
    """
    start = time.perf_counter()

    status = located["status"]
    seen_at = located.get("seen_at_raw")

    prefix = _status_prefix(status, seen_at)

    # Registered object not visible, but a look-alike is: say so first
    if status == "last_seen" and located.get("other_live"):
        when = _format_time(seen_at)
        prefix = (
            f"I can see a {located.get('class_name') or 'similar object'} "
            f"on the {located.get('source_name') or 'CCTV'} right now, "
            "but it isn't yours. "
            + (
                f"Yours was last seen on {when}."
                if when else
                "This is where yours was last seen."
            )
        )
    fallback = f"{prefix} I couldn't generate a description of its location."

    try:
        prompt = _build_location_prompt(
            located["query"],
            status,
            located.get("registered_name")
        )

        # The user still gets the full-size image; the VLM gets a smaller
        # copy, which uploads and processes much faster.
        image_b64 = _vlm_image_b64(located["image"], located["image_b64"])

        # Fast try first (reasoning off). If the model rejects that or
        # returns nothing, retry once with reasoning on. Reasoning tokens
        # count toward max_tokens, so the retry needs a bigger cap.
        description = _ask_vlm(image_b64, prompt, reasoning=False)

        if not description:
            print("VLM: empty/failed reply without reasoning, retrying with reasoning on")
            description = _ask_vlm(image_b64, prompt, reasoning=True)

        response_text = f"{prefix} {description}" if description else fallback

        print("STATUS:", status)
        print("LOCATION DESCRIPTION:", response_text)
        print("VLM ELAPSED:", round(time.perf_counter() - start, 2), "seconds")

        return response_text

    except Exception as e:
        print("OPENROUTER ERROR:", str(e))
        return fallback


VLM_MODEL = "nvidia/nemotron-3.5-super-vl:free"
VLM_MAX_WIDTH = 640  # px; enough detail for a one-sentence location
VLM_JPEG_QUALITY = 80


def _vlm_image_b64(image, original_b64):
    """
    Downscale the frame for the VLM. Falls back to the original
    base64 image if anything goes wrong.
    """
    try:
        height, width = image.shape[:2]

        if width > VLM_MAX_WIDTH:
            scale = VLM_MAX_WIDTH / width
            image = cv2.resize(
                image,
                (VLM_MAX_WIDTH, max(1, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            )

        ok, buffer = cv2.imencode(
            ".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, VLM_JPEG_QUALITY]
        )

        if ok:
            return base64.b64encode(buffer.tobytes()).decode("utf-8")

    except Exception as e:
        print("VLM IMAGE RESIZE ERROR:", str(e))

    return original_b64


def _ask_vlm(image_b64, prompt, reasoning=False):
    """
    One VLM request. Returns the description text, or "" if the call
    failed or the model returned no answer.
    """
    try:
        api_response = requests.post(
            url=OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "Content-Type": "application/json",
            },
            data=json.dumps({
                "model": VLM_MODEL,
                "messages": [{
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{image_b64}"
                            }
                        },
                        {
                            "type": "text",
                            "text": prompt
                        },
                    ],
                }],
                "reasoning": (
                    {"enabled": True} if reasoning else {"effort": "none"}
                ),
                # One sentence needs far fewer than 60 tokens; with
                # reasoning on, the thinking tokens also count.
                "max_tokens": 400 if reasoning else 60,
                "temperature": 0,
            }),
            timeout=120,
        )

        if api_response.status_code != 200:
            print(
                "OPENROUTER ERROR:",
                api_response.status_code,
                api_response.text
            )
            return ""

        message = api_response.json()["choices"][0]["message"]
        return (message.get("content") or "").strip()

    except Exception as e:
        print("OPENROUTER ERROR:", str(e))
        return ""


def VLM_model(query, user=None):
    """Kept for backwards compatibility: locate + describe in one call."""
    located = locate_object(query, user)

    if (
        located.get("success")
        and located.get("image") is not None
        and not located.get("response")
    ):
        located["response"] = describe_location(located)

    return located


# ==========================================================
# INTENT
# ==========================================================
def extract_intent(user_input):
    text = user_input.lower().strip()

    # Intent: still can't find it after Memora answered. Checked first:
    # "I still can't find my wallet" would otherwise match "find my".
    if recall_cards.is_still_cant_find(text):
        return {"intent": "still_cant_find"}

    # Intent: Find an object (English)
    find_object_patterns = [
        # English - Where questions
        r"\bwhere\s+(?:is|are|was|were)\s+(?:my|the|a|an)\b",
        r"\bwhere['’]s\s+(?:my|the|a|an)\b",
        r"\bwhere\s+is\s+\w+",
        r"\bwhere['’]s\s+\w+",
        r"\bwhere\s+are\s+\w+",

        # English - Finding objects
        r"\bwhere\s+did\s+i\s+leave\b",
        r"\bwhere\s+did\s+i\s+put\b",
        r"\bwhere\s+have\s+i\s+put\b",
        r"\b(?:find|locate|search\s+for)\s+(?:my|the|a|an)\b",
        r"\bcan\s+you\s+find\b",
        r"\bhave\s+you\s+seen\s+(?:my|the)\b",
        r"\bdo\s+you\s+know\s+where\s+(?:my|the)\b",
    ]

    for pattern in find_object_patterns:
        if re.search(pattern, text):
            return {"intent": "find_object"}

    # Default intent
    return {"intent": "talk_AI"}


# ==========================================================
# HELPERS
# ==========================================================
def _format_time(seen_at):

    if seen_at is None:
        return None

    if timezone.is_aware(seen_at):
        seen_at = timezone.localtime(seen_at)

    return seen_at.strftime("%B %d, %Y at %I:%M %p")


def _status_prefix(status, seen_at):
    """
    Fixed sentence put in front of the VLM's description, so the user
    is always told clearly whether the object is live or last seen.
    """

    if status == "live in cctv":
        return "It's visible right now on the CCTV."

    if status == "live in camera":
        return "It's visible right now on the camera."

    when = _format_time(seen_at)

    if when:
        return f"I can't see it right now. It was last seen on {when}."

    return "I can't see it right now. This is where it was last seen."


def _message_only(query, status, message, success=True):
    """Result with no image (nothing to show the user)."""

    return {
        "success": success,
        "query": query,
        "status": status,
        "live": False,
        "image": None,
        "response": message
    }


def _build_location_prompt(query, status, name):
    """
    Tell the VLM whether the image is a live frame or the last-seen
    frame, so its wording (present vs. past tense) is correct.
    """

    if status == "last_seen":
        box, tense = "red", "past tense (it WAS there)"
    else:
        box, tense = "green", "present tense"

    target = f"{query} (registered as: {name})" if name else query

    return (
        f"Target: {target}. It is inside the {box} box "
        "(several boxes = same object). "
        f"In ONE short sentence (max 20 words), {tense}, say where it is: "
        "the surface it is on and one or two nearby objects "
        "(on/under/beside/behind/between). "
        "Only state what is clearly visible. "
        "Do not mention boxes, the camera, or the image. "
        'Example: "The remote is on the sofa, next to a black phone."'
    )


# ==========================================================
# REMOVE REGISTERED OBJECTS
# ==========================================================

@csrf_exempt
@require_http_methods(["POST"])
def remove_objects(request):
    try:
        print("\n========== REMOVE OBJECT REQUEST ==========")
        print("CONTENT TYPE:", request.content_type)
        print("RAW BODY:", request.body)

        # 1. Get logged-in user
        user_id = request.session.get("user_id")

        print("SESSION USER ID:", user_id)

        user = User.objects.filter(id=user_id).first()

        if not user:
            return JsonResponse({
                "success": False,
                "message": "User not found."
            }, status=401)

        # 2. Decode request body
        try:
            if request.content_type == "application/json":
                data = json.loads(request.body.decode("utf-8"))
            else:
                data = request.POST.dict()

        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            print("JSON DECODE ERROR:", str(e))

            return JsonResponse({
                "success": False,
                "message": "Invalid JSON data.",
                "debug": str(e)
            }, status=400)

        print("RECEIVED DATA:", data)

        # 3. Get object ID
        object_id = data.get("object_id")

        print("OBJECT ID:", object_id)

        if object_id is None or str(object_id).strip() == "":
            return JsonResponse({
                "success": False,
                "message": "Object ID is required."
            }, status=400)

        # Validate object ID
        try:
            object_id = int(object_id)
        except (ValueError, TypeError):
            return JsonResponse({
                "success": False,
                "message": "Invalid object ID."
            }, status=400)

        # 4. Find object owned by logged-in user
        registered_object = user.registered_objects.filter(
            id=object_id
        ).first()

        if not registered_object:
            return JsonResponse({
                "success": False,
                "message": "Registered object not found."
            }, status=404)

        object_name = registered_object.name

        # 5. Delete object
        registered_object.delete()

        print("OBJECT DELETED:", object_name)
        print("===========================================\n")

        return JsonResponse({
            "success": True,
            "message": f"{object_name} removed successfully.",
            "object_id": object_id
        }, status=200)

    except Exception as e:
        print("REMOVE OBJECT ERROR:", str(e))
        traceback.print_exc()

        return JsonResponse({
            "success": False,
            "message": "Failed to remove registered object."
        }, status=500)


# ==========================================================
# VOICE ASSISTANT GREETING
# Spoken when the Speak screen opens. Generated ONCE with the same TTS
# voice as the answers, saved to a file and served from that file from
# then on (the app also keeps its own copy).
# ==========================================================

GREETING_TEXT = "Hello, I'm Memora. How can I help you?"

# Saved greeting audio lives here (created automatically)
GREETING_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "tts_cache"
)

_greeting_lock = threading.Lock()


def _greeting_version():
    """Changes when the greeting text or the TTS voice settings change."""
    key = "|".join([
        GREETING_TEXT,
        str(tts_service.TTS_MODEL),
        str(tts_service.VOICE),
        str(tts_service.SPEED),
        str(tts_service.OUTPUT_FORMAT),
    ])
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _greeting_path(version):
    return os.path.join(
        GREETING_DIR,
        f"greeting_{version}.{tts_service.OUTPUT_FORMAT}"
    )


def get_greeting_audio():
    """
    The greeting audio bytes: read from the saved file, or generated
    once and saved. Returns (version, bytes) or (version, None) if the
    TTS service failed (nothing is saved then, so it is retried).
    """
    version = _greeting_version()
    path = _greeting_path(version)

    with _greeting_lock:

        if os.path.exists(path):
            with open(path, "rb") as file:
                return version, file.read()

        audio_b64 = generate_audio(GREETING_TEXT)

        if not audio_b64:
            return version, None

        audio = base64.b64decode(audio_b64)

        os.makedirs(GREETING_DIR, exist_ok=True)

        # Write to a temp file first so a half-written file is never used
        temp_path = path + ".tmp"
        with open(temp_path, "wb") as file:
            file.write(audio)
        os.replace(temp_path, path)

        # Remove greetings saved for an older text / voice
        for name in os.listdir(GREETING_DIR):
            if name.startswith("greeting_") and name != os.path.basename(path):
                try:
                    os.remove(os.path.join(GREETING_DIR, name))
                except OSError:
                    pass

        print(f"[GREETING] Generated and saved {path}")

        return version, audio


@require_http_methods(["GET"])
def greeting_audio(request):
    """
    GET /api/greeting_audio/            -> {"version", "text", "audio" (base64), "audio_type"}
    GET /api/greeting_audio/?check=1    -> {"version", "text"} only (cheap
                                           check whether the app's copy is current)
    """
    version = _greeting_version()

    if request.GET.get("check"):
        return JsonResponse({"version": version, "text": GREETING_TEXT})

    try:
        version, audio = get_greeting_audio()
    except Exception:
        traceback.print_exc()
        audio = None

    if audio is None:
        return JsonResponse(
            {"error": "The greeting audio could not be generated."},
            status=503
        )

    return JsonResponse({
        "version": version,
        "text": GREETING_TEXT,
        "audio": base64.b64encode(audio).decode("ascii"),
        "audio_type": tts_service.AUDIO_MIME,
    })
