from django.urls import path

from . import auth, views, mfa, faces, knowledge, signs, people, sign_registry
from assistance.sign_recognition import recognize_signs
from assistance.companion import chat
from assistance.conversation import conversation
from assistance.gloss import gloss
from assistance.voice import speak
from assistance.extension import extension_token, ext_hello, ext_gloss, ext_transcribe, transcribe
from assistance import agent

urlpatterns = [
    path("auth/session/", auth.session),
    path("auth/login/", auth.authenticate_user),
    path("auth/register/", auth.authenticate_user, {"register": True}),
    path("auth/logout/", auth.sign_out),
    path("auth/mfa/verify/", mfa.verify_challenge),
    path("auth/mfa/status/", mfa.mfa_status),
    path("auth/mfa/setup/", mfa.mfa_setup),
    path("auth/mfa/enable/", mfa.mfa_enable),
    path("auth/mfa/disable/", mfa.mfa_disable),
    path("profiles/", views.profiles),
    path("invites/accept/", views.accept_invite),
    path("profiles/<uuid:profile_id>/", views.profile_detail),
    path("profiles/<uuid:profile_id>/communication/", views.communication),
    path("profiles/<uuid:profile_id>/resources/search/", knowledge.resources),
    path("profiles/<uuid:profile_id>/companion/chat/", chat),
    path("profiles/<uuid:profile_id>/conversation/", conversation),
    path("profiles/<uuid:profile_id>/signs/catalog/", signs.catalog),
    path("profiles/<uuid:profile_id>/signs/lookup/", signs.lookup),
    path("profiles/<uuid:profile_id>/signs/gloss/", gloss),
    path("profiles/<uuid:profile_id>/signs/recognize/", recognize_signs),
    path("signs/registry/", sign_registry.registry),
    path("signs/feedback/", sign_registry.feedback),
    path("profiles/<uuid:profile_id>/voice/", speak),
    path("profiles/<uuid:profile_id>/transcribe/", transcribe),
    path("auth/extension-token/", extension_token),
    path("ext/hello/", ext_hello),
    path("ext/gloss/", ext_gloss),
    path("ext/transcribe/", ext_transcribe),
    path("ext/converse/", agent.ext_converse),
    path("ext/voice/", agent.ext_voice),
    path("ext/look/", agent.ext_look),
    path("agent/config/", agent.agent_config),
    path("agent/pair/start/", agent.pair_start),
    path("agent/pair/approve/", agent.pair_approve),
    path("agent/pair/poll/", agent.pair_poll),
    path("profiles/<uuid:profile_id>/signs/clips/<str:clip_id>/", signs.clip_content),
    path("profiles/<uuid:profile_id>/circle/", views.circle),
    path("profiles/<uuid:profile_id>/circle/<uuid:member_id>/", views.membership),
    path(
        "profiles/<uuid:profile_id>/invitations/<uuid:invitation_id>/",
        views.cancel_invite,
    ),
    path("profiles/<uuid:profile_id>/routines/", views.routines),
    path(
        "profiles/<uuid:profile_id>/routines/<uuid:routine_id>/", views.routine_detail
    ),
    path(
        "profiles/<uuid:profile_id>/routines/<uuid:routine_id>/confirm/",
        views.routine_confirm,
    ),
    path("profiles/<uuid:profile_id>/messages/", views.messages),
    path(
        "profiles/<uuid:profile_id>/messages/<uuid:message_id>/", views.message_delete
    ),
    path("profiles/<uuid:profile_id>/memories/", views.memories),
    path("profiles/<uuid:profile_id>/memories/<uuid:memory_id>/", views.memory_detail),
    path("profiles/<uuid:profile_id>/ask/", views.ask),
    path("profiles/<uuid:profile_id>/audit/", views.audit_events),
    path("profiles/<uuid:profile_id>/people/", people.people),
    path("profiles/<uuid:profile_id>/people/scan-check/", people.scan_check),
    path("profiles/<uuid:profile_id>/people/identify/", people.identify_view),
    path("profiles/<uuid:profile_id>/people/<uuid:person_id>/", people.person_detail),
    path("profiles/<uuid:profile_id>/faces/", faces.family_faces),
    path("profiles/<uuid:profile_id>/faces/consent/", faces.face_consent),
    path("profiles/<uuid:profile_id>/faces/recognize/", faces.recognize_family),
]
