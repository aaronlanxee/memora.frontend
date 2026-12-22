import base64
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone as dt_timezone

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from . import recall_cards
from .models import LastSeen, RegisteredObjects
from .views import extract_intent

TEMP_MEDIA = tempfile.mkdtemp()

# A tiny valid JPEG is not needed: the cards only base64 the file bytes
FAKE_JPEG = b"\xff\xd8\xff\xe0fake-jpeg\xff\xd9"


class StillCantFindIntentTests(TestCase):

    def test_still_cant_find_phrases(self):
        for text in [
            "I still can't find it",
            "I still cannot find my wallet",
            "still can't find my keys",
            "It's not there",
            "it is not there anymore",
            "I can't find it",
            "hindi ko pa rin mahanap",
            "di ko makita",
            "wala pa rin",
            "wala doon yung wallet ko",
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    extract_intent(text)["intent"], "still_cant_find"
                )

    def test_normal_questions_unchanged(self):
        self.assertEqual(extract_intent("where is my wallet?")["intent"], "find_object")
        self.assertEqual(extract_intent("can you find my phone")["intent"], "find_object")
        self.assertEqual(extract_intent("I can't find my keys")["intent"], "find_object")
        self.assertEqual(extract_intent("hello, how are you?")["intent"], "talk_AI")


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class RecallCardsTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        recall_cards._answers.clear()
        self.user = User.objects.create_user("tester", password="pw")
        self.wallet = RegisteredObjects.objects.create(
            user=self.user, name="wallet", color="#ff0000",
            image=ContentFile(FAKE_JPEG, name="wallet.jpg"),
        )
        self.phone = RegisteredObjects.objects.create(
            user=self.user, name="phone", color="#00ff00",
            image=ContentFile(FAKE_JPEG, name="phone.jpg"),
        )

    def _last_seen(self, companions):
        record = LastSeen(
            registered_object=self.wallet,
            seen_at=datetime(2026, 12, 2, 15, 42, tzinfo=dt_timezone.utc),
            source="cctv",
            similarity=0.9,
            companions=companions,
        )
        record.image.save("ls.jpg", ContentFile(FAKE_JPEG), save=False)
        record.save()

    def test_companion_card_comes_first(self):
        self._last_seen([{"name": "phone", "registered": True}])

        data = recall_cards.build_cards(self.wallet)
        kinds = [c["kind"] for c in data["cards"]]

        self.assertEqual(kinds[:2], ["companion", "context"])
        self.assertEqual(
            data["cards"][0]["question"],
            "Your phone was also in this picture. Did you pick them up together?",
        )
        self.assertTrue(data["cards"][0]["show_image"])
        self.assertEqual(
            data["cards"][1]["question"],
            "Your wallet was last seen here at 3:42 PM on December 2. "
            "What were you doing then?",
        )
        self.assertEqual(data["seen_at_text"], "December 02, 2026 at 03:42 PM")
        self.assertIsNotNone(data["image"])
        self.assertEqual(kinds[-1], "rest")

    def test_several_companions(self):
        self._last_seen([
            {"name": "phone", "registered": True},
            {"name": "cup", "registered": False},
        ])

        first = recall_cards.build_cards(self.wallet)["cards"][0]["question"]

        self.assertEqual(
            first,
            "Your phone and a cup were also in this picture. "
            "Did you pick any of them up together?",
        )

    def test_no_companions_starts_with_context(self):
        self._last_seen([])

        cards = recall_cards.build_cards(self.wallet)["cards"]

        self.assertEqual(cards[0]["kind"], "context")
        self.assertTrue(cards[0]["show_image"])

    def test_never_seen_has_no_image(self):
        data = recall_cards.build_cards(self.wallet)

        self.assertIsNone(data["image"])
        self.assertEqual(data["cards"][0]["kind"], "context")
        self.assertIn("When do you last remember having it?", data["cards"][0]["question"])
        self.assertFalse(any(c["show_image"] for c in data["cards"]))

    def test_resolve_object(self):
        self.assertEqual(
            recall_cards.resolve_object(self.user, "I still can't find my phone"),
            self.phone,
        )
        # Not named: use the last "where is my ..." question
        self.assertEqual(
            recall_cards.resolve_object(self.user, "still can't find it", "where is my wallet"),
            self.wallet,
        )
        self.assertIsNone(recall_cards.resolve_object(self.user, "still can't find it"))

    def test_uses_answer_in_memory_when_nothing_saved(self):
        recall_cards._answers.clear()
        seen = datetime(2026, 12, 2, 4, 5, tzinfo=dt_timezone.utc)
        recall_cards.remember_answer(self.user.id, "Wallet", "QUJD", seen, "cctv")

        data = recall_cards.build_cards(self.wallet)

        self.assertEqual(data["image"], "QUJD")
        self.assertEqual(data["source"], "cctv")
        self.assertEqual(data["cards"][0]["kind"], "context")
        self.assertTrue(data["cards"][0]["show_image"])
        self.assertIn("4:05 AM on December 2", data["cards"][0]["question"])
        # Memory has no "other objects", so no companion card
        self.assertNotIn("companion", [c["kind"] for c in data["cards"]])

    def test_saved_last_seen_wins_over_memory(self):
        recall_cards._answers.clear()
        recall_cards.remember_answer(self.user.id, "wallet", "TUVN", None, "cctv")
        self._last_seen([{"name": "phone", "registered": True}])

        data = recall_cards.build_cards(self.wallet)

        self.assertNotEqual(data["image"], "TUVN")
        self.assertEqual(data["cards"][0]["kind"], "companion")

    def test_answer_in_memory_expires(self):
        from unittest import mock

        recall_cards._answers.clear()
        recall_cards.remember_answer(self.user.id, "wallet", "QUJD", None)

        later = recall_cards.time.monotonic() + recall_cards.ANSWER_TTL_SECONDS + 1
        with mock.patch.object(recall_cards.time, "monotonic", return_value=later):
            self.assertIsNone(recall_cards.recent_answer(self.user.id, "wallet"))
            self.assertIsNone(recall_cards.build_cards(self.wallet)["image"])

    def test_find_answer_is_remembered_only_for_last_seen(self):
        from unittest import mock
        from . import views

        recall_cards._answers.clear()

        def located(status):
            return {
                "success": True, "query": "where is my wallet", "status": status,
                "registered_name": "wallet", "seen_at": None, "seen_at_raw": None,
                "class_name": "wallet", "source_name": "CCTV",
                "image": object(), "image_b64": "SU1H",
            }

        with mock.patch.object(views, "describe_location", return_value="It is here."), \
             mock.patch.object(views, "generate_audio", return_value=None):

            with mock.patch.object(views, "locate_object", return_value=located("live in cctv")):
                list(views._stream_find_object(self.user, "where is my wallet"))
            self.assertIsNone(recall_cards.recent_answer(self.user.id, "wallet"))

            with mock.patch.object(views, "locate_object", return_value=located("last_seen")):
                list(views._stream_find_object(self.user, "where is my wallet"))
            self.assertEqual(recall_cards.recent_answer(self.user.id, "wallet")["image"], "SU1H")

    def test_name_companions(self):
        from unittest import mock
        from . import registered_objects as ro

        companions = [
            {"class_id": "cell phone", "views": ["v"]},   # looks like the phone
            {"class_id": "cup", "views": ["v"]},          # not registered
            {"class_id": "cell phone", "views": ["v"]},   # duplicate
        ]

        with mock.patch.object(ro.memora, "detector_class", return_value="cell phone"), \
             mock.patch.object(ro.memora, "appearance_similarity", return_value=0.9), \
             mock.patch.object(ro, "get_reference_views", return_value=["ref"]):
            named = ro.name_companions(self.wallet, companions)

        self.assertEqual(named, [
            {"name": "phone", "registered": True},
            {"name": "cup", "registered": False},
        ])

    def _login(self):
        session = self.client.session
        session["user_id"] = self.user.id
        session["last_find_query"] = "where is my wallet?"
        session.save()

    def test_recall_cards_endpoint(self):
        self._last_seen([{"name": "phone", "registered": True}])
        self._login()

        resp = self.client.get("/api/recall_cards/", {"object_id": self.wallet.id})

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["object"]["name"], "wallet")
        self.assertEqual(data["cards"][0]["kind"], "companion")
        self.assertIn("intro", data)

        other = self.client.get("/api/recall_cards/", {"object_id": 9999})
        self.assertEqual(other.status_code, 404)

    def test_user_prompt_streams_cards(self):
        self._last_seen([{"name": "phone", "registered": True}])
        self._login()

        resp = self.client.post(
            "/api/user_prompt/",
            data=json.dumps({"query": "I still can't find it", "source": "chat"}),
            content_type="application/json",
        )

        self.assertEqual(resp.status_code, 200)
        events = [
            json.loads(line)
            for line in b"".join(resp.streaming_content).decode().splitlines()
            if line.strip()
        ]
        types = [e["type"] for e in events]

        # Typed in chat, but recall cards are always spoken
        self.assertEqual(types, ["meta", "cards", "text", "audio", "done"])
        self.assertTrue(events[0]["audio"])
        self.assertTrue(all(c["audio_id"] for c in events[1]["cards"]))
        self.assertEqual(events[0]["intent"], "recall_cards")
        self.assertEqual(events[1]["object"]["name"], "wallet")
        self.assertEqual(events[1]["cards"][0]["kind"], "companion")


class CardAudioTests(TestCase):
    """Each card's TTS is made once, saved, and reused."""

    def setUp(self):
        from unittest import mock

        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

        patcher = mock.patch.object(recall_cards, "CARD_AUDIO_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.calls = []

        def fake_tts(text):
            self.calls.append(text)
            return base64.b64encode(f"MP3:{text}".encode()).decode()

        tts = mock.patch.object(recall_cards.tts_service, "generate_audio", side_effect=fake_tts)
        tts.start()
        self.addCleanup(tts.stop)

        self.user = User.objects.create_user("tester", password="pw")

    def _card(self):
        return recall_cards._card("after", "Where did you go next?", "Go step by step.")

    def test_audio_id_is_stable_and_follows_the_words(self):
        a = self._card()["audio_id"]
        b = self._card()["audio_id"]
        c = recall_cards._card("after", "Something else?", "")["audio_id"]

        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertRegex(a, r"^[0-9a-f]{16}$")

    def test_generated_once_then_reused_from_file(self):
        card = self._card()

        first = recall_cards.get_card_audio(card["audio_id"])
        again = recall_cards.get_card_audio(card["audio_id"])

        self.assertEqual(first, b"MP3:Where did you go next? Go step by step.")
        self.assertEqual(again, first)
        self.assertEqual(len(self.calls), 1)   # TTS called only once
        self.assertTrue(os.path.exists(recall_cards.card_audio_path(card["audio_id"])))

        # Even after a server restart (text registry empty) the file is reused
        recall_cards._card_texts.clear()
        self.assertEqual(recall_cards.get_card_audio(card["audio_id"]), first)
        self.assertEqual(len(self.calls), 1)

    def test_unknown_or_bad_ids_are_refused(self):
        self.assertIsNone(recall_cards.get_card_audio("0123456789abcdef"))
        self.assertIsNone(recall_cards.get_card_audio("../../etc/passwd"))
        self.assertIsNone(recall_cards.get_card_audio(""))
        self.assertEqual(self.calls, [])

    def test_old_files_are_trimmed(self):
        from unittest import mock

        with mock.patch.object(recall_cards, "MAX_CARD_AUDIO_FILES", 2):
            for i in range(4):
                card = recall_cards._card("after", f"Question {i}?", "")
                recall_cards.get_card_audio(card["audio_id"])

        self.assertEqual(len(os.listdir(self.dir)), 2)

    def test_card_audio_endpoint(self):
        card = self._card()

        self.assertEqual(
            self.client.get("/api/card_audio/", {"id": card["audio_id"]}).status_code, 401
        )

        session = self.client.session
        session["user_id"] = self.user.id
        session.save()

        resp = self.client.get("/api/card_audio/", {"id": card["audio_id"]})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            base64.b64decode(resp.json()["audio"]),
            b"MP3:Where did you go next? Go step by step.",
        )

        self.assertEqual(
            self.client.get("/api/card_audio/", {"id": "0123456789abcdef"}).status_code, 404
        )

    def test_reply_audio_reads_intro_and_first_card(self):
        from unittest import mock
        from . import views

        wallet = RegisteredObjects.objects.create(
            user=self.user, name="wallet",
            image=ContentFile(FAKE_JPEG, name="wallet.jpg"),
        )
        spoken = []

        with mock.patch.object(views, "generate_audio", side_effect=lambda t: spoken.append(t) or None), \
             mock.patch.object(recall_cards, "prepare_card_audio"):
            list(views._stream_recall_cards(self.user, wallet))

        self.assertEqual(len(spoken), 1)
        self.assertTrue(spoken[0].startswith("Let's try to remember where your wallet is."))
        self.assertIn("When do you last remember having it?", spoken[0])
