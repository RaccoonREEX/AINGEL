import asyncio
import base64
import contextlib
import json
import os
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from asgiref.sync import sync_to_async
from django.core.cache import cache
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from care.permissions import access
from .meta_quota import MetaQuotaError, reserve_meta_call


class CaptionConsumer(AsyncWebsocketConsumer):
    @database_sync_to_async
    def profile_allows(self, profile_id, private_test=False):
        if not isinstance(profile_id, str):
            return False
        try:
            user = self.scope["user"]
            profile = access(user, profile_id)
            return profile is not None
        except Exception:
            return False

    async def connect(self):
        self.upstream = None
        self.receiver = None
        self.timer = None
        self.lease = False
        self.ended = False
        self.bytes_sent = 0
        self.turn = 0
        user = self.scope.get("user")
        if not user or not user.is_authenticated or not user.is_active:
            await self.close(code=4401)
            return
        if not await self.valid_epoch():
            await self.close(code=4401)
            return
        self.lease_key = f"captions:{user.pk}"
        if not await cache.aadd(self.lease_key, True, 660):
            await self.close(code=4429)
            return
        self.lease = True
        await self.accept()
        self.timer = asyncio.create_task(self.expire(10))

    @database_sync_to_async
    def valid_epoch(self):
        from care.models import MFADevice

        device = MFADevice.objects.filter(user=self.scope["user"]).first()
        return (
            not device
            or not device.epoch
            or self.scope["session"].get("mfa_epoch") == device.epoch
        )

    async def expire(self, seconds):
        await asyncio.sleep(seconds)
        await self.fail("caption_session_expired")

    async def fail(self, code):
        await self.send(text_data=json.dumps({"type": "error", "code": code}))
        await self.close(code=4400)

    async def receive(self, text_data=None, bytes_data=None):
        if bytes_data is not None:
            if (
                not self.upstream
                or self.ended
                or not 0 < len(bytes_data) <= 9600
                or len(bytes_data) % 2
            ):
                await self.fail("audio_frame_invalid")
                return
            self.bytes_sent += len(bytes_data)
            if self.bytes_sent > 48000 * 600 or self.bytes_sent > 48000 * (
                time.monotonic() - self.started + 5
            ):
                await self.fail("audio_rate_exceeded")
                return
            try:
                if time.monotonic() - self.quota_checked_at >= 30:
                    await sync_to_async(reserve_meta_call, thread_sensitive=False)(account=self.scope["user"].pk)
                    self.quota_checked_at = time.monotonic()
                await self.upstream.send(json.dumps({"message_type": "input_audio_chunk", "audio_base_64": base64.b64encode(bytes_data).decode("ascii"), "sample_rate": 24000}))
            except MetaQuotaError as error:
                await self.fail(str(error))
                return
            except ConnectionClosed:
                await self.fail("transcription_unavailable")
            return
        if not text_data or len(text_data) > 1000:
            await self.fail("caption_control_invalid")
            return
        try:
            value = json.loads(text_data)
        except ValueError:
            await self.fail("caption_control_invalid")
            return
        if not isinstance(value, dict):
            await self.fail("caption_control_invalid")
            return
        if value.get("type") == "stop" and self.upstream and not self.ended:
            self.ended = True
            try:
                await self.upstream.send(json.dumps({"message_type": "input_audio_chunk", "audio_base_64": "", "commit": True, "sample_rate": 24000}))
            except ConnectionClosed:
                await self.fail("transcription_unavailable")
                return
            if self.timer:
                self.timer.cancel()
            self.timer = asyncio.create_task(self.expire(30))
            return
        if value.get("type") != "start" or self.upstream:
            await self.fail("caption_control_invalid")
            return
        if value.get("locale") not in ["es-EC", "en-US"]:
            await self.fail("caption_language_unsupported")
            return
        if not await self.profile_allows(value.get("profile"), value.get("private_test")):
            await self.fail("profile_invalid")
            return
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not key:
            await self.fail("transcription_unavailable")
            return
        try:
            await sync_to_async(reserve_meta_call, thread_sensitive=False)(account=self.scope["user"].pk)
        except MetaQuotaError as error:
            await self.fail(str(error))
            return
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.create_task(self.expire(40))
        try:
            self.upstream = await connect(
                "wss://api.elevenlabs.io/v1/speech-to-text/realtime?model_id=scribe_v2_realtime&audio_format=pcm_24000&commit_strategy=vad",
                additional_headers={"xi-api-key": key},
                open_timeout=15,
                max_size=65536,
                max_queue=8,
            )
            ack = json.loads(await asyncio.wait_for(self.upstream.recv(), 15))
            if not isinstance(ack, dict) or ack.get("message_type") != "session_started":
                await self.fail("transcription_unavailable")
                return
        except (OSError, ValueError, TimeoutError, WebSocketException):
            await self.fail("transcription_unavailable")
            return
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.create_task(self.expire(600))
        self.started = time.monotonic()
        self.quota_checked_at = self.started
        await self.send(
            text_data=json.dumps(
                {
                    "type": "ready",
                    "model": "scribe_v2_realtime",
                    "sample_rate": 24000,
                }
            )
        )
        self.receiver = asyncio.create_task(self.drain())

    async def drain(self):
        try:
            async for raw in self.upstream:
                if not isinstance(raw, str):
                    continue
                event = json.loads(raw)
                kind = event.get("message_type")
                if kind in {"error", "auth_error", "quota_exceeded", "rate_limited", "unaccepted_terms"}:
                    await self.fail("transcription_unavailable")
                    return
                if kind in {"partial_transcript", "committed_transcript"}:
                    text = event.get("text", "")
                    if not isinstance(text, str) or len(text) > 10000:
                        await self.fail("transcript_too_large")
                        return
                    await self.send(text_data=json.dumps({"type": "transcript", "turnId": self.turn, "transcript": text, "final": kind == "committed_transcript"}))
                    if kind == "committed_transcript":
                        self.turn += 1
                        if self.ended:
                            await self.send(text_data=json.dumps({"type": "closed"}))
                            await self.close(code=1000)
                            return
            await self.send(text_data=json.dumps({"type": "closed"}))
            await self.close(code=1000)
        except (ConnectionClosed, ValueError, TypeError, AttributeError):
            await self.fail("transcription_unavailable")

    async def disconnect(self, close_code):
        for task in [self.timer, self.receiver]:
            if task and task is not asyncio.current_task():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        if self.upstream:
            await self.upstream.close()
        if self.lease:
            await cache.adelete(self.lease_key)
