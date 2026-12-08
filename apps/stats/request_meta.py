"""Coarse, privacy-preserving request provenance for AnalyticsEvent.

Only the derived values ever reach the database: a country code, an optional
city / region name (Cloudflare headers), a keyed IP hash, and a coarse browser
bucket. The raw IP and the full User-Agent string
are deliberately never stored.
"""

import hashlib
import hmac
import re
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.utils import timezone

# Cloudflare uses XX for "no country data" and T1 for Tor exits; neither is a
# country, so both are treated as unknown.
_UNKNOWN_COUNTRIES = {"XX", "T1"}

_MOBILE_RE = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.I)

# Checked in order: in-app browsers and Edge/Samsung/Firefox all also carry a
# "Chrome" or "Safari" token, so the more specific families must win first.
_UA_FAMILIES = (
    ("facebook_app", re.compile(r"FBAN|FBAV|FB_IAB|FBIOS", re.I)),
    ("instagram_app", re.compile(r"Instagram", re.I)),
    ("tiktok_app", re.compile(r"BytedanceWebview|musical_ly|TikTok", re.I)),
    ("edge", re.compile(r"Edg(?:e|A|iOS)?/", re.I)),
    ("samsung", re.compile(r"SamsungBrowser", re.I)),
    ("firefox", re.compile(r"Firefox|FxiOS", re.I)),
    ("chrome", re.compile(r"Chrome|CriOS|Chromium", re.I)),
    ("safari", re.compile(r"Safari", re.I)),
)

_IN_APP_UA_SOURCES = (
    ("facebook_app", "facebook"),
    ("instagram_app", "instagram"),
    ("tiktok_app", "tiktok"),
)


def in_app_source_from_ua_family(family):
    """Map an in-app browser ua_family (e.g. instagram_app_mobile) to its social source."""
    value = (family or "").strip().lower()
    for prefix, source in _IN_APP_UA_SOURCES:
        if value == prefix or value.startswith(f"{prefix}_"):
            return source
    return None


def country_code_from_request(request):
    raw = (request.META.get("HTTP_CF_IPCOUNTRY") or "").strip().upper()
    if len(raw) != 2 or not raw.isascii() or not raw.isalpha() or raw in _UNKNOWN_COUNTRIES:
        return ""
    return raw


# Cloudflare sends these literals when it has no location for the visitor.
_UNKNOWN_PLACES = {"", "unknown", "xx", "t1", "-", "n/a", "none", "null"}
_PLACE_MAX_LENGTH = 64


def _place_from_header(request, meta_key):
    """A city or region name from a Cloudflare location header, or "".

    WSGI hands headers over as latin-1, so a UTF-8 name ("Kathmandu" is safe,
    "Zürich" is not) arrives mangled; it is re-decoded when that round-trips.
    Whitespace is collapsed and the length capped; unknown markers are blank."""
    raw = request.META.get(meta_key) or ""
    try:
        raw = raw.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    cleaned = " ".join(raw.split())
    if cleaned.lower() in _UNKNOWN_PLACES or any(ord(ch) < 32 for ch in cleaned):
        return ""
    return cleaned[:_PLACE_MAX_LENGTH]


def city_from_request(request):
    return _place_from_header(request, "HTTP_CF_IPCITY")


def region_from_request(request):
    return _place_from_header(request, "HTTP_CF_REGION")


def hash_ip(ip_address):
    if not ip_address:
        return ""
    key = getattr(settings, "ANALYTICS_IP_HASH_KEY", "") or settings.SECRET_KEY
    return hmac.new(key.encode(), ip_address.encode(), hashlib.sha256).hexdigest()


def ua_family(user_agent):
    user_agent = (user_agent or "").strip()
    if not user_agent:
        return ""
    family = "other"
    for name, pattern in _UA_FAMILIES:
        if pattern.search(user_agent):
            family = name
            break
    return f"{family}_{'mobile' if _MOBILE_RE.search(user_agent) else 'desktop'}"


def request_provenance(request):
    # Imported here: apps.story.api imports from apps.stats at module load.
    from apps.story.api import get_client_ip

    return {
        "country_code": country_code_from_request(request),
        "city": city_from_request(request),
        "region": region_from_request(request),
        "ip_hash": hash_ip(get_client_ip(request)),
        "ua_family": ua_family(request.META.get("HTTP_USER_AGENT", "")),
    }


def get_analytics_v2_from():
    """Parse settings.ANALYTICS_V2_FROM (ISO datetime) into an aware UTC datetime, or None."""
    raw = getattr(settings, "ANALYTICS_V2_FROM", "") or ""
    if isinstance(raw, datetime):
        return raw if timezone.is_aware(raw) else timezone.make_aware(raw, dt_timezone.utc)
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed, dt_timezone.utc)
