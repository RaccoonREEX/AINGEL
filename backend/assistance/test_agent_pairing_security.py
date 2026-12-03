"""Synthetic checks for single-use desktop pairing and scoped approval."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from care.models import Profile
from .agent import pair_approve, pair_poll, pair_start
from .extension import ext_hello
from .models import AgentPairing, ExtensionGrant


class AgentPairingSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.factory = APIRequestFactory()
        self.user = get_user_model().objects.create_user("pair-owner", password="synthetic-test-password")
        self.other = get_user_model().objects.create_user("pair-other", password="synthetic-test-password")
        self.profile = Profile.objects.create(owner=self.user, display_name="Synthetic", locale="es-EC")

    def start(self):
        return pair_start(self.factory.post("/", {"name": "Synthetic PC"}, format="json"))

    def approve(self, actor, code):
        request = self.factory.post("/", {"code": code, "profile": str(self.profile.pk)}, format="json")
        force_authenticate(request, actor)
        return pair_approve(request)

    def poll(self, code):
        return pair_poll(self.factory.post("/", {"device_code": code}, format="json"))

    def test_approval_and_token_are_single_use(self):
        pairing = self.start().data
        self.assertEqual(self.poll(pairing["device_code"]).data, {"pending": True})
        self.assertEqual(self.approve(self.user, pairing["user_code"]).status_code, 200)
        self.assertEqual(self.approve(self.user, pairing["user_code"]).status_code, 409)
        token = self.poll(pairing["device_code"]).data["token"]
        self.assertEqual(self.poll(pairing["device_code"]).status_code, 404)
        request = self.factory.get("/", HTTP_AUTHORIZATION="Bearer " + token)
        self.assertEqual(ext_hello(request).status_code, 200)
        self.assertEqual(ExtensionGrant.objects.count(), 1)

    def test_outsider_cannot_approve_someone_elses_profile(self):
        pairing = self.start().data
        self.assertEqual(self.approve(self.other, pairing["user_code"]).status_code, 404)
        self.assertEqual(self.poll(pairing["device_code"]).data, {"pending": True})
        self.assertFalse(ExtensionGrant.objects.exists())

    def test_expired_or_revoked_pairing_never_yields_token(self):
        pairing = self.start().data
        AgentPairing.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.approve(self.user, pairing["user_code"]).status_code, 404)
        self.assertEqual(self.poll(pairing["device_code"]).status_code, 404)
        pairing = self.start().data
        self.assertEqual(self.approve(self.user, pairing["user_code"]).status_code, 200)
        ExtensionGrant.objects.update(revoked_at=timezone.now())
        self.assertEqual(self.poll(pairing["device_code"]).status_code, 404)

    def test_code_collision_never_overwrites_existing_pairing(self):
        with patch("assistance.agent.secrets.choice", return_value="A"):
            first = self.start()
            second = self.start()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 503)
        self.assertEqual(AgentPairing.objects.count(), 1)
        self.assertEqual(self.poll(first.data["device_code"]).data, {"pending": True})
