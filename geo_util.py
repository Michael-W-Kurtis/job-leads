"""Distance from Midtown Manhattan for job locations (stdlib only).

Midtown is fixed at W 42nd St & 6th Ave (Bryant Park), 40.7540 N, 73.9840 W.
Coordinates come from, in order:
  1. latitude/longitude on the posting (Adzuna provides these for most hits),
  2. geo/nyc_area_places.tsv, a US Census 2024 Gazetteer extract of NY, NJ,
     CT and PA places, towns/townships and counties within 80 miles,
     looked up by "Place, ST", by Adzuna's location area list, or by an
     Adzuna "Place, X County" label.
A place that is not found yields None (unknown distance), never a guess.
"""
import math
import os
import re

MIDTOWN = (40.7540, -73.9840)
RADIUS_MILES = 50.0
TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geo", "nyc_area_places.tsv")

STATE_CODES = {"new york": "NY", "new jersey": "NJ", "connecticut": "CT", "pennsylvania": "PA"}
TABLE_STATES = set(STATE_CODES.values())


def haversine_miles(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(min(1.0, math.sqrt(h)))


def norm_place(name):
    s = (name or "").lower().replace("’", "'")
    s = re.sub(r"[.\-'`/]", " ", s)
    s = re.sub(r"\bst\b", "saint", s)
    s = re.sub(r"\bmt\b", "mount", s)
    s = re.sub(r"\bft\b", "fort", s)
    s = re.sub(r"\btwp\b", "township", s)
    s = re.sub(r"\s+(township|town|village|city|borough|cdp)$", "", s.strip())
    return re.sub(r"\s+", " ", s).strip()


_places = None


def _load():
    global _places
    if _places is None:
        _places = {}
        try:
            with open(TABLE) as f:
                for line in f:
                    if line.startswith("#") or not line.strip():
                        continue
                    kind, st, name, lat, lon, miles = line.rstrip("\n").split("\t")
                    if float(miles) < 0:
                        continue  # ambiguous name in this state
                    _places[(kind, st, name)] = (float(lat), float(lon))
        except OSError:
            pass
    return _places


def lookup(name, state=None, kind="place"):
    """(lat, lon) for a place or county name; state optional (unique match only)."""
    places = _load()
    n = norm_place(name)
    if not n:
        return None
    if state:
        hit = places.get((kind, state, n))
        if hit is None and re.search(r"\bcent(?:er|re)\b", n):  # Rockville Center / Centre
            alt = re.sub(r"\bcenter\b", "centre", n) if "center" in n else re.sub(r"\bcentre\b", "center", n)
            hit = places.get((kind, state, alt))
        return hit
    hits = [v for (k, st, nm), v in places.items() if k == kind and nm == n]
    return hits[0] if len(hits) == 1 else None


_STATE_ALT = r"NY|NJ|CT|PA|N\.Y\.|N\.J\.|New York|New Jersey|Connecticut|Pennsylvania"
_CITY_STATE_RE = re.compile(r"([A-Za-z][A-Za-z .'’\-]*?)\s*,\s*(" + _STATE_ALT + r")\b", re.I)
_COUNTY_LABEL_RE = re.compile(r"^\s*([A-Za-z][A-Za-z .'’\-]*?)\s*,\s*([A-Za-z .'\-]+?)\s+County\s*$", re.I)
_BARE_COUNTY_RE = re.compile(r"([A-Za-z][A-Za-z .'’\-]*?)\s+County\b(?:\s*,\s*(" + _STATE_ALT + r")\b)?", re.I)
_WORKPLACE_RE = re.compile(r"\((?:hybrid|remote|on-?site|in[- ]office)\)|\b(?:hybrid|on-?site)\b", re.I)


def _state_code(tok):
    t = (tok or "").strip().lower().replace(".", "")
    if t in STATE_CODES:
        return STATE_CODES[t]
    t = t.upper()
    return t if t in TABLE_STATES else None


def _points_from_text(loc):
    pts = []
    text = _WORKPLACE_RE.sub(" ", loc or "")
    for seg in re.split(r"[;|•]|\s+or\s+|\s+/\s+", text):
        seg = seg.strip(" ,-")
        if not seg:
            continue
        found = False
        for m in _CITY_STATE_RE.finditer(seg):
            city = m.group(1).split(",")[-1].strip()
            city = re.sub(r"^(?:greater|downtown|metro)\s+", "", city, flags=re.I)
            st = _state_code(m.group(2))
            p = lookup(city, st)
            if p is None and city.lower().endswith(" county"):
                p = lookup(city[:-7], st, kind="county")
            if p:
                pts.append(p)
                found = True
        if found:
            continue
        m = _COUNTY_LABEL_RE.match(seg)  # Adzuna "Melville, Suffolk County"
        if m:
            p = lookup(m.group(1)) or lookup(m.group(2), kind="county")
            if p:
                pts.append(p)
                continue
        m = _BARE_COUNTY_RE.search(seg)
        if m:
            p = lookup(m.group(1), _state_code(m.group(2)) if m.group(2) else None, kind="county")
            if p:
                pts.append(p)
    return pts


def _points_from_area(area):
    """Adzuna location.area, e.g. ["US", "New Jersey", "Morris County", "Parsippany Troy Hills"]."""
    if not area or len(area) < 2:
        return []
    st = _state_code(area[1])
    if not st:
        return []
    for name in reversed(area[2:]):
        if name.lower().endswith(" county"):
            p = lookup(name[:-7], st, kind="county")
        else:
            p = lookup(name, st)
        if p:
            return [p]
    return []


def miles_from_midtown(location="", lat=None, lon=None, area=None):
    """Smallest distance in miles from Midtown to any place in the posting, or None if unknown."""
    try:
        if lat is not None and lon is not None:
            return round(haversine_miles(MIDTOWN, (float(lat), float(lon))), 1)
    except (TypeError, ValueError):
        pass
    pts = _points_from_area(area) or _points_from_text(location)
    if not pts:
        return None
    return round(min(haversine_miles(MIDTOWN, p) for p in pts), 1)


def within_radius(miles, radius=RADIUS_MILES):
    return miles is not None and miles <= radius
