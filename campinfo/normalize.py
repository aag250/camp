"""Standardize attribute values so every provider reports the same thing the same way.

Applied by every provider after mapping its native field names to the shared ones; `fetch --raw` skips it.
Rules were derived from the value spellings seen in the RIDB export and ReserveCalifornia (Nov 2026).
"""
import re

from .model import EQUIPMENT_PREFIX, fmt_number, norm

# Attributes measured in feet: "30'", "55 ft", "70FT", "40.0" -> "30", "55", "70", "40"
LENGTH_ATTRS = {norm(a) for a in (
    "Driveway Length", "Max Vehicle Length", "Site Length", "Site Width", "Tent Pad Length", "Tent Pad Width",
    "Site Height/Overhead Clearance", "Hike In Distance to Site",
)}
AMP_ATTRS = {norm(a) for a in ("Electricity Hookup", "Full Hookup")}
ENTRY = {"back in": "Back-In", "back-in": "Back-In", "backin": "Back-In",
         "pull through": "Pull-Through", "pull-through": "Pull-Through", "pull thru": "Pull-Through",
         "pull-thru": "Pull-Through", "pullthrough": "Pull-Through", "parallel": "Parallel",
         "walk in": "Walk-In", "walk-in": "Walk-In"}
YES = {"y", "yes", "true"}
NO = {"n", "no", "false"}
NA = {"n/a", "na", "none listed", "unknown", "not applicable"}
# Placeholder text some RIDB records carry instead of a number ("NaN" seen in Max Vehicle Length): no value.
NO_VALUE = {"nan", "inf", "+inf", "-inf", "infinity", "-infinity", "null", "undefined"}
# "None" means "there isn't one" for these (ReserveCalifornia), so it becomes "No"
NONE_IS_NO = {norm(a) for a in ("Electricity Hookup", "Full Hookup", "Water Hookup", "Sewer Hookup", "Shade")}

_LENGTH = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:'|ft\.?|feet|foot)?$", re.I)
_ACCESS = re.compile(r"\b(drive|walk|hike|boat|bike)[ -]?(in|up)\b", re.I)


def _title(value):
    return value if any(c.islower() for c in value) and value[0].isupper() else value.title()


def value(attr, raw):
    """Standardize one value of attribute `attr` (any spelling of its name)."""
    if raw is None:
        return ""
    v = " ".join(str(raw).split())
    if not v:
        return ""
    key = norm(attr)
    low = v.casefold().rstrip(".")

    if low in NO_VALUE:
        return ""
    if low in NA:
        return "N/A"
    if key in LENGTH_ATTRS or key.startswith(EQUIPMENT_PREFIX):
        m = _LENGTH.match(v)
        return fmt_number(m.group(1)) if m else v
    if low == "none" and key in NONE_IS_NO:
        return "No"
    if key in AMP_ATTRS:
        amps = sorted({int(a) for a in re.findall(r"\d+", v)})
        if amps:
            return "/".join(map(str, amps))
    if key == norm("Driveway Entry"):
        return ENTRY.get(low, v)
    if key == norm("Site Access"):
        return _ACCESS.sub(lambda m: f"{m.group(1).title()}-{m.group(2).title()}", v)
    if low in YES or low == key:  # "Sewer Hookup: Sewer Hookup" means yes
        return "Yes"
    if low in NO:
        return "No"
    if key in {norm("Driveway Grade"), norm("Driveway Surface"), norm("Shade"), norm("Capacity/Size Rating")}:
        return _title(v)
    return v


def attributes(attrs):
    """{norm(name): value} -> same dict with standardized values."""
    return {k: value(k, v) for k, v in attrs.items()}
