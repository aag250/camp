"""Source-independent campsite model and input-file parsing."""
from dataclasses import dataclass, field
from pathlib import Path

# Requested attributes with this prefix read the site's permitted-equipment max length
# instead of a regular attribute, e.g. "Equipment: Trailer".
EQUIPMENT_PREFIX = "equipment:"


def norm(name):
    """Attribute names vary in case between sources ("IS EQUIPMENT MANDATORY" vs "Is Equipment Mandatory")."""
    return " ".join(name.split()).casefold()


def fmt_number(value):
    """27.000000 -> '27', 27.5 -> '27.5', '' / None -> ''."""
    if value is None or value == "":
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(f)) if f.is_integer() else str(f)


@dataclass
class Campsite:
    provider: str          # "us" (recreation.gov) or "ca" (ReserveCalifornia)
    campground_id: str     # the provider's own id, without prefix
    campground_name: str
    campsite_id: str
    site: str
    loop: str
    type: str
    attributes: dict = field(default_factory=dict)  # norm(name) -> value
    equipment: dict = field(default_factory=dict)   # norm(name) -> max length (str)
    url: str = ""
    bookable: bool = True  # False for camp-host / staff / admin sites the public can't reserve
    availability: dict = None  # {date: standardized status} when a stay was requested, else None
    photo: str = ""            # URL of the site's preview photo on the booking site's CDN (link only)
    lat: float = None          # the site's own position, when the provider has one (recreation.gov)
    lon: float = None
    pos: str = ""             # where lat/lon came from: "" official, "manual" hand-placed, "est" estimated (sitepos)
    map_x: float = None        # pixel position on the campground's own map image (ReserveCalifornia), else None
    map_y: float = None

    @property
    def ref(self):
        return f"{self.provider}:{self.campground_id}"

    def get(self, requested):
        key = norm(requested)
        if key.startswith(EQUIPMENT_PREFIX):
            return self.equipment.get(norm(key[len(EQUIPMENT_PREFIX):]), "")
        return self.attributes.get(key, "")


def read_list_file(path):
    """One entry per line. Blank lines and '#' comments (whole-line or trailing) are ignored."""
    entries = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and line not in entries:
            entries.append(line)
    return entries


PROVIDER_PREFIXES = ("us", "ca")
DEFAULT_PROVIDER = "us"


def parse_campground_ref(text):
    """'us:232805' / 'ca:797' / bare '232805' (= us) -> ('us', '232805')."""
    token = text.split()[0]
    provider, sep, cid = token.partition(":")
    if not sep:
        provider, cid = DEFAULT_PROVIDER, token
    provider = provider.casefold()
    if provider not in PROVIDER_PREFIXES:
        raise ValueError(f"unknown provider prefix {provider!r} in {text!r} (use {', '.join(PROVIDER_PREFIXES)})")
    if not cid.isdigit():
        raise ValueError(f"campground id must be numeric, got {text!r}")
    return provider, cid


def read_campground_ids(path):
    """-> [(provider, id)], de-duplicated, in file order."""
    refs = []
    for entry in read_list_file(path):
        try:
            ref = parse_campground_ref(entry)
        except ValueError as e:
            raise ValueError(f"{path}: {e}") from None
        if ref not in refs:
            refs.append(ref)
    return refs
