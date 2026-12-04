"""Quota checks use fake providers, synthetic data and no network access."""

import asyncio
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from django.test import SimpleTestCase, override_settings

from .gemini import AIUnavailable, generate
from .live import LiveConsumer
from .meta_quota import MetaQuotaError, ProviderQuotaAccountMiddleware, _account
from .voice import VoiceUnavailable, synthesize


class ProviderQuotaTests(SimpleTestCase):
    def test_request_account_is_bound_and_cleared(self):
        user = SimpleNamespace(is_authenticated=True, pk=42)
        observed = []
        middleware = ProviderQuotaAccountMiddleware(lambda request: observed.append(_account.get()))
        middleware(SimpleNamespace(user=user))
        self.assertEqual(observed, [42])
        self.assertIsNone(_account.get())

    @patch.dict(os.environ, {"GEMINI_API_KEY": "synthetic", "GEMINI_FALLBACK_MODEL": "off"})
    def test_retry_reserves_again_before_second_provider_request(self):
        response = httpx.Response(503, request=httpx.Request("POST", "https://example.test"))
        with patch("assistance.gemini.httpx.Client") as client, patch("assistance.gemini.time.sleep"), \
             patch("assistance.gemini.reserve_meta_call", side_effect=[None, MetaQuotaError("quota")]) as reserve:
            post = client.return_value.__enter__.return_value.post
            post.return_value = response
            with self.assertRaisesMessage(AIUnavailable, "quota"):
                generate("synthetic", ["synthetic"])
            self.assertEqual(reserve.call_count, 2)
            self.assertEqual(post.call_count, 1)

    def test_voice_does_not_contact_provider_when_quota_exhausted(self):
        with patch("assistance.voice.reserve_meta_call", side_effect=MetaQuotaError("quota")), \
             patch("assistance.voice.httpx.Client") as client:
            with self.assertRaises(VoiceUnavailable):
                synthesize("synthetic", "es-EC")
            client.assert_not_called()

    def test_live_stops_before_forwarding_when_renewal_fails(self):
        async def run():
            consumer = LiveConsumer()
            consumer.scope = {"user": SimpleNamespace(pk=42)}
            consumer.upstream = SimpleNamespace(send=AsyncMock())
            consumer.end = AsyncMock()
            consumer.quota_lock = asyncio.Lock()
            consumer.quota_checked_at = time.monotonic() - 31
            with patch("assistance.live.reserve_meta_call", side_effect=MetaQuotaError("quota")):
                await consumer.forward({"realtimeInput": {"text": "synthetic"}})
            consumer.upstream.send.assert_not_awaited()
            consumer.end.assert_awaited_once_with("quota")
        asyncio.run(run())
