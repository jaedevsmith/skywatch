"""Sun, moon and sky positions, plus the night-sky star catalog."""
import json
import math
import os
import threading
import time

import pygame

from .config import CACHE_DIR
from .state import wait_awake


# ------------------------------------------------------------------ astronomy (sun, moon, sky positions)
def julian(t):
    return t / 86400.0 + 2440587.5


def gmst_deg(t):
    return (280.46061837 + 360.98564736629 * (julian(t) - 2451545.0)) % 360


def _ecl_to_eq(lon, lat, eps):
    lon, lat, eps = math.radians(lon), math.radians(lat), math.radians(eps)
    ra = math.atan2(math.sin(lon) * math.cos(eps) - math.tan(lat) * math.sin(eps), math.cos(lon))
    dec = math.asin(math.sin(lat) * math.cos(eps) + math.cos(lat) * math.sin(eps) * math.sin(lon))
    return math.degrees(ra) % 360, math.degrees(dec)


def sun_pos(t):
    """(ra, dec, ecliptic longitude) in degrees; good to ~0.01 deg."""
    d = julian(t) - 2451545.0
    g = math.radians(357.529 + 0.98560028 * d)
    lon = (280.459 + 0.98564736 * d + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360
    ra, dec = _ecl_to_eq(lon, 0.0, 23.439 - 0.00000036 * d)
    return ra, dec, lon


def moon_pos(t):
    """(ra, dec, ecliptic longitude) in degrees; good to a few tenths of a degree."""
    d = julian(t) - 2451545.0
    L = 218.316 + 13.176396 * d
    M = math.radians(134.963 + 13.064993 * d)
    F = math.radians(93.272 + 13.229350 * d)
    D = math.radians(297.850 + 12.190749 * d)
    Ms = math.radians(357.529 + 0.98560028 * d)
    lon = (L + 6.289 * math.sin(M) + 1.274 * math.sin(2 * D - M) + 0.658 * math.sin(2 * D)
           + 0.214 * math.sin(2 * M) - 0.186 * math.sin(Ms) - 0.114 * math.sin(2 * F)) % 360
    lat = 5.128 * math.sin(F)
    ra, dec = _ecl_to_eq(lon, lat, 23.439 - 0.00000036 * d)
    return ra, dec, lon


def altaz(ra, dec, t, lat, lon):
    """Equatorial -> horizontal. Azimuth is degrees east of north."""
    h = math.radians((gmst_deg(t) + lon - ra) % 360)
    la, de = math.radians(lat), math.radians(dec)
    alt = math.asin(math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(h))
    az = math.atan2(-math.sin(h) * math.cos(de), math.cos(la) * math.sin(de) - math.sin(la) * math.cos(de) * math.cos(h))
    return math.degrees(alt), math.degrees(az) % 360


MOON_NAMES = ["New moon", "Waxing crescent", "First quarter", "Waxing gibbous", "Full moon", "Waning gibbous",
              "Last quarter", "Waning crescent"]


def moon_phase(t):
    """(phase 0..1 where 0 = new and 0.5 = full, illuminated fraction, name)."""
    f = ((moon_pos(t)[2] - sun_pos(t)[2]) % 360) / 360.0
    return f, (1 - math.cos(2 * math.pi * f)) / 2, MOON_NAMES[int((f * 8) + 0.5) % 8]


def sun_events(lat, lon, t=None):
    """Today's (sunrise, sunset) epoch seconds, local day."""
    lt = time.localtime(t)
    day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    rise = sett = None
    prev = None
    for m in range(0, 24 * 60 + 1, 5):
        tt = day0 + m * 60
        ra, dec, _ = sun_pos(tt)
        a = altaz(ra, dec, tt, lat, lon)[0] + 0.833
        if prev is not None:
            if prev[1] < 0 <= a and rise is None:
                rise = prev[0] + (tt - prev[0]) * (-prev[1]) / (a - prev[1])
            elif prev[1] >= 0 > a and sett is None:
                sett = prev[0] + (tt - prev[0]) * prev[1] / (prev[1] - a)
        prev = (tt, a)
    return rise, sett


def draw_moon(surf, center, r, phase, lit=(240, 236, 220), dark=(45, 48, 60)):
    """Moon disc with the terminator drawn for the given phase (0 new .. 0.5 full .. 1 new)."""
    cx, cy = center
    pygame.draw.circle(surf, dark, center, r)
    c = math.cos(2 * math.pi * phase)
    left, right = [], []
    for i in range(-r, r + 1):
        w = math.sqrt(max(0, r * r - i * i))
        if phase <= 0.5:      # waxing: lit on the right (northern hemisphere view)
            a, b = w * c, w
        else:
            a, b = -w, -w * c
        left.append((cx + a, cy + i))
        right.append((cx + b, cy + i))
    pts = left + right[::-1]
    if len(pts) > 2:
        pygame.draw.polygon(surf, lit, pts)
    pygame.draw.circle(surf, (90, 90, 100), center, r, 1)


# ------------------------------------------------------------------ night-sky catalog
SKY_DATA = "https://cdn.jsdelivr.net/gh/ofrohn/d3-celestial@master/data/"
SKY_MAG_LIMIT = 5.0
BRIGHT_STAR_NAMES = {7588: "Achernar", 21421: "Aldebaran", 24436: "Rigel", 24608: "Capella", 27989: "Betelgeuse",
                     30438: "Canopus", 32349: "Sirius", 33579: "Adhara", 36850: "Castor", 37279: "Procyon",
                     37826: "Pollux", 49669: "Regulus", 60718: "Acrux", 61084: "Gacrux", 62434: "Mimosa",
                     65474: "Spica", 68702: "Hadar", 69673: "Arcturus", 71683: "Rigil Kentaurus",
                     80763: "Antares", 91262: "Vega", 97649: "Altair", 102098: "Deneb", 113368: "Fomalhaut",
                     11767: "Polaris"}


class SkyCatalog(threading.Thread):
    """Star, constellation-line and constellation-name data from d3-celestial (BSD), cached to disk."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.stars, self.lines, self.names = [], [], []
        self.ready = False

    def _json(self, name):
        path = os.path.join(CACHE_DIR, "sky", name)
        if not os.path.exists(path):
            r = self.session.get(SKY_DATA + name, timeout=60)
            r.raise_for_status()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(r.content)
        with open(path) as f:
            return json.load(f)

    def run(self):
        while not self.ready:
            wait_awake()
            try:
                stars = []
                for f in self._json("stars.6.json")["features"]:
                    mag = f["properties"]["mag"]
                    if mag <= SKY_MAG_LIMIT:
                        ra, dec = f["geometry"]["coordinates"]
                        try:
                            bv = float(f["properties"].get("bv") or 0.6)
                        except ValueError:
                            bv = 0.6
                        stars.append((ra % 360, dec, mag, bv, f.get("id")))
                lines = []
                for f in self._json("constellations.lines.json")["features"]:
                    for seg in f["geometry"]["coordinates"]:
                        lines += [((a[0] % 360, a[1]), (b[0] % 360, b[1])) for a, b in zip(seg, seg[1:])]
                names = [(f["properties"]["name"], f["geometry"]["coordinates"][0] % 360,
                          f["geometry"]["coordinates"][1]) for f in self._json("constellations.json")["features"]]
                self.stars, self.lines, self.names = stars, lines, names
                self.ready = True
            except Exception as e:  # noqa: BLE001
                print("sky catalog failed:", e)
                time.sleep(120)
