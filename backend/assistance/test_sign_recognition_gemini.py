import io
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from care.models import Profile


class SignRecognitionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="sign-test")
        self.profile = Profile.objects.create(owner=self.user, display_name="Synthetic")
        self.client = APIClient(); self.client.force_authenticate(self.user)
        self.url = f"/api/v1/profiles/{self.profile.pk}/signs/recognize/"

    def frames(self):
        images = []
        for _ in range(3):
            image = io.BytesIO(); Image.new("RGB", (32, 32), "white").save(image, format="JPEG")
            image.seek(0); image.name = "synthetic.jpg"; images.append(image)
        return images

    @patch("assistance.sign_recognition.ai_mode", return_value="gemini")
    @patch("assistance.sign_recognition.generate_json")
    def test_only_known_ids_returned_with_validation_status(self, generate, mode):
        generate.return_value = {"json": {"signs": [{"id": "hola", "certainty": "uncertain"}], "observed": "hand"}, "model": "test"}
        response = self.client.post(self.url, {"image": self.frames()}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["experimental"])
        self.assertIn("validated", response.data["signs"][0])
        generate.return_value["json"]["signs"][0]["id"] = "invented"
        response = self.client.post(self.url, {"image": self.frames()}, format="multipart")
        self.assertEqual(response.status_code, 503)

    @patch("assistance.sign_recognition.generate_json")
    def test_inaccessible_profile_does_not_call_provider(self, generate):
        other = get_user_model().objects.create_user(username="other-sign")
        self.client.force_authenticate(other)
        response = self.client.post(self.url, {"image": self.frames()}, format="multipart")
        self.assertEqual(response.status_code, 404)
        generate.assert_not_called()
