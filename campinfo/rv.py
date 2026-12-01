"""Does a site take RVs / trailers? Shared by every provider and the web export.

Returns "No" (evidence it doesn't), "Yes" (evidence it does) or "" (unknown: keep the site visible).
1. The site type names something without a parking pad (tent, walk-in, cabin, boat-in, ...): "No". This wins
   over equipment lists, so "TENT ONLY" sites that also list a trailer still count as tent sites.
2. The type names a regular drive-in or vehicle site (STANDARD, RV, ELECTRIC, Hook Up, Equestrian): "Yes".
   recreation.gov's STANDARD sites take RVs; an equipment list there showing only tents/cars is treated as
   incomplete data, not a restriction.
3. Otherwise, with a permitted-equipment list (recreation.gov): "Yes" if it names a vehicle-type rig
   (RV, trailer, fifth wheel, pop-up, pickup camper, camper van), else "No" (tents / cars only).
4. Otherwise "" (no equipment data, or a type like "Primitive Campsite" that doesn't say).

web/js/logic.js has a copy of rule 1 (NO_RV_TYPE) for data exported before this existed; CI checks both agree.
"""
import re

NO_RV_TYPE = re.compile(
    r"\b(tent|walk|hike|bike|boat|cabin|yurt|cottage|lodge|shelter|picnic|parking|mooring|anchorage|lookout"
    r"|ball field|day ?use|dailyuse|floating|environmental|dorm|hostel|hut|tipi|teepee)\b", re.I)
RV_TYPE = re.compile(r"\b(standard|rv|electric|hook ?up|equestrian)\b", re.I)
RV_EQUIPMENT = {"rv", "trailer", "fifth wheel", "rv/motorhome", "caravan/camper van", "pickup camper", "pop up"}


def rv_allowed(site_type, equipment=()):
    """site_type: the provider's site type; equipment: permitted-equipment names (any case), if known."""
    if NO_RV_TYPE.search(site_type or ""):
        return "No"
    if RV_TYPE.search(site_type or ""):
        return "Yes"
    names = {" ".join(e.split()).casefold() for e in equipment}
    if names:
        return "Yes" if names & RV_EQUIPMENT else "No"
    return ""
