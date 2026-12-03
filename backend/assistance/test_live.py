"""Gemini Live proxy: setup sent upstream, audio relayed both ways, tools, and the key never sent to the browser."""

import asyncio
import base64
import json
import os
from unittest.mock import patch

from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from care.models import Profile
from config.asgi import application


class FakeGemini:
    def __init__(self):
        self.sent = []
        self.queue = asyncio.Queue()

    async def send(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        if "setup" in msg:
            await self.queue.put(json.dumps({"setupComplete": {}}))
        elif "realtimeInput" in msg and "text" in msg["realtimeInput"]:
            for reply in (
                {"serverContent": {"inputTranscription": {"text": "¿quién está?"}}},
                {"toolCall": {"functionCalls": [{"id": "t1", "name": "who_is_here", "args": {}}]}},
                {"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": base64.b64encode(b"\x01\x00" * 8).decode()}}]}, "outputTranscription": {"text": "Hola."}}},
                {"serverContent": {"turnComplete": True}},
            ):
                await self.queue.put(json.dumps(reply))

    async def recv(self):
        return await self.queue.get()

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.queue.get()

    async def close(self):
        pass


class LiveTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("live-user", password="Synthetic!Password-2479")
        self.profile = Profile.objects.create(owner=self.user, display_name="Rosa", locale="es-EC", timezone="America/Guayaquil")
        self.client.force_login(self.user)
        self.cookie = f"sessionid={self.client.cookies['sessionid'].value}".encode()

    async def open(self):
        ws = WebsocketCommunicator(application, "/ws/live/", headers=[(b"origin", b"http://127.0.0.1:5173"), (b"cookie", self.cookie)])
        connected, _ = await ws.connect()
        self.assertTrue(connected)
        return ws

    @patch.dict(os.environ, {"GEMINI_API_KEY": "secret-test-key", "GEMINI_LIVE_SEARCH": ""})
    def test_session_relays_voice_text_and_tools(self):
        fake = FakeGemini()

        async def fake_connect(url, **kwargs):
            self.assertIn("secret-test-key", url)
            return fake

        async def run():
            with patch("assistance.live.connect", fake_connect):
                ws = await self.open()
                await ws.send_json_to({"type": "start", "profile": str(self.profile.id)})
                ready = await ws.receive_json_from(timeout=5)
                self.assertEqual(ready["type"], "ready")
                setup = fake.sent[0]["setup"]
                self.assertEqual(setup["generationConfig"]["responseModalities"], ["AUDIO"])
                self.assertIn("Rosa", setup["systemInstruction"]["parts"][0]["text"])
                self.assertNotIn("googleSearch", json.dumps(setup["tools"]))
                await ws.send_to(bytes_data=b"\x00\x01" * 160)
                await asyncio.sleep(0.2)
                self.assertEqual(fake.sent[-1]["realtimeInput"]["audio"]["mimeType"], "audio/pcm;rate=16000")
                await ws.send_json_to({"type": "text", "text": "¿quién está?"})
                seen, audio = [], b""
                for _ in range(8):
                    out = await ws.receive_output(timeout=5)
                    if out.get("bytes"):
                        audio += out["bytes"]
                        continue
                    msg = json.loads(out["text"])
                    seen.append(msg["type"])
                    if msg["type"] == "turn":
                        break
                self.assertEqual(seen, ["heard", "tool", "said", "turn"])
                self.assertEqual(audio, b"\x01\x00" * 8)
                # The camera was off: the server answered the tool itself, upstream.
                response = next(m for m in fake.sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]
                self.assertEqual(response["id"], "t1")
                self.assertIn("camera", response["response"]["result"])
                await ws.disconnect()
        asyncio.run(run())

    def test_anonymous_is_refused(self):
        async def run():
            ws = WebsocketCommunicator(application, "/ws/live/", headers=[(b"origin", b"http://127.0.0.1:5173")])
            connected, _ = await ws.connect()
            self.assertFalse(connected)
        asyncio.run(run())


class ArrivalTests(LiveTests):
    @patch.dict(os.environ, {"GEMINI_API_KEY": "secret-test-key"})
    def test_known_person_is_announced_once(self):
        fake = FakeGemini()

        async def fake_connect(url, **kwargs):
            return fake

        carlos = {"box": [0.3, 0.2, 0.6, 0.8], "horizontal": "center", "score": 0.7,
                  "person": {"id": "c1", "display_name": "Carlos", "relationship": "Padre", "is_self": False}}

        async def run():
            with patch("assistance.live.connect", fake_connect), patch("care.people.identify", return_value=[carlos]), \
                    patch("assistance.live.SCAN_EVERY", 0.0):
                ws = await self.open()
                await ws.send_json_to({"type": "start", "profile": str(self.profile.id)})
                self.assertEqual((await ws.receive_json_from(timeout=5))["type"], "ready")
                frame = base64.b64encode(b"jpeg").decode()
                await ws.send_json_to({"type": "video", "data": frame})
                arrival = await ws.receive_json_from(timeout=5)
                self.assertEqual(arrival, {"type": "arrival", "text": "Parece ser Carlos, tu padre."})
                notes = [m["realtimeInput"]["text"] for m in fake.sent if "text" in m.get("realtimeInput", {})]
                self.assertEqual(len(notes), 1)
                self.assertTrue(notes[0].startswith("[AINGEL]"))
                # Still there a few frames later: not announced again.
                for _ in range(3):
                    await ws.send_json_to({"type": "video", "data": frame})
                    await asyncio.sleep(0.1)
                notes = [m for m in fake.sent if "text" in m.get("realtimeInput", {})]
                self.assertEqual(len(notes), 1)
                await ws.disconnect()
        asyncio.run(run())
