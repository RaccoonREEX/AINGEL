"""Legacy consent flags kept on the profile. Since 2026-11-25 access is open: every check below allows."""

from django.utils import timezone

CONSENT_VERSION = "2026-10-29"
KEYS = ("camera", "microphone", "meta_data")
NEEDS = {
    "conversation": ("meta_data",),
    "image": ("camera", "meta_data"),
    "audio": ("microphone", "meta_data"),
}


def meta_user_allowed(user):
    """Open access: every signed-in account can use the AI features (decision of 2026-11-25)."""
    return True


def clean_consents(value, user):
    """Validated, stamped consents from a sign-up or settings request; None if the shape is wrong."""
    if not isinstance(value, dict) or set(value) - set(KEYS) or not all(isinstance(value.get(k, False), bool) for k in KEYS):
        return None
    return {
        **{k: value.get(k, False) for k in KEYS},
        "version": CONSENT_VERSION,
        "granted_at": timezone.now().isoformat(),
        "granted_by": user.get_username(),
    }


def real_data_enabled():
    return True


def meta_allowed(profile, kind):
    """Open access: real questions, images and audio go to the AI provider."""
    return True


def private_media_allowed(profile, user, kind, declared):
    return kind in ("image", "audio")


def synthetic_allowed(synthetic):
    return True
