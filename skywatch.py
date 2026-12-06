#!/usr/bin/env python3
"""
SkyWatch - ADS-B aircraft tracker for a Raspberry Pi + 7" 1024x600 touchscreen.

  Positions : adsb.lol  (falls back to adsb.fi)
  Routes    : adsbdb.com (airline, origin -> destination, aircraft type, photo)
  Map       : Esri dark gray canvas, cached to disk

Usage:
  python3 skywatch.py              fullscreen (normal)
  python3 skywatch.py --windowed   in a window, for testing on a desktop
  python3 skywatch.py --demo       fake planes, no aircraft data needed

Touch: tap the tabs at the bottom to switch views, tap a plane (on the radar
or in a list) to open its detail card, tap the detail card for the next plane,
tap an alert banner to jump to that aircraft.  Keys: 1/2/3, arrows, Esc/q.
"""
import argparse
import calendar
import io
import itertools
import json
import subprocess
import math
import os
import queue
import random
import re
import threading
import time
from collections import deque

import pygame
import requests

# ============================ SETTINGS - edit these ============================
HOME_LAT = 30.6936            # your house (the "Home" button on the location screen) - set these!
HOME_LON = -88.0431           # (defaults to downtown Mobile, AL)
HOME_NAME = "Home"

RANGE_MI = 25                 # starting range; change it on screen with the - / + buttons
RANGE_STEPS = [10, 15, 25, 30, 40, 50, 75, 100]

# One-tap presets on the location screen (Home is always first). Add your own: (name, lat, lon)
PLACES = [
    ("Mobile Regional (MOB)", 30.6912, -88.2428),
    ("Brookley (BFM)", 30.6268, -88.0681),
    ("Downtown Mobile", 30.6936, -88.0431),
    ("Gulf Shores", 30.2460, -87.7008),
    ("Pensacola (PNS)", 30.4734, -87.1866),
    ("NAS Pensacola", 30.3527, -87.3186),
    ("NAS Whiting Field", 30.7244, -87.0219),
    ("Keesler AFB / Biloxi", 30.4104, -88.9244),
    ("Gulfport (GPT)", 30.4073, -89.0701),
    ("New Orleans (MSY)", 29.9934, -90.2580),
    ("Eglin AFB", 30.4832, -86.5254),
]
US_AIRPORTS = [
    ("ATL  Atlanta", 33.6407, -84.4277), ("DFW  Dallas/Fort Worth", 32.8998, -97.0403),
    ("DEN  Denver", 39.8561, -104.6737), ("ORD  Chicago O'Hare", 41.9742, -87.9073),
    ("LAX  Los Angeles", 33.9416, -118.4085), ("JFK  New York JFK", 40.6413, -73.7781),
    ("LGA  New York LaGuardia", 40.7769, -73.8740), ("EWR  Newark", 40.6895, -74.1745),
    ("LAS  Las Vegas", 36.0840, -115.1537), ("MCO  Orlando", 28.4312, -81.3081),
    ("MIA  Miami", 25.7959, -80.2870), ("CLT  Charlotte", 35.2144, -80.9473),
    ("SEA  Seattle", 47.4502, -122.3088), ("PHX  Phoenix", 33.4342, -112.0116),
    ("SFO  San Francisco", 37.6213, -122.3790), ("IAH  Houston", 29.9902, -95.3368),
    ("BOS  Boston", 42.3656, -71.0096), ("MSP  Minneapolis", 44.8848, -93.2223),
    ("DTW  Detroit", 42.2162, -83.3554), ("PHL  Philadelphia", 39.8744, -75.2424),
    ("DCA  Washington National", 38.8512, -77.0402), ("BNA  Nashville", 36.1263, -86.6774),
    ("SLC  Salt Lake City", 40.7899, -111.9791), ("HNL  Honolulu", 21.3245, -157.9251),
]
WORLD_AIRPORTS = [
    ("LHR  London Heathrow", 51.4700, -0.4543), ("CDG  Paris", 49.0097, 2.5479),
    ("FRA  Frankfurt", 50.0379, 8.5622), ("AMS  Amsterdam", 52.3105, 4.7683),
    ("MAD  Madrid", 40.4983, -3.5676), ("IST  Istanbul", 41.2753, 28.7519),
    ("DXB  Dubai", 25.2532, 55.3657), ("DOH  Doha", 25.2731, 51.6081),
    ("HND  Tokyo Haneda", 35.5494, 139.7798), ("ICN  Seoul", 37.4602, 126.4407),
    ("HKG  Hong Kong", 22.3080, 113.9185), ("SIN  Singapore", 1.3644, 103.9915),
    ("SYD  Sydney", -33.9399, 151.1753), ("YYZ  Toronto", 43.6777, -79.6248),
    ("MEX  Mexico City", 19.4361, -99.0719), ("CUN  Cancun", 21.0365, -86.8771),
    ("GRU  Sao Paulo", -23.4356, -46.4731), ("NAS  Nassau", 25.0390, -77.4662),
]

FOLLOW_POLL_SECONDS = 30      # how often the follow list is checked worldwide
TRACK_LOST_MINUTES = 20       # stop tracking if the plane hasn't been heard from this long
MIL_BANNER_SECONDS = 20       # military banner shows this long when a new military plane appears
                              # (emergency squawk banners stay until you tap them)
MAX_ALT_FT = 40000            # hide anything above this altitude
MIN_ALT_FT = 0                # raise (e.g. 1000) to hide low traffic
SHOW_GROUND = False           # show aircraft sitting on the ground

POLL_SECONDS = 5              # how often to pull positions (keep >= 3, be nice)
AUTO_CYCLE_SECONDS = 0        # 0 = views change only when tapped; e.g. 20 = rotate
SCREEN_W, SCREEN_H = 1024, 600
MAP_TILES = True              # dark street map under the radar
RADAR_FPS = 20                # radar view frame rate (smooth sweep); drop to 12-15 if the Pi struggles
SWEEP_DEG_PER_SEC = 45        # sweep speed (45 = one turn every 8 seconds)

# ---- Ships tab (AIS) ----
SHIP_SOURCE = "openwaters"    # "openwaters" (internet, no key) or "aiscatcher" (your own RTL-SDR receiver)
AISCATCHER_URL = "http://localhost:8100/ships.json"   # AIS-catcher's web server, if you set one up
SHIP_BBOX = (29.9, -88.45, 30.85, -87.75)   # min lat, min lon, max lat, max lon: Mobile Bay + port
SHIP_CENTER = (30.38, -88.03)               # map center for the Ships tab: docks down to the Gulf anchorage
SHIP_RANGE_MI = 25                          # starting zoom for the Ships tab (- / + change it there)
SHIP_RANGE_STEPS = [3, 6, 10, 15, 25, 35]
SHIP_POLL_SECONDS = 60
SHIP_STALE_MIN = 60                         # older than this = greyed out "ghost"
SHIP_MAX_AGE_HOURS = 96                     # older than this = not shown at all
SHIP_MAP_SHOW_STALE = False                 # stale ships stay in the list but are hidden on the map
# ===============================================================================

# Personal overrides live in local_config.py next to this file (git-ignored), e.g.
#   HOME_LAT = 30.1234
#   HOME_LON = -88.1234
# so you can `git pull` updates without merge conflicts or committing your location.
try:
    from local_config import *  # noqa: F401,F403
except ImportError:
    pass

SOURCES = [
    ("adsb.lol", "https://api.adsb.lol/v2/point/{lat:.4f}/{lon:.4f}/{nm}"),
    ("adsb.fi", "https://opendata.adsb.fi/api/v3/lat/{lat:.4f}/lon/{lon:.4f}/dist/{nm}"),
]
ROUTE_URL = "https://api.adsbdb.com/v0/callsign/{}"
AIRCRAFT_URL = "https://api.adsbdb.com/v0/aircraft/{}"
TILE_LAYERS = [   # Esri dark gray canvas: base map + labels on top (no API key needed)
    ("base", "jpg", "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"),
    ("labels", "png", "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}"),
]
MAP_CREDIT = "Map: Esri, HERE, Garmin, OpenStreetMap contributors"
# Weather overlays (toggled with the Radar / Sat checkboxes in the top bar)
WX_RADAR_URL = "https://mesonet.agron.iastate.edu/cache/tile.py/1.0.0/nexrad-n0q-900913/{z}/{x}/{y}.png"
WX_SAT_URL = ("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GOES-East_ABI_GeoColor/default/default/"
              "GoogleMapsCompatible_Level7/{z}/{y}/{x}.png")
WX_CREDIT = {"radar": "Radar: NOAA NEXRAD via Iowa Env. Mesonet", "sat": "Satellite: NASA GOES-East"}
USER_AGENT = "SkyWatch/1.0 (Raspberry Pi hobby aircraft display)"
CACHE_DIR = os.path.expanduser("~/.cache/skywatch")
SETTINGS_FILE = os.path.expanduser("~/.config/skywatch/settings.json")

EMERGENCY_SQUAWKS = {"7500": "HIJACK", "7600": "RADIO FAILURE", "7700": "EMERGENCY"}
KT_TO_MPH = 1.15078
NM_PER_MI = 0.868976
M_PER_MI = 1609.344

# Colors
BG = (8, 12, 20)
PANEL = (16, 22, 34)
PANEL2 = (24, 32, 48)
GRID = (50, 80, 105)
TEXT = (225, 232, 240)
DIM = (125, 140, 158)
ACCENT = (0, 200, 255)
MIL = (255, 170, 0)
EMERG = (255, 45, 45)
HOME = (0, 255, 190)
GOOD = (60, 220, 120)
BAD = (255, 80, 80)

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
HAVE_DEJAVU = os.path.exists(FONT_DIR + "DejaVuSans-Bold.ttf")
ARROW = "→" if HAVE_DEJAVU else "->"
UP = "↑" if HAVE_DEJAVU else "^"
DN = "↓" if HAVE_DEJAVU else "v"
DEG = "°" if HAVE_DEJAVU else ""
ELL = "…" if HAVE_DEJAVU else "..."


# ------------------------------------------------------------------ geo helpers
def haversine_mi(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 3958.8 * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


CARDINALS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def cardinal(b):
    return CARDINALS[int((b + 11.25) // 22.5) % 16]


def world_px(lat, lon, z):
    """Web-mercator world pixel coordinates at zoom z (256px tiles)."""
    n = 256 * 2 ** z
    lr = math.radians(lat)
    x = (lon + 180.0) / 360.0 * n
    y = (1 - math.log(math.tan(lr) + 1 / math.cos(lr)) / math.pi) / 2 * n
    return x, y


def m_per_px(lat, z):
    return 156543.03392 * math.cos(math.radians(lat)) / 2 ** z


# ------------------------------------------------------------------ formatting
def fmt_alt(p, short=False):
    if p["ground"]:
        return "GND"
    if p["alt"] is None:
        return "?"
    arrow = ""
    if p["rate"] is not None and p["rate"] > 300:
        arrow = " " + UP
    elif p["rate"] is not None and p["rate"] < -300:
        arrow = " " + DN
    if short:
        return (f"{p['alt'] / 1000:.1f}k" if p["alt"] >= 1000 else f"{p['alt']}") + arrow
    return f"{p['alt']:,} ft{arrow}"


def fmt_speed(p):
    return f"{p['gs'] * KT_TO_MPH:.0f} mph" if p["gs"] is not None else "?"


def label_of(p):
    return p["callsign"] or p["reg"] or p["hex"].upper()


def alt_color(p):
    if p["ground"] or p["alt"] is None:
        return pygame.Color(150, 150, 150)
    c = pygame.Color(0, 0, 0)
    h = 20 + 260 * min(max(p["alt"], 0), 40000) / 40000.0
    c.hsva = (h, 80, 100, 100)
    return c


def alt_text_color(p):
    """Altitude color lightened so blue/purple stays readable on the dark background."""
    c = alt_color(p)
    return pygame.Color(c.r + (255 - c.r) * 45 // 100, c.g + (255 - c.g) * 45 // 100, c.b + (255 - c.b) * 45 // 100)


# ------------------------------------------------------------------ current view center + range
CENTER = {"lat": HOME_LAT, "lon": HOME_LON, "name": HOME_NAME}
WX = {"radar": False, "sat": False}
UI = {"sweep": True, "sleep_min": 0}   # display options from the System screen
FOLLOW = {"list": [], "auto": True}   # followed aircraft: [{"reg": "N942DZ", "hex": "ad14f9"}]
TRACK_SAVED = {}              # the user's real center while tracking moves the map around
STAR = "\u2605" if HAVE_DEJAVU else "*"
STAR_OPEN = "\u2606" if HAVE_DEJAVU else "+"
GOLD = (255, 200, 40)


def follow_key(e):
    return (e.get("reg") or e.get("hex") or "").upper()


def is_followed_raw(reg, hx):
    reg, hx = (reg or "").upper(), (hx or "").lower()
    return any((reg and (e.get("reg") or "").upper() == reg) or (hx and (e.get("hex") or "").lower() == hx)
               for e in FOLLOW["list"])
FEED_WAKE = threading.Event()     # set to make the feed refetch right away
SLEEPING = threading.Event()      # set while the display sleeps: every network thread pauses
SLEEP_STEPS = [0, 5, 15, 30, 60]  # auto-sleep choices in minutes (0 = never)


def wait_awake():
    while SLEEPING.is_set():
        time.sleep(1)


def load_settings():
    global RANGE_MI
    try:
        with open(SETTINGS_FILE) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    if d.get("range") in RANGE_STEPS:
        RANGE_MI = d["range"]
    for k in WX:
        WX[k] = bool(d.get("wx_" + k, False))
    UI["sweep"] = bool(d.get("sweep", True))
    UI["sleep_min"] = d.get("sleep_min", 0) if d.get("sleep_min", 0) in SLEEP_STEPS else 0
    FOLLOW["list"] = [e for e in d.get("follow", []) if isinstance(e, dict) and (e.get("reg") or e.get("hex"))]
    FOLLOW["auto"] = bool(d.get("follow_auto", True))
    if d.get("name") and d["name"] != HOME_NAME \
            and isinstance(d.get("lat"), (int, float)) and isinstance(d.get("lon"), (int, float)):
        CENTER.update(lat=d["lat"], lon=d["lon"], name=d["name"])


def save_settings():
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w") as f:
            json.dump({"range": RANGE_MI, **(TRACK_SAVED or CENTER), **{"wx_" + k: v for k, v in WX.items()},
                       "sweep": UI["sweep"], "sleep_min": UI["sleep_min"],
                       "follow": FOLLOW["list"], "follow_auto": FOLLOW["auto"]}, f)
    except OSError as e:
        print("couldn't save settings:", e)


def set_range(r):
    global RANGE_MI
    RANGE_MI = r
    save_settings()
    FEED_WAKE.set()


def set_center(lat, lon, name):
    CENTER.update(lat=lat, lon=lon, name=name)
    save_settings()
    FEED_WAKE.set()


def route_plausible(p, route):
    """adsbdb matches routes by flight number only, and airlines reuse numbers for other legs.
    Return False when the plane's position/heading clearly doesn't fit origin -> destination."""
    o, d = (route or {}).get("orig"), (route or {}).get("dest")
    if not (o and d) or None in (o.get("lat"), o.get("lon"), d.get("lat"), d.get("lon")):
        return True                                  # nothing to check against
    R = 3958.8
    total = haversine_mi(o["lat"], o["lon"], d["lat"], d["lon"])
    from_o = haversine_mi(o["lat"], o["lon"], p["lat"], p["lon"])
    to_d = haversine_mi(p["lat"], p["lon"], d["lat"], d["lon"])
    t13 = math.radians(bearing_deg(o["lat"], o["lon"], p["lat"], p["lon"]))
    t12 = math.radians(bearing_deg(o["lat"], o["lon"], d["lat"], d["lon"]))
    d13 = from_o / R
    xt = math.asin(max(-1.0, min(1.0, math.sin(d13) * math.sin(t13 - t12)))) * R    # off-course miles
    along = math.acos(max(-1.0, min(1.0, math.cos(d13) / max(1e-9, math.cos(xt / R))))) * R
    if math.cos(t13 - t12) < 0:
        along = -along
    if abs(xt) > max(150, 0.3 * total) or along < -60 or along > total + 60:
        return False
    if p.get("track") is not None and to_d > 60 and from_o > 40:
        off = abs((bearing_deg(p["lat"], p["lon"], d["lat"], d["lon"]) - p["track"] + 180) % 360 - 180)
        if off > 75:                                 # not pointed anywhere near the destination
            return False
    return True


# ------------------------------------------------------------------ data store
def normalize(a):
    lat, lon = a.get("lat"), a.get("lon")
    if lat is None or lon is None:
        return None
    alt = a.get("alt_baro")
    ground = alt == "ground"
    if ground:
        alt = 0
    elif not isinstance(alt, (int, float)):
        alt = a.get("alt_geom")
    if ground and not SHOW_GROUND:
        return None
    if not ground and alt is not None and (alt > MAX_ALT_FT or alt < MIN_ALT_FT) \
            and not is_followed_raw(a.get("r"), a.get("hex")):
        return None
    dist = haversine_mi(CENTER["lat"], CENTER["lon"], lat, lon)
    if dist > RANGE_MI:
        return None
    sq = str(a.get("squawk") or "")
    emerg = EMERGENCY_SQUAWKS.get(sq)
    em_field = a.get("emergency")
    if not emerg and em_field and em_field != "none":
        emerg = str(em_field).upper()
    track = a.get("track")
    if track is None:
        track = a.get("true_heading", a.get("mag_heading"))
    rate = a.get("baro_rate", a.get("geom_rate"))
    return {
        "hex": str(a.get("hex", "")).lower(),
        "callsign": (a.get("flight") or "").strip(),
        "reg": a.get("r"),
        "type": a.get("t"),
        "desc": a.get("desc"),
        "owner": a.get("ownOp"),
        "lat": lat, "lon": lon,
        "alt": int(alt) if alt is not None else None,
        "ground": ground,
        "gs": a.get("gs"),
        "track": track,
        "rate": rate,
        "squawk": sq,
        "emerg": emerg,
        "mil": bool((a.get("dbFlags") or 0) & 1),
        "dist": dist,
        "brg": bearing_deg(CENTER["lat"], CENTER["lon"], lat, lon),
    }


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.planes = {}
        self.trails = {}
        self.last_seen = {}
        self.source = "-"
        self.last_ok = 0.0
        self.error = None

    def update(self, aclist, source):
        now = time.time()
        new = {}
        for a in aclist:
            p = normalize(a)
            if p:
                new[p["hex"]] = p
        with self.lock:
            for h, p in new.items():
                tr = self.trails.setdefault(h, deque(maxlen=80))
                if not tr or tr[-1] != (p["lat"], p["lon"]):
                    tr.append((p["lat"], p["lon"]))
                self.last_seen[h] = now
            for h in [h for h, t in self.last_seen.items() if now - t > 90]:
                self.trails.pop(h, None)
                self.last_seen.pop(h, None)
            self.planes = new
            self.source = source
            self.last_ok = now
            self.error = None

    def snapshot(self):
        clat, clon, rng = CENTER["lat"], CENTER["lon"], RANGE_MI
        with self.lock:
            raw = list(self.planes.values())
            trails = {h: list(self.trails.get(h, ())) for h in self.planes}
            meta = (self.source, self.last_ok, self.error)
        planes = []
        for p in raw:          # center or range may have changed since the last fetch
            d = haversine_mi(clat, clon, p["lat"], p["lon"])
            if d <= rng:
                q = dict(p)
                q["dist"], q["brg"] = d, bearing_deg(clat, clon, p["lat"], p["lon"])
                planes.append(q)
        planes.sort(key=lambda p: p["dist"])
        return (planes, trails) + meta


def make_session():
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


class Feed(threading.Thread):
    def __init__(self, store, session):
        super().__init__(daemon=True)
        self.store, self.session = store, session

    def run(self):
        while True:
            wait_awake()
            t0 = time.time()
            FEED_WAKE.clear()
            nm = math.ceil(RANGE_MI * NM_PER_MI) + 2
            for name, url in SOURCES:
                try:
                    r = self.session.get(url.format(lat=CENTER["lat"], lon=CENTER["lon"], nm=nm), timeout=10)
                    r.raise_for_status()
                    data = r.json()
                    self.store.update(data.get("ac") or data.get("aircraft") or [], name)
                    break
                except Exception as e:  # noqa: BLE001 - keep the display alive no matter what
                    self.store.error = f"{name}: {type(e).__name__}"
            FEED_WAKE.wait(max(1.0, POLL_SECONDS - (time.time() - t0)))


# ------------------------------------------------------------------ lookups (adsbdb)
class Lookups(threading.Thread):
    """Background route / aircraft / photo lookups, closest planes first."""

    def __init__(self, session, offline=False):
        super().__init__(daemon=True)
        self.session, self.offline = session, offline
        self.routes, self.aircraft, self.photos = {}, {}, {}
        self.failed = {}
        self.pending = set()
        self.q = queue.PriorityQueue()
        self.counter = itertools.count()

    def _want(self, kind, key, prio, cache):
        if self.offline or not key or key in cache or (kind, key) in self.pending:
            return
        if time.time() - self.failed.get((kind, key), 0) < 300:
            return
        self.pending.add((kind, key))
        self.q.put((prio, next(self.counter), kind, key))

    def want(self, p, prio=1):
        if p["callsign"] and not p["callsign"].startswith("N"):  # N-number = private GA, no route
            self._want("route", p["callsign"], prio, self.routes)
        if not p["hex"].startswith("~"):
            self._want("aircraft", p["hex"], prio, self.aircraft)

    @staticmethod
    def _airport(a):
        if not a:
            return None
        return {"code": a.get("iata_code") or a.get("icao_code") or "?",
                "lat": a.get("latitude"), "lon": a.get("longitude"),
                "city": a.get("municipality") or a.get("name") or ""}

    def run(self):
        while True:
            _, _, kind, key = self.q.get()
            wait_awake()
            try:
                if kind == "route":
                    r = self.session.get(ROUTE_URL.format(key), timeout=10)
                    if r.status_code == 404:
                        self.routes[key] = None
                    else:
                        r.raise_for_status()
                        fr = r.json()["response"]["flightroute"]
                        self.routes[key] = {
                            "airline": (fr.get("airline") or {}).get("name"),
                            "orig": self._airport(fr.get("origin")),
                            "dest": self._airport(fr.get("destination")),
                        }
                else:
                    r = self.session.get(AIRCRAFT_URL.format(key), timeout=10)
                    if r.status_code == 404:
                        self.aircraft[key] = None
                    else:
                        r.raise_for_status()
                        ac = r.json()["response"]["aircraft"]
                        self.aircraft[key] = {
                            "type": " ".join(x for x in (ac.get("manufacturer"), ac.get("type")) if x),
                            "owner": ac.get("registered_owner"),
                            "reg": ac.get("registration"),
                        }
                        url = ac.get("url_photo_thumbnail") or ac.get("url_photo")
                        if url:
                            img = self.session.get(url, timeout=10)
                            img.raise_for_status()
                            self.photos[key] = pygame.image.load(io.BytesIO(img.content), "photo.jpg")
            except Exception:  # noqa: BLE001
                self.failed[(kind, key)] = time.time()
            finally:
                self.pending.discard((kind, key))
            time.sleep(0.5)


# ------------------------------------------------------------------ map tiles
class MapLayer:
    def __init__(self, session, rect, center, radius_px, enabled=True, lat=None, lon=None, range_mi=None):
        self.session, self.rect, self.center = session, rect, center
        self.lat = CENTER["lat"] if lat is None else lat
        self.lon = CENTER["lon"] if lon is None else lon
        self.mpp = (range_mi or RANGE_MI) * M_PER_MI / radius_px          # meters per screen pixel
        zf = math.log2(m_per_px(self.lat, 0) / self.mpp)
        self.z = max(3, min(16, math.ceil(zf)))
        self.s = m_per_px(self.lat, self.z) / self.mpp      # world px -> screen px
        self.wc = world_px(self.lat, self.lon, self.z)
        self.surface = None
        if enabled:
            threading.Thread(target=self._build, daemon=True).start()

    def project(self, lat, lon):
        x, y = world_px(lat, lon, self.z)
        return (self.center[0] + (x - self.wc[0]) * self.s,
                self.center[1] + (y - self.wc[1]) * self.s)

    def unproject(self, sx, sy):
        """Screen pixel -> (lat, lon)."""
        n = 256 * 2 ** self.z
        x = self.wc[0] + (sx - self.center[0]) / self.s
        y = self.wc[1] + (sy - self.center[1]) / self.s
        lon = x / n * 360.0 - 180.0
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
        return lat, lon

    def _tile(self, x, y):
        """Base tile with the label layer composited on top; cached to disk."""
        out = None
        for name, ext, url in TILE_LAYERS:
            path = os.path.join(CACHE_DIR, "tiles", name, str(self.z), str(x), f"{y}.{ext}")
            if not os.path.exists(path):
                r = self.session.get(url.format(z=self.z, x=x, y=y), timeout=15)
                r.raise_for_status()
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(r.content)
            img = pygame.image.load(path)
            if out is None:
                out = img
            else:
                out.blit(img, (0, 0))
        return out

    def _build(self):
        try:
            w, h = self.rect.size
            ox, oy = self.center[0] - self.rect.x, self.center[1] - self.rect.y
            left, top = self.wc[0] - ox / self.s, self.wc[1] - oy / self.s
            right, bottom = self.wc[0] + (w - ox) / self.s, self.wc[1] + (h - oy) / self.s
            tx0, ty0 = int(left // 256), int(top // 256)
            tx1, ty1 = int(right // 256), int(bottom // 256)
            big = pygame.Surface(((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256))
            big.fill(BG)
            for tx in range(tx0, tx1 + 1):
                for ty in range(ty0, ty1 + 1):
                    for attempt in range(3):
                        try:
                            big.blit(self._tile(tx, ty), ((tx - tx0) * 256, (ty - ty0) * 256))
                            break
                        except Exception:  # noqa: BLE001
                            time.sleep(2)
            crop = pygame.Rect(int(left - tx0 * 256), int(top - ty0 * 256),
                               int(math.ceil(right - left)), int(math.ceil(bottom - top)))
            crop = crop.clip(big.get_rect())
            surf = pygame.transform.smoothscale(big.subsurface(crop), (w, h))
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            shade.fill((0, 0, 0, 40))
            surf.blit(shade, (0, 0))
            self.surface = surf
        except Exception as e:  # noqa: BLE001
            print("map build failed:", e)


# ------------------------------------------------------------------ demo feed
DEMO_FLEET = [
    ("DAL1532", "A321", "N356DN", "Airbus A321-211", "Delta Air Lines", ("ATL", "Atlanta"), ("MOB", "Mobile")),
    ("SWA2210", "B38M", "N8710M", "Boeing 737 MAX 8", "Southwest Airlines", ("HOU", "Houston"), ("MCO", "Orlando")),
    ("AAL445", "A319", "N9011P", "Airbus A319-112", "American Airlines", ("CLT", "Charlotte"), ("MOB", "Mobile")),
    ("UAL918", "B739", "N38443", "Boeing 737-924ER", "United Airlines", ("IAH", "Houston"), ("TPA", "Tampa")),
    ("ENY3401", "E175", "N401YX", "Embraer ERJ-175", "Envoy Air", ("DFW", "Dallas-Fort Worth"), ("MOB", "Mobile")),
    ("FDX1207", "B763", "N128FE", "Boeing 767-3S2F", "FedEx", ("MEM", "Memphis"), ("JAX", "Jacksonville")),
    ("AAY622", "A320", "N267NV", "Airbus A320-214", "Allegiant Air", ("SFB", "Sanford"), ("AUS", "Austin")),
    ("JIA5221", "CRJ9", "N559NN", "Bombardier CRJ-900", "PSA Airlines", ("CLT", "Charlotte"), ("MSY", "New Orleans")),
    ("N52TX", "C172", "N52TX", "Cessna 172S", None, None, None),
    ("N818PA", "PA28", "N818PA", "Piper PA-28-181", None, None, None),
    ("RCH421", "C17", "05-5140", "Boeing C-17A Globemaster III", "US Air Force", None, None),
    ("DAL2217", "B712", "N938AT", "Boeing 717-200", "Delta Air Lines", ("ATL", "Atlanta"), ("HOU", "Houston")),
]


class DemoFeed(threading.Thread):
    def __init__(self, store, lookups):
        super().__init__(daemon=True)
        self.store, self.ac = store, []
        rnd = random.Random(7)
        for i, (cs, t, reg, typ, airline, o, d) in enumerate(DEMO_FLEET):
            hx = f"a{rnd.randrange(16**5):05x}"
            small = t in ("C172", "PA28")
            r, b = rnd.uniform(2, RANGE_MI * 0.9), rnd.uniform(0, 360)
            lat = CENTER["lat"] + r * math.cos(math.radians(b)) / 69.0
            lon = CENTER["lon"] + r * math.sin(math.radians(b)) / (69.0 * math.cos(math.radians(CENTER["lat"])))
            self.ac.append({
                "hex": hx, "flight": cs.ljust(8), "r": reg, "t": t, "lat": lat, "lon": lon,
                "alt_baro": rnd.randrange(1500, 5500, 100) if small else rnd.randrange(6000, 38000, 500),
                "gs": rnd.uniform(95, 130) if small else rnd.uniform(280, 480),
                "track": rnd.uniform(0, 360), "baro_rate": rnd.choice([0, 0, 1280, -960]),
                "squawk": "7700" if cs == "UAL918" else ("1200" if small else f"{rnd.randrange(1000, 6777):04d}"),
                "dbFlags": 1 if cs == "RCH421" else 0,
            })
            if airline and o:
                lookups.routes[cs] = {"airline": airline, "orig": {"code": o[0], "city": o[1]},
                                      "dest": {"code": d[0], "city": d[1]}}
            else:
                lookups.routes[cs] = {"airline": airline, "orig": None, "dest": None} if airline else None
            lookups.aircraft[hx] = {"type": typ, "owner": airline or "Private owner", "reg": reg}

    def run(self):
        dt = 1.0
        while True:
            for a in self.ac:
                d_mi = a["gs"] * KT_TO_MPH * dt / 3600 * 20   # sped up 20x so it's watchable
                a["lat"] += d_mi * math.cos(math.radians(a["track"])) / 69.0
                a["lon"] += d_mi * math.sin(math.radians(a["track"])) / (69.0 * math.cos(math.radians(a["lat"])))
                if haversine_mi(CENTER["lat"], CENTER["lon"], a["lat"], a["lon"]) > RANGE_MI * 0.98:
                    a["track"] = (bearing_deg(a["lat"], a["lon"], CENTER["lat"], CENTER["lon"]) + random.uniform(-40, 40)) % 360
            self.store.update([dict(a) for a in self.ac], "demo")
            time.sleep(dt)



# ------------------------------------------------------------------ follow list watcher
class FollowWatcher(threading.Thread):
    """Checks every followed aircraft worldwide (adsb.lol by registration or hex)."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.status = {}     # key -> {"checked", "ac", "airborne", "last_air"}

    def check(self, e):
        kind, val = ("reg", e["reg"]) if e.get("reg") else ("hex", e["hex"])
        r = self.session.get(f"https://api.adsb.lol/v2/{kind}/{val}", timeout=15)
        r.raise_for_status()
        acs = [a for a in r.json().get("ac") or [] if a.get("lat") is not None]
        air = next((a for a in acs if a.get("alt_baro") != "ground"), None)
        k = follow_key(e)
        prev = self.status.get(k, {})
        self.status[k] = {"checked": time.time(), "ac": air or (acs[0] if acs else None), "airborne": bool(air),
                          "last_air": time.time() if air else prev.get("last_air")}
        if air and not e.get("hex"):
            e["hex"] = air.get("hex", "").lower()      # learn the hex for matching in the local feed

    def run(self):
        while True:
            wait_awake()
            entries = list(FOLLOW["list"])
            if not entries:
                time.sleep(3)
                continue
            for e in entries:
                wait_awake()
                try:
                    self.check(e)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(max(2.0, FOLLOW_POLL_SECONDS / len(entries)))

    def check_now(self, e):
        threading.Thread(target=lambda: self._safe(e), daemon=True).start()

    def _safe(self, e):
        try:
            self.check(e)
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------ weather overlays
class Weather(threading.Thread):
    """Builds radar / satellite / label overlays matching a MapLayer's geometry, in the background."""
    # kind: (url, max zoom, refresh seconds, zoom offset, disk-cache dir or None)
    KINDS = {
        "radar": (WX_RADAR_URL, 10, 300, -1, None),
        "sat": (WX_SAT_URL, 7, 600, 0, None),
        "labels": (TILE_LAYERS[1][2], 16, 7 * 86400, 0, "labels"),
    }

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.cache = {}            # key -> [built_at, surface, last_used]
        self.pending = set()
        self.q = queue.Queue()

    def get(self, kind, layer):
        key = (kind, round(layer.lat, 4), round(layer.lon, 4), round(layer.mpp, 2), layer.rect.size,
               (layer.center[0] - layer.rect.x, layer.center[1] - layer.rect.y))
        now = time.time()
        ent = self.cache.get(key)
        if (ent is None or now - ent[0] > self.KINDS[kind][2]) and key not in self.pending:
            self.pending.add(key)
            self.q.put(key)
        if ent:
            ent[2] = now
            return ent[1]
        return None

    def run(self):
        while True:
            key = self.q.get()
            wait_awake()
            try:
                surf = self._build(*key)
                if surf is not None:
                    self.cache[key] = [time.time(), surf, time.time()]
            except Exception as e:  # noqa: BLE001
                print("weather build failed:", e)
            finally:
                self.pending.discard(key)
            now = time.time()
            for k in [k for k, v in self.cache.items() if now - v[2] > 900]:
                del self.cache[k]          # overlays nobody has looked at for 15 min

    def _tile(self, kind, z, x, y):
        url, _, _, _, disk = self.KINDS[kind]
        path = os.path.join(CACHE_DIR, "tiles", disk, str(z), str(x), f"{y}.png") if disk else None
        if path and os.path.exists(path):
            return pygame.image.load(path)
        r = self.session.get(url.format(z=z, x=x, y=y), timeout=15)
        r.raise_for_status()
        if path:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(r.content)
        return pygame.image.load(io.BytesIO(r.content), "tile.png")

    def _build(self, kind, lat, lon, mpp, size, offset):
        _, maxz, _, dz, _ = self.KINDS[kind]
        zf = math.log2(m_per_px(lat, 0) / mpp)
        z = max(3, min(maxz, math.ceil(zf) + dz))
        sc = m_per_px(lat, z) / mpp                      # tile px -> screen px (may be > 1 = upscaled)
        wcx, wcy = world_px(lat, lon, z)
        (w, h), (ox, oy) = size, offset
        left, top = wcx - ox / sc, wcy - oy / sc
        right, bottom = wcx + (w - ox) / sc, wcy + (h - oy) / sc
        n = 2 ** z
        tx0, ty0, tx1, ty1 = int(left // 256), int(top // 256), int(right // 256), int(bottom // 256)
        big = pygame.Surface(((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256), pygame.SRCALPHA)
        big.fill((0, 0, 0, 0))
        got = 0
        for tx in range(tx0, tx1 + 1):
            for ty in range(max(0, ty0), min(n - 1, ty1) + 1):
                try:
                    big.blit(self._tile(kind, z, tx % n, ty), ((tx - tx0) * 256, (ty - ty0) * 256))
                    got += 1
                except Exception:  # noqa: BLE001 - missing tile = transparent
                    pass
        if not got:
            return None
        crop = pygame.Rect(int(left - tx0 * 256), int(top - ty0 * 256),
                           max(1, int(math.ceil(right - left))), max(1, int(math.ceil(bottom - top))))
        crop = crop.clip(big.get_rect())
        surf = pygame.transform.smoothscale(big.subsurface(crop), (w, h))
        if kind == "sat":
            surf.fill((165, 165, 165), special_flags=pygame.BLEND_RGB_MULT)   # dim so icons/text pop
        elif kind == "radar":
            surf.set_alpha(225)
        return surf


# ------------------------------------------------------------------ ships (AIS)
SHIP_KINDS = [   # (AIS type codes, label, color)
    (range(70, 80), "Cargo", (80, 200, 110)),
    (range(80, 90), "Tanker", (235, 80, 80)),
    (range(60, 70), "Passenger", (80, 150, 255)),
    ((31, 32, 52, 53), "Tug", (0, 210, 230)),
    ((50,), "Pilot", (255, 140, 200)),
    ((51,), "Search & rescue", (255, 200, 0)),
    ((55,), "Law enforcement", (255, 200, 0)),
    ((35,), "Military", MIL),
    ((33,), "Dredger", (190, 150, 90)),
    ((30,), "Fishing", (230, 160, 70)),
    ((36, 37), "Pleasure/sail", (190, 120, 255)),
    (range(40, 50), "High-speed craft", (80, 150, 255)),
    ((57, 58, 59, 34), "Special", (150, 160, 175)),
]
NAV_STATUS = {0: "Underway", 1: "At anchor", 2: "Not under command", 3: "Restricted maneuverability",
              4: "Constrained by draught", 5: "Moored", 6: "Aground", 7: "Fishing", 8: "Sailing"}
FLAGS = {"US": "USA", "LR": "Liberia", "MH": "Marshall Is.", "PA": "Panama", "MT": "Malta", "SG": "Singapore",
         "HK": "Hong Kong", "BS": "Bahamas", "GR": "Greece", "CY": "Cyprus", "NO": "Norway", "DK": "Denmark",
         "GB": "UK", "NL": "Netherlands", "DE": "Germany", "JP": "Japan", "CN": "China", "KR": "S. Korea",
         "IT": "Italy", "PT": "Portugal", "AG": "Antigua & Barbuda", "BB": "Barbados", "BM": "Bermuda",
         "KY": "Cayman Is.", "IN": "India", "TR": "Turkey", "CA": "Canada", "MX": "Mexico", "BE": "Belgium",
         "FR": "France", "ES": "Spain", "SE": "Sweden", "FI": "Finland", "IM": "Isle of Man", "GI": "Gibraltar",
         "VC": "St Vincent", "KN": "St Kitts", "TG": "Togo", "CK": "Cook Is.", "PH": "Philippines", "VN": "Vietnam"}
LOCODES = {"USMOB": "Mobile", "USNOL": "New Orleans", "USMSY": "New Orleans", "USHOU": "Houston",
           "USTPA": "Tampa", "USPCL": "Pascagoula", "USGPT": "Gulfport", "USPNS": "Pensacola", "USBTR": "Baton Rouge",
           "USCRP": "Corpus Christi", "USSAV": "Savannah", "USNYC": "New York", "USBAL": "Baltimore",
           "MXVER": "Veracruz", "MXATM": "Altamira", "BRSSZ": "Santos", "NLRTM": "Rotterdam", "BEANR": "Antwerp"}


def ship_kind(t):
    for codes, label, col in SHIP_KINDS:
        if t in codes:
            return label, col
    return ("Other" if t else "Unknown"), (150, 160, 175)


def clean_destination(d):
    d = (d or "").strip().strip("@").strip()
    if not d or d in ("0", "-") or any(c in d for c in "^>@<\\"):
        return ""
    key = d.replace(" ", "").upper()
    return LOCODES.get(key, d.title() if d.isupper() and len(d) > 5 else d)


def fmt_age(sec):
    if sec < 90:
        return "now"
    if sec < 3600:
        return f"{sec / 60:.0f}m ago"
    if sec < 86400:
        return f"{sec / 3600:.0f}h ago"
    return f"{sec / 86400:.0f}d ago"


class ShipFeed(threading.Thread):
    """Polls ship positions into self.ships (mmsi -> dict)."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.ships = {}
        self.last_ok = 0.0
        self.error = None

    def _openwaters(self):
        b = SHIP_BBOX
        r = self.session.get(f"https://ais.openwaters.io/v1/vessels?bbox={b[0]},{b[1]},{b[2]},{b[3]}", timeout=20)
        r.raise_for_status()
        out = []
        for f in r.json().get("features", []):
            pr, (lon, lat) = f.get("properties", {}), f["geometry"]["coordinates"]
            try:
                seen = calendar.timegm(time.strptime(pr["seen"][:19], "%Y-%m-%dT%H:%M:%S"))
            except (KeyError, ValueError):
                seen = 0
            out.append(dict(mmsi=pr.get("mmsi"), name=pr.get("name"), lat=lat, lon=lon, type=pr.get("type"),
                            sog=pr.get("sog"), cog=pr.get("cog"), heading=pr.get("heading"),
                            status=pr.get("nav_status"), dest=pr.get("destination"), eta=pr.get("eta"),
                            length=pr.get("length"), beam=pr.get("beam"), draught=pr.get("draught"),
                            flag=pr.get("flag"), imo=pr.get("imo"), callsign=pr.get("callsign"),
                            seen=seen, source=pr.get("source") or "openwaters"))
        return out

    def _aiscatcher(self):
        """AIS-catcher's web server JSON (untested until you have a receiver running)."""
        r = self.session.get(AISCATCHER_URL, timeout=10)
        r.raise_for_status()
        now, out = time.time(), []
        for sh in r.json().get("ships", []):
            if sh.get("lat") is None or sh.get("lon") is None:
                continue
            bow, stern = sh.get("to_bow") or 0, sh.get("to_stern") or 0
            port, stbd = sh.get("to_port") or 0, sh.get("to_starboard") or 0
            out.append(dict(mmsi=sh.get("mmsi"), name=sh.get("shipname"), lat=sh["lat"], lon=sh["lon"],
                            type=sh.get("shiptype"), sog=sh.get("speed"), cog=sh.get("cog"),
                            heading=sh.get("heading"), status=sh.get("status"), dest=sh.get("destination"),
                            eta=None, length=(bow + stern) or None, beam=(port + stbd) or None,
                            draught=sh.get("draught"), flag=sh.get("country"), imo=sh.get("imo"),
                            callsign=sh.get("callsign"), seen=now - (sh.get("last_signal") or 0), source="local"))
        return out

    def run(self):
        while True:
            wait_awake()
            try:
                ships = self._aiscatcher() if SHIP_SOURCE == "aiscatcher" else self._openwaters()
                self.ships = {s_["mmsi"]: s_ for s_ in ships if s_.get("mmsi")}
                self.last_ok, self.error = time.time(), None
            except Exception as e:  # noqa: BLE001
                self.error = f"ships: {type(e).__name__}"
            time.sleep(SHIP_POLL_SECONDS)

    def snapshot(self):
        now = time.time()
        out = []
        for sh in self.ships.values():
            age = now - sh["seen"]
            if age > SHIP_MAX_AGE_HOURS * 3600:
                continue
            q = dict(sh)
            q["age"] = age
            q["stale"] = age > SHIP_STALE_MIN * 60
            q["kind"], q["color"] = ship_kind(sh.get("type"))
            q["moving"] = (sh.get("sog") or 0) >= 1.0 and sh.get("status") not in (1, 5, 6)
            q["dir"] = ""
            # in the main ship channel (~-88.06..-87.97) and moving: northbound = inbound to the port
            if q["moving"] and -88.07 < sh["lon"] < -87.96 and sh["lat"] < 30.72 and sh.get("cog") is not None:
                c = sh["cog"] % 360
                q["dir"] = "Inbound" if (c > 300 or c < 60) else ("Outbound" if 120 < c < 240 else "")
            out.append(q)
        out.sort(key=lambda q: (q["stale"], not q["moving"], q["age"]))
        return out


# ------------------------------------------------------------------ system helpers (wifi, power, info)
def run(args, timeout=20):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return subprocess.CompletedProcess(args, 1, "", str(e))


def nmcli(args, timeout=20):
    """nmcli via passwordless sudo (install.sh sets that up), falling back to plain nmcli."""
    r = run(["sudo", "-n", "/usr/bin/nmcli"] + args, timeout)
    if r.returncode != 0 and ("sudo" in r.stderr or "password" in r.stderr or "No such file" in r.stderr):
        r = run(["nmcli"] + args, timeout)
    return r


def nm_split(line):
    """Split nmcli -t output on unescaped colons."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def wifi_status():
    r = run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "dev", "wifi"], 10)
    for line in r.stdout.splitlines():
        f = nm_split(line)
        if len(f) >= 3 and f[0] == "yes":
            return f"Connected to {f[1]}  ({f[2]}%)"
    return "Not connected to WiFi" if r.returncode == 0 else "WiFi status unavailable"


_info_cache = [0.0, []]


def device_info():
    if time.time() - _info_cache[0] < 5:
        return _info_cache[1]
    ip = (run(["hostname", "-I"], 5).stdout.split() or ["-"])[0]
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            t = int(f.read()) / 1000
        temp = f"{t:.0f}{DEG}C / {t * 9 / 5 + 32:.0f}{DEG}F"
    except (OSError, ValueError):
        temp = "-"
    try:
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
        uptime = f"{int(up // 86400)}d {int(up % 86400 // 3600)}h {int(up % 3600 // 60)}m"
    except (OSError, ValueError):
        uptime = "-"
    _info_cache[:] = [time.time(), [("HOSTNAME", os.uname().nodename), ("IP ADDRESS", ip),
                                    ("CPU TEMP", temp), ("UPTIME", uptime)]]
    return _info_cache[1]


# ------------------------------------------------------------------ framebuffer + touch (Pi console mode)
FB_PATH = "/dev/fb0"


class FrameBuffer:
    """Writes finished frames straight to the Linux framebuffer. No X, Wayland or GPU needed."""

    def __init__(self, path=FB_PATH):
        sysd = "/sys/class/graphics/" + os.path.basename(path)

        def rd(name, default):
            try:
                with open(os.path.join(sysd, name)) as f:
                    return f.read().strip()
            except OSError:
                return default

        vw, vh = (int(v) for v in rd("virtual_size", f"{SCREEN_W},{SCREEN_H}").split(","))
        m = re.search(r"(\d+)x(\d+)", rd("modes", ""))
        self.size = (int(m.group(1)), int(m.group(2))) if m else (vw, vh)
        self.bpp = int(rd("bits_per_pixel", "32"))
        self.stride = int(rd("stride", str(vw * self.bpp // 8)))
        self.f = open(path, "r+b", buffering=0)
        self.tmp16 = pygame.Surface(self.size, 0, 16) if self.bpp == 16 else None
        print(f"framebuffer {path}: {self.size[0]}x{self.size[1]} {self.bpp}bpp stride {self.stride}")
        try:   # stop the console cursor blinking through the picture (works when run as root)
            with open("/sys/class/graphics/fbcon/cursor_blink", "w") as f:
                f.write("0")
        except OSError:
            pass

    def blank(self, off):
        """Turn the HDMI output off/on via the fbdev blank control (service makes it writable)."""
        try:
            with open("/sys/class/graphics/" + os.path.basename(FB_PATH) + "/blank", "w") as f:
                f.write("1" if off else "0")
            return True
        except OSError as e:
            print("display blank not available (screen will just go black):", e)
            return False

    def show(self, surf):
        if surf.get_size() != self.size:
            surf = pygame.transform.smoothscale(surf, self.size)
        if self.bpp == 16:
            self.tmp16.blit(surf, (0, 0))
            data, pitch = self.tmp16.get_buffer().raw, self.tmp16.get_pitch()
        else:
            data, pitch = pygame.image.tobytes(surf, "BGRA"), self.size[0] * 4
        if pitch == self.stride:
            self.f.seek(0)
            self.f.write(data)
        else:
            row = self.size[0] * self.bpp // 8
            for y in range(self.size[1]):
                self.f.seek(y * self.stride)
                self.f.write(data[y * pitch:y * pitch + row])


class TouchReader(threading.Thread):
    """Reads the USB touchscreen directly via evdev and queues taps as (x, y) in 0..1."""

    def __init__(self, q):
        super().__init__(daemon=True)
        self.q = q

    @staticmethod
    def _find():
        import evdev
        from evdev import ecodes as e
        for path in evdev.list_devices():
            d = evdev.InputDevice(path)
            caps = d.capabilities()
            absc = [c[0] if isinstance(c, tuple) else c for c in caps.get(e.EV_ABS, [])]
            keys = caps.get(e.EV_KEY, [])
            if (e.ABS_X in absc or e.ABS_MT_POSITION_X in absc) and (e.BTN_TOUCH in keys or e.BTN_LEFT in keys):
                return d
            d.close()
        return None

    def run(self):
        try:
            from evdev import ecodes as e
        except ImportError:
            print("python3-evdev not installed - touch disabled (sudo apt install python3-evdev)")
            return
        while True:
            try:
                dev = self._find()
                if not dev:
                    time.sleep(5)
                    continue
                print("touchscreen:", dev.name, dev.path)
                ai = {code: info for code, info in dev.capabilities(absinfo=True)[e.EV_ABS]}

                def norm(code, v):
                    i = ai[code]
                    return (v - i.min) / float((i.max - i.min) or 1)

                x = y = None
                down = False
                for ev in dev.read_loop():
                    if ev.type == e.EV_ABS:
                        if ev.code in (e.ABS_X, e.ABS_MT_POSITION_X):
                            x = norm(ev.code, ev.value)
                        elif ev.code in (e.ABS_Y, e.ABS_MT_POSITION_Y):
                            y = norm(ev.code, ev.value)
                    elif ev.type == e.EV_KEY and ev.code in (e.BTN_TOUCH, e.BTN_LEFT) and ev.value == 1:
                        down = True
                    elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT and down and x is not None and y is not None:
                        self.q.put((min(max(x, 0), 1), min(max(y, 0), 1)))
                        down = False
            except Exception as ex:  # noqa: BLE001 - unplugged etc.; keep retrying
                print("touch error:", ex)
                time.sleep(3)


# ------------------------------------------------------------------ the app
PLANE_SHAPE = [(0, -10), (1.5, -7), (2, -2), (10, 2), (10, 4), (2, 2.5), (1.5, 7), (5, 9.5), (5, 11),
               (0, 10), (-5, 11), (-5, 9.5), (-1.5, 7), (-2, 2.5), (-10, 4), (-10, 2), (-2, -2), (-1.5, -7)]
VIEWS = ["radar", "list", "detail", "ships", "follow"]


class App:
    TOP_H, TAB_H, BANNER_H = 44, 64, 42

    def __init__(self, args):
        os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
        # On the Pi console (no desktop) draw straight to /dev/fb0; SDL's own KMS driver
        # shows a black screen on some Pi/OS combos.
        self.fb = None
        self.taps = queue.Queue()
        use_fb = (not args.windowed and not args.kms and not args.screenshot
                  and os.path.exists(FB_PATH)
                  and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"))
        if use_fb:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
        pygame.display.init()   # no audio needed
        pygame.font.init()
        if use_fb:
            self.display = pygame.display.set_mode((SCREEN_W, SCREEN_H))
            self.fb = FrameBuffer()
            TouchReader(self.taps).start()
        else:
            flags = 0 if args.windowed else pygame.FULLSCREEN
            self.display = pygame.display.set_mode((0, 0) if flags else (SCREEN_W, SCREEN_H), flags)
        # Draw to a fixed 1024x600 canvas; if the screen came up at another size, scale to fit.
        self.screen = self.display if self.display.get_size() == (SCREEN_W, SCREEN_H) \
            else pygame.Surface((SCREEN_W, SCREEN_H))
        pygame.display.set_caption("SkyWatch")
        pygame.mouse.set_visible(bool(args.windowed))
        self.args = args

        def font(size, bold=False, cond=False):
            name = "DejaVuSans" + ("Condensed" if cond else "") + ("-Bold" if bold else "") + ".ttf"
            path = FONT_DIR + name
            return pygame.font.Font(path if os.path.exists(path) else None, size)

        self.f = {
            "xs": font(14), "s": font(17), "sb": font(17, True), "m": font(21), "mb": font(22, True),
            "lb": font(28, True), "xl": font(44, True), "xxl": font(60, True), "lc": font(20, True, True),
        }
        session = make_session()
        self.store = Store()
        self.lookups = Lookups(session, offline=args.demo)
        self.shipfeed = ShipFeed(session)
        self.shipfeed.start()
        self.weather = Weather(session)
        self.weather.start()
        self.follow = FollowWatcher(session)
        self.follow.start()
        self.asleep = False
        self.track = None
        self.track_dismissed = {}
        self.toast = None
        self.follow_page = 0
        self.follow_confirm = None
        self.alert_first, self.alert_dismissed = {}, set()
        self.place_group, self.place_page = 0, 0
        self.sys = {"networks": [], "status": "", "msg": "", "busy": False, "scanned": 0, "confirm": None,
                    "power": None}
        self.kb = None
        self.ship_range = SHIP_RANGE_MI
        self.ship_center = SHIP_CENTER
        self.ship_sel = None
        self.ship_page = 0
        if args.demo:
            DemoFeed(self.store, self.lookups).start()
        else:
            Feed(self.store, session).start()
            self.lookups.start()

        content_h = SCREEN_H - self.TOP_H - self.TAB_H
        self.radar_rect = pygame.Rect(0, self.TOP_H, 660, content_h)
        self.side_rect = pygame.Rect(660, self.TOP_H, SCREEN_W - 660, content_h)
        self.center = (self.radar_rect.centerx, self.radar_rect.centery)
        self.radius = content_h // 2 - 16
        self.session = session
        self.maps = {}
        self.move_mode = False

        self.view = args.view
        self.selected = None
        self.hits = []
        self.last_touch = time.time()
        self.last_cycle = time.time()
        self.last_tap = 0.0
        self.photo_cache = {}
        self._text_cache = {}

    @property
    def map(self):
        """Map layer for the current center + range (cached, so flipping back is instant)."""
        key = (round(CENTER["lat"], 4), round(CENTER["lon"], 4), RANGE_MI)
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.radar_rect, self.center, self.radius, MAP_TILES)
        return m

    @property
    def ship_map(self):
        key = ("ships", self.ship_center, self.ship_range)
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.radar_rect, self.center, self.radius, MAP_TILES,
                                          lat=self.ship_center[0], lon=self.ship_center[1],
                                          range_mi=self.ship_range)
        return m

    def go_to_sleep(self):
        if self.asleep:
            return
        self.asleep = True
        self.slept_at = time.time()
        SLEEPING.set()
        self.screen.fill((0, 0, 0))
        self.present()
        if self.fb:
            self.fb.blank(True)

    def wake(self):
        if not self.asleep:
            return
        if self.fb:
            self.fb.blank(False)
        with self.store.lock:                  # don't show hour-old planes while the first fetch runs
            self.store.planes = {}
            self.store.trails = {}
            self.store.last_ok = 0
        self.shipfeed.ships = {}
        if self.track:
            self.track["last"] = time.time()
        SLEEPING.clear()
        FEED_WAKE.set()
        self.asleep = False
        self.last_touch = self.last_tap = time.time()
        self.show_toast("Waking up - refreshing data" + ELL, 3)

    def cycle_sleep(self):
        i = SLEEP_STEPS.index(UI["sleep_min"]) if UI["sleep_min"] in SLEEP_STEPS else 0
        UI["sleep_min"] = SLEEP_STEPS[(i + 1) % len(SLEEP_STEPS)]
        save_settings()

    def present(self):
        if self.fb:
            self.fb.show(self.screen)
        else:
            if self.screen is not self.display:
                pygame.transform.smoothscale(self.screen, self.display.get_size(), self.display)
            pygame.display.flip()

    def toggle_sweep(self):
        UI["sweep"] = not UI["sweep"]
        save_settings()

    def toggle_wx(self, key):
        WX[key] = not WX[key]
        save_settings()

    def draw_wx(self, layer, rr):
        """Satellite under, radar over, labels back on top of the satellite. Call with clip set to rr."""
        scr = self.screen
        waiting = []
        if WX["sat"]:
            sat = self.weather.get("sat", layer)
            if sat:
                scr.blit(sat, rr.topleft)
                lab = self.weather.get("labels", layer)
                if lab:
                    scr.blit(lab, rr.topleft)
            else:
                waiting.append("satellite")
        if WX["radar"]:
            rad = self.weather.get("radar", layer)
            if rad:
                scr.blit(rad, rr.topleft)
            else:
                waiting.append("radar")
        if waiting:
            self.text("Loading " + " + ".join(waiting) + ELL, "s", ACCENT, (rr.centerx, rr.bottom - 40), "center")

    def credit(self):
        parts = [MAP_CREDIT] + [WX_CREDIT[k] for k in ("radar", "sat") if WX[k]]
        return "   ".join(parts) if len(parts) == 1 else "Map: Esri   " + "   ".join(parts[1:])

    def step_range(self, d):
        if self.view == "ships":
            i = SHIP_RANGE_STEPS.index(self.ship_range) if self.ship_range in SHIP_RANGE_STEPS else 0
            self.ship_range = SHIP_RANGE_STEPS[max(0, min(len(SHIP_RANGE_STEPS) - 1, i + d))]
            return
        i = RANGE_STEPS.index(RANGE_MI) if RANGE_MI in RANGE_STEPS else \
            min(range(len(RANGE_STEPS)), key=lambda k: abs(RANGE_STEPS[k] - RANGE_MI))
        j = max(0, min(len(RANGE_STEPS) - 1, i + d))
        if RANGE_STEPS[j] != RANGE_MI:
            set_range(RANGE_STEPS[j])

    def go_place(self, name, lat, lon):
        if self.track:
            self.stop_track(manual=True, quiet=True)
        set_center(lat, lon, name)
        self.selected = None
        self.move_mode = False
        self.view = "radar"

    def recenter_at(self, pos):
        if self.track:
            self.stop_track(manual=True, quiet=True)
        lat, lon = self.map.unproject(*pos)
        set_center(lat, lon, f"{lat:.3f}, {lon:.3f}")
        self.selected = None

    # ---------------------------------------------------------- drawing helpers
    def text(self, s, font, color, pos, anchor="topleft", maxw=None):
        f = self.f[font]
        s = str(s)
        if maxw and f.size(s)[0] > maxw:
            while s and f.size(s + ELL)[0] > maxw:
                s = s[:-1]
            s += ELL
        key = (s, font, tuple(color))
        surf = self._text_cache.get(key)
        if surf is None:                         # rendering text is the slowest part of a frame on a Pi 3
            if len(self._text_cache) > 1500:
                self._text_cache.clear()
            surf = self._text_cache[key] = f.render(s, True, color)
        r = surf.get_rect(**{anchor: pos})
        self.screen.blit(surf, r)
        return r

    def hit(self, rect, fn):
        self.hits.append((pygame.Rect(rect), fn))

    def select(self, p, go_detail=True):
        self.selected = p["hex"]
        if go_detail:
            self.view = "detail"

    def route_of(self, p):
        return self.lookups.routes.get(p["callsign"]) if p["callsign"] else None

    def route_codes(self, p):
        r = self.route_of(p)
        if r and r.get("orig") and r.get("dest") and route_plausible(p, r):
            return f"{r['orig']['code']} {ARROW} {r['dest']['code']}"
        return ""

    def type_of(self, p):
        info = self.lookups.aircraft.get(p["hex"])
        return (info or {}).get("type") or p["desc"] or p["type"] or "Unknown type"

    # ---------------------------------------------------------- frame
    def draw(self, planes, trails, source, last_ok, error):
        self.hits = []
        scr = self.screen
        scr.fill(BG)
        now = time.time()

        for p in planes:
            if (p["emerg"] or p["mil"]) and p["hex"] not in self.alert_first:
                self.alert_first[p["hex"]] = now
        alerts = [p for p in planes if p["emerg"] and p["hex"] not in self.alert_dismissed] + \
                 [p for p in planes if p["mil"] and not p["emerg"] and p["hex"] not in self.alert_dismissed
                  and now - self.alert_first[p["hex"]] < MIL_BANNER_SECONDS]
        content = pygame.Rect(0, self.TOP_H, SCREEN_W, SCREEN_H - self.TOP_H - self.TAB_H)
        if self.view != "radar":
            self.move_mode = False
        track_banner = self.track and self.view in ("radar", "list", "detail")
        if (alerts or track_banner) and self.view not in ("radar", "places", "ships", "system", "keyboard",
                                                          "follow"):
            content.y += self.BANNER_H
            content.h -= self.BANNER_H

        if self.view == "radar":
            self.draw_radar(planes, trails, error, last_ok)
        elif self.view == "list":
            self.draw_list(planes, content)
        elif self.view == "places":
            self.draw_places(content)
        elif self.view == "ships":
            self.draw_ships()
        elif self.view == "system":
            self.draw_system(content)
        elif self.view == "keyboard":
            self.draw_keyboard(content)
        elif self.view == "follow":
            self.draw_follow(content)
        else:
            self.draw_detail(planes, content)

        if self.move_mode:
            self.draw_move_banner()
        elif track_banner:
            self.draw_track_banner(planes, self.radar_rect.w if self.view == "radar" else SCREEN_W)
        elif alerts and self.view not in ("places", "ships", "system", "keyboard", "follow"):
            self.draw_banner(alerts, now)
        self.draw_top(planes, source, last_ok, error, now)
        self.draw_tabs()
        self.draw_toast()
        if self.sys["power"]:
            self.screen.fill((0, 0, 0))
            self.text(self.sys["power"], "lb", TEXT, (SCREEN_W // 2, SCREEN_H // 2 - 20), "center")
            self.text("Wait for the Pi's green light to stop blinking before unplugging", "s", DIM,
                      (SCREEN_W // 2, SCREEN_H // 2 + 24), "center")

    def draw_top(self, planes, source, last_ok, error, now):
        r = pygame.Rect(0, 0, SCREEN_W, self.TOP_H)
        pygame.draw.rect(self.screen, PANEL, r)
        pygame.draw.line(self.screen, PANEL2, r.bottomleft, r.bottomright)
        scr = self.screen
        x = self.text("SKYWATCH", "mb", ACCENT, (14, 22), "midleft").right
        # location chip -> places screen
        name = CENTER["name"]
        tw = min(self.f["s"].size(name)[0], 120)
        chip = pygame.Rect(x + 10, 6, tw + 40, 32)
        active = self.view == "places"
        pygame.draw.rect(scr, (0, 70, 95) if active else PANEL2, chip, border_radius=8)
        pygame.draw.rect(scr, ACCENT if active else GRID, chip, 1, border_radius=8)
        self.text(name, "s", TEXT, (chip.x + 10, chip.centery + 1), "midleft", maxw=120)
        ax, ay = chip.right - 15, chip.centery
        pygame.draw.polygon(scr, ACCENT, [(ax - 6, ay - 3), (ax + 6, ay - 3), (ax, ay + 4)])
        self.hit(chip.inflate(0, 8), lambda: setattr(self, "view", "places"))

        # weather checkboxes
        bx = chip.right + 16
        for key, label in (("radar", "Radar"), ("sat", "Sat")):
            box = pygame.Rect(bx, 12, 20, 20)
            on = WX[key]
            pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, box, border_radius=4)
            pygame.draw.rect(scr, ACCENT if on else GRID, box, 2, border_radius=4)
            if on:
                pygame.draw.lines(scr, (255, 255, 255), False,
                                  [(box.x + 4, box.y + 10), (box.x + 8, box.y + 15), (box.x + 16, box.y + 5)], 3)
            lr = self.text(label, "s", TEXT if on else DIM, (box.right + 6, box.centery + 1), "midleft")
            self.hit(pygame.Rect(box.x - 6, 2, lr.right - box.x + 12, 40), lambda k=key: self.toggle_wx(k))
            bx = lr.right + 14

        if self.view == "ships":
            steps, cur = SHIP_RANGE_STEPS, self.ship_range
        else:
            steps, cur = RANGE_STEPS, RANGE_MI

        # range - / +
        i = steps.index(cur) if cur in steps else -1
        for d, bx in ((-1, 548), (1, 688)):
            b = pygame.Rect(bx, 5, 44, 34)
            can = (i > 0) if d < 0 else (i < len(steps) - 1)
            pygame.draw.rect(scr, PANEL2, b, border_radius=8)
            pygame.draw.rect(scr, GRID, b, 1, border_radius=8)
            col = ACCENT if can else (60, 70, 85)
            pygame.draw.line(scr, col, (b.centerx - 9, b.centery), (b.centerx + 9, b.centery), 4)
            if d > 0:
                pygame.draw.line(scr, col, (b.centerx, b.centery - 9), (b.centerx, b.centery + 9), 4)
            self.hit(b.inflate(10, 10), lambda d=d: self.step_range(d))
        self.text(f"{cur} mi", "mb", TEXT, (640, 22), "center")
        g = pygame.Rect(SCREEN_W - 46, 5, 40, 34)
        gactive = self.view in ("system", "keyboard")
        pygame.draw.rect(scr, (0, 70, 95) if gactive else PANEL2, g, border_radius=8)
        gc = ACCENT
        for k in range(8):                       # gear teeth
            a = k * math.pi / 4
            pygame.draw.line(scr, gc, (g.centerx + 7 * math.cos(a), g.centery + 7 * math.sin(a)),
                             (g.centerx + 12 * math.cos(a), g.centery + 12 * math.sin(a)), 4)
        pygame.draw.circle(scr, gc, g.center, 8, 3)
        self.hit(g.inflate(10, 8), self.open_system)
        clock = time.strftime("%I:%M %p").lstrip("0")
        cr = self.text(clock, "mb", TEXT, (g.left - 10, 22), "midright")
        age = now - last_ok if last_ok else None
        ok = age is not None and age < max(30, POLL_SECONDS * 4)
        status = f"{source} {age:.0f}s" if age is not None else (error or "connecting" + ELL)
        if not ok and error:
            status = error
        sr = self.text(status, "xs", DIM, (cr.left - 16, 23), "midright", maxw=95)
        pygame.draw.circle(self.screen, GOOD if ok else BAD, (sr.left - 10, 22), 5)

    def draw_tabs(self):
        y = SCREEN_H - self.TAB_H
        pygame.draw.rect(self.screen, PANEL, (0, y, SCREEN_W, self.TAB_H))
        w = SCREEN_W // len(VIEWS)
        for i, v in enumerate(VIEWS):
            r = pygame.Rect(i * w + 6, y + 8, w - 12, self.TAB_H - 14)
            active = v == self.view
            pygame.draw.rect(self.screen, (0, 70, 95) if active else PANEL2, r, border_radius=10)
            if active:
                pygame.draw.rect(self.screen, ACCENT, r, 2, border_radius=10)
            self.text(v.upper(), "mb", TEXT if active else DIM, r.center, "center")
            self.hit(r, lambda v=v: setattr(self, "view", v))

    def draw_banner(self, alerts, now):
        a = alerts[int(now / 3) % len(alerts)]
        r = pygame.Rect(0, self.TOP_H, SCREEN_W if self.view != "radar" else self.radar_rect.w, self.BANNER_H)
        where = f"{a['dist']:.0f} mi {cardinal(a['brg'])}  {fmt_alt(a)}"
        if a["emerg"]:
            flash = int(now * 2) % 2 == 0
            pygame.draw.rect(self.screen, EMERG if flash else (120, 10, 10), r)
            msg = f"!! {a['emerg']}  SQUAWK {a['squawk']}   {label_of(a)}   {where}"
            self.text(msg, "mb", (255, 255, 255), (r.x + 14, r.centery), "midleft", maxw=r.w - 70)
        else:
            pygame.draw.rect(self.screen, MIL, r)
            msg = f"MILITARY   {label_of(a)}  {a['type'] or ''}   {where}"
            self.text(msg, "mb", (20, 14, 0), (r.x + 14, r.centery), "midleft", maxw=r.w - 70)
        if len(alerts) > 1:
            self.text(f"+{len(alerts) - 1}", "sb", (255, 255, 255), (r.right - 10, r.centery), "midright")
        def open_alert():
            self.alert_dismissed.add(a["hex"])
            self.select(a)
        self.hit(r, open_alert)

    # ---------------------------------------------------------- radar view
    def draw_radar(self, planes, trails, error, last_ok):
        scr = self.screen
        rr = self.radar_rect
        cx, cy = self.center
        scr.set_clip(rr)
        if self.map.surface:
            scr.blit(self.map.surface, rr.topleft)
        self.draw_wx(self.map, rr)
        step = next((st for st in (1, 2, 5, 10, 15, 20, 25, 50, 100) if RANGE_MI / st <= 5), 100)
        rings = list(range(step, int(RANGE_MI) + 1, step))
        if not rings or rings[-1] < RANGE_MI:
            rings.append(RANGE_MI)
        for v in rings:
            rad = self.radius * v / RANGE_MI
            pygame.draw.circle(scr, GRID, (cx, cy), int(rad), 1)
            self.text(f"{v:g} mi", "xs", GRID, (cx + 4, cy - rad + 2))
        pygame.draw.line(scr, (30, 48, 64), (cx - self.radius, cy), (cx + self.radius, cy))
        pygame.draw.line(scr, (30, 48, 64), (cx, cy - self.radius), (cx, cy + self.radius))
        self.text("N", "sb", GRID, (cx, cy - self.radius - 2), "midbottom")
        if UI["sweep"]:
            self.draw_sweep(cx, cy)

        sel = self.selected
        for p in reversed(planes):            # closest drawn last = on top
            col = alt_color(p)
            tr = trails.get(p["hex"], [])
            if len(tr) > 1:
                pts = [self.map.project(la, lo) for la, lo in tr]
                dark = (col.r // 2, col.g // 2, col.b // 2)
                pygame.draw.lines(scr, dark, False, pts, 2)
            x, y = self.map.project(p["lat"], p["lon"])
            th = math.radians(p["track"] or 0)
            c, s = math.cos(th), math.sin(th)
            k = 1.5 if p["alt"] and p["alt"] > 12000 else 1.25
            poly = [(x + (px * c - py * s) * k, y + (px * s + py * c) * k) for px, py in PLANE_SHAPE]
            fill = EMERG if p["emerg"] else (MIL if p["mil"] else col)
            pygame.draw.polygon(scr, fill, poly)
            pygame.draw.polygon(scr, (0, 0, 0), poly, 1)
            if p["hex"] == sel:
                pygame.draw.circle(scr, (255, 255, 255), (int(x), int(y)), 22, 2)
            lb = self.text(label_of(p), "xs", GOLD if self.followed(p) else TEXT, (x + 17, y - 15))
            if self.followed(p):
                self.text(STAR, "xs", GOLD, (lb.right + 3, lb.y))
            self.text(fmt_alt(p, short=True), "xs", alt_text_color(p), (x + 17, y + 1))
            if not self.move_mode:
                self.hit((x - 24, y - 24, 48, 48), lambda p=p: self.select(p))
        if self.move_mode:
            self.hit(rr, None)      # placeholder; real handler needs the tap position

        pygame.draw.circle(scr, HOME, (cx, cy), 5)
        pygame.draw.circle(scr, HOME, (cx, cy), 10, 1)
        if not planes:
            msg = "Clear skies" if last_ok else ("No data - " + error if error else "Connecting" + ELL)
            self.text(msg, "m", DIM, (cx, cy + 40), "center")
        if self.map.surface:
            self.text(self.credit(), "xs", (110, 120, 135), (rr.right - 6, rr.bottom - 4), "bottomright")
        scr.set_clip(None)

        # side panel: nearest aircraft
        sr = self.side_rect
        pygame.draw.rect(scr, PANEL, sr)
        pygame.draw.line(scr, PANEL2, sr.topleft, sr.bottomleft, 2)
        self.text("NEAREST", "sb", DIM, (sr.x + 16, sr.y + 12))
        self.text(f"{len(planes)} aircraft", "s", DIM, (sr.right - 14, sr.y + 12), "topright")
        row_h = 68
        y = sr.y + 40
        for p in planes[: (sr.h - 44) // row_h]:
            r = pygame.Rect(sr.x + 8, y, sr.w - 16, row_h - 6)
            bg = (70, 14, 14) if p["emerg"] else ((60, 44, 6) if p["mil"] else PANEL2)
            pygame.draw.rect(scr, bg, r, border_radius=8)
            if p["hex"] == sel:
                pygame.draw.rect(scr, ACCENT, r, 2, border_radius=8)
            pygame.draw.rect(scr, alt_color(p), (r.x, r.y + 8, 5, r.h - 16), border_radius=2)
            name_col = EMERG if p["emerg"] else (MIL if p["mil"] else TEXT)
            self.text((STAR + " " if self.followed(p) else "") + label_of(p), "mb",
                      GOLD if self.followed(p) and not p["emerg"] else name_col, (r.x + 14, r.y + 6), maxw=150)
            self.text(self.route_codes(p), "sb", ACCENT, (r.right - 10, r.y + 8), "topright")
            info = f"{p['type'] or '?'}  {fmt_alt(p, True)}  {p['dist']:.1f} mi {cardinal(p['brg'])}"
            self.text(info, "s", DIM, (r.x + 14, r.y + 35), maxw=r.w - 24)
            self.hit(r, lambda p=p: self.select(p))
            y += row_h

    # ---------------------------------------------------------- list view
    def draw_list(self, planes, area):
        scr = self.screen
        cols = [("CALLSIGN", 22), ("TYPE", 190), ("ROUTE", 290), ("ALTITUDE", 500),
                ("SPEED", 660), ("DIST", 790), ("DIR", 905)]
        hy = area.y + 8
        for name, x in cols:
            self.text(name, "sb", DIM, (x, hy))
        pygame.draw.line(scr, PANEL2, (10, hy + 28), (SCREEN_W - 10, hy + 28), 2)
        row_h = 46
        y = hy + 34
        max_rows = (area.bottom - y) // row_h
        for i, p in enumerate(planes[:max_rows]):
            r = pygame.Rect(10, y, SCREEN_W - 20, row_h - 4)
            if p["emerg"]:
                pygame.draw.rect(scr, (90, 12, 12), r, border_radius=6)
            elif p["hex"] == self.selected:
                pygame.draw.rect(scr, (0, 55, 75), r, border_radius=6)
            elif i % 2 == 0:
                pygame.draw.rect(scr, PANEL, r, border_radius=6)
            col = alt_color(p)
            pygame.draw.rect(scr, col, (r.x + 2, r.y + 8, 5, r.h - 16), border_radius=2)
            name_col = EMERG if p["emerg"] else (MIL if p["mil"] else TEXT)
            cy = r.centery
            self.text((STAR + " " if self.followed(p) else "") + label_of(p), "mb",
                      GOLD if self.followed(p) and not p["emerg"] else name_col, (cols[0][1], cy), "midleft", maxw=160)
            self.text(p["type"] or "?", "m", TEXT, (cols[1][1], cy), "midleft", maxw=95)
            self.text(self.route_codes(p) or "-", "m", ACCENT, (cols[2][1], cy), "midleft", maxw=200)
            self.text(fmt_alt(p), "m", alt_text_color(p), (cols[3][1], cy), "midleft")
            self.text(fmt_speed(p), "m", TEXT, (cols[4][1], cy), "midleft")
            self.text(f"{p['dist']:.1f} mi", "m", TEXT, (cols[5][1], cy), "midleft")
            self.text(cardinal(p["brg"]), "m", TEXT, (cols[6][1], cy), "midleft")
            self.hit(r, lambda p=p: self.select(p))
            y += row_h
        if not planes:
            self.text("No aircraft in range", "lb", DIM, area.center, "center")
        elif len(planes) > max_rows:
            self.text(f"+{len(planes) - max_rows} more farther out", "s", DIM,
                      (SCREEN_W // 2, area.bottom - 4), "midbottom")

    def draw_sweep(self, cx, cy):
        """Fading wedge added (BLEND_RGB_ADD) on top of the map, so it glows instead of hiding it."""
        scr, R = self.screen, self.radius
        lead = (time.time() * SWEEP_DEG_PER_SEC) % 360
        span, n = 55.0, 28
        angs = [math.radians(lead - span + span * i / n) for i in range(n + 1)]
        pts = [(cx + R * math.sin(a), cy - R * math.cos(a)) for a in angs]
        xs, ys = [cx] + [p[0] for p in pts], [cy] + [p[1] for p in pts]
        box = pygame.Rect(int(min(xs)) - 2, int(min(ys)) - 2, int(max(xs) - min(xs)) + 5, int(max(ys) - min(ys)) + 5)
        if getattr(self, "_sweep_buf", None) is None:
            self._sweep_buf = pygame.Surface((2 * R + 8, 2 * R + 8))
        buf = self._sweep_buf
        buf.fill((0, 0, 0), pygame.Rect(0, 0, box.w, box.h))
        ox, oy = cx - box.x, cy - box.y
        for i in range(n):                      # tail (dim) -> leading edge (bright)
            f = ((i + 1) / n) ** 2
            col = (0, int(70 * f), int(55 * f))
            p0, p1 = pts[i], pts[i + 1]
            pygame.draw.polygon(buf, col, [(ox, oy), (p0[0] - box.x, p0[1] - box.y), (p1[0] - box.x, p1[1] - box.y)])
        scr.blit(buf, box.topleft, pygame.Rect(0, 0, box.w, box.h), special_flags=pygame.BLEND_RGB_ADD)
        le = pts[-1]
        pygame.draw.aaline(scr, (60, 230, 190), (cx, cy), le)
        pygame.draw.aaline(scr, (30, 150, 120), (cx + 0.7, cy + 0.7), (le[0] + 0.7, le[1] + 0.7))

    # ---------------------------------------------------------- follow / tracking
    def followed(self, p):
        return is_followed_raw(p.get("reg"), p.get("hex"))

    def toggle_follow(self, p):
        reg = (p.get("reg") or (self.lookups.aircraft.get(p["hex"]) or {}).get("reg") or "").upper()
        if self.followed(p):
            FOLLOW["list"] = [e for e in FOLLOW["list"]
                              if not ((reg and (e.get("reg") or "").upper() == reg) or e.get("hex") == p["hex"])]
            self.show_toast(f"Stopped following {reg or p['hex'].upper()}")
        else:
            e = {"reg": reg, "hex": p["hex"]}
            FOLLOW["list"].append(e)
            self.follow.check_now(e)
            self.show_toast(f"Following {reg or p['hex'].upper()}. It'll be tracked whenever it's flying")
        save_settings()

    def add_follow(self, text):
        t = text.strip().replace(" ", "")
        if not t:
            return
        if re.fullmatch(r"[0-9A-Fa-f]{6}", t) and not t.upper().startswith("N"):
            e = {"reg": "", "hex": t.lower()}
        else:
            e = {"reg": t.upper(), "hex": ""}
        if follow_key(e) not in {follow_key(x) for x in FOLLOW["list"]}:
            FOLLOW["list"].append(e)
            save_settings()
            self.follow.check_now(e)
        self.show_toast(f"Following {follow_key(e)}")

    def remove_follow(self, key):
        c = self.follow_confirm
        if not c or c[0] != key or time.time() - c[1] > 4:
            self.follow_confirm = (key, time.time())
            return
        self.follow_confirm = None
        FOLLOW["list"] = [e for e in FOLLOW["list"] if follow_key(e) != key]
        if self.track and self.track["key"] == key:
            self.stop_track(manual=True)
        save_settings()

    def show_toast(self, text, secs=5):
        self.toast = (text, time.time() + secs)

    def start_track(self, key, ac):
        if not self.track:
            TRACK_SAVED.clear()
            TRACK_SAVED.update(CENTER)
        hx = (ac.get("hex") or "").lower()
        label = key
        self.track = {"key": key, "hex": hx, "label": label, "started": time.time(), "last": time.time()}
        CENTER.update(lat=ac["lat"], lon=ac["lon"], name=f"{STAR} {label}")
        FEED_WAKE.set()
        self.view = "radar"
        self.selected = hx
        self.move_mode = False
        self.show_toast(f"{label} is flying - tracking it")

    def stop_track(self, manual=False, reason="", quiet=False):
        t = self.track
        if not t:
            return
        if manual:      # don't yank the view to another plane that's already up; re-arm after they land
            now = time.time()
            self.track_dismissed[t["key"]] = now
            for k, st in self.follow.status.items():
                if st.get("airborne"):
                    self.track_dismissed[k] = now
        self.track = None
        if TRACK_SAVED:
            CENTER.update(TRACK_SAVED)
            TRACK_SAVED.clear()
        FEED_WAKE.set()
        self.selected = None
        if not quiet:
            self.show_toast(f"Stopped tracking {t['label']}" + (f" - {reason}" if reason else ""))

    def update_tracking(self, planes):
        now = time.time()
        st = self.follow.status
        for k in list(self.track_dismissed):      # re-arm once the plane has landed (or after 6 h)
            s = st.get(k)
            if (s and s["checked"] > self.track_dismissed[k] + 5 and not s["airborne"]) \
                    or now - self.track_dismissed[k] > 6 * 3600:
                del self.track_dismissed[k]
        if not self.track:
            if FOLLOW["auto"] and not self.move_mode:
                for e in FOLLOW["list"]:
                    k = follow_key(e)
                    s = st.get(k)
                    if s and s["airborne"] and s["ac"] and k not in self.track_dismissed:
                        self.start_track(k, s["ac"])
                        break
            return
        t = self.track
        p = next((q for q in planes if q["hex"] == t["hex"]), None)
        if p:
            t["last"] = now
            if p["dist"] > RANGE_MI * 0.35:                 # step the map along with the plane
                CENTER.update(lat=p["lat"], lon=p["lon"])
                FEED_WAKE.set()
        else:
            s = st.get(t["key"])
            if s and s["checked"] > t["started"] + 20 and not s["airborne"]:
                self.stop_track(reason="landed")
                return
            if s and s["airborne"] and s["ac"] and s["checked"] > t.get("moved", 0):
                CENTER.update(lat=s["ac"]["lat"], lon=s["ac"]["lon"])
                t["moved"] = s["checked"]
                t["last"] = max(t["last"], s["checked"])
                FEED_WAKE.set()
            if now - t["last"] > TRACK_LOST_MINUTES * 60:
                self.stop_track(reason="signal lost")
                return
        self.selected = t["hex"]

    def draw_track_banner(self, planes, width):
        t = self.track
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        pygame.draw.rect(self.screen, GOLD, r)
        p = next((q for q in planes if q["hex"] == t["hex"]), None)
        bits = [f"{STAR} {t['label']}"]
        if p:
            bits += [p["callsign"] if p["callsign"] != t["label"] else "", p["type"] or "", fmt_alt(p)]
            d = haversine_mi(HOME_LAT, HOME_LON, p["lat"], p["lon"])
            bits.append(f"{d:,.0f} mi away")
        else:
            bits.append("waiting for position" + ELL)
        stop = pygame.Rect(r.right - 120, r.y + 5, 110, r.h - 10)
        self.text("   ".join(b for b in bits if b), "mb", (30, 20, 0), (r.x + 14, r.centery), "midleft",
                  maxw=stop.x - r.x - 24)
        pygame.draw.rect(self.screen, (60, 40, 0), stop, border_radius=8)
        self.text("STOP", "mb", (255, 230, 160), stop.center, "center")
        self.hit(stop.inflate(10, 6), lambda: self.stop_track(manual=True))

    def draw_toast(self):
        if not self.toast or time.time() > self.toast[1]:
            self.toast = None
            return
        surf = self.f["sb"].render(self.toast[0], True, (255, 255, 255))
        r = surf.get_rect(midbottom=(SCREEN_W // 2, SCREEN_H - self.TAB_H - 14)).inflate(30, 16)
        pygame.draw.rect(self.screen, (20, 30, 45), r, border_radius=10)
        pygame.draw.rect(self.screen, GOLD, r, 2, border_radius=10)
        self.screen.blit(surf, surf.get_rect(center=r.center))

    def draw_follow(self, area):
        scr = self.screen
        st = self.follow.status
        self.text("FOLLOWING", "sb", DIM, (24, area.y + 14))
        self.text(f"{len(FOLLOW['list'])} aircraft, checked worldwide every {FOLLOW_POLL_SECONDS}s", "s", DIM,
                  (150, area.y + 15))
        cb = pygame.Rect(SCREEN_W - 360, area.y + 10, 24, 24)
        on = FOLLOW["auto"]
        pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, cb, border_radius=5)
        pygame.draw.rect(scr, ACCENT if on else GRID, cb, 2, border_radius=5)
        if on:
            pygame.draw.lines(scr, (255, 255, 255), False,
                              [(cb.x + 5, cb.y + 12), (cb.x + 10, cb.y + 17), (cb.x + 19, cb.y + 6)], 3)
        lr = self.text("Auto-track when airborne", "sb", TEXT if on else DIM, (cb.right + 8, cb.centery), "midleft")
        self.hit(pygame.Rect(cb.x - 6, cb.y - 8, lr.right - cb.x + 12, 40),
                 lambda: (FOLLOW.update(auto=not FOLLOW["auto"]), save_settings()))

        entries = FOLLOW["list"]
        row_h, y0 = 64, area.y + 46
        per = (area.h - 46 - 70) // row_h
        pages = max(1, (len(entries) + per - 1) // per)
        self.follow_page = min(self.follow_page, pages - 1)
        if not entries:
            self.text(f"Nothing followed yet. Tap {STAR_OPEN} FOLLOW on any plane's detail card,", "m", DIM,
                      (SCREEN_W // 2, area.y + 160), "center")
            self.text("or add a tail number below.", "m", DIM, (SCREEN_W // 2, area.y + 192), "center")
        y = y0
        for e in entries[self.follow_page * per:(self.follow_page + 1) * per]:
            k = follow_key(e)
            s = st.get(k)
            r = pygame.Rect(16, y, SCREEN_W - 32, row_h - 8)
            tracking = self.track and self.track["key"] == k
            pygame.draw.rect(scr, (60, 48, 10) if tracking else PANEL2, r, border_radius=10)
            self.text(STAR, "lb", GOLD, (r.x + 14, r.centery), "midleft")
            self.text(k, "mb", TEXT, (r.x + 50, r.y + 6))
            if s is None:
                info, col = "Checking" + ELL, DIM
            elif s["airborne"] and s["ac"]:
                a = s["ac"]
                d = haversine_mi(HOME_LAT, HOME_LON, a["lat"], a["lon"])
                b = cardinal(bearing_deg(HOME_LAT, HOME_LON, a["lat"], a["lon"]))
                alt = a.get("alt_baro")
                alt = f"{alt:,} ft" if isinstance(alt, (int, float)) else ""
                fl = (a.get("flight") or "").strip()
                info = "  ".join(x for x in ["In the air", fl if fl != k else "", a.get("t") or "", alt,
                                              f"{d:,.0f} mi {b} of home"] if x)
                col = GOOD
            else:
                la = s.get("last_air")
                info = "Not flying" + (f"   last seen airborne {fmt_age(time.time() - la)}" if la else "")
                col = DIM
            self.text(info, "s", col, (r.x + 50, r.y + 33), maxw=r.w - 330)
            bx = r.right - 10
            rm = pygame.Rect(bx - 120, r.y + 8, 120, r.h - 16)
            armed = self.follow_confirm and self.follow_confirm[0] == k and time.time() - self.follow_confirm[1] < 4
            pygame.draw.rect(scr, EMERG if armed else (70, 25, 25), rm, border_radius=8)
            self.text("CONFIRM" if armed else "REMOVE", "sb", (255, 220, 220), rm.center, "center")
            self.hit(rm, lambda k=k: self.remove_follow(k))
            if tracking:
                tb = pygame.Rect(rm.x - 130, rm.y, 120, rm.h)
                pygame.draw.rect(scr, (90, 70, 10), tb, border_radius=8)
                self.text("STOP", "sb", GOLD, tb.center, "center")
                self.hit(tb, lambda: self.stop_track(manual=True))
            elif s and s["airborne"] and s["ac"]:
                tb = pygame.Rect(rm.x - 130, rm.y, 120, rm.h)
                pygame.draw.rect(scr, (0, 90, 120), tb, border_radius=8)
                self.text("TRACK", "sb", TEXT, tb.center, "center")
                self.hit(tb, lambda k=k, a=s["ac"]: (self.stop_track(quiet=True), self.start_track(k, a)))
            y += row_h
        by = area.bottom - 60
        add = pygame.Rect(16, by, 380, 52)
        pygame.draw.rect(scr, (0, 90, 120), add, border_radius=10)
        pygame.draw.rect(scr, ACCENT, add, 2, border_radius=10)
        self.text("+ ADD TAIL NUMBER", "mb", TEXT, add.center, "center")
        self.hit(add, lambda: self.open_keyboard("Tail number (e.g. N942DZ) or 6-character ICAO hex",
                                                 self.add_follow, back="follow", shift=True))
        if pages > 1:
            for d, bx2, lbl in ((-1, 420, "PREV"), (1, 640, "NEXT")):
                b = pygame.Rect(bx2, by, 110, 52)
                ok = 0 <= self.follow_page + d < pages
                pygame.draw.rect(scr, PANEL2, b, border_radius=10)
                self.text(lbl, "sb", ACCENT if ok else (60, 70, 85), b.center, "center")
                if ok:
                    self.hit(b, lambda d=d: setattr(self, "follow_page", self.follow_page + d))
            self.text(f"{self.follow_page + 1} / {pages}", "s", DIM, (585, by + 26), "center")

    # ---------------------------------------------------------- ships view
    def draw_ships(self):
        scr = self.screen
        rr = self.radar_rect
        m = self.ship_map
        ships = self.shipfeed.snapshot()
        scr.set_clip(rr)
        if m.surface:
            scr.blit(m.surface, rr.topleft)
        self.draw_wx(m, rr)
        self.hit(rr, "ship-recenter")     # empty map tap; ship taps registered below win
        sel = self.ship_sel
        for q in sorted(ships, key=lambda q: (not q["stale"], q["mmsi"] == sel)):   # live + selected on top
            if q["stale"] and not SHIP_MAP_SHOW_STALE and q["mmsi"] != sel:
                continue                    # a ghost you tapped in the list still shows where it was last heard
            x, y = m.project(q["lat"], q["lon"])
            if not rr.inflate(40, 40).collidepoint(x, y):
                continue
            col = q["color"] if not q["stale"] else (85, 92, 104)
            hdg = q.get("heading")
            hdg = q.get("cog") if hdg is None or hdg >= 360 else hdg
            if hdg is None or (not q["moving"] and q.get("heading") in (None, 511)):
                pygame.draw.circle(scr, col, (int(x), int(y)), 5)
                pygame.draw.circle(scr, (0, 0, 0), (int(x), int(y)), 5, 1)
            else:
                th = math.radians(hdg)
                c, s_ = math.cos(th), math.sin(th)
                k = 1.4 if (q.get("length") or 0) > 120 else 1.0
                hull = [(0, -11), (5, -3), (5, 9), (-5, 9), (-5, -3)]
                poly = [(x + (px * c - py * s_) * k, y + (px * s_ + py * c) * k) for px, py in hull]
                pygame.draw.polygon(scr, col, poly)
                pygame.draw.polygon(scr, (0, 0, 0), poly, 1)
            if q["mmsi"] == sel:
                pygame.draw.circle(scr, (255, 255, 255), (int(x), int(y)), 18, 2)
            if q["moving"] or q["mmsi"] == sel:
                self.text(q["name"] or q["mmsi"], "xs", TEXT if not q["stale"] else DIM, (x + 13, y - 8))
            self.hit((x - 20, y - 20, 40, 40), lambda q=q: self._pick_ship(q))
        if m.surface:
            self.text(self.credit(), "xs", (110, 120, 135), (rr.right - 6, rr.bottom - 4), "bottomright")
        src = "your receiver" if SHIP_SOURCE == "aiscatcher" else "Open Waters AIS"
        self.text(f"Ships: {src}  -  tap map to recenter", "xs", (110, 120, 135), (rr.x + 8, rr.y + 6))
        if not ships:
            msg = self.shipfeed.error or ("Loading ships" + ELL if not self.shipfeed.last_ok else "No ships reported")
            self.text(msg, "m", DIM, rr.center, "center")
        scr.set_clip(None)

        sr = self.side_rect
        pygame.draw.rect(scr, PANEL, sr)
        pygame.draw.line(scr, PANEL2, sr.topleft, sr.bottomleft, 2)
        chosen = next((q for q in ships if q["mmsi"] == sel), None)
        if chosen:
            self.draw_ship_detail(chosen, sr)
        else:
            self.draw_ship_list(ships, sr)

    def _pick_ship(self, q):
        self.ship_sel = None if self.ship_sel == q["mmsi"] else q["mmsi"]

    def ship_status(self, q):
        if q["moving"]:
            st = f"{q['dir']} {q['sog']:.0f} kn" if q["dir"] else f"Underway {q['sog']:.0f} kn"
        else:
            st = NAV_STATUS.get(q.get("status"), "Stopped")
            if st in ("Underway", "Sailing"):
                st = "Stopped"
        return st

    def draw_ship_list(self, ships, sr):
        scr = self.screen
        live = sum(1 for q in ships if not q["stale"])
        self.text("SHIPS", "sb", DIM, (sr.x + 16, sr.y + 12))
        self.text(f"{live} live  {len(ships) - live} stale", "s", DIM, (sr.right - 14, sr.y + 12), "topright")
        row_h, top = 62, sr.y + 40
        per = (sr.h - 40 - 50) // row_h
        pages = max(1, (len(ships) + per - 1) // per)
        self.ship_page = min(self.ship_page, pages - 1)
        y = top
        for q in ships[self.ship_page * per:(self.ship_page + 1) * per]:
            r = pygame.Rect(sr.x + 8, y, sr.w - 16, row_h - 6)
            pygame.draw.rect(scr, PANEL2, r, border_radius=8)
            pygame.draw.rect(scr, q["color"] if not q["stale"] else (70, 76, 88), (r.x, r.y + 8, 5, r.h - 16),
                             border_radius=2)
            ncol = TEXT if not q["stale"] else DIM
            self.text(q["name"] or str(q["mmsi"]), "sb", ncol, (r.x + 14, r.y + 6), maxw=r.w - 100)
            self.text(fmt_age(q["age"]), "xs", GOOD if not q["stale"] else DIM, (r.right - 10, r.y + 8), "topright")
            info = f"{q['kind']}  {self.ship_status(q)}"
            dest = clean_destination(q.get("dest"))
            if dest:
                info += f"  {ARROW} {dest}"
            self.text(info, "xs", DIM, (r.x + 14, r.y + 31), maxw=r.w - 24)
            self.hit(r, lambda q=q: self._pick_ship(q))
            y += row_h
        if pages > 1:
            by = sr.bottom - 46
            for d, bx, lbl in ((-1, sr.x + 12, "PREV"), (1, sr.right - 112, "NEXT")):
                b = pygame.Rect(bx, by, 100, 38)
                ok = 0 <= self.ship_page + d < pages
                pygame.draw.rect(scr, PANEL2, b, border_radius=8)
                self.text(lbl, "sb", ACCENT if ok else (60, 70, 85), b.center, "center")
                if ok:
                    self.hit(b, lambda d=d: setattr(self, "ship_page", self.ship_page + d))
            self.text(f"{self.ship_page + 1} / {pages}", "s", DIM, (sr.centerx, by + 19), "center")

    def draw_ship_detail(self, q, sr):
        x, y, w = sr.x + 16, sr.y + 12, sr.w - 32
        self.text("SHIP" + ("  (stale)" if q["stale"] else ""), "sb", DIM, (x, y))
        back = pygame.Rect(sr.right - 92, sr.y + 6, 80, 32)
        pygame.draw.rect(self.screen, PANEL2, back, border_radius=8)
        self.text("BACK", "sb", ACCENT, back.center, "center")
        self.hit(back, lambda: setattr(self, "ship_sel", None))
        y += 34
        r = self.text(q["name"] or str(q["mmsi"]), "lb", TEXT if not q["stale"] else DIM, (x, y), maxw=w)
        y = r.bottom + 2
        flag = FLAGS.get(q.get("flag") or "", q.get("flag") or "")
        self.text(f"{q['kind']}" + (f"  -  {flag}" if flag else ""), "s", q["color"], (x, y), maxw=w)
        y += 30
        size = f"{q['length']} x {q['beam']} m" if q.get("length") and q.get("beam") else "-"
        eta = q.get("eta") or ""
        try:
            eta = time.strftime("%b %d %H:%M", time.strptime(eta, "%m-%d %H:%M")) + " UTC" if eta else "-"
        except ValueError:
            pass
        rows = [
            ("STATUS", self.ship_status(q)),
            ("DESTINATION", clean_destination(q.get("dest")) or "-"),
            ("ETA (ship-reported)", eta or "-"),
            ("SIZE / DRAUGHT", size + (f"  /  {q['draught']} m" if q.get("draught") else "")),
            ("COURSE / SPEED", (f"{q['cog']:.0f}{DEG}" if q.get("cog") is not None else "-") +
             (f"  /  {q['sog']:.1f} kn" if q.get("sog") is not None else "")),
            ("MMSI / IMO", f"{q['mmsi']}" + (f"  /  {q['imo']}" if q.get("imo") else "")),
            ("LAST HEARD", f"{fmt_age(q['age'])}  via {q.get('source')}"),
        ]
        for k, v in rows:
            self.text(k, "xs", DIM, (x, y))
            self.text(v, "sb", TEXT, (x, y + 16), maxw=w)
            y += 44

    # ---------------------------------------------------------- places / location view
    def draw_places(self, area):
        scr = self.screen
        self.text("LOCATION", "sb", DIM, (24, area.y + 12))
        self.text(f"Centered on {CENTER['name']}   ({CENTER['lat']:.4f}, {CENTER['lon']:.4f})",
                  "s", TEXT, (130, area.y + 12), maxw=860)
        groups = [("LOCAL", [(HOME_NAME, HOME_LAT, HOME_LON)] + list(PLACES)),
                  ("US AIRPORTS", US_AIRPORTS), ("WORLD AIRPORTS", WORLD_AIRPORTS)]
        for gi, (gname, _) in enumerate(groups):
            r = pygame.Rect(24 + gi * 250, area.y + 42, 238, 44)
            on = gi == self.place_group
            pygame.draw.rect(scr, (0, 70, 95) if on else PANEL, r, border_radius=10)
            pygame.draw.rect(scr, ACCENT if on else GRID, r, 2 if on else 1, border_radius=10)
            self.text(gname, "sb", TEXT if on else DIM, r.center, "center")
            self.hit(r, lambda gi=gi: (setattr(self, "place_group", gi), setattr(self, "place_page", 0)))
        places = groups[self.place_group][1]
        cols, rows_, bw, bh, gap = 3, 4, 318, 54, 10
        per = cols * rows_
        pages = max(1, (len(places) + per - 1) // per)
        self.place_page = min(self.place_page, pages - 1)
        x0, y0 = 24, area.y + 100
        for k, (name, lat, lon) in enumerate(places[self.place_page * per:(self.place_page + 1) * per]):
            r = pygame.Rect(x0 + (k % cols) * (bw + gap), y0 + (k // cols) * (bh + gap), bw, bh)
            here = abs(lat - CENTER["lat"]) < 1e-4 and abs(lon - CENTER["lon"]) < 1e-4
            pygame.draw.rect(scr, (0, 70, 95) if here else PANEL2, r, border_radius=10)
            pygame.draw.rect(scr, ACCENT if here else GRID, r, 2 if here else 1, border_radius=10)
            self.text(name, "mb", HOME if name == HOME_NAME else TEXT, r.center, "center", maxw=bw - 20)
            self.hit(r, lambda n=name, la=lat, lo=lon: self.go_place(n.split("  ")[-1] if "  " in n else n, la, lo))
        by = area.bottom - 62
        mv = pygame.Rect(24, by, 410, 54)
        pygame.draw.rect(scr, (0, 90, 120), mv, border_radius=10)
        pygame.draw.rect(scr, ACCENT, mv, 2, border_radius=10)
        self.text("TAP THE MAP TO MOVE", "mb", TEXT, mv.center, "center")
        self.hit(mv, self.start_move)
        for d, bx, lbl in ((-1, 450, "PREV"), (1, 690, "NEXT")):
            b = pygame.Rect(bx, by, 110, 54)
            ok = 0 <= self.place_page + d < pages
            pygame.draw.rect(scr, PANEL2, b, border_radius=10)
            self.text(lbl, "sb", ACCENT if ok else (60, 70, 85), b.center, "center")
            if ok:
                self.hit(b, lambda d=d: setattr(self, "place_page", self.place_page + d))
        self.text(f"{self.place_page + 1} / {pages}", "s", DIM, (625, by + 27), "center")
        bk = pygame.Rect(816, by, 184, 54)
        pygame.draw.rect(scr, PANEL2, bk, border_radius=10)
        self.text("BACK", "mb", DIM, bk.center, "center")
        self.hit(bk, lambda: setattr(self, "view", "radar"))

    # ---------------------------------------------------------- system screen: wifi + power
    def open_system(self):
        self.view = "system"
        if time.time() - self.sys["scanned"] > 30 and not self.sys["busy"]:
            self.wifi_scan()

    def _bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def wifi_scan(self):
        def work():
            self.sys["busy"] = True
            self.sys["msg"] = "Scanning" + ELL
            r = nmcli(["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes"], 30)
            nets = {}
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    f = nm_split(line)
                    if len(f) < 4 or not f[1]:
                        continue
                    inuse, ssid, sig, sec = f[0] == "*", f[1], int(f[2] or 0), f[3]
                    old = nets.get(ssid)
                    if not old or sig > old["signal"] or inuse:
                        nets[ssid] = {"ssid": ssid, "signal": sig, "secure": sec not in ("", "--"),
                                      "inuse": inuse or (old or {}).get("inuse", False)}
                self.sys["networks"] = sorted(nets.values(), key=lambda n: (not n["inuse"], -n["signal"]))
                self.sys["msg"] = f"Found {len(nets)} networks"
            else:
                self.sys["msg"] = "Scan failed: " + (r.stderr.strip().splitlines() or ["?"])[-1][:80]
            self.sys["status"] = wifi_status()
            self.sys["scanned"] = time.time()
            self.sys["busy"] = False
        self._bg(work)

    def wifi_pick(self, net):
        if net is None:                              # hidden network
            self.open_keyboard("Network name (SSID)", lambda ssid: self.open_keyboard(
                f"Password for {ssid} (leave empty if open)", lambda pw: self.wifi_connect(ssid, pw, True)))
        elif net["secure"]:
            self.open_keyboard(f"Password for {net['ssid']}", lambda pw: self.wifi_connect(net["ssid"], pw))
        else:
            self.wifi_connect(net["ssid"], "")

    def wifi_connect(self, ssid, pw, hidden=False):
        self.view = "system"

        def work():
            self.sys["busy"] = True
            self.sys["msg"] = f"Connecting to {ssid}" + ELL
            args = ["dev", "wifi", "connect", ssid] + (["password", pw] if pw else []) + \
                   (["hidden", "yes"] if hidden else [])
            r = nmcli(args, 60)
            if r.returncode == 0:
                self.sys["msg"] = f"Connected to {ssid}"
            else:
                err = (r.stderr or r.stdout).strip().splitlines() or ["unknown error"]
                self.sys["msg"] = "Failed: " + err[-1].replace("Error: ", "")[:90]
            time.sleep(2)
            self.sys["status"] = wifi_status()
            self.sys["busy"] = False
        self._bg(work)

    def power(self, action):
        c = self.sys["confirm"]
        if not c or c[0] != action or time.time() - c[1] > 4:
            self.sys["confirm"] = (action, time.time())       # first tap arms, second tap within 4 s fires
            return
        self.sys["confirm"] = None
        if action == "restart":
            os._exit(0)                                       # systemd restarts the app
        self.sys["power"] = "Shutting down" + ELL if action == "poweroff" else "Rebooting" + ELL

        def work():
            time.sleep(1.5)
            r = run(["sudo", "-n", "/usr/bin/systemctl", action], 20)
            if r.returncode != 0:
                self.sys["power"] = None
                self.sys["msg"] = f"{action} failed: " + (r.stderr.strip().splitlines() or ["?"])[-1][:80]
        self._bg(work)

    def draw_system(self, area):
        scr = self.screen
        sy = self.sys
        lx, lw = 24, 600
        self.text("WIFI", "sb", DIM, (lx, area.y + 12))
        self.text(sy["status"] or "Checking" + ELL, "s", TEXT, (lx + 60, area.y + 12), maxw=lw - 170)
        sc = pygame.Rect(lx + lw - 100, area.y + 4, 100, 36)
        pygame.draw.rect(scr, PANEL2, sc, border_radius=8)
        self.text("SCAN", "sb", ACCENT if not sy["busy"] else (60, 70, 85), sc.center, "center")
        if not sy["busy"]:
            self.hit(sc, self.wifi_scan)
        y = area.y + 48
        rows = list(sy["networks"][:6]) + [None]
        for net in rows:
            r = pygame.Rect(lx, y, lw, 50)
            pygame.draw.rect(scr, (0, 55, 75) if net and net["inuse"] else PANEL2, r, border_radius=8)
            if net:
                self.text(net["ssid"], "mb", TEXT, (r.x + 14, r.centery), "midleft", maxw=lw - 200)
                bars = 1 + min(3, net["signal"] // 25)
                for b in range(4):
                    h = 6 + b * 5
                    pygame.draw.rect(scr, ACCENT if b < bars else (60, 70, 85),
                                     (r.right - 150 + b * 9, r.centery + 10 - h, 6, h))
                tag = "connected" if net["inuse"] else ("locked" if net["secure"] else "open")
                self.text(tag, "xs", GOOD if net["inuse"] else DIM, (r.right - 14, r.centery), "midright")
            else:
                self.text("Other network (hidden SSID)" + ELL, "m", DIM, (r.x + 14, r.centery), "midleft")
            if not sy["busy"]:
                self.hit(r, lambda n=net: self.wifi_pick(n))
            y += 56
        self.text(sy["msg"], "s", GOOD if sy["msg"].startswith("Connected") else DIM, (lx, area.bottom - 26),
                  maxw=lw)

        rx, rw = 650, SCREEN_W - 650 - 24
        self.text("DEVICE", "sb", DIM, (rx, area.y + 12))
        info = device_info()
        yy = area.y + 44
        for i, (k, v) in enumerate(info):
            cx_ = rx + (i % 2) * (rw // 2)
            cy_ = yy + (i // 2) * 44
            self.text(k, "xs", DIM, (cx_, cy_))
            self.text(v, "sb", TEXT, (cx_, cy_ + 16), maxw=rw // 2 - 8)
        yy += ((len(info) + 1) // 2) * 44

        # display options
        self.text("DISPLAY", "sb", DIM, (rx, yy + 6))
        cb = pygame.Rect(rx, yy + 36, 26, 26)
        on = UI["sweep"]
        pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, cb, border_radius=5)
        pygame.draw.rect(scr, ACCENT if on else GRID, cb, 2, border_radius=5)
        if on:
            pygame.draw.lines(scr, (255, 255, 255), False,
                              [(cb.x + 5, cb.y + 13), (cb.x + 11, cb.y + 19), (cb.x + 21, cb.y + 7)], 3)
        lr = self.text("Radar sweep", "mb", TEXT if on else DIM, (cb.right + 10, cb.centery + 1), "midleft")
        self.hit(pygame.Rect(rx - 6, cb.y - 8, lr.right - rx + 16, cb.h + 16), self.toggle_sweep)
        sl = pygame.Rect(rx, cb.bottom + 14, rw // 2 - 6, 46)
        mins = UI["sleep_min"]
        pygame.draw.rect(scr, PANEL2, sl, border_radius=8)
        pygame.draw.rect(scr, ACCENT if mins else GRID, sl, 1, border_radius=8)
        self.text("AUTO-SLEEP", "xs", DIM, (sl.x + 10, sl.y + 5))
        self.text(f"after {mins} min idle" if mins else "Off", "sb", TEXT if mins else DIM, (sl.x + 10, sl.y + 22))
        self.hit(sl, self.cycle_sleep)
        sn = pygame.Rect(sl.right + 12, sl.y, rw - sl.w - 12, 46)
        pygame.draw.rect(scr, (30, 40, 90), sn, border_radius=8)
        self.text("SLEEP NOW", "mb", (190, 200, 255), sn.center, "center")
        self.hit(sn, self.go_to_sleep)
        c = sy["confirm"] if sy["confirm"] and time.time() - sy["confirm"][1] < 4 else None
        btns = [("restart", "RESTART APP", PANEL2, ACCENT), ("reboot", "REBOOT", PANEL2, MIL),
                ("poweroff", "SHUT DOWN", (90, 20, 20), (255, 150, 150))]
        by = area.bottom - 3 * 62 + 4
        for action, label, bg, fg in btns:
            r = pygame.Rect(rx, by, rw, 54)
            armed = c and c[0] == action
            pygame.draw.rect(scr, EMERG if armed else bg, r, border_radius=10)
            self.text("TAP AGAIN TO CONFIRM" if armed else label, "mb", (255, 255, 255) if armed else fg,
                      r.center, "center")
            self.hit(r, lambda a=action: self.power(a))
            by += 62

    # ---------------------------------------------------------- on-screen keyboard
    KB_ROWS = ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
    KB_SYM = ["1234567890", "!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?"]

    def open_keyboard(self, prompt, on_done, back="system", shift=False):
        self.kb = {"prompt": prompt, "text": "", "shift": shift, "sym": False, "show": True, "done": on_done,
                   "back": back}
        self.view = "keyboard"

    def draw_keyboard(self, area):
        scr, kb = self.screen, self.kb
        if not kb:
            self.view = "system"
            return
        self.text(kb["prompt"], "sb", DIM, (24, area.y + 10), maxw=900)
        field = pygame.Rect(24, area.y + 36, SCREEN_W - 48 - 120, 50)
        pygame.draw.rect(scr, PANEL2, field, border_radius=8)
        pygame.draw.rect(scr, ACCENT, field, 2, border_radius=8)
        shown = kb["text"] if kb["show"] else "*" * len(kb["text"])
        cur = "|" if int(time.time() * 2) % 2 else " "
        self.text(shown + cur, "lb", TEXT, (field.x + 12, field.centery), "midleft", maxw=field.w - 24)
        sh = pygame.Rect(field.right + 10, field.y, 110, 50)
        pygame.draw.rect(scr, PANEL2, sh, border_radius=8)
        self.text("HIDE" if kb["show"] else "SHOW", "sb", ACCENT, sh.center, "center")
        self.hit(sh, lambda: kb.update(show=not kb["show"]))

        def key(r, label, fn, bg=PANEL2, fg=TEXT, font="mb"):
            pygame.draw.rect(scr, bg, r, border_radius=8)
            self.text(label, font, fg, r.center, "center")
            self.hit(r, fn)

        def add(ch):
            kb["text"] += ch

        rows = self.KB_SYM if kb["sym"] else self.KB_ROWS
        y, kh, gap, W = area.y + 98, 60, 6, SCREEN_W - 40
        for ri, row in enumerate(rows):
            x = 20
            if ri == 3:
                sw_ = 120
                key(pygame.Rect(x, y, sw_, kh), "SHIFT", lambda: kb.update(shift=not kb["shift"]),
                    (0, 70, 95) if kb["shift"] else PANEL2, ACCENT, "sb")
                x += sw_ + gap
                kw = (W - 2 * (sw_ + gap) - (len(row) - 1) * gap) / len(row)
            else:
                kw = (W - (len(row) - 1) * gap) / len(row)
            for ch in row:
                c = ch.upper() if kb["shift"] and not kb["sym"] else ch
                key(pygame.Rect(int(x), y, int(kw), kh), c, lambda c=c: add(c))
                x += kw + gap
            if ri == 3:
                key(pygame.Rect(int(x), y, 120, kh), "DEL", lambda: kb.update(text=kb["text"][:-1]),
                    PANEL2, ACCENT, "sb")
            y += kh + gap
        x = 20
        bottom = [(110, "ABC" if kb["sym"] else "?123", lambda: kb.update(sym=not kb["sym"]), PANEL2, ACCENT)]
        if kb["sym"]:
            bottom += [(70, "`", lambda: add("`"), PANEL2, TEXT), (70, "~", lambda: add("~"), PANEL2, TEXT)]
        rest = W - sum(b[0] for b in bottom) - 2 * 150 - (len(bottom) + 2) * gap
        bottom += [(rest, "space", lambda: add(" "), PANEL2, DIM),
                   (150, "CANCEL", lambda: (setattr(self, "view", kb["back"]), setattr(self, "kb", None)),
                    PANEL2, DIM),
                   (150, "DONE", lambda: self._kb_done(), (0, 90, 120), TEXT)]
        for w_, label, fn, bg, fg in bottom:
            key(pygame.Rect(int(x), y, int(w_), kh), label, fn, bg, fg, "sb")
            x += w_ + gap

    def _kb_done(self):
        kb = self.kb
        self.kb = None
        self.view = kb["back"]
        kb["done"](kb["text"])

    def start_move(self):
        self.view = "radar"
        self.move_mode = True

    def draw_move_banner(self):
        r = pygame.Rect(0, self.TOP_H, self.radar_rect.w, self.BANNER_H)
        pygame.draw.rect(self.screen, ACCENT, r)
        self.text("Tap the map to center there", "mb", (0, 20, 30), (r.x + 14, r.centery), "midleft")
        done = pygame.Rect(r.right - 110, r.y + 5, 100, r.h - 10)
        pygame.draw.rect(self.screen, (0, 40, 55), done, border_radius=8)
        self.text("DONE", "mb", TEXT, done.center, "center")
        self.hit(done.inflate(10, 6), lambda: setattr(self, "move_mode", False))

    # ---------------------------------------------------------- detail view
    def detail_target(self, planes):
        for p in planes:
            if p["hex"] == self.selected:
                return p, "SELECTED"
        return (planes[0], "CLOSEST AIRCRAFT") if planes else (None, None)

    def next_plane(self, planes, cur):
        if not planes:
            return
        idx = next((i for i, p in enumerate(planes) if p["hex"] == cur["hex"]), -1)
        self.selected = planes[(idx + 1) % len(planes)]["hex"]

    def draw_detail(self, planes, area):
        p, tag = self.detail_target(planes)
        if not p:
            self.text("No aircraft in range", "lb", DIM, area.center, "center")
            return
        scr = self.screen
        self.hit(area, lambda: self.next_plane(planes, p))
        x, y = 32, area.y + 14
        tx = self.text(tag, "sb", DIM, (x, y)).right
        if p["emerg"]:
            self.text(f"  {p['emerg']}", "sb", EMERG, (tx, y))
        elif p["mil"]:
            self.text("  MILITARY", "sb", MIL, (tx, y))
        name_col = EMERG if p["emerg"] else (MIL if p["mil"] else TEXT)
        big = "xxl" if area.h > 420 else "xl"
        if self.track and self.track["hex"] == p["hex"]:
            self.text(f"  {STAR} TRACKING", "sb", GOLD, (tx + (90 if (p['emerg'] or p['mil']) else 0), y))
        r = self.text(label_of(p), big, name_col, (x - 3, y + 20))
        fb = pygame.Rect(440, area.y + 10, 170, 44)
        fol = self.followed(p)
        pygame.draw.rect(scr, (70, 55, 10) if fol else PANEL2, fb, border_radius=10)
        pygame.draw.rect(scr, GOLD if fol else GRID, fb, 2, border_radius=10)
        self.text(f"{STAR} FOLLOWING" if fol else f"{STAR_OPEN} FOLLOW", "sb", GOLD if fol else TEXT, fb.center, "center")
        self.hit(fb.inflate(8, 8), lambda: self.toggle_follow(p))
        route = self.route_of(p)
        airline = (route or {}).get("airline") or (self.lookups.aircraft.get(p["hex"]) or {}).get("owner") or p["owner"]
        y = r.bottom + 2
        if airline:
            y = self.text(airline, "m", DIM, (x, y), maxw=560).bottom
        y += 14
        has_route = bool(route and route.get("orig") and route.get("dest"))
        if has_route and not route_plausible(p, route):
            o, d = route["orig"], route["dest"]
            self.text("Route unverified", "lb", DIM, (x, y))
            y += 40
            self.text(f"Database says {o['code']} {ARROW} {d['code']}, but that doesn't fit where it's flying",
                      "s", DIM, (x, y), maxw=590)
            y += 30
        elif has_route:
            o, d = route["orig"], route["dest"]
            self.text(f"{o['code']}  {ARROW}  {d['code']}", "xl", ACCENT, (x, y))
            y += 52
            self.text(f"{o['city']}  {ARROW}  {d['city']}", "m", TEXT, (x, y), maxw=580)
            y += 34
        else:
            pending = p["callsign"] and p["callsign"] not in self.lookups.routes and not self.args.demo
            self.text("Looking up route" + ELL if pending else "Route unknown", "lb", DIM, (x, y))
            y += 46

        # stats grid
        rate = p["rate"]
        stats = [
            ("ALTITUDE", fmt_alt(p)),
            ("SPEED" + (f"  ({p['gs']:.0f} kt)" if p["gs"] else ""), fmt_speed(p)),
            ("HEADING", f"{p['track']:.0f}{DEG} {cardinal(p['track'])}" if p["track"] is not None else "?"),
            ("DISTANCE", f"{p['dist']:.1f} mi {cardinal(p['brg'])}"),
            ("CLIMB / DESCENT", f"{rate:+,} fpm" if rate is not None else "-"),
            ("SQUAWK", p["squawk"] or "-"),
        ]
        gy = max(y + 6, area.bottom - 172)
        cw = 200
        for i, (k, v) in enumerate(stats):
            cx = x + (i % 3) * cw
            cy = gy + (i // 3) * 82
            cell = pygame.Rect(cx - 10, cy, cw - 12, 74)
            pygame.draw.rect(scr, PANEL, cell, border_radius=8)
            self.text(k, "xs", DIM, (cx, cy + 8))
            vcol = EMERG if (k == "SQUAWK" and p["emerg"]) else (alt_text_color(p) if k == "ALTITUDE" else TEXT)
            self.text(v, "lc", vcol, (cx, cy + 32), maxw=cw - 30)

        # right column: photo + aircraft info
        rx, rw = 640, SCREEN_W - 640 - 24
        ry = area.y + 16
        ph = 236
        prect = pygame.Rect(rx, ry, rw, ph)
        photo = self.lookups.photos.get(p["hex"])
        if photo:
            key = (p["hex"], rw, ph)
            if key not in self.photo_cache:
                pw, phh = photo.get_size()
                sc = min(rw / pw, ph / phh)
                self.photo_cache[key] = pygame.transform.smoothscale(photo, (int(pw * sc), int(phh * sc)))
            img = self.photo_cache[key]
            scr.blit(img, img.get_rect(center=prect.center))
        else:
            pygame.draw.rect(scr, PANEL, prect, border_radius=10)
            silhouette = [(prect.centerx + px * 6, prect.centery + py * 6) for px, py in PLANE_SHAPE]
            pygame.draw.polygon(scr, PANEL2, silhouette)
            self.text("No photo", "s", DIM, (prect.centerx, prect.bottom - 14), "midbottom")
        info = self.lookups.aircraft.get(p["hex"]) or {}
        lines = [
            ("TYPE", self.type_of(p)),
            ("REGISTRATION", info.get("reg") or p["reg"] or "-"),
            ("OWNER", info.get("owner") or p["owner"] or "-"),
            ("ICAO HEX", p["hex"].upper()),
        ]
        iy = prect.bottom + 14
        for k, v in lines:
            self.text(k, "xs", DIM, (rx, iy))
            self.text(v, "sb", TEXT, (rx, iy + 17), maxw=rw)
            iy += 46
        idx = next((i for i, q in enumerate(planes) if q["hex"] == p["hex"]), 0)
        self.text(f"{idx + 1} of {len(planes)}  -  tap for next", "xs", DIM,
                  (SCREEN_W - 24, area.bottom - 6), "bottomright")

    # ---------------------------------------------------------- input + loop
    def tap(self, pos):
        if self.asleep:
            if time.time() - self.slept_at > 1.0:   # ignore the tail of the touch that hit SLEEP NOW
                self.wake()                          # the waking touch doesn't press anything
            return
        now = time.time()
        if now - self.last_tap < 0.15:      # debounce double-fired touch events
            return
        self.last_tap = self.last_touch = now
        for rect, fn in reversed(self.hits):
            if rect.collidepoint(pos):
                if fn is None:          # radar in move mode
                    self.recenter_at(pos)
                elif fn == "ship-recenter":
                    self.ship_center = self.ship_map.unproject(*pos)
                else:
                    fn()
                return

    def run(self):
        clock = pygame.time.Clock()
        start = time.time()
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type == pygame.KEYDOWN:
                    if e.key in (pygame.K_ESCAPE, pygame.K_q):
                        return
                    if self.asleep:
                        self.wake()
                        continue
                    if e.unicode and e.unicode in "12345":
                        self.view = VIEWS[int(e.unicode) - 1]
                    if e.key in (pygame.K_RIGHT, pygame.K_LEFT):
                        step = 1 if e.key == pygame.K_RIGHT else -1
                        cur = VIEWS.index(self.view) if self.view in VIEWS else 0
                        self.view = VIEWS[(cur + step) % len(VIEWS)]
                    if e.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                        self.step_range(-1)
                    if e.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                        self.step_range(1)
                elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and not getattr(e, "touch", False):
                    dw, dh = self.display.get_size()
                    self.tap((int(e.pos[0] * SCREEN_W / dw), int(e.pos[1] * SCREEN_H / dh)))
                elif e.type == pygame.FINGERDOWN:
                    self.tap((int(e.x * SCREEN_W), int(e.y * SCREEN_H)))
            while not self.taps.empty():
                tx, ty = self.taps.get()
                self.tap((int(tx * SCREEN_W), int(ty * SCREEN_H)))

            if self.asleep:
                clock.tick(5)
                continue
            if UI["sleep_min"] and time.time() - self.last_touch > UI["sleep_min"] * 60:
                self.go_to_sleep()
                continue

            planes, trails, source, last_ok, error = self.store.snapshot()
            self.update_tracking(planes)
            sel, _ = self.detail_target(planes)
            for i, p in enumerate(planes[:12]):
                self.lookups.want(p, 0 if p is sel else 1 + i)

            if AUTO_CYCLE_SECONDS and time.time() - self.last_touch > 60 \
                    and time.time() - self.last_cycle > AUTO_CYCLE_SECONDS:
                if self.view in VIEWS:
                    self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
                self.last_cycle = time.time()

            self.draw(planes, trails, source, last_ok, error)
            self.present()
            clock.tick(RADAR_FPS if self.view == "radar" and UI["sweep"] else 10)

            if self.args.screenshot and time.time() - start > self.args.shot_delay:
                pygame.image.save(self.screen, self.args.screenshot)
                return


def main():
    ap = argparse.ArgumentParser(description="SkyWatch aircraft tracker")
    ap.add_argument("--windowed", action="store_true", help="run in a window instead of fullscreen")
    ap.add_argument("--kms", action="store_true", help="use SDL's KMS driver instead of /dev/fb0")
    ap.add_argument("--demo", action="store_true", help="fake aircraft, for testing")
    ap.add_argument("--view", choices=VIEWS + ["places"], default="radar", help="starting view")
    ap.add_argument("--move", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--screenshot", help=argparse.SUPPRESS)
    ap.add_argument("--shot-delay", type=float, default=6, help=argparse.SUPPRESS)
    args = ap.parse_args()
    load_settings()
    try:
        app = App(args)
        app.move_mode = args.move
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
