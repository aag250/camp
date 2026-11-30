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
    campground_id: str
    campground_name: str
    campsite_id: str
    site: str
    loop: str
    type: str
    attributes: dict = field(default_factory=dict)  # norm(name) -> value
    equipment: dict = field(default_factory=dict)   # norm(name) -> max length (str)

    def get(self, requested):
        key = norm(requested)
        if key.startswith(EQUIPMENT_PREFIX):
            return self.equipment.get(norm(key[len(EQUIPMENT_PREFIX):]), "")
        return self.attributes.get(key, "")

    @property
    def url(self):
        return f"https://www.recreation.gov/camping/campsites/{self.campsite_id}"


def read_list_file(path):
    """One entry per line. Blank lines and '#' comments (whole-line or trailing) are ignored."""
    entries = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and line not in entries:
            entries.append(line)
    return entries


def read_campground_ids(path):
    ids = []
    for entry in read_list_file(path):
        token = entry.split()[0]
        if not token.isdigit():
            raise ValueError(f"{path}: campground id must be numeric, got {entry!r}")
        ids.append(token)
    return ids
