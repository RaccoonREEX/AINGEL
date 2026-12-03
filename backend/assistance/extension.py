"""API for the AINGEL browser extension. The person creates a token in the web app (Personalizar) and pastes it in
the extension; requests carry it as `Authorization: Bearer <token>`. Tokens are signed, carry the profile and last
30 days. No cookies, so no CSRF; only a revocable grant identifier is stored."""

import base64
from datetime import timedelta

from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication
from rest_framework.decorators import api_view, authentication_classes, parser_classes, throttle_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from care.permissions import access

from .gemini import AIUnavailable, ai_mode, generate
from .gloss import MAX_TEXT, clean_vocabulary
from .models import ExtensionGrant

SALT = "aingel-extension"
MAX_AGE = 30 * 24 * 3600
MAX_AUDIO = 3 * 1024 * 1024
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/wav", "audio/mpeg", "audio/mp4", "audio/aac", "audio/flac"}
PREFIX = "Bearer aingel."


def token_for_grant(grant):
    return "aingel." + signing.dumps({"u": grant.user_id, "p": str(grant.profile_id), "g": str(grant.pk)}, salt=SALT, compress=True)


def make_token(user, profile):
    return token_for_grant(ExtensionGrant.objects.create(user=user, profile=profile))


class ExtensionTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header.startswith(PREFIX):
            return None
        try:
            data = signing.loads(header[len(PREFIX):], salt=SALT, max_age=MAX_AGE)
        except signing.BadSignature:
            raise exceptions.AuthenticationFailed("extension_token_invalid") from None
        if not isinstance(data, dict) or not isinstance(data.get("g"), str):
            raise exceptions.AuthenticationFailed("extension_token_invalid")
        try:
            grant = ExtensionGrant.objects.select_related("user").filter(
                pk=data["g"], user_id=data.get("u"), profile_id=data.get("p"), revoked_at__isnull=True,
                user__is_active=True,
            ).first()
        except (ValueError, TypeError, DjangoValidationError):
            grant = None
        if not grant:
            raise exceptions.AuthenticationFailed("extension_token_invalid")
        request.extension_profile = data.get("p")
        request.extension_grant = grant
        return (grant.user, None)

    def authenticate_header(self, request):
        return "Bearer"


class ExtensionRate(UserRateThrottle):
    scope = "extension"


def profile_of(request):
    return access(request.user, getattr(request._request, "extension_profile", None) or getattr(request, "extension_profile", None))


@api_view(["POST"])
def extension_token(request):
    """Session-authenticated (web app): a token for the extension, bound to one profile."""
    profile_id = request.data.get("profile") if isinstance(request.data, dict) else None
    if not isinstance(profile_id, str):
        return Response({"error": "profile_invalid"}, status=400)
    profile = access(request.user, profile_id)
    return Response({"token": make_token(request.user, profile), "days": MAX_AGE // 86400})


@api_view(["GET", "DELETE"])
def extension_grants(request):
    """List the caller's grants or revoke one, without exposing any bearer tokens."""
    if request.method == "GET":
        grants = ExtensionGrant.objects.filter(user=request.user, revoked_at__isnull=True,
                                                created_at__gte=timezone.now() - timedelta(seconds=MAX_AGE)).order_by("-created_at")
        return Response([{"id": str(g.pk), "profile": str(g.profile_id), "created_at": g.created_at} for g in grants])
    grant_id = request.data.get("id") if isinstance(request.data, dict) else None
    try:
        changed = ExtensionGrant.objects.filter(pk=grant_id, user=request.user, revoked_at__isnull=True).update(revoked_at=timezone.now())
    except (ValueError, TypeError, DjangoValidationError):
        changed = 0
    return Response(status=204 if changed else 404)


@api_view(["GET"])
@authentication_classes([ExtensionTokenAuthentication])
@throttle_classes([ExtensionRate])
def ext_hello(request):
    profile = profile_of(request)
    return Response({"name": profile.display_name, "locale": profile.locale, "ai": ai_mode()})


@api_view(["POST"])
@authentication_classes([ExtensionTokenAuthentication])
@throttle_classes([ExtensionRate])
@parser_classes([JSONParser])
def ext_gloss(request):
    profile_of(request)
    data = request.data if isinstance(request.data, dict) else {}
    text = data.get("text").strip() if isinstance(data.get("text"), str) else ""
    vocabulary = clean_vocabulary(data.get("vocabulary"))
    if not text or len(text) > MAX_TEXT or vocabulary is None:
        return Response({"error": "gloss_request_invalid"}, status=400)
    # The old extension expected a helper removed by the current consent-aware
    # implementation. Fail closed until this route is integrated with that flow.
    return Response({"error": "extension_gloss_unavailable"}, status=503)


def transcribe_upload(request, profile):
    """Speech in an uploaded clip (webm/ogg/mp4/wav…) → text with Gemini. Empty text when nobody spoke."""
    upload = request.FILES.get("audio")
    if not upload or upload.size > MAX_AUDIO:
        return Response({"error": "audio_invalid"}, status=400)
    mime = (upload.content_type or "").split(";")[0].strip().lower()
    if mime == "video/webm":
        mime = "audio/webm"
    if mime not in AUDIO_TYPES:
        return Response({"error": "audio_invalid"}, status=400)
    if ai_mode() == "mock":
        return Response({"text": "", "mode": "mock"})
    previous = request.data.get("previous", "")
    previous = previous[-300:] if isinstance(previous, str) else ""
    language = "Spanish" if profile.locale == "es-EC" else "English"
    instruction = (
        f"Transcribe the speech in this audio clip verbatim, in its original language (usually {language}). "
        "Return only the spoken words: no labels, timestamps or descriptions. "
        "If there is no clear speech (music, silence, noise), return exactly: -"
        " The previous transcript is context only; do not repeat it."
    )
    part = {"inline_data": {"mime_type": mime, "data": base64.b64encode(upload.read()).decode("ascii")}}
    try:
        result = generate(instruction, [part, f"Previous transcript: {previous}"], 400, timeout=30)
    except AIUnavailable as error:
        if str(error) == "ai_empty_response":
            return Response({"text": "", "mode": "gemini"})
        return Response({"error": str(error)}, status=503)
    text = result["text"].strip()
    if text in {"-", "—"} or text.startswith("[") or text.startswith("("):
        text = ""
    return Response({"text": text[:1000], "mode": result["mode"]})


@api_view(["POST"])
@authentication_classes([ExtensionTokenAuthentication])
@throttle_classes([ExtensionRate])
@parser_classes([MultiPartParser])
def ext_transcribe(request):
    """A few seconds of a tab's audio: what was said."""
    return transcribe_upload(request, profile_of(request))


class TranscribeRate(UserRateThrottle):
    scope = "transcribe"


@api_view(["POST"])
@throttle_classes([TranscribeRate])
@parser_classes([MultiPartParser])
def transcribe(request, profile_id):
    """Web app: speech to text where the browser has no speech recognition (Firefox) or it failed (Safari)."""
    return transcribe_upload(request, access(request.user, profile_id))
