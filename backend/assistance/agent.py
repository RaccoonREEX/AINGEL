"""AINGEL for Windows: the agent the person downloads from the web app to control the whole computer by voice.

Pairing works like connecting a TV: the agent asks for a short code, opens AINGEL in the browser with it, the person
(already signed in) presses «Conectar», and the agent receives the same kind of signed token the browser extension
uses. Nothing else is collected: the agent only sends audio, text and screenshots when the person talks to it.
"""

import hashlib
import os
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from care.permissions import access

from .companion import CompanionUnavailable, categorical_preferences
from .conversation import APP_ACTIONS, MAX_TURN_CHARS, converse
from .extension import ExtensionRate, ExtensionTokenAuthentication, profile_of, token_for_grant
from .locate import locate_object
from .models import AgentPairing, ExtensionGrant
from .scene import SceneUnavailable, describe_scene, normalize_image
from .voice import MAX_TEXT, VoiceUnavailable, synthesize, voice_configured

AGENT_VERSION = "0.1.0"
# Fixed by the signing key in .local/aingel-extension.pem (web/extension/pack_crx.py). AINGEL_EXTENSION_ID=off disables it.
EXTENSION_ID = "fcfhmmfkcghehmlfpnajkbhcjfijhfjk"
CHROME_STORE = "https://clients2.google.com/service/update2/crx"
PAIR_SECONDS = 600
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


class PairingRate(AnonRateThrottle):
    scope = "pairing"


class PairApprovalRate(UserRateThrottle):
    scope = "pair_approval"


def _hash(device_code):
    return hashlib.sha256(device_code.encode()).hexdigest()


def _clean_name(value):
    return "".join(c for c in str(value or "")[:60] if c.isprintable()).strip() or "PC"


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def agent_config(request):
    """What the installer needs: the agent version, and the extension it asks Chrome, Edge and Brave to install from
    this server (signed .crx + update.xml in /downloads/extension/, like Atalaya)."""
    extension = os.environ.get("AINGEL_EXTENSION_ID", EXTENSION_ID).strip()
    # Home computers (not in a domain) only accept store extensions: set AINGEL_EXTENSION_SOURCE=store once the
    # extension is in the Chrome Web Store (same id, thanks to the manifest key), and AINGEL_EDGE_EXTENSION_ID for Edge.
    store = os.environ.get("AINGEL_EXTENSION_SOURCE", "").strip() == "store"
    return Response({
        "version": AGENT_VERSION,
        "extension_id": "" if extension == "off" else extension,
        "extension_update": CHROME_STORE if store else "/downloads/extension/update.xml",
        "edge_extension_id": os.environ.get("AINGEL_EDGE_EXTENSION_ID", "").strip(),
        "download": "/downloads/AINGEL-Setup.exe",
    })


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PairingRate])
def pair_start(request):
    device_code = secrets.token_urlsafe(32)
    name = _clean_name(request.data.get("name") if isinstance(request.data, dict) else "")
    # Expired challenges contain no bearer token; cleaning only these avoids unbounded growth.
    AgentPairing.objects.filter(expires_at__lte=timezone.now()).delete()
    for _ in range(5):
        user_code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        try:
            with transaction.atomic():
                AgentPairing.objects.create(user_code=user_code, device_hash=_hash(device_code), device_name=name,
                                            expires_at=timezone.now() + timedelta(seconds=PAIR_SECONDS))
            break
        except IntegrityError:
            continue
    else:
        return Response({"error": "pairing_unavailable"}, status=503)
    return Response({"device_code": device_code, "user_code": user_code, "path": f"/?conectar={user_code}",
                     "interval": 2, "expires_in": PAIR_SECONDS})


@api_view(["GET", "POST"])
@throttle_classes([PairApprovalRate])
def pair_approve(request):
    """Session (web app). GET: which computer asks; POST {code, profile}: connect it to that profile."""
    code = (request.query_params.get("code") if request.method == "GET" else (request.data.get("code") if isinstance(request.data, dict) else "")) or ""
    code = str(code).strip().upper()[:12]
    with transaction.atomic():
        entry = AgentPairing.objects.select_for_update().filter(user_code=code, expires_at__gt=timezone.now(),
                                                                consumed_at__isnull=True).first()
        if not entry:
            return Response({"error": "pairing_expired"}, status=404)
        if request.method == "GET":
            return Response({"name": entry.device_name})
        if entry.grant_id is not None:
            return Response({"error": "pairing_already_approved"}, status=409)
        profile_id = request.data.get("profile")
        if not isinstance(profile_id, str):
            return Response({"error": "profile_invalid"}, status=400)
        profile = access(request.user, profile_id)
        entry.grant = ExtensionGrant.objects.create(user=request.user, profile=profile)
        entry.save(update_fields=["grant"])
        return Response({"ok": True, "name": entry.device_name})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PairingRate])
def pair_poll(request):
    device_code = request.data.get("device_code") if isinstance(request.data, dict) else None
    if not isinstance(device_code, str) or len(device_code) > 100:
        return Response({"error": "pairing_invalid"}, status=400)
    with transaction.atomic():
        entry = AgentPairing.objects.select_for_update().filter(device_hash=_hash(device_code),
            expires_at__gt=timezone.now(), consumed_at__isnull=True).first()
        if not entry:
            return Response({"error": "pairing_expired"}, status=404)
        if not entry.grant_id:
            return Response({"pending": True})
        grant = ExtensionGrant.objects.select_related("user", "profile").filter(pk=entry.grant_id, revoked_at__isnull=True,
                                                                                user__is_active=True).first()
        if not grant:
            return Response({"error": "pairing_expired"}, status=404)
        # Access could have changed after the person approved and before the agent polled.
        profile = access(grant.user, grant.profile_id)
        entry.consumed_at = timezone.now()
        entry.save(update_fields=["consumed_at"])
        return Response({"token": token_for_grant(grant), "name": profile.display_name, "locale": profile.locale})


# ---------- What the agent uses after pairing (Bearer token, like the extension) ----------

@api_view(["POST"])
@authentication_classes([ExtensionTokenAuthentication])
@throttle_classes([ExtensionRate])
@parser_classes([JSONParser])
def ext_converse(request):
    """One spoken turn: the agent sends what the person said, the recent turns and the window in front."""
    if settings.PRODUCTION:
        return Response({"error": "agent_conversation_unavailable"}, status=503)
    profile = profile_of(request)
    data = request.data if isinstance(request.data, dict) else {}
    text = data.get("text").strip() if isinstance(data.get("text"), str) else ""
    actions = data.get("actions", [])
    window = data.get("window", "")
    if not text or len(text) > MAX_TURN_CHARS or not isinstance(actions, list) or not set(actions) <= set(APP_ACTIONS):
        return Response({"error": "conversation_request_invalid"}, status=400)
    turns = []
    for turn in (data.get("history") or [])[-10:]:
        if isinstance(turn, dict) and turn.get("role") in ("user", "assistant") and isinstance(turn.get("text"), str) and turn["text"].strip():
            turns.append({"role": turn["role"], "text": turn["text"].strip()[:MAX_TURN_CHARS]})
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    turns.append({"role": "user", "text": text})
    window = window.strip()[:200] if isinstance(window, str) else ""
    try:
        result = converse(turns, profile.locale, categorical_preferences(profile.communication), profile, tuple(actions),
                          window_in_front=window)
    except CompanionUnavailable as error:
        return Response({"error": str(error)}, status=503)
    return Response({"text": result.get("text", ""), "action": result.get("action"), "mode": result.get("mode")})


@api_view(["POST"])
@authentication_classes([ExtensionTokenAuthentication])
@throttle_classes([ExtensionRate])
@parser_classes([JSONParser])
def ext_voice(request):
    profile = profile_of(request)
    text = request.data.get("text") if isinstance(request.data, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return Response({"error": "voice_request_invalid"}, status=400)
    if not voice_configured():
        return Response({"error": "voice_not_configured"}, status=503)
    try:
        audio = HttpResponse(synthesize(text.strip(), profile.locale), content_type="audio/mpeg")
    except VoiceUnavailable:
        return Response({"error": "voice_unavailable"}, status=503)
    audio["Cache-Control"] = "no-store"
    return audio


@api_view(["POST"])
@authentication_classes([ExtensionTokenAuthentication])
@throttle_classes([ExtensionRate])
@parser_classes([MultiPartParser])
def ext_look(request):
    """A screenshot of the person's screen: described (kind screen or drawing), or searched for something to click."""
    # This older endpoint has not yet been integrated with screen-specific consent,
    # revocation and the synthetic-only policy. Refuse before reading the upload.
    if settings.PRODUCTION:
        return Response({"error": "agent_screen_unavailable"}, status=503)
    profile = profile_of(request)
    upload = request.FILES.get("image")
    if not upload:
        return Response({"error": "image_invalid"}, status=400)
    try:
        image = normalize_image(upload)
    except ValueError as error:
        return Response({"error": str(error)}, status=400)
    target = str(request.data.get("target", "")).strip()[:120]
    try:
        if target:
            return Response(locate_object(image, target))
        kind = request.data.get("kind") if request.data.get("kind") in ("screen", "drawing") else "screen"
        focus = str(request.data.get("focus", "")).strip()[:200]
        return Response(describe_scene(image, profile.locale, kind=kind, focus=focus))
    except SceneUnavailable as error:
        return Response({"error": str(error)}, status=503)
