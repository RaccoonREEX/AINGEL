"""Authorization lifecycle tests; no third-party provider is contacted."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import signing
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from care.models import Profile
from .extension import SALT, ext_hello, extension_grants, make_token
from .models import ExtensionGrant


class ExtensionGrantTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = get_user_model().objects.create_user("grant-owner", password="synthetic-password-only")
        self.other = get_user_model().objects.create_user("grant-other", password="synthetic-password-only")
        self.profile = Profile.objects.create(owner=self.user, display_name="Synthetic", locale="es-EC")
        self.token = make_token(self.user, self.profile)
        self.grant = ExtensionGrant.objects.get(user=self.user)

    def hello(self, token):
        request = self.factory.get("/", HTTP_AUTHORIZATION="Bearer " + token)
        return ext_hello(request)

    def revoke(self, actor, grant_id):
        request = self.factory.delete("/", {"id": str(grant_id)}, format="json")
        force_authenticate(request, actor)
        return extension_grants(request)

    def test_owner_can_revoke_a_single_token_immediately(self):
        second = make_token(self.user, self.profile)
        self.assertEqual(self.hello(self.token).status_code, 200)
        self.assertEqual(self.revoke(self.user, self.grant.pk).status_code, 204)
        self.assertEqual(self.hello(self.token).status_code, 401)
        self.assertEqual(self.hello(second).status_code, 200)

    def test_other_user_cannot_revoke_and_forgery_is_rejected(self):
        self.assertEqual(self.revoke(self.other, self.grant.pk).status_code, 404)
        self.assertEqual(self.hello(self.token).status_code, 200)
        self.assertEqual(self.hello(self.token + "x").status_code, 401)

    def test_legacy_and_malformed_signed_tokens_are_rejected(self):
        for data in ({"u": self.user.pk, "p": str(self.profile.pk)}, {"u": self.user.pk, "p": str(self.profile.pk), "g": "not-a-uuid"}):
            token = "aingel." + signing.dumps(data, salt=SALT)
            self.assertEqual(self.hello(token).status_code, 401)

    def test_expired_token_is_rejected(self):
        with patch("assistance.extension.MAX_AGE", -1):
            self.assertEqual(self.hello(self.token).status_code, 401)

    def test_membership_loss_stops_existing_token(self):
        # The token identifies a grant; profile access is rechecked on every use.
        self.profile.owner = self.other
        self.profile.save(update_fields=["owner"])
        self.assertEqual(self.hello(self.token).status_code, 404)
