
import os, sys
from django.apps import AppConfig
from .tts_service import load_tts_model
from .detector_service import start_detector


class ObjectsConfig(AppConfig):

    default_auto_field = "django.db.models.BigAutoField"

    name = "api"

    def ready(self):

        # Prevent duplicate startup in Django autoreloader.
        if os.environ.get("RUN_MAIN") != "true":
            return


        start_detector()

        # Only load during runserver
        if "runserver" not in sys.argv:
            return
        
        load_tts_model()
