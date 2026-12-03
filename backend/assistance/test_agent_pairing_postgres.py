"""Concurrency regression: execute on PostgreSQL, not SQLite's no-op row locks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from rest_framework.test import APIRequestFactory, force_authenticate

from care.models import Profile
from .agent import pair_approve, pair_poll, pair_start
from .models import ExtensionGrant


@skipUnlessDBFeature("has_select_for_update")
class AgentPairingConcurrencyTests(TransactionTestCase):
    def test_simultaneous_approvals_create_only_one_grant(self):
        factory = APIRequestFactory()
        user = get_user_model().objects.create_user("approval-race", password="synthetic-test-password")
        profile = Profile.objects.create(owner=user, display_name="Synthetic", locale="es-EC")
        start = pair_start(factory.post("/", {"name": "Synthetic PC"}, format="json")).data
        barrier = Barrier(2, timeout=10)

        def approve_once():
            close_old_connections()
            try:
                request = APIRequestFactory().post("/", {"code": start["user_code"], "profile": str(profile.pk)}, format="json")
                force_authenticate(request, user)
                barrier.wait()
                return pair_approve(request).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: approve_once(), range(2)))
        self.assertEqual(sorted(outcomes), [200, 409])
        self.assertEqual(ExtensionGrant.objects.count(), 1)

    def test_simultaneous_polls_issue_only_one_token(self):
        factory = APIRequestFactory()
        user = get_user_model().objects.create_user("pair-race", password="synthetic-test-password")
        profile = Profile.objects.create(owner=user, display_name="Synthetic", locale="es-EC")
        start = pair_start(factory.post("/", {"name": "Synthetic PC"}, format="json")).data
        approve = factory.post("/", {"code": start["user_code"], "profile": str(profile.pk)}, format="json")
        force_authenticate(approve, user)
        self.assertEqual(pair_approve(approve).status_code, 200)
        barrier = Barrier(2, timeout=10)

        def poll_once():
            close_old_connections()
            try:
                request = APIRequestFactory().post("/", {"device_code": start["device_code"]}, format="json")
                barrier.wait()
                response = pair_poll(request)
                return response.status_code, "token" in (response.data or {})
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: poll_once(), range(2)))
        self.assertEqual(sorted(outcomes), [(200, True), (404, False)])
        self.assertEqual(ExtensionGrant.objects.count(), 1)
