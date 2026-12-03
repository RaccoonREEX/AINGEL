"""Fail-closed checks for features awaiting production privacy integration."""

import asyncio
from unittest.mock import patch

from channels.testing import WebsocketCommunicator
from django.test import SimpleTestCase, override_settings

from assistance.live import LiveConsumer
from care.faces import FaceRecognitionDisabled
from care.people import identify


class IntegrationGuardTests(SimpleTestCase):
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
