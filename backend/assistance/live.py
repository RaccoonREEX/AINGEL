"""Live conversation with AINGEL through Gemini Live (WebSocket proxy; the key never reaches the browser).

Browser → here: binary frames = microphone PCM16 16 kHz mono; JSON {type: start|video|text|tool_result|stop}.
Here → browser: binary frames = AINGEL's voice PCM16 24 kHz (only with voice "gemini");
JSON {type: ready|heard|said|turn|interrupted|tool|error|closed}.

The session reconnects by itself with Gemini's resumption handle when a connection ends (~10 min) and keeps a
sliding context window, so it can run for as long as the person keeps it open (capped at MAX_MINUTES).
"Who is in front?" is answered here, with local face recognition on the last camera frame.
"""

import asyncio
import base64
import contextlib
import json
import logging
import os
import time

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from care.permissions import access

from .conversation import support_needs
from .meta_quota import MetaQuotaError, reserve_meta_call

log = logging.getLogger(__name__)
URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key="
MAX_MINUTES = 60
SCAN_EVERY = 2.0      # seconds between local face checks of the camera
GONE_AFTER = 20.0     # a person unseen this long has left
ANNOUNCE_AGAIN = 300  # a person who left and came back is announced again after 5 minutes
QUIET = 1.5           # wait this long after the person stops talking before AINGEL speaks up
MAX_FRAME = 600_000
OBJECT = {"type": "OBJECT", "properties": {}}

SERVER_TOOLS = {
    "who_is_here": "Recognise the known people (family, friends, carers, the person themself) in the current camera "
                   "image. Use it when asked who is there or when a person appears; never guess names yourself.",
}
CLIENT_TOOLS = {
    "open_sign_translator": "Open the sign-language translator screen.",
    "stop_live": "End this live conversation when the person says goodbye or asks to stop.",
}


def model():
    return os.environ.get("GEMINI_LIVE_MODEL", "").strip() or "gemini-3.8-live"


class LiveConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.upstream = None
        self.reader = None
        self.handle = ""
        self.frame = None
        self.profile = None
        self.options = {}
        self.closing = False
        self.reconnecting = False
        # Arrivals: known people seen in the camera, announced by AINGEL without being asked.
        self.seen = {}          # person id -> last time seen
        self.announced = {}     # person id -> last time announced
        self.waiting = []       # people to announce when the conversation allows it
        self.scanning = False
        self.last_scan = 0.0
        self.user_at = 0.0      # last time the person was heard
        self.model_busy = False
        self.quota_lock = asyncio.Lock()
        self.audio_bytes = 0
        self.last_video_at = 0.0
        user = self.scope.get("user")
        if not user or not user.is_authenticated or not user.is_active:
            await self.close(code=4401)
            return
        await self.accept()
        self.deadline = asyncio.get_running_loop().call_later(MAX_MINUTES * 60, lambda: asyncio.ensure_future(self.end("time_limit")))

    @database_sync_to_async
    def load_profile(self, profile_id):
        profile = access(self.scope["user"], profile_id)
        return {"id": str(profile.id), "name": profile.display_name, "locale": profile.locale,
                "timezone": profile.timezone or "America/Guayaquil", "support": support_needs(profile),
                "allergies": (profile.allergies or "").strip()[:300]}

    def setup(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        p = self.profile
        es = p["locale"] == "es-EC"
        try:
            now = datetime.now(ZoneInfo(p["timezone"])).strftime("%A %Y-%m-%d %H:%M")
        except Exception:
            now = datetime.now().strftime("%A %Y-%m-%d %H:%M")
        rules = (
            f"You are AINGEL, a warm, calm and patient accessibility companion. Speak {'Spanish (Ecuador)' if es else 'English'}, "
            "short and natural, like a person, never like a list. You may see the person's camera; describe what matters "
            "(obstacles, people, readable text) only when it helps or when asked, saying left, right or in front. "
            "When you see a drawing or picture and the person asks about it, do not interpret it: say what it is, then its parts, "
            "then how it is drawn (which lines are thicker or thinner, pressure, sketchy or firm strokes, shading, colours, whether "
            "the pupils have a shine, what is missing), concretely and part by part. "
            "Never guess who someone is: call who_is_here. When a message starts with [AINGEL], it comes from the app, "
            "not from the person: say its news briefly and kindly, with care (recognition can be wrong). Do not diagnose or give doses; for danger, advise local "
            "emergency services or a trusted person. "
            f"The person's name is {p['name']}. Local date and time: {now} ({p['timezone']}). "
            + (f"Support needs: {p['support']}. " if p["support"] else "")
            + (f"Allergies: {p['allergies']}. " if p["allergies"] else "")
        )
        declarations = [{"name": n, "description": d, "parameters": OBJECT} for n, d in {**SERVER_TOOLS, **CLIENT_TOOLS}.items()]
        setup = {
            "model": "models/" + model(),
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.options.get("gemini_voice", "Kore")}}}},
            "systemInstruction": {"parts": [{"text": rules}]},
            # Google Search inside Live needs a paid Gemini plan: opt in with GEMINI_LIVE_SEARCH=1.
            "tools": [{"functionDeclarations": declarations}] + ([{"googleSearch": {}}] if os.environ.get("GEMINI_LIVE_SEARCH") == "1" else []),
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
            "contextWindowCompression": {"slidingWindow": {}},
            "sessionResumption": {"handle": self.handle} if self.handle else {},
        }
        return {"setup": setup}

    async def open_upstream(self):
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise RuntimeError("ai_not_configured")
        await sync_to_async(reserve_meta_call, thread_sensitive=False)(account=self.scope["user"].pk)
        self.quota_checked_at = time.monotonic()
        self.audio_started_at = self.quota_checked_at
        self.audio_bytes = 0
        upstream = await connect(URL + key, open_timeout=20, max_size=None, max_queue=64)
        await upstream.send(json.dumps(self.setup()))
        first = json.loads(await asyncio.wait_for(upstream.recv(), 20))
        if "setupComplete" not in first:
            await upstream.close()
            raise RuntimeError("live_setup_failed")
        self.upstream = upstream
        self.reader = asyncio.create_task(self.drain(upstream))

    async def send_json(self, value):
        with contextlib.suppress(Exception):
            await self.send(text_data=json.dumps(value))

    async def receive(self, text_data=None, bytes_data=None):
        if bytes_data is not None:
            if self.upstream and 0 < len(bytes_data) <= 64_000:
                self.audio_bytes += len(bytes_data)
                if self.audio_bytes > 32_000 * (time.monotonic() - self.audio_started_at + 5):
                    await self.end("audio_rate_exceeded")
                    return
                await self.forward({"realtimeInput": {"audio": {"data": base64.b64encode(bytes_data).decode("ascii"), "mimeType": "audio/pcm;rate=16000"}}})
            return
        try:
            msg = json.loads(text_data or "{}")
        except ValueError:
            return
        kind = msg.get("type")
        if kind == "start" and not self.upstream and not self.profile:
            try:
                self.profile = await self.load_profile(msg.get("profile"))
            except Exception:
                await self.end("profile_invalid")
                return
            voice = msg.get("gemini_voice")
            self.options = {"gemini_voice": voice if isinstance(voice, str) and voice.isalpha() and len(voice) < 30 else "Kore"}
            try:
                await self.open_upstream()
            except MetaQuotaError as error:
                await self.end(str(error))
                return
            except (OSError, ValueError, TimeoutError, WebSocketException, RuntimeError) as error:
                # Only the failure kind is logged, never the key or the content.
                status = getattr(getattr(error, "response", None), "status_code", "")
                log.warning("live upstream failed: %s %s %s", type(error).__name__, status, str(error)[:80] if isinstance(error, RuntimeError) else "")
                await self.end(str(error) if isinstance(error, RuntimeError) else "live_unavailable")
                return
            await self.send_json({"type": "ready", "model": model()})
        elif kind == "video" and isinstance(msg.get("data"), str) and len(msg["data"]) <= MAX_FRAME:
            if time.monotonic() - self.last_video_at < 0.5:
                return
            self.last_video_at = time.monotonic()
            self.frame = msg["data"]
            await self.forward({"realtimeInput": {"video": {"data": msg["data"], "mimeType": "image/jpeg"}}})
            if not self.scanning and time.monotonic() - self.last_scan >= SCAN_EVERY:
                self.scanning = True
                self.last_scan = time.monotonic()
                asyncio.ensure_future(self.scan(self.frame))
        elif kind == "text" and isinstance(msg.get("text"), str) and msg["text"].strip():
            await self.forward({"realtimeInput": {"text": msg["text"][:1000]}})
        elif kind == "tool_result" and isinstance(msg.get("id"), str):
            await self.forward({"toolResponse": {"functionResponses": [{"id": msg["id"], "name": str(msg.get("name", ""))[:60], "response": {"result": str(msg.get("result", "ok"))[:500]}}]}})
        elif kind == "stop":
            await self.end("")

    async def forward(self, value):
        if not self.upstream:
            return
        async with self.quota_lock:
            if time.monotonic() - self.quota_checked_at >= 30:
                try:
                    await sync_to_async(reserve_meta_call, thread_sensitive=False)(account=self.scope["user"].pk)
                except MetaQuotaError as error:
                    await self.end(str(error))
                    return
                self.quota_checked_at = time.monotonic()
        if not self.upstream:
            return
        try:
            await self.upstream.send(json.dumps(value))
        except ConnectionClosed:
            pass  # drain() reconnects

    async def who_is_here(self):
        if not self.frame:
            return "The camera is off; ask the person to open AINGEL's eyes."
        from care.models import Profile
        from care.people import identify, people_line

        def run():
            profile = Profile.objects.get(pk=self.profile["id"])
            found = identify(profile, base64.b64decode(self.frame))
            return people_line(found, self.profile["locale"]) or ("No reconozco a nadie conocido en la imagen." if self.profile["locale"] == "es-EC" else "I don't recognise anyone known in the image.")
        try:
            return await sync_to_async(run, thread_sensitive=True)()
        except Exception:
            return "Face recognition is not available right now."

    async def scan(self, frame):
        """Local face check of one camera frame; new arrivals wait for a quiet moment to be announced."""
        from care.models import Profile
        from care.people import identify

        def run():
            return identify(Profile.objects.get(pk=self.profile["id"]), base64.b64decode(frame))
        try:
            found = await sync_to_async(run, thread_sensitive=True)()
        except Exception:
            found = []
        finally:
            self.scanning = False
        now = time.monotonic()
        for face in found:
            person = face["person"]
            if not person or person["is_self"]:
                continue
            pid = person["id"]
            arrived = now - self.seen.get(pid, -1e9) > GONE_AFTER
            self.seen[pid] = now
            if arrived and now - self.announced.get(pid, -1e9) > ANNOUNCE_AGAIN and pid not in [p["id"] for p in self.waiting]:
                self.waiting.append(person)
        await self.announce()

    async def announce(self):
        """Tell the person who just arrived, when nobody is talking."""
        if not self.waiting or not self.upstream or self.model_busy or time.monotonic() - self.user_at < QUIET:
            return
        from care.people import describe_person, join_names

        es = self.profile["locale"] == "es-EC"
        people, self.waiting = self.waiting, []
        now = time.monotonic()
        for p in people:
            self.announced[p["id"]] = now
        names = join_names([describe_person(p, es) for p in people], es)
        say = (f"Parece ser {names}." if len(people) == 1 else f"Parecen ser {names}.") if es else (f"That looks like {names}.")
        note = ("[AINGEL] Se acaba de acercar alguien que la persona conoce. Díselo con estas palabras o parecidas: «" + say + "»"
                if es else "[AINGEL] Someone the person knows just came close. Tell them in these words or similar: «" + say + "»")
        self.model_busy = True
        await self.forward({"realtimeInput": {"text": note}})
        await self.send_json({"type": "arrival", "text": say})

    async def drain(self, upstream):
        try:
            async for raw in upstream:
                msg = json.loads(raw)
                if "sessionResumptionUpdate" in msg:
                    update = msg["sessionResumptionUpdate"]
                    if update.get("resumable") and update.get("newHandle"):
                        self.handle = update["newHandle"]
                if "goAway" in msg:
                    asyncio.ensure_future(self.reconnect())
                if "toolCall" in msg:
                    for call in msg["toolCall"].get("functionCalls", []):
                        name, cid = call.get("name"), call.get("id")
                        if name in SERVER_TOOLS:
                            result = await self.who_is_here()
                            await self.forward({"toolResponse": {"functionResponses": [{"id": cid, "name": name, "response": {"result": result}}]}})
                            await self.send_json({"type": "tool", "name": name, "result": result})
                        elif name in CLIENT_TOOLS:
                            await self.send_json({"type": "tool", "name": name, "id": cid})
                sc = msg.get("serverContent")
                if not sc:
                    continue
                if sc.get("interrupted"):
                    self.model_busy = False
                    await self.send_json({"type": "interrupted"})
                if (sc.get("inputTranscription") or {}).get("text"):
                    self.user_at = time.monotonic()
                    await self.send_json({"type": "heard", "text": sc["inputTranscription"]["text"]})
                if (sc.get("outputTranscription") or {}).get("text"):
                    self.model_busy = True
                    await self.send_json({"type": "said", "text": sc["outputTranscription"]["text"]})
                for part in (sc.get("modelTurn") or {}).get("parts", []):
                    data = (part.get("inlineData") or {}).get("data")
                    if data:
                        with contextlib.suppress(Exception):
                            await self.send(bytes_data=base64.b64decode(data))
                if sc.get("turnComplete"):
                    self.model_busy = False
                    await self.send_json({"type": "turn"})
                    await self.announce()
        except (ConnectionClosed, ValueError, TypeError, AttributeError):
            pass
        if not self.closing and upstream is self.upstream:
            await self.reconnect()

    async def reconnect(self):
        if self.reconnecting:
            return
        self.reconnecting = True
        try:
            await self._reconnect()
        finally:
            self.reconnecting = False

    async def _reconnect(self):
        if self.closing or not self.handle:
            if not self.closing:
                await self.end("live_closed")
            return
        old = self.upstream
        self.upstream = None
        try:
            await self.open_upstream()
        except Exception:
            await self.end("live_unavailable")
            return
        if old:
            with contextlib.suppress(Exception):
                await old.close()

    async def end(self, code):
        if self.closing:
            return
        self.closing = True
        if code:
            await self.send_json({"type": "error", "code": code})
        await self.send_json({"type": "closed"})
        with contextlib.suppress(Exception):
            await self.close(code=1000)

    async def disconnect(self, close_code):
        self.closing = True
        with contextlib.suppress(Exception):
            self.deadline.cancel()
        if self.reader and self.reader is not asyncio.current_task():
            self.reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.reader
        if self.upstream:
            with contextlib.suppress(Exception):
                await self.upstream.close()
