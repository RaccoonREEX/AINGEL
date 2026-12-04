import io
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from . import desktop_fixtures as fixtures


class WindowsCompatibilityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="desktop-test")
        self.client = APIClient(); self.client.force_authenticate(self.user)

    @patch("assistance.desktop_api.ai_mode", return_value="gemini")
    @patch("assistance.desktop_api.generate")
    def test_deep_vision_uses_three_calls_and_session_is_account_bound(self, generate, mode):
        generate.return_value = {"text": "Synthetic screen details", "mode": "gemini", "model": "test"}
        response = self.client.post("/api/v1/vision/", {"locale": "es-EC", "fixture": "screen_desktop", "detail_level": "deep"}, format="multipart")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(generate.call_count, 3)
        self.assertTrue(response.data["text"])
        token = response.data["session"]
        other = APIClient(); other.force_authenticate(get_user_model().objects.create_user(username="other"))
        denied = other.post("/api/v1/vision/", {"locale": "es-EC", "session": token}, format="multipart")
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v1/vision/sessions/{token}/").status_code, 204)
        self.assertEqual(self.client.post("/api/v1/vision/", {"locale": "es-EC", "session": token}, format="multipart").status_code, 404)

    @patch("assistance.desktop_api.generate")
    def test_fixture_rejects_client_content_before_provider(self, generate):
        response = self.client.post("/api/v1/vision/", {"locale": "es-EC", "fixture": "screen_desktop", "question": "private"}, format="multipart")
        self.assertEqual(response.status_code, 400)
        generate.assert_not_called()

    def test_document_open_read_search_and_close(self):
        upload = io.BytesIO(fixtures.book_pdf()); upload.name = "fictional.pdf"
        from care.models import Profile
        profile = Profile.objects.create(owner=self.user, display_name="Synthetic")
        opened = self.client.post("/api/v1/documents/", {"locale": "es-EC", "profile": str(profile.pk), "file": upload}, format="multipart")
        self.assertEqual(opened.status_code, 200, opened.data)
        self.assertEqual(opened.data["pages"], 4)
        token = opened.data["document"]
        page = self.client.get(f"/api/v1/documents/{token}/pages/2/")
        self.assertTrue(page.data["has_text"])
        self.assertIn("Rosa", page.data["text"])
        results = self.client.get(f"/api/v1/documents/{token}/search/", {"q": "Rosa"})
        self.assertTrue(results.data["results"])
        self.assertEqual(self.client.delete(f"/api/v1/documents/{token}/").status_code, 204)
        self.assertEqual(self.client.get(f"/api/v1/documents/{token}/pages/2/").status_code, 404)

    def test_synthetic_document_does_not_accept_personal_content(self):
        opened = self.client.post("/api/v1/documents/", {"locale": "es-EC", "fixture": "book_pdf"}, format="multipart")
        self.assertEqual(opened.status_code, 200, opened.data)
        token = opened.data["document"]
        response = self.client.post(f"/api/v1/documents/{token}/ask/", {"action": "question", "question": "private"}, format="json")
        self.assertEqual(response.status_code, 400)

    @patch("assistance.desktop_api.ai_mode", return_value="gemini")
    @patch("assistance.desktop_api.generate")
    def test_scanned_document_transcription_and_answer(self, generate, mode):
        generate.return_value = {"text": "Texto sintético de prueba.", "mode": "gemini", "model": "test"}
        opened = self.client.post("/api/v1/documents/", {"locale": "es-EC", "fixture": "scanned_pdf"}, format="multipart")
        self.assertEqual(opened.status_code, 200, opened.data)
        token = opened.data["document"]
        response = self.client.post(f"/api/v1/documents/{token}/pages/1/transcribe/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        page = self.client.get(f"/api/v1/documents/{token}/pages/1/")
        self.assertTrue(page.data["transcribed"])
        self.assertIn("sintético", page.data["text"])
        answer = self.client.post(f"/api/v1/documents/{token}/ask/", {"action": "summarize"}, format="json")
        self.assertEqual(answer.status_code, 200, answer.data)
        self.assertEqual(generate.call_count, 2)
