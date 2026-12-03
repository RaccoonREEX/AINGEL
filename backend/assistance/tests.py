import io
import os
from unittest.mock import patch

import httpx
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from PIL import Image
from rest_framework.test import APIClient

from .scene import SceneUnavailable, describe_scene, normalize_image


def fixture_image():
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "blue").save(buffer, format="PNG")
    return SimpleUploadedFile(
        "fixture.png", buffer.getvalue(), content_type="image/png"
    )


class SceneContractTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(username="fixture-user")

    def test_anonymous_upload_denied(self):
        response = self.client.post(
            "/api/v1/scene/", {"image": fixture_image(), "locale": "en-US"}
        )
        self.assertEqual(response.status_code, 403)

    @patch.dict(os.environ, {"AINGEL_AI_MODE": "mock"})
    def test_mock_is_explicit_and_claims_no_scene(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/v1/scene/", {"image": fixture_image(), "locale": "es-EC"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["mode"], "mock")
        self.assertIn("no se analizó", response.data["text"])
        self.assertIsNone(response.data["model"])
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_invalid_image_rejected(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/v1/scene/",
            {
                "image": SimpleUploadedFile("bad.png", b"not an image"),
                "locale": "en-US",
            },
        )
        self.assertEqual(response.data["error"], "image_invalid")

    def test_oversized_image_rejected(self):
        upload = SimpleUploadedFile("big.png", b"x" * (5 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, "image_too_large"):
            normalize_image(upload)

    def test_unsupported_locale_rejected(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/v1/scene/", {"image": fixture_image(), "locale": "xx"}
        )
        self.assertEqual(response.status_code, 400)


