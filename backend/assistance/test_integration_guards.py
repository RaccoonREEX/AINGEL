"""Fail-closed checks for features awaiting production privacy integration."""

import asyncio
from unittest.mock import patch
import httpx

from channels.testing import WebsocketCommunicator
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from assistance.live import LiveConsumer
from assistance.gemini import AIUnavailable, generate
from assistance.agent import ext_look, ext_converse
from assistance.extension import transcribe_upload
from assistance.meta_quota import MetaQuotaError
from assistance.voice import VoiceUnavailable, synthesize, voice_configured
from care.faces import FaceRecognitionDisabled
from care.people import identify, identify_view, people, scan_check


class IntegrationGuardTests(SimpleTestCase):
    @override_settings(PRODUCTION=True)
    def test_unintegrated_transcription_refuses_before_reading_audio(self):
        # A bare object has no FILES attribute: this proves the upload is not accessed.
        with patch("assistance.extension.generate") as generate:
            response = transcribe_upload(object(), object())
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.data["error"], "extension_transcription_unavailable")
            generate.assert_not_called()

    @override_settings(PRODUCTION=True)
    def test_unintegrated_agent_paths_refuse_before_capture_or_provider_access(self):
        factory = APIRequestFactory()
        user = type("User", (), {"is_authenticated": True, "is_active": True, "pk": 123})()
        with patch("assistance.agent.normalize_image") as normalize, \
             patch("assistance.agent.locate_object") as locate, \
             patch("assistance.agent.converse") as converse:
            look = factory.post("/", {"image": b"synthetic"}, format="multipart")
            force_authenticate(look, user=user)
            response = ext_look(look)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.data["error"], "agent_screen_unavailable")
            talk = factory.post("/", {"text": "synthetic"}, format="json")
            force_authenticate(talk, user=user)
            response = ext_converse(talk)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.data["error"], "agent_conversation_unavailable")
            normalize.assert_not_called()
            locate.assert_not_called()
            converse.assert_not_called()

    @override_settings(PRODUCTION=True)
    @patch.dict("os.environ", {"ELEVENLABS_API_KEY": "synthetic-key", "ELEVENLABS_VOICE_ID": "synthetic-id"})
    def test_elevenlabs_is_not_advertised_or_contacted_in_production(self):
        with patch("assistance.voice.httpx.Client") as client:
            self.assertFalse(voice_configured())
            with self.assertRaises(VoiceUnavailable):
                synthesize("synthetic", "es-EC")
            client.assert_not_called()

    @override_settings(PRODUCTION=True)
    @patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic-key"})
    def test_gemini_rest_is_blocked_before_network_in_production(self):
        with patch("assistance.gemini.httpx.Client") as client:
            with self.assertRaisesMessage(AIUnavailable, "gemini_unavailable_pending_privacy_review"):
                generate("synthetic", ["synthetic"])
            client.assert_not_called()

    @override_settings(PRODUCTION=False)
    @patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic-key", "GEMINI_FALLBACK_MODEL": "off"})
    def test_retry_requires_a_second_quota_reservation(self):
        response = httpx.Response(503, request=httpx.Request("POST", "https://example.test"))
        with patch("assistance.gemini.httpx.Client") as client, \
             patch("assistance.gemini.time.sleep"), \
             patch("assistance.gemini.reserve_meta_call", side_effect=[None, MetaQuotaError("quota")]) as reserve:
            post = client.return_value.__enter__.return_value.post
            post.return_value = response
            with self.assertRaisesMessage(AIUnavailable, "quota"):
                generate("synthetic", ["synthetic"])
            self.assertEqual(reserve.call_count, 2)
            self.assertEqual(post.call_count, 1)

    @override_settings(PRODUCTION=True)
    def test_live_websocket_is_closed_before_upstream_connect_in_production(self):
        async def check():
            with patch("assistance.live.connect") as upstream:
                socket = WebsocketCommunicator(LiveConsumer.as_asgi(), "/ws/live/")
                connected, code = await socket.connect()
                self.assertFalse(connected)
                self.assertEqual(code, 4403)
                upstream.assert_not_called()

        asyncio.run(check())

    @patch.dict("os.environ", {"AINGEL_FACE_RECOGNITION_ENABLED": "0"})
    def test_identify_refuses_before_loading_candidates_or_running_opencv(self):
        with patch("care.people.candidates_for") as candidates, patch("care.people.embeddings") as embeddings:
            with self.assertRaises(FaceRecognitionDisabled):
                identify(object(), b"synthetic")
            candidates.assert_not_called()
            embeddings.assert_not_called()

    @override_settings(PRODUCTION=True)
    @patch.dict("os.environ", {"AINGEL_FACE_RECOGNITION_ENABLED": "1"})
    def test_identify_is_unavailable_in_production_even_if_switch_is_enabled(self):
        with patch("care.people.candidates_for") as candidates, patch("care.people.embeddings") as embeddings:
            with self.assertRaises(FaceRecognitionDisabled):
                identify(object(), b"synthetic")
            candidates.assert_not_called()
            embeddings.assert_not_called()

    @override_settings(PRODUCTION=True)
    @patch.dict("os.environ", {"AINGEL_FACE_RECOGNITION_ENABLED": "1"})
    def test_new_face_capture_views_remain_closed_even_if_switch_is_enabled(self):
        factory = APIRequestFactory()
        user = type("User", (), {"is_authenticated": True, "is_active": True, "pk": 42})()
        with patch("care.people.embeddings") as embeddings, patch("care.people.access") as access:
            for view in (people, scan_check, identify_view):
                request = factory.post("/", {}, format="multipart")
                force_authenticate(request, user=user)
                response = view(request, profile_id="synthetic")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.data, {"error": "face_recognition_disabled"})
            embeddings.assert_not_called()
            access.assert_not_called()
