import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from care.models import AuditEvent, Membership, Profile

META = {"AINGEL_AI_MODE": "meta", "MODEL_API_KEY": "synthetic-key", "AINGEL_REAL_DATA": "1"}
CONSENTS = {"camera": True, "microphone": True, "meta_data": True}


class AuditFixTests(TestCase):
    """Disconnections found by the 29-10-2026 audit."""

    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.owner = users.create_user(username="audit-owner")
        self.caregiver = users.create_user(username="audit-caregiver")
        self.profile = Profile.objects.create(owner=self.owner, display_name="Owner", consents=CONSENTS)
        Membership.objects.create(profile=self.profile, user=self.caregiver, relationship="Hija", can_configure=True)
        self.client = APIClient()



