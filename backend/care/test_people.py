"""Known people: enrolment from several frames, matching, the spoken line and the scene integration."""

import io
from unittest.mock import patch

import numpy as np
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from .models import KnownFace, Profile
from .people import best_match, people_line


def vec(seed, noise=0.0, base=None):
    rng = np.random.default_rng(seed)
    v = (base if base is not None else rng.normal(size=128) / np.sqrt(128)) + noise * rng.normal(size=128) / np.sqrt(128)
    return (v / np.linalg.norm(v)).astype(np.float32)


def jpeg(color):
    out = io.BytesIO()
    Image.new("RGB", (200, 200), color).save(out, format="JPEG")
    return SimpleUploadedFile("f.jpg", out.getvalue(), content_type="image/jpeg")


def detection(embedding, x=0.3, yaw=0.0):
    return {"embedding": embedding.tolist(), "sharpness": 80, "box": [x, 0.2, x + 0.3, 0.7], "yaw": yaw, "pitch": 0.6, "size": 120}


CARLOS = vec(1)
ROSA = vec(2)


class MatchingTests(TestCase):
    def test_best_match_needs_similarity_and_margin(self):
        people = [{"id": "c", "samples": np.stack([vec(10, 0.3, CARLOS), vec(11, 0.3, CARLOS)])},
                  {"id": "r", "samples": np.stack([vec(12, 0.3, ROSA)])}]
        person, _ = best_match(vec(13, 0.35, CARLOS), people)
        self.assertEqual(person["id"], "c")
        stranger, _ = best_match(vec(99), people)
        self.assertIsNone(stranger)

    def test_spoken_line(self):
        found = [
            {"box": [0.6, 0, 0.8, 1], "person": {"display_name": "Carlos", "relationship": "Hijo", "is_self": False}},
            {"box": [0.1, 0, 0.3, 1], "person": {"display_name": "Rosa", "relationship": "", "is_self": True}},
            {"box": [0.4, 0, 0.5, 1], "person": None},
        ]
        self.assertEqual(people_line(found, "es-EC"), "Te veo, Rosa. Contigo parece estar Carlos, tu hijo.")
        self.assertEqual(people_line(found[:1], "es-EC"), "Parece ser Carlos, tu hijo.")
        self.assertEqual(people_line(found[2:], "es-EC"), "")


class PeopleApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("people-user", password="Synthetic!Password-2479")
        self.profile = Profile.objects.create(owner=self.user, display_name="Rosa", locale="es-EC", timezone="America/Guayaquil")
        self.client.force_login(self.user)
        self.base = f"/api/v1/profiles/{self.profile.id}/people/"

    def enroll(self, name, relationship, embeddings, is_self=False):
        with patch("care.people.embeddings", side_effect=[[detection(e)] for e in embeddings]):
            return self.client.post(self.base, {"display_name": name, "relationship": relationship, "is_self": str(is_self).lower(),
                                                "image": [jpeg((i * 40, 80, 80)) for i in range(len(embeddings))]})

    def test_enroll_list_identify_and_delete_without_any_switch(self):
        self.assertFalse(self.profile.face_recognition_enabled)
        created = self.enroll("Carlos", "Hijo", [vec(20 + i, 0.3, CARLOS) for i in range(5)])
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.json()["samples"], 5)
        self.assertEqual(self.enroll("Rosa", "", [vec(30 + i, 0.3, ROSA) for i in range(3)], is_self=True).status_code, 201)
        listed = self.client.get(self.base).json()
        self.assertEqual([p["display_name"] for p in listed], ["Rosa", "Carlos"])
        stored = KnownFace.objects.get(display_name="Carlos").embedding_encrypted
        self.assertNotIn("0.", stored[:200])  # templates are encrypted

        with patch("care.people.embeddings", return_value=[detection(vec(40, 0.35, CARLOS), x=0.6), detection(vec(41, 0.35, ROSA), x=0.1)]):
            faces = self.client.post(self.base + "identify/", {"image": jpeg((1, 2, 3))}).json()["faces"]
        self.assertEqual(sorted(f["person"]["display_name"] for f in faces), ["Carlos", "Rosa"])

        person = listed[1]["id"]
        self.assertEqual(self.client.delete(f"{self.base}{person}/").status_code, 204)
        self.assertEqual(len(self.client.get(self.base).json()), 1)

    def test_photos_of_different_people_are_rejected(self):
        response = self.enroll("Mezcla", "Amigo", [CARLOS, ROSA, vec(3)])
        self.assertEqual(response.status_code, 400)
        self.assertIn("inconsistent", response.content.decode())

    def test_scan_check_reports_pose(self):
        with patch("care.people.embeddings", return_value=[detection(CARLOS, yaw=0.31)]):
            check = self.client.post(self.base + "scan-check/", {"image": jpeg((9, 9, 9))}).json()
        self.assertEqual(check["faces"], 1)
        self.assertAlmostEqual(check["yaw"], 0.31)
        self.assertTrue(check["sharp"])

    @patch.dict("os.environ", {"AINGEL_AI_MODE": "mock"})
    def test_eyes_say_who_is_in_front(self):
        self.enroll("Carlos", "Hijo", [vec(50 + i, 0.3, CARLOS) for i in range(3)])
        with patch("care.people.embeddings", return_value=[detection(vec(60, 0.35, CARLOS))]):
            result = self.client.post("/api/v1/scene/", {"image": jpeg((5, 5, 5)), "locale": "es-EC", "profile": str(self.profile.id), "family": "true"}).json()
        self.assertEqual(result["people_line"], "Parece ser Carlos, tu hijo.")
