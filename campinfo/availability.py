"""Stay dates, per-night availability statuses shared by all providers, and the run cooldown."""
import datetime
import json
import time
from dataclasses import dataclass
from pathlib import Path

MAX_NIGHTS = 30

# Standardized per-night statuses. Providers map their own codes onto these.
AVAILABLE = "Available"
RESERVED = "Reserved"
WALK_IN = "Walk-in"                 # first-come, first-served that night
NOT_RESERVABLE = "Not Reservable"
NOT_YET_RELEASED = "Not Yet Released"
CLOSED = "Closed"
UNAVAILABLE = "Unavailable"         # blocked, out of season, or no data for that night
LOTTERY = "Lottery"

RECGOV_STATUS = {
    "available": AVAILABLE, "reserved": RESERVED, "not reservable": NOT_RESERVABLE,
    "not reservable management": NOT_RESERVABLE, "nyr": NOT_YET_RELEASED, "closed": CLOSED,
    "not available": UNAVAILABLE, "not available cutoff": UNAVAILABLE, "open": WALK_IN, "lottery": LOTTERY,
}


def recgov_status(code):
    return RECGOV_STATUS.get((code or "").strip().casefold(), code or UNAVAILABLE)


@dataclass(frozen=True)
class Stay:
    arrive: datetime.date
    depart: datetime.date

    @property
    def nights(self):
        """The dates you sleep there: arrive .. depart - 1."""
        return [self.arrive + datetime.timedelta(days=i) for i in range((self.depart - self.arrive).days)]

    @property
    def last_night(self):
        return self.depart - datetime.timedelta(days=1)

    def months(self):
        """First day of every calendar month the nights touch."""
        firsts = []
        for d in self.nights:
            first = d.replace(day=1)
            if first not in firsts:
                firsts.append(first)
        return firsts


def parse_stay(arrive, depart, today=None):
    today = today or datetime.date.today()
    try:
        a, d = datetime.date.fromisoformat(arrive), datetime.date.fromisoformat(depart)
    except ValueError:
        raise ValueError("--arrive and --depart must be dates like 2027-06-12") from None
    if d <= a:
        raise ValueError("--depart must be after --arrive")
    if a < today:
        raise ValueError(f"--arrive {a} is in the past")
    if (d - a).days > MAX_NIGHTS:
        raise ValueError(f"stays are limited to {MAX_NIGHTS} nights")
    return Stay(a, d)


def summarize(stay, nights):
    """nights: {date: status} for one site -> (available 'Yes'|'No'|'Partial', free 'n/N', detail text)."""
    statuses = [nights.get(d, UNAVAILABLE) for d in stay.nights]
    free = sum(s == AVAILABLE for s in statuses)
    available = "Yes" if free == len(statuses) else "No" if free == 0 else "Partial"
    detail = "; ".join(f"{d.month:02d}-{d.day:02d} {s}" for d, s in zip(stay.nights, statuses))
    return available, f"{free}/{len(statuses)}", detail


# ---------------------------------------------------------------- cooldown

class CooldownError(Exception):
    pass


class Cooldown:
    """Exponential gap between real runs, remembered across invocations.

    Runs separated by less than RESET seconds form a streak. Run n of a streak (n >= 2) must start at least
    BASE * 2**(n-2) seconds after run n-1: 30 s, 1 min, 2, 4, 8, 16, then CAP (30 min). A quiet RESET (1 h)
    clears it. CAP must stay below RESET, or waiting out the cap would itself reset the streak.
    """
    BASE = 30.0
    CAP = 1800.0
    RESET = 3600.0

    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.clock = clock

    def _load(self):
        try:
            return json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return {"streak": []}

    def required_gap(self, streak):
        return 0.0 if not streak else min(self.BASE * 2 ** (len(streak) - 1), self.CAP)

    def check_and_record(self):
        """Raise CooldownError if a run now would be too soon; otherwise record it."""
        now = self.clock()
        state = self._load()
        streak = [t for t in state.get("streak", []) if isinstance(t, (int, float))]
        if streak and now - streak[-1] >= self.RESET:
            streak = []
        gap = self.required_gap(streak)
        if streak and now - streak[-1] < gap:
            wait = gap - (now - streak[-1])
            raise CooldownError(
                f"cooldown: run {len(streak) + 1} in a row needs {_fmt(gap)} after the previous one; wait "
                f"{_fmt(wait)} more (it resets after {_fmt(self.RESET)} without runs). This protects you from "
                "being blocked by the booking sites. Override with --ignore-cooldown.")
        streak.append(now)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"streak": streak[-20:]}))
        return gap


def _fmt(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    m, s = divmod(seconds, 60)
    return f"{m}m{s:02d}s" if m < 60 else f"{m // 60}h{m % 60:02d}m"
