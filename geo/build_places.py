#!/usr/bin/env python3
"""Build geo/nyc_area_places.tsv from the US Census 2024 Gazetteer files.

Source (public domain, U.S. Census Bureau):
  https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/
  2024_Gaz_place_national.zip    (cities, villages, boroughs, CDPs)
  2024_Gaz_cousubs_national.zip  (towns and townships, e.g. NJ townships, CT towns)
  2024_Gaz_counties_national.zip (county centroids)

Usage: python3 geo/build_places.py DIR_WITH_UNZIPPED_TXT_FILES
Keeps NY, NJ, CT and PA rows whose internal point is within RADIUS_MI of
Midtown. Output columns: kind (place|county), state, normalized name, lat, lon,
miles from Midtown. A name that appears twice in one state with distances on
both sides of 50 miles is written with miles = -1 (ambiguous; not used).
Not run at job-fetch time; the TSV is committed.
"""
import csv, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from geo_util import MIDTOWN, haversine_miles, norm_place  # noqa: E402

STATES = {"NY", "NJ", "CT", "PA"}
RADIUS_MI = 80.0
SUFFIX = re.compile(r"\s+(city|town|village|borough|township|CDP|CCD|municipality|plantation|city and borough|charter township)$", re.I)


def rows(path):
    with open(path, newline="", encoding="latin-1") as f:
        r = csv.reader(f, delimiter="\t")
        head = [h.strip() for h in next(r)]
        for line in r:
            yield dict(zip(head, (c.strip() for c in line)))


# Names that occur more than once in a state, resolved to the county most job
# ads mean (checked against the cousub GEOID county code).
PREFER_COUNTY = {
    ("NJ", "union"): "Union", ("NJ", "springfield"): "Union",
    ("NJ", "franklin"): "Somerset", ("NJ", "hopewell"): "Mercer",
    ("NJ", "ocean"): "Monmouth", ("NJ", "washington"): "Morris",
    ("NY", "new windsor"): "Orange", ("NY", "fairview"): "Westchester",
}


def main(src):
    out = {}
    counties = {}
    for row in rows(os.path.join(src, "2024_Gaz_counties_national.txt")):
        counties[row["GEOID"]] = re.sub(r"\s+County$", "", row["NAME"])
    preferred = {}
    for row in rows(os.path.join(src, "2024_Gaz_cousubs_national.txt")):
        st = row["USPS"]
        name = norm_place(SUFFIX.sub("", row["NAME"]))
        want = PREFER_COUNTY.get((st, name))
        if want and counties.get(row["GEOID"][:5]) == want:
            preferred[("place", st, name)] = (float(row["INTPTLAT"]), float(row["INTPTLONG"]))
    def add(kind, st, name, lat, lon):
        d = haversine_miles(MIDTOWN, (lat, lon))
        if d > RADIUS_MI:
            return
        key = (kind, st, name)
        if key in out:
            prev = out[key]
            if prev[2] < 0:
                return
            if (prev[2] <= 50) != (d <= 50):
                out[key] = (lat, lon, -1.0)
            elif d < prev[2]:
                out[key] = (lat, lon, d)
            return
        out[key] = (lat, lon, d)
    for fn in ("2024_Gaz_place_national.txt", "2024_Gaz_cousubs_national.txt"):
        for row in rows(os.path.join(src, fn)):
            st = row["USPS"]
            if st not in STATES:
                continue
            name = SUFFIX.sub("", row["NAME"])
            name = re.sub(r"\s*\(.*?\)\s*", " ", name).strip()
            if not name or name.lower().startswith("county subdivisions not defined"):
                continue
            add("place", st, norm_place(name), float(row["INTPTLAT"]), float(row["INTPTLONG"]))
    for row in rows(os.path.join(src, "2024_Gaz_counties_national.txt")):
        st = row["USPS"]
        if st not in STATES:
            continue
        name = re.sub(r"\s+County$", "", row["NAME"])
        add("county", st, norm_place(name), float(row["INTPTLAT"]), float(row["INTPTLONG"]))
    for key, (lat, lon) in preferred.items():
        out[key] = (lat, lon, haversine_miles(MIDTOWN, (lat, lon)))
    dst = os.path.join(HERE, "nyc_area_places.tsv")
    with open(dst, "w") as f:
        f.write("# kind\tstate\tname\tlat\tlon\tmiles  (US Census 2024 Gazetteer; see geo/build_places.py)\n")
        for (kind, st, name), (lat, lon, d) in sorted(out.items()):
            f.write(f"{kind}\t{st}\t{name}\t{lat:.5f}\t{lon:.5f}\t{d:.1f}\n")
    print(f"wrote {len(out)} rows to {dst}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
