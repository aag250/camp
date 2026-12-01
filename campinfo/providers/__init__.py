"""Data providers. Each one turns a booking site's API into Campsite objects and catalog entries.

A provider module defines a Provider subclass and registers it in PROVIDERS. Everything outside this
package (CLI, CSV output, templates, --near, the mock server) works only through this interface.
"""
from dataclasses import dataclass, field
from collections import Counter


class ProviderError(Exception):
    pass


@dataclass
class CatalogData:
    """What a provider contributes to the templates."""
    campgrounds: list                                 # [{id, name, state, lat, lon, sites (int|None)}]
    attributes: Counter = field(default_factory=Counter)  # attribute name -> how many sites have it
    equipment: Counter = field(default_factory=Counter)   # permitted-equipment name -> count


class Provider:
    prefix = ""           # campground id prefix, e.g. "us"
    label = ""            # human name for logs and templates
    # Shared attribute names this provider can fill (beyond its native names). Used to tag attributes.txt.
    shared_attributes = frozenset()

    def __init__(self, client, base_url=None, **options):
        """base_url: None for the real site, or the mock server's URL with --local."""
        self.client = client
        self.base_url = base_url
        self.options = options

    def campsites(self, campground_id, wanted, stay=None):
        """All sites in a campground. `wanted` = requested attribute names, so a provider can skip
        requests for data nobody asked for. With `stay` (availability.Stay), each site's .availability is
        filled with {date: standardized status} for the nights of the stay. Unknown id -> []."""
        raise NotImplementedError

    def catalog(self, log):
        """-> CatalogData for every campground this provider knows."""
        raise NotImplementedError

    @staticmethod
    def mock(fixtures, state):
        """-> object with handle(method, path, query, body, headers) -> (status, payload, ctype) | None."""
        raise NotImplementedError


def registry():
    from . import recgov, reservecal
    return {p.prefix: p for p in (recgov.RecGov, reservecal.ReserveCal)}
