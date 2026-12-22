# api/urls.py

from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("user_prompt/", views.user_prompt, name="user_prompt"),
    path("login/", views.login_user, name="login_user"),
    path("register/", views.register_user, name="register_user"),
    path("logout/", views.logout_user, name="logout_user"),
    path("get_messages/", views.get_user_messages, name="get_user_messages"),
    path('check-session/', views.check_session, name='check_session'),
    path("message_list/", views.message_list, name="message_list"),
    path("get_registered_objects/", views.get_registered_objects, name="get_registered_objects"),
    path("register_object/", views.register_object, name="register_object"),
    path("recall_cards/", views.get_recall_cards, name="get_recall_cards"),
    path("card_audio/", views.get_card_audio, name="get_card_audio"),
    path('remove_objects/', views.remove_objects, name='remove_objects'),
    path("greeting_audio/", views.greeting_audio, name="greeting_audio"),
]   