"""AINGEL's voice: ElevenLabs text-to-speech. Key and voice come from the environment:
ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID, ELEVENLABS_MODEL (default eleven_flash_v2_5). Text is never stored."""

import os
import re

import httpx
from django.conf import settings
from django.http import HttpResponse
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from care.permissions import access

MAX_TEXT = 1200


class VoiceRate(UserRateThrottle):
    scope = "tts"


def voice_configured():
    # Provider-specific consent and spending controls are not integrated yet.
    return not settings.PRODUCTION and bool(os.environ.get("ELEVENLABS_API_KEY", "").strip() and os.environ.get("ELEVENLABS_VOICE_ID", "").strip())


def spoken(text, locale):
    """The name is pronounced like "angel" (AYN-jel)."""
    return re.sub(r"\bAINGEL\b", "Éinyel" if locale == "es-EC" else "Angel", text, flags=re.IGNORECASE)


@api_view(["POST"])
@throttle_classes([VoiceRate])
def speak(request, profile_id):
    profile = access(request.user, profile_id)
    text = request.data.get("text") if isinstance(request.data, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return Response({"error": "voice_request_invalid"}, status=400)
    if not voice_configured():
        return Response({"error": "voice_not_configured"}, status=503)
    try:
        content = synthesize(text.strip(), profile.locale)
    except VoiceUnavailable:
        return Response({"error": "voice_unavailable"}, status=503)
    audio = HttpResponse(content, content_type="audio/mpeg")
    audio["Cache-Control"] = "no-store"
    return audio


class VoiceUnavailable(Exception):
    pass


def synthesize(text, locale):
    """MP3 bytes of [text] in AINGEL's ElevenLabs voice."""
    if settings.PRODUCTION:
        raise VoiceUnavailable("voice_unavailable_pending_privacy_review")
    voice = os.environ["ELEVENLABS_VOICE_ID"].strip()
    model = os.environ.get("ELEVENLABS_MODEL", "").strip() or "eleven_flash_v2_5"
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            response = client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"].strip(), "Accept": "audio/mpeg"},
                json={
                    "text": spoken(text, locale),
                    "model_id": model,
                    "language_code": "es" if locale == "es-EC" else "en",
                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.8, "speed": 1.0},
                },
            )
        response.raise_for_status()
    except httpx.HTTPError:
        raise VoiceUnavailable() from None
    return response.content
