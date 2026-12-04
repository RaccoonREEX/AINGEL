import asyncio
import base64
import json
import os
from unittest.mock import AsyncMock, patch

from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TransactionTestCase

from config.asgi import application
from care.models import Profile


class FakeMeta:
    def __init__(self):
        self.sent = []
        self.queue = asyncio.Queue()
        self.closed = False

    async def send(self, value):
        self.sent.append(value)

    async def recv(self):
        return json.dumps({"message_type": "session_started", "session_id": "synthetic-session"})

    def __aiter__(self):
        return self

    async def __anext__(self):
        value = await self.queue.get()
        if value is None:
            raise StopAsyncIteration
        return value

    async def close(self):
        self.closed = True


class CaptionTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        user = get_user_model().objects.create_user(username="caption-test")
        self.profile = Profile.objects.create(owner=user, display_name="Owner", consents={"microphone": True, "meta_data": True})
        self.client.force_login(user)
        self.cookie = f"sessionid={self.client.cookies['sessionid'].value}".encode()

    def socket(self, origin=b"http://127.0.0.1:5173", auth=True):
        return WebsocketCommunicator(
            application,
            "/ws/captions/",
            headers=[(b"origin", origin)]
            + ([(b"cookie", self.cookie)] if auth else []),
        )

    async def test_unauthenticated_and_untrusted_origins_denied(self):
        ws = self.socket(auth=False)
        ok, code = await ws.connect()
        self.assertFalse(ok)
        await ws.disconnect()
        ws = self.socket(origin=b"https://untrusted.invalid")
        ok, code = await ws.connect()
        self.assertFalse(ok)
        await ws.disconnect()



    @patch.dict(
        os.environ,
        {
            "ELEVENLABS_API_KEY": "synthetic-key",
        },
    )
    async def test_meta_handshake_pcm_forwarding_and_partial_events(self):
        meta = FakeMeta()
        with patch("assistance.captions.connect", new=AsyncMock(return_value=meta)):
            ws = self.socket()
            self.assertTrue((await ws.connect())[0])
            await ws.send_json_to(
                {"type": "start", "locale": "es-EC", "profile": str(self.profile.pk)}
            )
            self.assertEqual((await ws.receive_json_from())["type"], "ready")
            await ws.send_to(bytes_data=b"\x00\x00" * 1920)
            await meta.queue.put(
                json.dumps(
                    {
                        "message_type": "partial_transcript",
                        "text": "Synthetic sentence",
                    }
                )
            )
            self.assertEqual(
                (await ws.receive_json_from())["transcript"], "Synthetic sentence"
            )
            await ws.send_json_to({"type": "stop"})
            for _ in range(100):
                if meta.sent and json.loads(meta.sent[-1]).get("commit"):
                    break
                await asyncio.sleep(0.01)
            await meta.queue.put(
                json.dumps(
                    {
                        "message_type": "committed_transcript",
                        "text": "Synthetic sentence.",
                    }
                )
            )
            self.assertTrue((await ws.receive_json_from())["final"])
            self.assertEqual((await ws.receive_json_from())["type"], "closed")
            await ws.disconnect()
            self.assertTrue(meta.closed)
            self.assertEqual(base64.b64decode(json.loads(meta.sent[0])["audio_base_64"]), b"\x00\x00" * 1920)
            self.assertTrue(json.loads(meta.sent[-1])["commit"])

    async def test_unsupported_language_rejected(self):
        ws = self.socket()
        await ws.connect()
        await ws.send_json_to({"type": "start", "locale": "ru-RU", "synthetic": True})
        self.assertEqual(
            (await ws.receive_json_from())["code"], "caption_language_unsupported"
        )
        await ws.disconnect()
