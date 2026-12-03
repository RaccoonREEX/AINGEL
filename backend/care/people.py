"""People AINGEL recognises for a profile: family, friends, carers and the person themself.

Faces are scanned with the camera (guided poses) or from photos. Matching runs here with OpenCV (YuNet + SFace),
never in the cloud; only encrypted 128-number templates are stored, the photos are discarded.
"""

import json

import cv2
import numpy as np
from django.conf import settings
from cryptography.fernet import InvalidToken
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from assistance.scene import normalize_image
from .crypto import decrypt, encrypt
from .faces import DISABLED, FaceRecognitionDisabled, embeddings, recognition_enabled, require_enabled
from .models import FamilyFace, KnownFace
from .permissions import access, audit

MAX_SAMPLES = 10
MIN_SAMPLES = 2
MATCH = 0.42   # SFace cosine; OpenCV's reference threshold is 0.363
MARGIN = 0.05  # best person must beat the second one by this much
MIN_SHARPNESS = 25


class ScanRate(UserRateThrottle):
    scope = "face_scan"


def samples_of(ciphertext):
    value = json.loads(decrypt(ciphertext))
    samples = value.get("samples") if isinstance(value, dict) else [value]
    matrix = np.asarray(samples, dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[1] != 128 or not len(matrix):
        raise ValueError("invalid_face_template")
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def person_data(face):
    return {
        "id": str(face.id),
        "display_name": face.display_name,
        "relationship": face.relationship,
        "is_self": face.is_self,
        "samples": face.sample_count,
        "created_at": face.created_at,
    }


def candidates_for(profile):
    """Everyone AINGEL may recognise for [profile]: known people plus legacy self-enrolled carers."""
    people = []
    for face in KnownFace.objects.filter(profile=profile):
        try:
            people.append({"id": str(face.id), "display_name": face.display_name, "relationship": face.relationship,
                           "is_self": face.is_self, "samples": samples_of(face.embedding_encrypted)})
        except (ValueError, TypeError, InvalidToken):
            continue
    for face in FamilyFace.objects.filter(member__profile=profile).select_related("member"):
        try:
            people.append({"id": str(face.id), "display_name": face.display_name, "relationship": face.member.relationship,
                           "is_self": False, "samples": samples_of(face.embedding_encrypted)})
        except (ValueError, TypeError, InvalidToken):
            continue
    return people


def best_match(embedding, people):
    query = np.asarray(embedding, dtype=np.float32)
    scored = []
    for person in people:
        sims = np.sort(person["samples"] @ query)[::-1]
        scored.append((float(np.mean(sims[:2])), person))
    scored.sort(key=lambda x: x[0], reverse=True)
    if not scored or scored[0][0] < MATCH or (len(scored) > 1 and scored[0][0] - scored[1][0] < MARGIN):
        return None, (scored[0][0] if scored else 0.0)
    return scored[0][1], scored[0][0]


def identify(profile, image):
    """Faces in [image] (normalized JPEG), each with its box and the person it matches, or None."""
    if settings.PRODUCTION:
        raise FaceRecognitionDisabled("face_recognition_disabled")
    require_enabled()
    people = candidates_for(profile)
    found = []
    for face in embeddings(image):
        person, score = best_match(face["embedding"], people) if face["sharpness"] >= MIN_SHARPNESS else (None, 0.0)
        center = (face["box"][0] + face["box"][2]) / 2
        found.append({
            "box": face["box"],
            "horizontal": "left" if center < 0.4 else "right" if center > 0.6 else "center",
            "person": {k: person[k] for k in ("id", "display_name", "relationship", "is_self")} if person else None,
            "score": round(score, 3),
        })
    return found


def frame(upload):
    try:
        return normalize_image(upload)
    except ValueError as error:
        raise ValidationError(str(error)) from None


@api_view(["GET", "POST"])
def people(request, profile_id):
    if request.method == "POST" and (settings.PRODUCTION or not recognition_enabled()):
        return Response(DISABLED, status=503)
    profile = access(request.user, profile_id)
    if request.method == "GET":
        return Response([person_data(x) for x in KnownFace.objects.filter(profile=profile).order_by("-is_self", "display_name")])
    profile = access(request.user, profile_id, "configure")
    name = request.data.get("display_name", "")
    relationship = request.data.get("relationship", "")
    is_self = request.data.get("is_self") in (True, "true", "1")
    images = request.FILES.getlist("image")
    if not isinstance(name, str) or not name.strip() or len(name) > 100 or not isinstance(relationship, str) or len(relationship) > 80:
        raise ValidationError("person_invalid")
    if not MIN_SAMPLES <= len(images) <= MAX_SAMPLES or sum(i.size for i in images) > 12 * 1024 * 1024:
        raise ValidationError("person_images_invalid")
    samples = []
    try:
        for image in images:
            faces = [f for f in embeddings(frame(image)) if f["sharpness"] >= MIN_SHARPNESS]
            if len(faces) == 1:
                samples.append(faces[0]["embedding"])
    except cv2.error:
        raise ValidationError("person_images_invalid") from None
    if len(samples) < MIN_SAMPLES:
        raise ValidationError("person_needs_clear_face")
    matrix = np.asarray(samples, dtype=np.float32)
    # All photos must be the same person: each one, on average, close to the others.
    sims = matrix @ matrix.T
    others = (sims.sum(axis=1) - 1) / (len(matrix) - 1)
    if float(others.min()) < 0.3:
        raise ValidationError("person_photos_inconsistent")
    if is_self:
        KnownFace.objects.filter(profile=profile, is_self=True).update(is_self=False)
    person = KnownFace.objects.create(
        profile=profile, display_name=name.strip(), relationship=relationship.strip(), is_self=is_self,
        embedding_encrypted=encrypt(json.dumps({"version": 3, "samples": matrix.tolist()})),
        sample_count=len(samples), created_by=request.user,
    )
    audit(profile, request.user, "face.person_enrolled", person.id)
    return Response(person_data(person), status=201)


@api_view(["PATCH", "DELETE"])
def person_detail(request, profile_id, person_id):
    profile = access(request.user, profile_id, "configure")
    person = KnownFace.objects.filter(profile=profile, pk=person_id).first()
    if not person:
        return Response(status=404)
    if request.method == "DELETE":
        person.delete()
        audit(profile, request.user, "face.person_deleted", person_id)
        return Response(status=204)
    for key, limit in (("display_name", 100), ("relationship", 80)):
        value = request.data.get(key)
        if isinstance(value, str) and len(value) <= limit and (value.strip() or key == "relationship"):
            setattr(person, key, value.strip())
    person.save()
    return Response(person_data(person))


@api_view(["POST"])
@throttle_classes([ScanRate])
def scan_check(request, profile_id):
    """One camera frame during a guided scan: is there exactly one clear face, and where is it looking?"""
    if settings.PRODUCTION or not recognition_enabled():
        return Response(DISABLED, status=503)
    access(request.user, profile_id)
    image = request.FILES.get("image")
    if not image:
        raise ValidationError("image_required")
    try:
        faces = embeddings(frame(image))
    except cv2.error:
        raise ValidationError("image_invalid") from None
    if len(faces) != 1:
        return Response({"faces": len(faces)})
    f = faces[0]
    return Response({"faces": 1, "yaw": round(f["yaw"], 3), "pitch": round(f["pitch"], 3), "sharp": f["sharpness"] >= MIN_SHARPNESS,
                     "size": round(f["size"]), "box": f["box"]})


@api_view(["POST"])
@throttle_classes([ScanRate])
def identify_view(request, profile_id):
    if settings.PRODUCTION or not recognition_enabled():
        return Response(DISABLED, status=503)
    profile = access(request.user, profile_id)
    image = request.FILES.get("image")
    if not image:
        raise ValidationError("image_required")
    try:
        return Response({"faces": identify(profile, frame(image))})
    except cv2.error:
        raise ValidationError("image_invalid") from None


def describe_person(p, es=True):
    """«Carlos, tu padre» / «Carlos, your dad» (just the name when the relationship is long or empty)."""
    rel = (p.get("relationship") or "").strip().lower()
    if rel and len(rel.split()) <= 2:
        return f"{p['display_name']}, {'tu' if es else 'your'} {rel}"
    return p["display_name"]


def join_names(parts, es=True):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + (" y " if es else " and ") + parts[-1]


def people_line(found, locale):
    """Who is in front, said with care (recognition can be wrong), left to right:
    «Te veo, Rosa. Contigo parece estar Carlos, tu hijo.» / «Parece ser Carlos, tu padre.»"""
    es = locale == "es-EC"
    named = [f["person"] for f in sorted(found, key=lambda f: f["box"][0]) if f["person"]]
    me = next((p for p in named if p["is_self"]), None)
    others = [describe_person(p, es) for p in named if not p["is_self"]]
    if es:
        lead = f"Te veo, {me['display_name']}." if me else ""
        if not others:
            tail = ""
        elif me:
            tail = (" Contigo parece estar " if len(others) == 1 else " Contigo parecen estar ") + join_names(others) + "."
        else:
            tail = ("Parece ser " if len(others) == 1 else "Parecen ser ") + join_names(others) + "."
    else:
        lead = f"I can see you, {me['display_name']}." if me else ""
        if not others:
            tail = ""
        elif me:
            tail = " It looks like " + join_names(others, False) + (" is with you." if len(others) == 1 else " are with you.")
        else:
            tail = ("That looks like " if len(others) == 1 else "Those look like ") + join_names(others, False) + "."
    return (lead + (" " if lead and tail and not tail.startswith(" ") else "") + tail).strip()
