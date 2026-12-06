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
import bisect
import calendar
import io
import itertools
import json
import sqlite3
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

try:
    from sgp4.api import Satrec       # satellite orbits (apt: python3-sgp4)
    HAVE_SGP4 = True
except ImportError:
    HAVE_SGP4 = False

# ============================ SETTINGS - edit these ============================
HOME_LAT = 30.6936            # your house (the "Home" button on the location screen) - set these!
HOME_LON = -88.0431           # (defaults to downtown Mobile, AL)
HOME_NAME = "Home"

RANGE_MI = 25                 # starting range; change it on screen with the - / + buttons
RANGE_STEPS = [10, 15, 25, 30, 40, 50, 58, 75, 100, 150, 200, 285]   # 58 mi = 50 nm; 285 mi = the feeds' 250 nm limit
LOCAL_RANGE_MI = 58           # tapping the RADAR or LIST tab snaps back to home at this range (58 mi = 50 nm)
WIDE_MI = 100                 # past this range: airliners and important planes only, drawn small, no labels
WIDE_FPS = 8                  # frame-rate cap at wide range (keeps a Pi 3 responsive with hundreds of planes)
LOG_MAX_MI = 100              # the logbook only records planes within this distance of home
BIG_CATEGORIES = {"A3", "A4", "A5"}   # ADS-B emitter category: large, B757-class, heavy
BIG_TYPE_PREFIXES = ("A19", "A20", "A21", "A22", "A30", "A31", "A32", "A33", "A34", "A35", "A38", "BCS",
                     "B37", "B38", "B39", "B3X", "B70", "B71", "B72", "B73", "B74", "B75", "B76", "B77", "B78",
                     "E17", "E19", "E29", "E75", "CRJ", "DH8D", "AT7", "AT4", "MD8", "MD9", "MD11", "DC10")
BIG_TYPES = {"C17", "C5", "C5M", "KC10", "KC46", "K35R", "K35E", "B52", "E3TF", "E3CF", "E6", "P8", "C130",
             "C30J", "A400", "IL76", "A124", "C2", "R135", "E8", "VC25"}   # exact codes (C17 != C172)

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

TRACK_LOST_MINUTES = 20       # stop tracking if the plane hasn't been heard from this long
MIL_BANNER_SECONDS = 20       # military banner shows this long when a new military plane appears
                              # (emergency squawk banners stay until you tap them)
MAX_ALT_FT = 40000            # hide anything above this altitude
MIN_ALT_FT = 0                # raise (e.g. 1000) to hide low traffic
SHOW_GROUND = False           # show aircraft sitting on the ground

POLL_SECONDS = 5              # how often to pull positions on the plane screens (keep >= 3, be nice)
POLL_IDLE_SECONDS = 30        # ...and on WX MAP / WEATHER / SHIPS / LOGBOOK, which don't show planes
                              # (the logbook, alerts and tracking keep working, just updated less often)
FOLLOW_POLL_SECONDS = 60      # how often each followed aircraft is checked worldwide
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
SHIPS_ON_RADAR = 8                          # the most recently heard ships (ghosts too) shown on the radar
# ===============================================================================

# ---- Weather tab: current conditions, from the first source in this list that answers ----
WX_SOURCES = ["wu", "nws"]    # "wu" = a Weather Underground station, "nws" = nearest NWS station; "ecowitt" later
WU_STATION = ""               # e.g. "KALMOBIL99" - set this in local_config.py, not here
WU_API_KEY = ""               # free for PWS owners: wunderground.com/member/api-keys - local_config.py only!
WX_CONDITIONS_SECONDS = 150   # how often current conditions refresh (WU allows 1,500 calls a day)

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
SAT_TILE_LAYERS = [   # Esri World Imagery + roads and place names (no API key needed)
    ("imagery", "jpg", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"),
    ("roads", "png", "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}"),
    ("places", "png", "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"),
]
BASEMAPS = {"dark": (TILE_LAYERS, 40), "sat": (SAT_TILE_LAYERS, 70)}   # layers, darkening (0-255)
SAT_MAP_CREDIT = "Imagery: Esri, Maxar, Earthstar Geographics"
MAP_CREDIT = "Map: Esri, HERE, Garmin, OpenStreetMap contributors"
# Weather overlays (toggled with the Radar / Sat checkboxes in the top bar)
WX_RADAR_URL = "https://mesonet.agron.iastate.edu/cache/tile.py/1.0.0/nexrad-n0q-900913/{z}/{x}/{y}.png"
RADAR_LOOP_MINUTES = list(range(45, 0, -5))   # past frames for the animated loop (+ the live one = 10)
RADAR_LOOP_FRAME_S, RADAR_LOOP_HOLD_S = 0.45, 1.8
WX_SAT_URL = ("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GOES-East_ABI_GeoColor/default/default/"
              "GoogleMapsCompatible_Level7/{z}/{y}/{x}.png")
REPLAY_STEP_S, REPLAY_KEEP_MIN = 20, 50    # aircraft position history for the loop replay (radar loop = 45 min)
REPLAY_KEYS = ("hex", "lat", "lon", "track", "alt", "rate", "ground", "emerg", "mil", "callsign", "reg")
WXMAP_RANGE_STEPS = [25, 50, 100, 150, 200, 300, 500]   # the WX MAP tab (no aircraft, so no feed limit)
WXMAP_RANGE_MI = 150
WIND_GRID = (10, 6)           # wind / temperature sample points across the WX MAP (columns, rows)
WIND_REFRESH_S = 1800         # Open-Meteo's free tier counts every point: 60 points / 30 min stays well under it
WARN_REFRESH_S = 300
WARN_WMS = ("https://mesonet.agron.iastate.edu/cgi-bin/wms/us/wwa.cgi?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap"
            "&LAYERS=warnings_p&STYLES=&SRS=EPSG:3857&BBOX={bbox}&WIDTH={w}&HEIGHT={h}&FORMAT=image/png&TRANSPARENT=true")
SAT_LOOP_FRAMES, SAT_LOOP_STEP_MIN = 10, 10   # GOES frames in the loop, minutes apart (GIBS has one every 10)
WX_CREDIT = {"radar": "Radar: NOAA NEXRAD via Iowa Env. Mesonet", "sat": "Satellite: NASA GOES-East"}
# Backup radar when Iowa State's server is down: NOAA's own MRMS reflectivity mosaic (live frame only, no loop)
WX_RADAR_BACKUP_WMS = ("https://opengeo.ncep.noaa.gov/geoserver/conus/conus_bref_qcd/ows?SERVICE=WMS&VERSION=1.1.1"
                       "&REQUEST=GetMap&LAYERS=conus_bref_qcd&STYLES=&SRS=EPSG:3857&BBOX={bbox}"
                       "&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=true")
WX_RADAR_BACKUP_CREDIT = "Radar: NOAA MRMS (backup)"
IEM_RETRY_S = 600             # while on the backup, check Iowa State again this often
USER_AGENT = "SkyWatch/1.0 (Raspberry Pi hobby aircraft display)"
CACHE_DIR = os.path.expanduser("~/.cache/skywatch")
SETTINGS_FILE = os.path.expanduser("~/.config/skywatch/settings.json")
LOG_DB = os.path.expanduser("~/.local/share/skywatch/logbook.db")
LOG_EVERY = 10                # seconds between logbook samples
PASS_GAP = 1800               # a plane seen again after 30 min counts as a new pass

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


def is_big(p):
    """Airliner-sized (or a big military type), going by emitter category or type code."""
    t = (p.get("type") or "").upper()
    return p.get("category") in BIG_CATEGORIES or t in BIG_TYPES or bool(t and t.startswith(BIG_TYPE_PREFIXES))


def wide_view():
    return RANGE_MI > WIDE_MI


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
WX = {"radar": False, "sat": False, "loop": False}
WXMAP = {"radar": True, "sat": False, "loop": True, "wind": True, "temps": False, "warn": True}   # WX MAP tab layers
UI = {"sweep": True, "rings": True, "radar_ships": True, "basemap": "dark", "sleep_min": 0, "quiet_auto": False, "iss": True, "wx_wake": False, "ghost_ships": SHIP_MAP_SHOW_STALE,
      "sched": False, "sched_start": 22, "sched_end": 7}     # display options (Settings > DISPLAY)
FILT = {"airliner": True, "regional": True, "light": True, "heli": True, "other": True,
        "no_route": False, "min_alt": MIN_ALT_FT, "max_alt": MAX_ALT_FT}   # Settings > FILTERS
CAT_GROUPS = [   # (key, label, ADS-B emitter categories)
    ("airliner", "Airliners", ("A3", "A4", "A5")),
    ("regional", "Regional & business jets", ("A2", "A6")),
    ("light", "Light aircraft", ("A1", "B1", "B4")),
    ("heli", "Helicopters", ("A7",)),
    ("other", "Other / unknown category", None),
]
MIN_ALT_STEPS = sorted({0, 500, 1000, 3000, 5000, 10000, MIN_ALT_FT})
MAX_ALT_STEPS = sorted({5000, 10000, 20000, 30000, 40000, 50000, 60000, MAX_ALT_FT})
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
    for store, key in ((UI, "ui"), (FILT, "filters"), (WXMAP, "wxmap")):
        for k, v in (d.get(key) or {}).items():
            if k in store and type(v) is type(store[k]):
                store[k] = v
    if UI["sleep_min"] not in SLEEP_STEPS:
        UI["sleep_min"] = 0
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
                       "sweep": UI["sweep"], "sleep_min": UI["sleep_min"], "ui": UI, "filters": FILT,
                       "follow": FOLLOW["list"], "follow_auto": FOLLOW["auto"], "wxmap": WXMAP}, f)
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


def route_progress(p, route):
    """(fraction flown, miles left, ETA epoch or None) for a believable route with airport coordinates."""
    o, d = (route or {}).get("orig"), (route or {}).get("dest")
    if not (o and d) or None in (o.get("lat"), o.get("lon"), d.get("lat"), d.get("lon")):
        return None
    if not route_plausible(p, route):
        return None
    flown = haversine_mi(o["lat"], o["lon"], p["lat"], p["lon"])
    left = haversine_mi(p["lat"], p["lon"], d["lat"], d["lon"])
    frac = flown / max(1e-6, flown + left)
    eta = None
    if p.get("gs") and p["gs"] > 60 and not p.get("ground"):
        # cruise at current ground speed, plus up to ~10 min for descent, approach and landing
        eta = time.time() + left / (p["gs"] * KT_TO_MPH) * 3600 + min(600, left * 6)
    return frac, left, eta


def fmt_clock(t):
    return time.strftime("%I:%M %p", time.localtime(t)).lstrip("0")


def fmt_duration(sec):
    m = max(0, int(sec // 60))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m} min"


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
        "category": a.get("category") or "",
        "dist": dist,
        "brg": bearing_deg(CENTER["lat"], CENTER["lon"], lat, lon),
    }


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.planes = {}
        self.trails = {}
        self.last_seen = {}
        self.history = deque()       # (time, {hex: small plane dict}) every REPLAY_STEP_S, for the loop replay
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
            if not self.history or now - self.history[-1][0] >= REPLAY_STEP_S:
                wide = wide_view()
                self.history.append((now, {h: tuple(p[k] for k in REPLAY_KEYS) for h, p in new.items()
                                           if not wide or is_big(p) or p["emerg"] or p["mil"]
                                           or is_followed_raw(p.get("reg"), h)}))
                while self.history and now - self.history[0][0] > REPLAY_KEEP_MIN * 60:
                    self.history.popleft()
            self.source = source
            self.last_ok = now
            self.error = None

    def replay(self, t, trail_s=300):
        """Planes (and short trails) as they were at time t, or None if there's no history that far back."""
        with self.lock:
            hist = list(self.history)
        if not hist or t < hist[0][0] - REPLAY_STEP_S or t > hist[-1][0] + 60:
            return None
        times = [h[0] for h in hist]
        i = max(0, min(len(hist) - 1, bisect.bisect_right(times, t) - 1))
        at, snap = hist[i]
        if abs(at - t) > 120:
            return None
        clat, clon, rng = CENTER["lat"], CENTER["lon"], RANGE_MI
        planes, trails = [], {}
        for h, tup in snap.items():
            p = dict(zip(REPLAY_KEYS, tup))
            d = haversine_mi(clat, clon, p["lat"], p["lon"])
            if d <= rng:
                p["dist"] = d
                planes.append(p)
                trails[h] = [(s_[h][1], s_[h][2]) for tt, s_ in hist[:i + 1]
                             if at - tt <= trail_s and h in s_]
        planes.sort(key=lambda p: p["dist"])
        return planes, trails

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


# ---- polite polling: slow down when no plane screen is up, back off a source that says 429
POLL_FAST = threading.Event()      # set by the app while a screen that shows planes is up
POLL_FAST.set()
BACKOFF = {}                       # source name -> {"until": time, "wait": seconds}
BACKOFF_MIN_S, BACKOFF_MAX_S = 300, 3600


def poll_every():
    return POLL_SECONDS if POLL_FAST.is_set() else POLL_IDLE_SECONDS


def backed_off(name):
    return time.time() < BACKOFF.get(name, {}).get("until", 0)


def note_rate_limit(name, r=None):
    """A source said 429: leave it alone for a while (Retry-After if it gives one), doubling up to an hour."""
    b = BACKOFF.setdefault(name, {"until": 0, "wait": 0})
    try:
        hint = int(r.headers.get("Retry-After", 0)) if r is not None else 0
    except ValueError:
        hint = 0
    b["wait"] = min(BACKOFF_MAX_S, max(BACKOFF_MIN_S, hint, b["wait"] * 2))
    b["until"] = time.time() + b["wait"]
    print(f"{name}: rate limited (429); not asking it again for {b['wait'] // 60} min")


def note_ok(name):
    if BACKOFF.pop(name, None):
        print(f"{name}: answering again")


class Feed(threading.Thread):
    def __init__(self, store, session):
        super().__init__(daemon=True)
        self.store, self.session = store, session

    def run(self):
        while True:
            wait_awake()
            t0 = time.time()
            FEED_WAKE.clear()
            nm = min(250, math.ceil(RANGE_MI * NM_PER_MI) + 2)
            live = [s for s in SOURCES if not backed_off(s[0])] or SOURCES[-1:]
            for name, url in live:
                try:
                    r = self.session.get(url.format(lat=CENTER["lat"], lon=CENTER["lon"], nm=nm), timeout=10)
                    if r.status_code == 429:
                        note_rate_limit(name, r)
                    r.raise_for_status()
                    data = r.json()
                    self.store.update(data.get("ac") or data.get("aircraft") or [], name)
                    note_ok(name)
                    break
                except Exception as e:  # noqa: BLE001 - keep the display alive no matter what
                    self.store.error = f"{name}: {type(e).__name__}"
            FEED_WAKE.wait(max(1.0, poll_every() - (time.time() - t0)))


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
    def __init__(self, session, rect, center, radius_px, enabled=True, lat=None, lon=None, range_mi=None,
                 style="dark"):
        self.session, self.rect, self.center = session, rect, center
        self.layers, self.shade = BASEMAPS.get(style, BASEMAPS["dark"])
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
        for name, ext, url in self.layers:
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
            shade.fill((0, 0, 0, self.shade))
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
        if backed_off("adsb.lol"):
            return
        kind, val = ("reg", e["reg"]) if e.get("reg") else ("hex", e["hex"])
        r = self.session.get(f"https://api.adsb.lol/v2/{kind}/{val}", timeout=15)
        if r.status_code == 429:
            note_rate_limit("adsb.lol", r)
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
                time.sleep(max(5.0, FOLLOW_POLL_SECONDS / len(entries)))

    def check_now(self, e):
        threading.Thread(target=lambda: self._safe(e), daemon=True).start()

    def _safe(self, e):
        try:
            self.check(e)
        except Exception:  # noqa: BLE001
            pass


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


# ------------------------------------------------------------------ satellites (ISS + bright satellites)
TLE_SOURCES = [
    ("celestrak", "https://celestrak.org/NORAD/elements/gp.php?GROUP=visual&FORMAT=tle"),
    ("amsat", "https://www.amsat.org/tle/current/nasabare.txt"),
]
ISS_TLE_URL = "https://live.ariss.org/iss.txt"
EARTH_R = 6371.0


def observer_ecef(lat, lon, h_km=0.0):
    a, e2 = 6378.137, 0.00669437999
    la, lo = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
    return ((n + h_km) * math.cos(la) * math.cos(lo), (n + h_km) * math.cos(la) * math.sin(lo),
            (n * (1 - e2) + h_km) * math.sin(la))


def sat_state(sat, t):
    """(ECEF km, TEME km) or None."""
    jd = julian(t)
    e, r, _ = sat.sgp4(math.floor(jd), jd - math.floor(jd))
    if e:
        return None
    th = math.radians(gmst_deg(t))
    c, s_ = math.cos(th), math.sin(th)
    return (c * r[0] + s_ * r[1], -s_ * r[0] + c * r[1], r[2]), r


def look(ecef, lat, lon, obs):
    """Elevation and azimuth (deg) and range (km) of an ECEF point from the observer."""
    dx, dy, dz = ecef[0] - obs[0], ecef[1] - obs[1], ecef[2] - obs[2]
    la, lo = math.radians(lat), math.radians(lon)
    e = -math.sin(lo) * dx + math.cos(lo) * dy
    n = -math.sin(la) * math.cos(lo) * dx - math.sin(la) * math.sin(lo) * dy + math.cos(la) * dz
    u = math.cos(la) * math.cos(lo) * dx + math.cos(la) * math.sin(lo) * dy + math.sin(la) * dz
    return math.degrees(math.atan2(u, math.hypot(e, n))), math.degrees(math.atan2(e, n)) % 360, \
        math.sqrt(dx * dx + dy * dy + dz * dz)


def subpoint(ecef):
    x, y, z = ecef
    gc = math.atan2(z, math.hypot(x, y))
    gd = math.atan(math.tan(gc) / (1 - 0.00669437999))        # geocentric -> geodetic latitude
    return math.degrees(gd), math.degrees(math.atan2(y, x)), math.sqrt(x * x + y * y + z * z) - EARTH_R


def sunlit(teme, t):
    ra, dec, _ = sun_pos(t)
    ra, dec = math.radians(ra), math.radians(dec)
    sv = (math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec))
    proj = sum(a * b for a, b in zip(teme, sv))
    if proj > 0:
        return True
    perp = math.sqrt(max(0.0, sum(a * a for a in teme) - proj * proj))
    return perp > EARTH_R


class Satellites(threading.Thread):
    """Downloads TLEs twice a day and predicts ISS passes over home."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.sats = []           # [(name, Satrec, norad)]
        self.iss = None
        self.passes = []         # upcoming ISS passes over home
        self.fetched = 0
        self.cache = os.path.join(CACHE_DIR, "tle.txt")

    @staticmethod
    def parse(text):
        lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
        out = []
        for i in range(len(lines) - 2):
            if lines[i + 1].startswith("1 ") and lines[i + 2].startswith("2 "):
                try:
                    out.append((lines[i].strip(), Satrec.twoline2rv(lines[i + 1], lines[i + 2]),
                                int(lines[i + 1][2:7])))
                except Exception:  # noqa: BLE001
                    pass
        return out

    def load(self, text):
        sats = self.parse(text)
        if not any(n == 25544 for _, _, n in sats):
            try:
                sats += self.parse(self.session.get(ISS_TLE_URL, timeout=15).text)
            except Exception:  # noqa: BLE001
                pass
        self.sats = sats
        self.iss = next((s_ for _, s_, n in sats if n == 25544), None)

    def run(self):
        if not HAVE_SGP4:
            print("python3-sgp4 not installed - ISS and satellites disabled")
            return
        try:
            if os.path.exists(self.cache):
                self.load(open(self.cache).read())
                self.fetched = os.path.getmtime(self.cache)
        except Exception:  # noqa: BLE001
            pass
        last_pred = 0
        while True:
            wait_awake()
            if time.time() - self.fetched > 12 * 3600:
                for name, url in TLE_SOURCES:
                    try:
                        r = self.session.get(url, timeout=20)
                        r.raise_for_status()
                        if len(self.parse(r.text)) > 5:
                            os.makedirs(CACHE_DIR, exist_ok=True)
                            with open(self.cache, "w") as f:
                                f.write(r.text)
                            self.load(r.text)
                            self.fetched = time.time()
                            break
                    except Exception as e:  # noqa: BLE001
                        print("TLE", name, "failed:", e)
                if not self.fetched:
                    self.fetched = time.time() - 11 * 3600     # retry in an hour
            if self.iss and time.time() - last_pred > 600:
                self.passes = self.predict(self.iss, time.time(), 26 * 3600)
                last_pred = time.time()
            time.sleep(20)

    @staticmethod
    def predict(sat, start, span, step=30):
        obs = observer_ecef(HOME_LAT, HOME_LON)
        passes, cur = [], None
        t = start
        while t < start + span:
            st = sat_state(sat, t)
            if st:
                el, az, _ = look(st[0], HOME_LAT, HOME_LON, obs)
                if el > 0:
                    if cur is None:
                        cur = {"rise": t, "rise_az": az, "max_el": el, "max_t": t, "max_az": az}
                    if el > cur["max_el"]:
                        cur.update(max_el=el, max_t=t, max_az=az)
                elif cur:
                    cur.update(set=t, set_az=az)
                    if cur["max_el"] >= 10:
                        ms = sat_state(sat, cur["max_t"])
                        ra, dec, _ = sun_pos(cur["max_t"])
                        sun_alt = altaz(ra, dec, cur["max_t"], HOME_LAT, HOME_LON)[0]
                        cur["visible"] = bool(ms and sunlit(ms[1], cur["max_t"]) and sun_alt < -6)
                        passes.append(cur)
                    cur = None
            t += step
        return passes

    def iss_now(self):
        """(lat, lon, alt_km, el, az) right now, or None."""
        if not self.iss:
            return None
        st = sat_state(self.iss, time.time())
        if not st:
            return None
        la, lo, h = subpoint(st[0])
        el, az, _ = look(st[0], HOME_LAT, HOME_LON, observer_ecef(HOME_LAT, HOME_LON))
        return la, lo, h, el, az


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


# ------------------------------------------------------------------ NWS forecast + warnings, FAA airport status
NWS_SEVERITY = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}


def parse_iso(s):
    """'2026-12-06T06:00:00-06:00' -> epoch seconds."""
    try:
        t = calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
        if len(s) >= 25 and s[19] in "+-":
            sign = 1 if s[19] == "+" else -1
            t -= sign * (int(s[20:22]) * 3600 + int(s[23:25]) * 60)
        return t
    except (ValueError, TypeError, IndexError):
        return None


# Current-conditions providers. Each returns a dict in imperial units (any field may be None):
# temp, feels, humidity, dewpt, wind, gust, wind_dir, pressure, precip_rate, precip_today, uv, solar,
# label (where it's from), time (epoch of the observation).
class WUProvider:
    name = "Weather Underground"

    def available(self):
        return bool(WU_STATION and WU_API_KEY)

    def fetch(self, session, svc):
        r = session.get("https://api.weather.com/v2/pws/observations/current",
                        params={"stationId": WU_STATION, "format": "json", "units": "e",
                                "numericPrecision": "decimal", "apiKey": WU_API_KEY}, timeout=20)
        if r.status_code == 204:
            raise RuntimeError(f"{WU_STATION} hasn't reported in the last hour")
        r.raise_for_status()
        o = r.json()["observations"][0]
        im = o.get("imperial") or {}
        t = im.get("temp")
        feels = im.get("heatIndex") if t is not None and t >= 80 else im.get("windChill") if t is not None \
            and t <= 50 else t
        return {"temp": t, "feels": feels, "humidity": o.get("humidity"), "dewpt": im.get("dewpt"),
                "wind": im.get("windSpeed"), "gust": im.get("windGust"), "wind_dir": o.get("winddir"),
                "pressure": im.get("pressure"), "precip_rate": im.get("precipRate"),
                "precip_today": im.get("precipTotal"), "uv": o.get("uv"), "solar": o.get("solarRadiation"),
                "label": f"{o.get('neighborhood') or WU_STATION} ({WU_STATION})",
                "time": o.get("epoch") or parse_iso(o.get("obsTimeUtc", ""))}


class NWSObsProvider:
    name = "National Weather Service"

    def available(self):
        return True

    def fetch(self, session, svc):
        if not svc.nws_station:
            p = svc._get(f"https://api.weather.gov/points/{HOME_LAT:.4f},{HOME_LON:.4f}").json()["properties"]
            st = svc._get(p["observationStations"]).json()["features"][0]["properties"]
            svc.nws_station = (st["stationIdentifier"], st["name"])
        sid, sname = svc.nws_station
        pr = svc._get(f"https://api.weather.gov/stations/{sid}/observations/latest").json()["properties"]

        def v(k, conv=lambda x: x):
            x = (pr.get(k) or {}).get("value")
            return None if x is None else conv(x)
        c2f = lambda c: c * 9 / 5 + 32                               # noqa: E731
        kmh = lambda k: k * 0.621371                                 # noqa: E731
        t = v("temperature", c2f)
        feels = v("heatIndex", c2f) or v("windChill", c2f) or t
        return {"temp": t, "feels": feels, "humidity": v("relativeHumidity"), "dewpt": v("dewpoint", c2f),
                "wind": v("windSpeed", kmh), "gust": v("windGust", kmh), "wind_dir": v("windDirection"),
                "pressure": v("barometricPressure", lambda pa: pa / 3386.389),
                "precip_rate": None, "precip_today": None, "uv": None, "solar": None,
                "label": f"NWS {sid} {sname}", "time": parse_iso(pr.get("timestamp", "")),
                "text": pr.get("textDescription")}


class EcowittProvider:
    """Placeholder for an Ecowitt station. Three ways it can feed SkyWatch once it's set up:
      1. Have the gateway upload to Weather Underground. You then own a PWS and get your own free WU API key,
         so set WU_STATION / WU_API_KEY and the "wu" provider just works. No code needed.
      2. Ecowitt's cloud API (api.ecowitt.net, free application + API keys from an ecowitt.net account).
      3. The gateway's local HTTP API (no internet needed; the Pi must be on the same network as the gateway).
    """
    name = "Ecowitt"

    def available(self):
        return False

    def fetch(self, session, svc):
        raise RuntimeError("Ecowitt isn't set up yet")


WX_PROVIDERS = {"wu": WUProvider(), "nws": NWSObsProvider(), "ecowitt": EcowittProvider()}


class WxService(threading.Thread):
    """NWS forecast and alerts for home (api.weather.gov) plus FAA airport delays (nasstatus.faa.gov)."""

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.forecast, self.now, self.alerts, self.faa = [], None, [], {}
        self.daily, self.hourly = [], []
        self.cond, self.cond_error, self.nws_station = None, None, None
        self.pressure_hist = deque(maxlen=200)
        self.urls = None
        self.wake_request = False
        self._seen_warnings = set()

    def run(self):
        due = {"alerts": 0, "forecast": 0, "faa": 0, "conditions": 0}
        while True:
            now = time.time()
            asleep = SLEEPING.is_set()
            for job, every in (("alerts", 120), ("forecast", 1800), ("faa", 300),
                               ("conditions", WX_CONDITIONS_SECONDS)):
                if asleep and not (job == "alerts" and UI["wx_wake"]):
                    continue          # sleeping = no network, except opted-in warning checks
                if now >= due[job]:
                    try:
                        getattr(self, "_" + job)()
                        due[job] = now + every
                    except Exception as e:  # noqa: BLE001
                        print(f"{job} failed:", e)
                        due[job] = now + 60
            time.sleep(10)

    def _get(self, url, **kw):
        r = self.session.get(url, timeout=20, headers={"Accept": "application/geo+json"}, **kw)
        r.raise_for_status()
        return r

    def _forecast(self):
        if not self.urls:
            p = self._get(f"https://api.weather.gov/points/{HOME_LAT:.4f},{HOME_LON:.4f}").json()["properties"]
            self.urls = (p["forecast"], p["forecastHourly"])
        periods = self._get(self.urls[0]).json()["properties"]["periods"]
        self.daily = self._days(periods)
        self.hourly = [{"t": parse_iso(x["startTime"]), "temp": x["temperature"],
                        "pop": (x.get("probabilityOfPrecipitation") or {}).get("value") or 0,
                        "short": x["shortForecast"]}
                       for x in self._get(self.urls[1]).json()["properties"]["periods"][:25]]
        self.forecast = [{"name": x["name"], "temp": x["temperature"], "unit": x["temperatureUnit"],
                          "short": x["shortForecast"], "day": x.get("isDaytime", True),
                          "pop": (x.get("probabilityOfPrecipitation") or {}).get("value")} for x in periods[:4]]
        h = self._get(self.urls[1]).json()["properties"]["periods"][0]
        self.now = {"temp": h["temperature"], "unit": h["temperatureUnit"], "short": h["shortForecast"],
                    "wind": f"{h.get('windDirection', '')} {h.get('windSpeed', '')}".strip()}

    @staticmethod
    def _days(periods):
        """Pair NWS day/night periods into [{name, hi, lo, short, pop}]."""
        days = []
        for x in periods:
            pop = (x.get("probabilityOfPrecipitation") or {}).get("value") or 0
            nm = x["name"]
            if x.get("isDaytime", True):
                short = "Today" if nm in ("Today", "This Afternoon", "This Morning") else nm[:3]
                days.append({"name": short, "hi": x["temperature"], "lo": None, "short": x["shortForecast"],
                             "pop": pop})
            elif days and days[-1]["hi"] is not None and days[-1]["lo"] is None:     # that day's night
                days[-1]["lo"] = x["temperature"]
                days[-1]["pop"] = max(days[-1]["pop"], pop)
            else:
                days.append({"name": "Tonight" if nm in ("Tonight", "Overnight") else nm[:3], "hi": None,
                             "lo": x["temperature"], "short": x["shortForecast"], "pop": pop})
        return days[:7]

    def _conditions(self):
        errors = []
        for key in WX_SOURCES:
            prov = WX_PROVIDERS.get(key)
            if not prov or not prov.available():
                continue
            try:
                c = prov.fetch(self.session, self)
                c["source"] = prov.name
                if c.get("pressure"):
                    self.pressure_hist.append((time.time(), c["pressure"]))
                self.cond, self.cond_error = c, ("; ".join(errors) or None)   # earlier sources that failed
                return
            except Exception as e:  # noqa: BLE001
                msg = str(e).split(" for url:")[0]
                errors.append(f"{prov.name}: {msg.replace(WU_API_KEY, '***') if WU_API_KEY else msg}")
        self.cond_error = "; ".join(errors) or "no conditions source configured"

    def pressure_trend(self):
        """+1 rising, -1 falling, 0 steady (0.02 inHg over ~3 hours), None if not enough history."""
        h = [x for x in self.pressure_hist if time.time() - x[0] < 3.5 * 3600]
        if len(h) < 2 or h[-1][0] - h[0][0] < 1800:
            return None
        d = h[-1][1] - h[0][1]
        return 1 if d > 0.02 else -1 if d < -0.02 else 0

    def _alerts(self):
        feats = self._get(f"https://api.weather.gov/alerts/active?point={HOME_LAT:.4f},{HOME_LON:.4f}").json()
        out = []
        for f in feats.get("features", []):
            pr = f["properties"]
            out.append({"id": pr.get("id"), "event": pr.get("event", "Alert"), "severity": pr.get("severity"),
                        "headline": pr.get("headline") or "", "desc": pr.get("description") or "",
                        "instr": pr.get("instruction") or "", "expires": parse_iso(pr.get("ends") or pr.get("expires"))})
        out.sort(key=lambda a: (NWS_SEVERITY.get(a["severity"], 4), "Warning" not in a["event"]))
        self.alerts = out
        for a in out:
            if a["event"].endswith("Warning") and a["severity"] in ("Extreme", "Severe") \
                    and a["id"] not in self._seen_warnings:
                self._seen_warnings.add(a["id"])
                self.wake_request = True

    def _faa(self):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(self.session.get("https://nasstatus.faa.gov/api/airport-status-information",
                                              timeout=20).content)
        out = {}
        for dt in root.findall("Delay_type"):
            name = (dt.findtext("Name") or "").strip()
            if "Closure" in name:
                continue                                   # mostly long-running NOTAMs, not delays
            for el in dt.iter():
                arpt = el.findtext("ARPT")
                if not arpt or el.find("ARPT") is None:
                    continue
                reason = (el.findtext("Reason") or "").replace("WX:", "weather: ").strip().lower()
                if "Ground Stop" in name:
                    txt = "Ground stop" + (f" until {el.findtext('End_Time')}" if el.findtext("End_Time") else "")
                elif "Ground Delay" in name:
                    txt = f"Ground delay program, avg {el.findtext('Avg') or '?'}"
                else:
                    ad = el.find("Arrival_Departure")
                    if ad is not None:
                        txt = f"{ad.get('Type', 'Arrival/departure')} delays {ad.findtext('Min') or ''}" \
                              f"-{ad.findtext('Max') or ''}"
                    else:
                        txt = name
                out.setdefault(arpt.strip().upper(), []).append(txt + (f" ({reason})" if reason else ""))
        self.faa = out


# ------------------------------------------------------------------ logbook (sightings history)
class Logbook(threading.Thread):
    """SQLite history of every plane that passes over home. All DB work happens on this thread."""
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS passes(id INTEGER PRIMARY KEY, hex TEXT, reg TEXT, callsign TEXT, airline TEXT,
        type TEXT, typedesc TEXT, category TEXT, mil INTEGER, first_seen REAL, last_seen REAL, min_dist REAL,
        min_alt INTEGER, min_slant REAL, orig TEXT, dest TEXT, orig_dist REAL, dest_dist REAL, day TEXT);
    CREATE INDEX IF NOT EXISTS passes_day ON passes(day);
    CREATE INDEX IF NOT EXISTS passes_hex ON passes(hex, last_seen);
    CREATE TABLE IF NOT EXISTS types(type TEXT PRIMARY KEY, typedesc TEXT, first_seen REAL, example TEXT);
    """

    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.events = queue.Queue()
        self.want_stats = threading.Event()
        self.stats = None
        self.started = time.time()
        self.batches = 0

    def run(self):
        os.makedirs(os.path.dirname(LOG_DB), exist_ok=True)
        db = sqlite3.connect(LOG_DB)
        db.executescript(self.SCHEMA)
        self.fresh = db.execute("SELECT COUNT(*) FROM types").fetchone()[0] == 0
        self.active = {h: {"id": i, "last": ls, "slant": ms, "orig": o}
                       for h, i, ls, ms, o in db.execute(
                           "SELECT hex, id, last_seen, min_slant, orig FROM passes WHERE last_seen > ?",
                           (time.time() - PASS_GAP,))}
        stats_at = 0
        while True:
            try:
                item = self.q.get(timeout=2)
            except queue.Empty:
                item = None
            try:
                if item:
                    self._log(db, *item)
                if self.want_stats.is_set() and time.time() - stats_at > 15:
                    self.stats = self._stats(db)
                    stats_at = time.time()
                    self.want_stats.clear()
            except Exception as e:  # noqa: BLE001 - never let the logbook take the display down
                print("logbook error:", e)

    def _log(self, db, t, rows):
        day = time.strftime("%Y-%m-%d", time.localtime(t))
        new_types = []
        for r in rows:
            slant = math.hypot(r["dist"] * 5280, r["alt"] or 0)
            a = self.active.get(r["hex"])
            if a and t - a["last"] < PASS_GAP:
                a["last"] = t
                sets, args = ["last_seen=?"], [t]
                if slant < a["slant"]:
                    a["slant"] = slant
                    sets += ["min_dist=?", "min_alt=?", "min_slant=?"]
                    args += [r["dist"], r["alt"], slant]
                if r["orig"] and not a["orig"]:
                    a["orig"] = r["orig"]
                    sets += ["orig=?", "dest=?", "orig_dist=?", "dest_dist=?", "airline=?"]
                    args += [r["orig"], r["dest"], r["orig_dist"], r["dest_dist"], r["airline"]]
                if r["type"]:
                    sets += ["type=COALESCE(NULLIF(type,''),?)", "typedesc=COALESCE(NULLIF(typedesc,''),?)"]
                    args += [r["type"], r["typedesc"]]
                db.execute(f"UPDATE passes SET {', '.join(sets)} WHERE id=?", args + [a["id"]])
            else:
                cur = db.execute(
                    "INSERT INTO passes(hex, reg, callsign, airline, type, typedesc, category, mil, first_seen, "
                    "last_seen, min_dist, min_alt, min_slant, orig, dest, orig_dist, dest_dist, day) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (r["hex"], r["reg"], r["callsign"], r["airline"], r["type"], r["typedesc"], r["category"],
                     int(r["mil"]), t, t, r["dist"], r["alt"], slant, r["orig"], r["dest"], r["orig_dist"],
                     r["dest_dist"], day))
                self.active[r["hex"]] = {"id": cur.lastrowid, "last": t, "slant": slant, "orig": r["orig"]}
            if r["type"]:
                cur = db.execute("INSERT OR IGNORE INTO types(type, typedesc, first_seen, example) VALUES (?,?,?,?)",
                                 (r["type"], r["typedesc"], t, r["reg"] or r["callsign"]))
                if cur.rowcount:
                    new_types.append(r)
                elif r["typedesc"]:
                    db.execute("UPDATE types SET typedesc=? WHERE type=? AND COALESCE(typedesc,'')=''",
                               (r["typedesc"], r["type"]))
        db.commit()
        self.batches += 1
        quiet_start = self.batches <= 1 or (self.fresh and time.time() - self.started < 600)
        if new_types and not quiet_start:
            self.events.put(new_types)
        for h in [h for h, a in self.active.items() if t - a["last"] > PASS_GAP]:
            del self.active[h]

    def _stats(self, db):
        q = lambda sql, *a: db.execute(sql, a).fetchall()   # noqa: E731
        today = time.strftime("%Y-%m-%d")
        st = {"today": today}
        st["today_count"], st["today_types"], st["today_mil"] = q(
            "SELECT COUNT(*), COUNT(DISTINCT NULLIF(type,'')), COALESCE(SUM(mil),0) FROM passes WHERE day=?",
            today)[0]
        hours = dict(q("SELECT strftime('%H', first_seen, 'unixepoch', 'localtime'), COUNT(*) FROM passes "
                       "WHERE day=? GROUP BY 1", today))
        st["busiest_hour"] = int(max(hours, key=hours.get)) if hours else None
        per_day = dict(q("SELECT day, COUNT(*) FROM passes WHERE first_seen > ? GROUP BY day",
                         time.time() - 15 * 86400))
        st["days"] = [(time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400)),) for i in range(13, -1, -1)]
        st["days"] = [(d, per_day.get(d, 0)) for (d,) in st["days"]]
        st["total"], st["since"] = q("SELECT COUNT(*), MIN(first_seen) FROM passes")[0]
        cols = "COALESCE(NULLIF(callsign,''), reg, hex), type, min_dist, min_alt, first_seen, orig, dest, " \
               "orig_dist, dest_dist"
        st["closest"] = (q(f"SELECT {cols} FROM passes WHERE min_alt > 0 ORDER BY min_slant LIMIT 1") or [None])[0]
        st["far_orig"] = (q(f"SELECT {cols} FROM passes WHERE orig_dist IS NOT NULL ORDER BY orig_dist DESC LIMIT 1")
                          or [None])[0]
        st["far_dest"] = (q(f"SELECT {cols} FROM passes WHERE dest_dist IS NOT NULL ORDER BY dest_dist DESC LIMIT 1")
                          or [None])[0]
        st["types_total"] = q("SELECT COUNT(*) FROM types")[0][0]
        st["newest"] = q("SELECT type, typedesc, first_seen FROM types ORDER BY first_seen DESC LIMIT 6")
        st["top_types"] = q("SELECT type, MAX(typedesc), COUNT(*) FROM passes WHERE type != '' "
                            "GROUP BY type ORDER BY 3 DESC LIMIT 6")
        st["top_airlines"] = q("SELECT COALESCE(MAX(airline), substr(callsign,1,3)), COUNT(*) FROM passes "
                               "WHERE day=? AND callsign GLOB '[A-Z][A-Z][A-Z][0-9]*' GROUP BY substr(callsign,1,3) "
                               "ORDER BY 2 DESC LIMIT 5", today)
        return st


# ------------------------------------------------------------------ weather overlays
class Weather(threading.Thread):
    """Builds radar / satellite / label overlays matching a MapLayer's geometry, in the background."""
    # kind: (url, max zoom, refresh seconds, zoom offset, disk-cache dir or None)
    KINDS = {
        "radar": (WX_RADAR_URL, 10, 300, -1, None),
        "sat": (WX_SAT_URL, 7, 600, 0, None),
        "labels": (TILE_LAYERS[1][2], 16, 7 * 86400, 0, "labels"),
    }
    for _m in RADAR_LOOP_MINUTES:      # IEM keeps 5-minute-old composites as separate layers
        KINDS[f"radar-m{_m:02d}"] = (WX_RADAR_URL.replace("nexrad-n0q-900913", f"nexrad-n0q-900913-m{_m:02d}m"),
                                    10, 300, -1, None)

    def __init__(self, session):
        super().__init__(daemon=True)
        self.session = session
        self.cache = {}            # key -> [built_at, surface, last_used]
        self.pending = set()
        self.q = queue.Queue()
        self.sat_latest = None       # newest GOES frame time GIBS has (it runs ~30-60 min behind)
        self.iem_down_until = 0.0    # Iowa State radar unreachable: use NOAA's backup until then
        self.radar_src = "iem"       # "iem" or "noaa" - which one the live radar layer came from
        self._sat_probe_at = 0.0

    def info(self, kind):
        if kind.startswith("sat@"):    # a past GOES frame: "sat@2026-12-06T07:00:00Z" (never changes)
            url, maxz, _, dz, disk = self.KINDS["sat"]
            return url.replace("/default/default/", f"/default/{kind[4:]}/"), maxz, 86400, dz, disk
        return self.KINDS[kind]

    def sat_times(self):
        """ISO times for the satellite loop, oldest first; None until the newest frame has been found."""
        if time.time() - self._sat_probe_at > 600:
            self._sat_probe_at = time.time()
            threading.Thread(target=self._probe_sat, daemon=True).start()
        if not self.sat_latest:
            return None
        return [time.strftime("%Y-%m-%dT%H:%M:00Z",
                              time.gmtime(self.sat_latest - k * SAT_LOOP_STEP_MIN * 60))
                for k in range(SAT_LOOP_FRAMES - 1, -1, -1)]

    def _probe_sat(self):
        wait_awake()
        step = SAT_LOOP_STEP_MIN * 60
        t = int(time.time() // step * step)
        for _ in range(18):            # look back up to 3 hours
            stamp = time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(t))
            try:
                url = self.info("sat@" + stamp)[0].format(z=3, x=2, y=3)
                if self.session.get(url, timeout=15).status_code == 200:
                    self.sat_latest = t - step     # one frame back: NASA fills in the newest frame's tiles over time
                    return
            except Exception:  # noqa: BLE001
                self._sat_probe_at = time.time() - 540    # network hiccup: try again in a minute
                return
            t -= step

    def get(self, kind, layer):
        key = (kind, round(layer.lat, 4), round(layer.lon, 4), round(layer.mpp, 2), layer.rect.size,
               (layer.center[0] - layer.rect.x, layer.center[1] - layer.rect.y))
        now = time.time()
        ent = self.cache.get(key)
        if (ent is None or now - ent[0] > self.info(kind)[2]) and key not in self.pending:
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

    def _radar_tile(self, kind, z, x, y):
        """Radar from Iowa State; if their server is down, NOAA's MRMS mosaic for the live frame."""
        if time.time() >= self.iem_down_until:
            try:
                r = self.session.get(self.info(kind)[0].format(z=z, x=x, y=y), timeout=8)
                if r.status_code < 500:
                    r.raise_for_status()           # a 404 is just a missing tile, not an outage
                    if kind == "radar" and self.radar_src != "iem":
                        print("radar: Iowa State is back, leaving the NOAA backup")
                    if kind == "radar":
                        self.radar_src = "iem"
                    return pygame.image.load(io.BytesIO(r.content), "tile.png")
                raise requests.HTTPError(f"{r.status_code} from Iowa State")
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
                if isinstance(e, requests.HTTPError) and "from Iowa State" not in str(e):
                    raise
                print(f"radar: Iowa State unreachable ({type(e).__name__}); using NOAA backup "
                      f"for {IEM_RETRY_S // 60} min")
                self.iem_down_until = time.time() + IEM_RETRY_S
        if kind != "radar":
            raise RuntimeError("past radar frames need Iowa State")   # loop just holds on the live frame
        size = 2 * math.pi * 6378137.0 / 2 ** z
        x0, y1 = -math.pi * 6378137.0 + x * size, math.pi * 6378137.0 - y * size
        bbox = f"{x0:.1f},{y1 - size:.1f},{x0 + size:.1f},{y1:.1f}"
        r = self.session.get(WX_RADAR_BACKUP_WMS.format(bbox=bbox), timeout=15)
        r.raise_for_status()
        if not r.headers.get("Content-Type", "").startswith("image/"):
            raise RuntimeError("NOAA radar returned an error page")
        self.radar_src = "noaa"
        return pygame.image.load(io.BytesIO(r.content), "tile.png")

    def _tile(self, kind, z, x, y):
        if kind.startswith("radar"):
            return self._radar_tile(kind, z, x, y)
        url, _, _, _, disk = self.info(kind)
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
        _, maxz, _, dz, _ = self.info(kind)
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
        elif kind.startswith("radar"):
            surf.set_alpha(225)
        return surf


class WxMapData:
    """NWS warning outlines (IEM WMS image) and an Open-Meteo wind/temperature grid for the WX MAP tab."""

    def __init__(self, session):
        self.session = session
        self.warn = {}          # key -> (time, surface)
        self.grid = {}          # key -> (time, [points])
        self.pending = set()
        self.error = None
        self.retry_at = {}      # "warn"/"grid" -> don't try again before this (backoff after a failure)

    @staticmethod
    def _key(layer):
        return (round(layer.lat, 3), round(layer.lon, 3), round(layer.mpp, 1))

    def _spawn(self, key, fn, *args):
        if key in self.pending or time.time() < self.retry_at.get(key[0], 0):
            return
        self.pending.add(key)

        def run():
            try:
                wait_awake()
                fn(*args)
                self.error = None
            except Exception as e:  # noqa: BLE001
                self.error = type(e).__name__
                wait = 900 if "429" in str(e) else 120      # rate-limited: back way off
                self.retry_at[key[0]] = time.time() + wait
                print(f"wx map {key[0]} failed ({type(e).__name__}); retrying in {wait // 60} min")
            finally:
                self.pending.discard(key)
        threading.Thread(target=run, daemon=True).start()

    def warnings(self, layer):
        key = ("warn",) + self._key(layer)
        ent = self.warn.get(key)
        if ent is None or time.time() - ent[0] > WARN_REFRESH_S:
            self._spawn(key, self._fetch_warn, key, layer)
        return ent[1] if ent else None

    def _fetch_warn(self, key, layer):
        rr = layer.rect
        R = 6378137.0
        lat0, lon0 = layer.unproject(rr.left, rr.bottom)
        lat1, lon1 = layer.unproject(rr.right, rr.top)
        mx = lambda lo: math.radians(lo) * R                                                     # noqa: E731
        my = lambda la: R * math.log(math.tan(math.pi / 4 + math.radians(la) / 2))              # noqa: E731
        bbox = f"{mx(lon0):.0f},{my(lat0):.0f},{mx(lon1):.0f},{my(lat1):.0f}"
        r = self.session.get(WARN_WMS.format(bbox=bbox, w=rr.w, h=rr.h), timeout=20)
        r.raise_for_status()
        img = pygame.image.load(io.BytesIO(r.content), "warn.png")
        surf = pygame.Surface(img.get_size(), pygame.SRCALPHA)
        surf.blit(img, (0, 0))
        thick = surf.copy()                       # the WMS draws 1 px outlines; fatten them so they read
        for dx, dy in ((1, 0), (0, 1), (1, 1)):
            thick.blit(surf, (dx, dy))
        self.warn[key] = (time.time(), thick)
        for k in [k for k in self.warn if k != key][:-4]:
            self.warn.pop(k, None)

    def points(self, layer):
        key = ("grid",) + self._key(layer)
        ent = self.grid.get(key)
        if ent is None or time.time() - ent[0] > WIND_REFRESH_S:
            self._spawn(key, self._fetch_grid, key, layer)
        return ent[1] if ent else None

    def _fetch_grid(self, key, layer):
        rr = layer.rect
        cols, rows = WIND_GRID
        pts = []
        for j in range(rows):
            for i in range(cols):
                sx = rr.x + (i + 0.5) * rr.w / cols
                sy = rr.y + 24 + (j + 0.5) * (rr.h - 70) / rows      # clear of the loop strip and credits
                pts.append(layer.unproject(sx, sy))
        url = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(f"{a:.3f}" for a, _ in pts)
               + "&longitude=" + ",".join(f"{b:.3f}" for _, b in pts)
               + "&current=temperature_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m"
               "&wind_speed_unit=mph&temperature_unit=fahrenheit")
        r = self.session.get(url, timeout=20)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict):
            data = [data]
        out = []
        for (la, lo), d in zip(pts, data):
            c = d.get("current") or {}
            out.append({"lat": la, "lon": lo, "temp": c.get("temperature_2m"), "wind": c.get("wind_speed_10m"),
                        "dir": c.get("wind_direction_10m"), "gust": c.get("wind_gusts_10m")})
        self.grid[key] = (time.time(), out)
        for k in [k for k in self.grid if k != key][:-4]:
            self.grid.pop(k, None)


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
    """Reads the USB touchscreen directly via evdev and queues ("down"|"move"|"up", x, y), x/y in 0..1."""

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
                pending = None          # "down" / "up" waiting for the end of this report
                held = moved = False
                for ev in dev.read_loop():
                    if ev.type == e.EV_ABS:
                        if ev.code in (e.ABS_X, e.ABS_MT_POSITION_X):
                            x = norm(ev.code, ev.value)
                            moved = True
                        elif ev.code in (e.ABS_Y, e.ABS_MT_POSITION_Y):
                            y = norm(ev.code, ev.value)
                            moved = True
                    elif ev.type == e.EV_KEY and ev.code in (e.BTN_TOUCH, e.BTN_LEFT):
                        pending = "down" if ev.value else "up"
                    elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT and x is not None and y is not None:
                        pt = (min(max(x, 0), 1), min(max(y, 0), 1))
                        if pending == "down" and not held:
                            held = True
                            self.q.put(("down",) + pt)
                        elif pending == "up" and held:
                            held = False
                            self.q.put(("up",) + pt)
                        elif held and moved:
                            self.q.put(("move",) + pt)
                        pending, moved = None, False
            except Exception as ex:  # noqa: BLE001 - unplugged etc.; keep retrying
                print("touch error:", ex)
                time.sleep(3)


# ------------------------------------------------------------------ the app
PLANE_SHAPE = [(0, -10), (1.5, -7), (2, -2), (10, 2), (10, 4), (2, 2.5), (1.5, 7), (5, 9.5), (5, 11),
               (0, 10), (-5, 11), (-5, 9.5), (-1.5, 7), (-2, 2.5), (-10, 4), (-10, 2), (-2, -2), (-1.5, -7)]
TABS = ["wxmap", "weather", "radar", "list", "ships", "follow", "log", "sky"]   # bottom bar, left to right
VIEWS = TABS + ["detail"]
PLANE_VIEWS = {"radar", "list", "follow", "sky", "detail", "places"}   # screens that show live planes     # DETAIL opens by tapping a plane on the radar or list; no tab of its own
TAB_LABELS = {"log": "LOGBOOK", "wxmap": "WX MAP"}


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
            "huge": font(124, True), "xsb": font(14, True),
        }
        session = make_session()
        self.store = Store()
        self.lookups = Lookups(session, offline=args.demo)
        self.shipfeed = ShipFeed(session)
        self.shipfeed.start()
        self.weather = Weather(session)
        self.wxdata = WxMapData(session)
        self.weather.start()
        self.follow = FollowWatcher(session)
        self.follow.start()
        self.wx = WxService(session)
        self.wx.start()
        self.satellites = Satellites(session)
        self.satellites.start()
        self.sky = SkyCatalog(session)
        self.sky.start()
        self.sky_layer = None          # (made_at, surface, named-star labels)
        self.sky_sats = (0, [])
        self.wx_dismissed = set()
        self.wx_open = None
        self.last_plane_seen = time.time()
        self.quiet_suppress = 0
        self.logbook = Logbook()
        if not args.demo:                 # don't pollute the real logbook with fake planes
            self.logbook.start()
        self.last_log = 0
        self.asleep = False
        self.sched_slept = False
        self.sys_page = "display"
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
        self.wxm_center = None          # WX MAP follows the radar's center until you drag it
        self.wxm_range = WXMAP_RANGE_MI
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
        self.wxm_rect = pygame.Rect(0, self.TOP_H, SCREEN_W, content_h)     # WX MAP: full width
        self.wxm_ctr = self.wxm_rect.center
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
        self.gest = None             # finger currently on the glass: {"start", "drag"}
        self.drag_off = None         # (dx, dy) while dragging a map
        self.map_fallback = {}       # "radar"/"ships" -> (old surface, offset) until the new map loads
        self.photo_cache = {}
        self.banner_on = False
        self._text_cache = {}

    @property
    def map(self):
        """Map layer for the current center + range (cached, so flipping back is instant)."""
        key = (round(CENTER["lat"], 4), round(CENTER["lon"], 4), RANGE_MI, UI["basemap"])
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.radar_rect, self.center, self.radius, MAP_TILES,
                                          style=UI["basemap"])
        return m

    @property
    def ship_map(self):
        key = ("ships", self.ship_center, self.ship_range, UI["basemap"])
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.radar_rect, self.center, self.radius, MAP_TILES,
                                          lat=self.ship_center[0], lon=self.ship_center[1],
                                          range_mi=self.ship_range, style=UI["basemap"])
        return m

    @property
    def wxm_map(self):
        lat, lon = self.wxm_center or (CENTER["lat"], CENTER["lon"])
        key = ("wxm", round(lat, 4), round(lon, 4), self.wxm_range, UI["basemap"])
        m = self.maps.get(key)
        if m is None:
            if len(self.maps) >= 6:
                self.maps.pop(next(iter(self.maps)))
            m = self.maps[key] = MapLayer(self.session, self.wxm_rect, self.wxm_ctr, self.radius, MAP_TILES,
                                          lat=lat, lon=lon, range_mi=self.wxm_range, style=UI["basemap"])
        return m

    def go_to_sleep(self, scheduled=False):
        if self.asleep:
            return
        self.sched_slept = scheduled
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
        self.sched_slept = False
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

    def plane_group(self, p):
        for key, _, codes in CAT_GROUPS:
            if codes and p.get("category") in codes:
                return key
        return "other"

    def important(self, p):
        return (p["emerg"] or p["mil"] or self.followed(p) or p["hex"] == self.selected
                or (self.track and p["hex"] == self.track["hex"]))

    def apply_filters(self, planes):
        out = []
        wide = wide_view()
        for p in planes:
            if p["emerg"] or self.followed(p) or (self.track and p["hex"] == self.track["hex"]):
                out.append(p)
                continue
            if wide and not (is_big(p) or self.important(p)):
                continue                   # regional view: no small fry
            if not FILT[self.plane_group(p)]:
                continue
            if not p["ground"] and p["alt"] is not None and not (FILT["min_alt"] <= p["alt"] <= FILT["max_alt"]):
                continue
            if FILT["no_route"]:
                cs = p["callsign"]
                if not cs or (cs in self.lookups.routes and not self.route_codes(p)):
                    continue       # lookup finished and there's no believable route
            out.append(p)
        return out

    def toggle(self, store, key):
        store[key] = not store[key]
        save_settings()

    def cycle(self, store, key, steps):
        i = steps.index(store[key]) if store[key] in steps else -1
        store[key] = steps[(i + 1) % len(steps)]
        save_settings()

    @staticmethod
    def in_sleep_window(t=None):
        h = time.localtime(t).tm_hour
        a, b = UI["sched_start"], UI["sched_end"]
        return (a <= h < b) if a < b else (h >= a or h < b) if a != b else False

    def checkbox(self, x, y, label, on, fn, font="mb", maxw=None):
        scr = self.screen
        cb = pygame.Rect(x, y, 26, 26)
        pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, cb, border_radius=5)
        pygame.draw.rect(scr, ACCENT if on else GRID, cb, 2, border_radius=5)
        if on:
            pygame.draw.lines(scr, (255, 255, 255), False,
                              [(cb.x + 5, cb.y + 13), (cb.x + 11, cb.y + 19), (cb.x + 21, cb.y + 7)], 3)
        lr = self.text(label, font, TEXT if on else DIM, (cb.right + 10, cb.centery + 1), "midleft", maxw=maxw)
        self.hit(pygame.Rect(x - 6, y - 8, lr.right - x + 16, cb.h + 16), fn)
        return lr

    def value_button(self, r, title, value, fn, active=True):
        pygame.draw.rect(self.screen, PANEL2, r, border_radius=8)
        pygame.draw.rect(self.screen, ACCENT if active else GRID, r, 1, border_radius=8)
        self.text(title, "xs", DIM, (r.x + 10, r.y + 5))
        self.text(value, "sb", TEXT if active else DIM, (r.x + 10, r.y + 22), maxw=r.w - 16)
        self.hit(r, fn)

    def toggle_sweep(self):
        UI["sweep"] = not UI["sweep"]
        save_settings()

    def wx_layers(self):
        return WXMAP if self.view == "wxmap" else WX

    def toggle_wx(self, key):
        L = self.wx_layers()
        L[key] = not L[key]
        if key == "loop" and L["loop"] and not (L["radar"] or L["sat"]):
            L["radar"] = True              # nothing to animate yet: start with the radar
        if key in ("radar", "sat") and not (L["radar"] or L["sat"]):
            L["loop"] = False
        save_settings()

    @staticmethod
    def loop_pick(frames):
        """frames: [(label, surface or None)] oldest first -> (index, label, surface, loaded indexes) to show now."""
        ready = [(i, lab, f) for i, (lab, f) in enumerate(frames) if f is not None]
        if not ready:
            return None
        n = len(frames)
        t = time.time() % (n * RADAR_LOOP_FRAME_S + RADAR_LOOP_HOLD_S)
        want = min(n - 1, int(t / RADAR_LOOP_FRAME_S))
        i, lab, f = max((r for r in ready if r[0] <= want), default=ready[0], key=lambda r: r[0])
        return i, lab, f, {r[0] for r in ready}

    def radar_loop_frames(self, layer):
        frames = [(f"-{m} min", self.weather.get(f"radar-m{m:02d}", layer)) for m in RADAR_LOOP_MINUTES]
        return frames + [("Now", self.weather.get("radar", layer))]

    def sat_loop_frames(self, layer):
        times = self.weather.sat_times()
        if not times:
            return None
        out = []
        for t in times:
            local = time.strftime("%I:%M %p", time.localtime(calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M:00Z"))))
            out.append((local.lstrip("0"), self.weather.get("sat@" + t, layer)))
        return out

    def draw_loop_strip(self, rr, n, i, loaded, text):
        scr = self.screen
        x0, y0 = rr.x + 10, rr.bottom - 30
        tw = self.f["xs"].size(text)[0]
        box = pygame.Rect(x0 - 6, y0 - 8, n * 12 + tw + 18, 26)
        sh = pygame.Surface(box.size, pygame.SRCALPHA)
        sh.fill((0, 0, 0, 150))
        scr.blit(sh, box.topleft)
        for k in range(n):
            col = ACCENT if k == i else ((120, 130, 145) if k in loaded else (55, 62, 72))
            pygame.draw.rect(scr, col, (x0 + k * 12, y0 + (0 if k == i else 3), 8, 10 if k == i else 4))
        self.text(text, "xs", TEXT, (x0 + n * 12 + 6, y0 + 5), "midleft")

    def draw_wx(self, layer, rr, layers=None):
        """Satellite under, radar over, labels back on top of the satellite. Call with clip set to rr.
        With Loop on, whichever of the two are checked animate."""
        scr = self.screen
        L = layers or WX
        waiting, strip = [], []
        self.loop_t = None
        sat_loop = self.sat_loop_frames(layer) if (L["sat"] and L["loop"]) else None
        sat_pick = self.loop_pick(sat_loop) if sat_loop else None
        if L["sat"] and sat_pick:
            scr.blit(sat_pick[2], rr.topleft)
            lab = self.weather.get("labels", layer)
            if lab:
                scr.blit(lab, rr.topleft)
            strip.append(("Sat " + sat_pick[1], sat_pick, len(sat_loop)))
            if not L["radar"] and sat_pick[0] < len(sat_loop) - 1:   # sat-only loop: planes follow its clock
                self.loop_t = self.weather.sat_latest - (len(sat_loop) - 1 - sat_pick[0]) * SAT_LOOP_STEP_MIN * 60
        elif L["sat"]:
            sat = self.weather.get("sat", layer)
            if L["loop"]:
                waiting.append("satellite loop")
            if sat:
                scr.blit(sat, rr.topleft)
                lab = self.weather.get("labels", layer)
                if lab:
                    scr.blit(lab, rr.topleft)
            else:
                waiting.append("satellite")
        if L["radar"] and L["loop"]:
            frames = self.radar_loop_frames(layer)
            pick = self.loop_pick(frames)
            if pick:
                scr.blit(pick[2], rr.topleft)
                strip.insert(0, ("Radar " + pick[1], pick, len(frames)))
                mins = (RADAR_LOOP_MINUTES + [0])[pick[0]]
                self.loop_t = time.time() - mins * 60 if mins else None
            else:
                waiting.append("radar loop")
        elif L["radar"]:
            rad = self.weather.get("radar", layer)
            if rad:
                scr.blit(rad, rr.topleft)
            else:
                waiting.append("radar")
        if strip:
            _, (i, _, _, loaded), n = strip[0]
            text = "   ".join(lab + ("" if len(p[3]) == m else f" ({len(p[3])}/{m})") for lab, p, m in strip)
            self.draw_loop_strip(rr, n, i, loaded, text)
        if waiting:
            self.text("Loading " + " + ".join(waiting) + ELL, "s", ACCENT, (rr.centerx, rr.bottom - 52), "center")

    def credit(self):
        sat = UI["basemap"] == "sat"
        radar = WX_RADAR_BACKUP_CREDIT if self.weather.radar_src == "noaa" else WX_CREDIT["radar"]
        parts = [SAT_MAP_CREDIT if sat else MAP_CREDIT] + \
            [radar if k == "radar" else WX_CREDIT[k] for k in ("radar", "sat") if WX[k]]
        return "   ".join(parts) if len(parts) == 1 else ("Imagery: Esri   " if sat else "Map: Esri   ") + "   ".join(parts[1:])

    def toggle_basemap(self):
        # keep the current picture up until the other style's tiles arrive
        for which, m in (("radar", self.map), ("ships", self.ship_map), ("wxmap", self.wxm_map)):
            if m.surface:
                self.map_fallback[which] = (m.surface, (0, 0))
        UI["basemap"] = "dark" if UI["basemap"] == "sat" else "sat"
        save_settings()

    def draw_basemap_button(self, rr):
        """Google-Maps-style layer chip floating on the map: a little preview of the other style."""
        to_sat = UI["basemap"] != "sat"
        y = rr.y + 10 + (self.BANNER_H if self.banner_on else 0)
        r = pygame.Rect(rr.right - 86, y, 76, 76)
        thumb = self.basemap_thumb(to_sat, r.size)
        scr = self.screen
        if thumb:
            scr.blit(thumb, r.topleft)
        else:
            pygame.draw.rect(scr, (40, 70, 45) if to_sat else (38, 40, 44), r, border_radius=10)
        lab = pygame.Rect(r.x, r.bottom - 24, r.w, 24)
        shade = pygame.Surface(lab.size, pygame.SRCALPHA)
        shade.fill((0, 0, 0, 150))
        scr.blit(shade, lab.topleft)
        self.text("Satellite" if to_sat else "Map", "xs", (255, 255, 255), lab.center, "center")
        pygame.draw.rect(scr, (255, 255, 255), r, 2, border_radius=6)
        self.hit(r.inflate(8, 8), self.toggle_basemap)

    def basemap_thumb(self, to_sat, size):
        """Crop of the other style's map around the center (once loaded) for the chip's picture."""
        key = ("thumb", to_sat)
        th = self.photo_cache.get(key)
        if th:
            return th
        for k, m in self.maps.items():
            if len(k) >= 4 and k[-1] == ("sat" if to_sat else "dark") and m.surface:
                cx, cy = self.center[0] - self.radar_rect.x, self.center[1] - self.radar_rect.y
                src = pygame.Rect(0, 0, size[0] * 2, size[1] * 2)
                src.center = (cx, cy)
                th = pygame.transform.smoothscale(m.surface.subsurface(src.clip(m.surface.get_rect())), size)
                self.photo_cache[key] = th
                return th
        if not getattr(self, "_thumb_req", {}).get(to_sat):   # build the other style once, quietly, for the chip
            self._thumb_req = getattr(self, "_thumb_req", {})
            self._thumb_req[to_sat] = True
            st = "sat" if to_sat else "dark"
            self.maps[(round(CENTER["lat"], 4), round(CENTER["lon"], 4), RANGE_MI, st)] = MapLayer(
                self.session, self.radar_rect, self.center, self.radius, MAP_TILES, style=st)
        return None

    def step_range(self, d):
        if self.view == "wxmap":
            i = WXMAP_RANGE_STEPS.index(self.wxm_range) if self.wxm_range in WXMAP_RANGE_STEPS else 0
            self.wxm_range = WXMAP_RANGE_STEPS[max(0, min(len(WXMAP_RANGE_STEPS) - 1, i + d))]
            return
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

    def blit_map(self, which, m, rr):
        if m.surface:
            self.map_fallback.pop(which, None)
            self.screen.blit(m.surface, rr.topleft)
        elif which in self.map_fallback:      # new spot still loading: keep showing the old map, shifted
            surf, (dx, dy) = self.map_fallback[which]
            self.screen.blit(surf, (rr.x + dx, rr.y + dy))

    def apply_drag(self, rr):
        """While a finger drags the map, slide everything drawn in the map area along with it."""
        if not self.drag_off:
            return
        dx, dy = self.drag_off
        snap = self.screen.subsurface(rr).copy()
        self.screen.fill(BG, rr)
        self.screen.blit(snap, (rr.x + dx, rr.y + dy))

    def finish_drag(self, dx, dy):
        which = self.view if self.view in ("ships", "wxmap") else "radar"
        cx, cy = self.wxm_ctr if which == "wxmap" else self.center
        m = {"ships": self.ship_map, "wxmap": self.wxm_map}.get(which) or self.map
        if m.surface:
            self.map_fallback[which] = (m.surface, (dx, dy))
        elif which in self.map_fallback:
            surf, (ox, oy) = self.map_fallback[which]
            self.map_fallback[which] = (surf, (ox + dx, oy + dy))
        lat, lon = m.unproject(cx - dx, cy - dy)
        if which == "ships":
            self.ship_center = (lat, lon)
        elif which == "wxmap":
            self.wxm_center = (lat, lon)
        else:
            if self.track:
                self.stop_track(manual=True, quiet=True)
            set_center(lat, lon, f"{lat:.3f}, {lon:.3f}")

    # touch gestures: a tap fires on release; a slide that starts on the map pans it
    DRAG_PX = 14

    def touch_down(self, pos):
        self.last_touch = time.time()
        if self.asleep:
            self.gest = None
            self.tap(pos)
            return
        self.gest = {"start": pos, "drag": False}

    def touch_move(self, pos):
        g = self.gest
        if not g:
            return
        self.last_touch = time.time()
        dx, dy = pos[0] - g["start"][0], pos[1] - g["start"][1]
        if not g["drag"]:
            if (self.view in ("radar", "ships", "wxmap")
                    and (self.wxm_rect if self.view == "wxmap" else self.radar_rect).collidepoint(g["start"])
                    and math.hypot(dx, dy) > self.DRAG_PX):
                g["drag"] = True
            else:
                return
        self.drag_off = (dx, dy)

    def touch_up(self, pos):
        g, self.gest = self.gest, None
        if not g:
            return
        if g["drag"]:
            self.drag_off = None
            dx, dy = pos[0] - g["start"][0], pos[1] - g["start"][1]
            self.finish_drag(dx, dy)
            self.last_tap = time.time()
        else:
            self.tap(g["start"])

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
        if planes:
            self.last_plane_seen = now
        banner_view = self.view in ("radar", "list", "detail", "sky")
        wxa = next((a for a in self.wx.alerts if ("Warning" in a["event"] or "Watch" in a["event"])
                    and a["id"] not in self.wx_dismissed), None) if banner_view else None
        emerg = [p for p in alerts if p["emerg"]]
        banner = None
        if self.move_mode:
            banner = ("move",)
        elif wxa and "Warning" in wxa["event"]:
            banner = ("wx", wxa)
        elif emerg and banner_view:
            banner = ("planes", alerts)
        elif self.track and banner_view:
            banner = ("track",)
        elif wxa:
            banner = ("wx", wxa)
        elif banner_view and self.iss_banner_text():
            banner = ("iss",)
        elif alerts and banner_view:
            banner = ("planes", alerts)
        self.banner_on = bool(banner) and self.view in ("radar", "list", "detail", "sky")
        quiet = (self.view == "radar" and UI["quiet_auto"] and not self.track and not self.move_mode and not planes
                 and now - self.last_plane_seen > 60 and now > self.quiet_suppress and last_ok)
        if banner and self.view in ("list", "detail", "sky"):
            content.y += self.BANNER_H
            content.h -= self.BANNER_H

        if self.wx_open:
            self.draw_wx_alert(content)
        elif quiet:
            self.draw_quiet(content)
        elif self.view == "radar":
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
        elif self.view == "log":
            self.draw_log(content)
        elif self.view == "sky":
            self.draw_sky(content, self.store.snapshot()[0])
        elif self.view == "weather":
            self.draw_weather(content)
        elif self.view == "wxmap":
            self.draw_wxmap()
        else:
            self.draw_detail(planes, content)

        bw = SCREEN_W if (self.view != "radar" or quiet) else self.radar_rect.w
        if self.wx_open:
            pass
        elif not banner:
            pass
        elif banner[0] == "move":
            self.draw_move_banner()
        elif banner[0] == "wx":
            self.draw_wx_banner(banner[1], bw, now)
        elif banner[0] == "track":
            self.draw_track_banner(planes, bw)
        elif banner[0] == "iss":
            self.draw_iss_banner(bw)
        else:
            self.draw_banner(banner[1], now)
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
        tw = min(self.f["s"].size(name)[0], 90)
        chip = pygame.Rect(x + 10, 6, tw + 40, 32)
        active = self.view == "places"
        pygame.draw.rect(scr, (0, 70, 95) if active else PANEL2, chip, border_radius=8)
        pygame.draw.rect(scr, ACCENT if active else GRID, chip, 1, border_radius=8)
        self.text(name, "s", TEXT, (chip.x + 10, chip.centery + 1), "midleft", maxw=90)
        ax, ay = chip.right - 15, chip.centery
        pygame.draw.polygon(scr, ACCENT, [(ax - 6, ay - 3), (ax + 6, ay - 3), (ax, ay + 4)])
        self.hit(chip.inflate(0, 8), lambda: setattr(self, "view", "places"))

        # weather checkboxes
        bx = chip.right + 16
        top_boxes = () if self.view == "wxmap" else (("radar", "Radar"), ("loop", "Loop"), ("sat", "Sat"))
        for key, label in top_boxes:      # WX MAP has its own buttons on the map
            box = pygame.Rect(bx, 12, 20, 20)
            on = self.wx_layers()[key]
            pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, box, border_radius=4)
            pygame.draw.rect(scr, ACCENT if on else GRID, box, 2, border_radius=4)
            if on:
                pygame.draw.lines(scr, (255, 255, 255), False,
                                  [(box.x + 4, box.y + 10), (box.x + 8, box.y + 15), (box.x + 16, box.y + 5)], 3)
            lr = self.text(label, "s", TEXT if on else DIM, (box.right + 6, box.centery + 1), "midleft")
            self.hit(pygame.Rect(box.x - 6, 2, lr.right - box.x + 12, 40), lambda k=key: self.toggle_wx(k))
            bx = lr.right + 12

        if self.view == "ships":
            steps, cur = SHIP_RANGE_STEPS, self.ship_range
        elif self.view == "wxmap":
            steps, cur = WXMAP_RANGE_STEPS, self.wxm_range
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
        ok = age is not None and age < max(30, poll_every() * 2 + 10)
        status = f"{source} {age:.0f}s" if age is not None else (error or "connecting" + ELL)
        if not ok and error:
            status = error
        sr = self.text(status, "xs", DIM, (cr.left - 16, 23), "midright", maxw=95)
        pygame.draw.circle(self.screen, GOOD if ok else BAD, (sr.left - 10, 22), 5)

    def draw_tabs(self):
        y = SCREEN_H - self.TAB_H
        pygame.draw.rect(self.screen, PANEL, (0, y, SCREEN_W, self.TAB_H))
        w = SCREEN_W // len(TABS)
        for i, v in enumerate(TABS):
            r = pygame.Rect(i * w + 6, y + 8, w - 12, self.TAB_H - 14)
            active = v == self.view
            pygame.draw.rect(self.screen, (0, 70, 95) if active else PANEL2, r, border_radius=10)
            if active:
                pygame.draw.rect(self.screen, ACCENT, r, 2, border_radius=10)
            self.text(TAB_LABELS.get(v, v.upper()), "mb" if len(TABS) <= 7 else "sb", TEXT if active else DIM,
                      r.center, "center")
            self.hit(r, lambda v=v: self.open_tab(v))

    def open_tab(self, v):
        """RADAR and LIST are for local planes: tapping either one snaps back to home at LOCAL_RANGE_MI.
        (Not while auto-tracking a followed plane; the map belongs to that plane until it lands or you STOP.)"""
        self.view = v
        if v in ("radar", "list") and not self.track:
            if (CENTER["lat"], CENTER["lon"]) != (HOME_LAT, HOME_LON):
                set_center(HOME_LAT, HOME_LON, HOME_NAME)
                self.selected = None
            if RANGE_MI != LOCAL_RANGE_MI:
                set_range(LOCAL_RANGE_MI)
            self.move_mode = False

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
        self.blit_map("radar", self.map, rr)
        self.draw_wx(self.map, rr)
        step = next((st for st in (1, 2, 5, 10, 15, 20, 25, 50, 100) if RANGE_MI / st <= 5), 100)
        rings = list(range(step, int(RANGE_MI) + 1, step))
        if not rings or rings[-1] < RANGE_MI:
            rings.append(RANGE_MI)
        if UI["rings"]:
            for v in rings:
                rad = self.radius * v / RANGE_MI
                pygame.draw.circle(scr, GRID, (cx, cy), int(rad), 1)
                self.text(f"{v:g} mi", "xs", GRID, (cx + 4, cy - rad + 2))
            pygame.draw.line(scr, (30, 48, 64), (cx - self.radius, cy), (cx + self.radius, cy))
            pygame.draw.line(scr, (30, 48, 64), (cx, cy - self.radius), (cx, cy + self.radius))
            self.text("N", "sb", GRID, (cx, cy - self.radius - 2), "midbottom")
        if UI["sweep"]:
            self.draw_sweep(cx, cy)
        self.draw_radar_ships(self.map, rr)

        sel = self.selected
        live = planes
        shown, trails_shown = planes, trails
        if self.loop_t:                       # radar/sat loop playing a past frame: planes where they were then
            r = self.store.replay(self.loop_t)
            if r:
                shown, trails_shown = r
        wide = wide_view()
        for p in reversed(shown):             # closest drawn last = on top
            col = alt_color(p)
            imp = self.important(p)
            if wide and not imp:             # regional view: small arrow, no trail or labels
                x, y = self.map.project(p["lat"], p["lon"])
                th = math.radians(p["track"] or 0)
                c, s = math.cos(th), math.sin(th)
                pygame.draw.polygon(scr, col, [(x + 6 * s, y - 6 * c), (x - 4 * c - 4 * s, y - 4 * s + 4 * c),
                                               (x + 4 * c - 4 * s, y + 4 * s + 4 * c)])
                if not self.move_mode:
                    self.hit((x - 14, y - 14, 28, 28), lambda p=p: self.select(p))
                continue
            tr = trails_shown.get(p["hex"], [])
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
        if HAVE_SGP4:
            self.draw_iss_on_map(self.map, rr)

        pygame.draw.circle(scr, HOME, (cx, cy), 5)
        pygame.draw.circle(scr, HOME, (cx, cy), 10, 1)
        if not planes:
            msg = "Clear skies" if last_ok else ("No data - " + error if error else "Connecting" + ELL)
            self.text(msg, "m", DIM, (cx, cy + 40), "center")
        if self.map.surface:
            self.text(self.credit(), "xs", (110, 120, 135), (rr.right - 6, rr.bottom - 4), "bottomright")
        self.apply_drag(rr)
        self.draw_basemap_button(rr)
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

    def log_sample(self, raw_planes, last_ok):
        """Queue a logbook sample: only for home, with fresh data, and not while tracking or moved."""
        now = time.time()
        if now - self.last_log < LOG_EVERY or self.args.demo:
            return
        self.last_log = now
        if self.track or now - last_ok > max(30, poll_every() * 2) or haversine_mi(CENTER["lat"], CENTER["lon"], HOME_LAT, HOME_LON) > 0.1:
            return
        rows = []
        for p in raw_planes:
            if p["ground"] or p["dist"] > LOG_MAX_MI:
                continue
            route = self.route_of(p)
            ok = route and route.get("orig") and route.get("dest") and route_plausible(p, route)
            o, d = (route["orig"], route["dest"]) if ok else (None, None)

            def far(a):
                return haversine_mi(HOME_LAT, HOME_LON, a["lat"], a["lon"]) if a and a.get("lat") is not None else None
            info = self.lookups.aircraft.get(p["hex"]) or {}
            rows.append({"hex": p["hex"], "reg": p["reg"] or info.get("reg") or "", "callsign": p["callsign"],
                         "airline": (route or {}).get("airline") if ok else None,
                         "type": p["type"] or "", "typedesc": info.get("type") or p["desc"] or "",
                         "category": p["category"], "mil": p["mil"], "dist": p["dist"], "alt": p["alt"],
                         "orig": o["code"] if o else None, "dest": d["code"] if d else None,
                         "orig_dist": far(o), "dest_dist": far(d)})
        if rows:
            self.logbook.q.put((now, rows))

    def draw_log(self, area):
        scr = self.screen
        self.logbook.want_stats.set()
        st = self.logbook.stats
        if self.args.demo:
            self.text("The logbook is off in demo mode", "lb", DIM, area.center, "center")
            return
        if not st:
            self.text("Opening the logbook" + ELL, "lb", DIM, area.center, "center")
            return
        x, y = 24, area.y + 12
        self.text("TODAY", "sb", DIM, (x, y))
        r = self.text(f"{st['today_count']:,}", "xxl", TEXT, (x - 2, y + 18))
        self.text("aircraft overhead", "m", DIM, (r.right + 12, r.bottom - 34))
        bits = [f"{st['today_types']} types", f"{st['today_mil']} military"]
        if st["busiest_hour"] is not None:
            bits.append(f"busiest hour {self.fmt_hour(st['busiest_hour'])}")
        self.text("   ".join(bits), "s", DIM, (x, r.bottom + 2))
        # 14-day bar chart
        cy, ch, cw = r.bottom + 34, 96, 576
        self.text("LAST 14 DAYS", "xs", DIM, (x, cy - 4))
        days = st["days"]
        mx = max([c for _, c in days] + [1])
        bw = cw / len(days)
        for i, (d, c) in enumerate(days):
            h = int((ch - 20) * c / mx)
            bx = x + int(i * bw)
            today = d == st["today"]
            pygame.draw.rect(scr, ACCENT if today else (40, 80, 110), (bx + 3, cy + 14 + (ch - 20 - h), int(bw) - 6, h),
                             border_radius=3)
            wd = time.strftime("%a", time.strptime(d, "%Y-%m-%d"))[0]
            self.text(wd, "xs", TEXT if today else DIM, (bx + bw / 2, cy + ch), "center")
            if c and (today or c == mx):
                self.text(str(c), "xs", TEXT, (bx + bw / 2, cy + 14 + (ch - 20 - h) - 9), "center")
        # records
        ry = cy + ch + 18
        self.text("RECORDS", "sb", DIM, (x, ry))
        ry += 28

        def when(t):
            return "today" if time.strftime("%Y-%m-%d", time.localtime(t)) == st["today"] else \
                time.strftime("%b %d", time.localtime(t)).replace(" 0", " ")
        recs = []
        c = st["closest"]
        if c:
            recs.append(("Closest pass", f"{c[0]}  {c[1] or ''}  {c[2]:.1f} mi out, {c[3]:,} ft  ({when(c[4])})"))
        c = st["far_orig"]
        if c:
            recs.append(("Farthest origin", f"{c[0]} from {c[5]}  {c[7]:,.0f} mi away  ({when(c[4])})"))
        c = st["far_dest"]
        if c:
            recs.append(("Farthest destination", f"{c[0]} to {c[6]}  {c[8]:,.0f} mi away  ({when(c[4])})"))
        if not recs:
            recs.append(("", "Records appear as planes pass over."))
        for k, v in recs:
            self.text(k, "xs", DIM, (x, ry))
            self.text(v, "sb", TEXT, (x, ry + 15), maxw=590)
            ry += 42
        # right column: collection
        rx, rw = 650, SCREEN_W - 650 - 24
        pygame.draw.line(scr, PANEL2, (rx - 22, area.y + 10), (rx - 22, area.bottom - 10), 2)
        y = area.y + 12
        self.text("TYPES COLLECTED", "sb", DIM, (rx, y))
        r = self.text(f"{st['types_total']}", "xl", GOLD, (rx, y + 20))
        since = time.strftime("%b %d, %Y", time.localtime(st["since"])) if st["since"] else "-"
        self.text(f"{st['total']:,} passes logged since {since}", "xs", DIM, (r.right + 12, r.centery - 8),
                  maxw=rw - r.w - 12)
        y = r.bottom + 10
        self.text("NEWEST", "xs", DIM, (rx, y))
        y += 18
        for typ, desc, t in st["newest"]:
            self.text(typ, "sb", GOLD, (rx, y))
            self.text(f"{desc or ''}", "s", TEXT, (rx + 64, y + 1), maxw=rw - 150)
            self.text(when(t), "xs", DIM, (rx + rw, y + 3), "topright")
            y += 25
        y += 8
        self.text("MOST SEEN", "xs", DIM, (rx, y))
        y += 18
        for typ, desc, n in st["top_types"]:
            self.text(typ, "sb", TEXT, (rx, y))
            self.text(f"{desc or ''}", "s", DIM, (rx + 64, y + 1), maxw=rw - 130)
            self.text(f"{n:,}", "sb", TEXT, (rx + rw, y), "topright")
            y += 25

    # ---------------------------------------------------------- ISS
    def next_pass(self, visible_only=False, min_el=10):
        now = time.time()
        for p in self.satellites.passes:
            if p.get("set", 0) > now and p["max_el"] >= min_el and (p["visible"] or not visible_only):
                return p
        return None

    def iss_banner_text(self):
        if not UI["iss"]:
            return None
        p = self.next_pass(min_el=20)
        if not p:
            return None
        now = time.time()
        vis = "  (visible!)" if p["visible"] else ""
        if p["rise"] <= now <= p["set"]:
            cur = self.satellites.iss_now()
            if cur and cur[3] > 0:
                return f"ISS OVERHEAD NOW  {cur[3]:.0f}{DEG} high in the {cardinal(cur[4])}{vis}"
        elif 0 < p["rise"] - now < 600:
            left = int(p["rise"] - now)
            return f"ISS rises in {left // 60}:{left % 60:02d} in the {cardinal(p['rise_az'])}, " \
                   f"max {p['max_el']:.0f}{DEG}{vis}"
        return None

    def draw_iss_banner(self, width):
        txt = self.iss_banner_text()
        if not txt:
            return
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        pygame.draw.rect(self.screen, (40, 60, 160), r)
        self.text(txt + "   tap for the sky", "mb", (255, 255, 255), (r.x + 14, r.centery), "midleft", maxw=r.w - 28)
        self.hit(r, lambda: setattr(self, "view", "sky"))

    def iss_summary(self):
        if not HAVE_SGP4:
            return None
        if not self.satellites.iss:
            return "Loading orbit data" + ELL
        p = self.next_pass(visible_only=True) or self.next_pass()
        if not p:
            return "No passes in the next day"
        day = "Today" if time.localtime(p["rise"]).tm_yday == time.localtime().tm_yday else "Tomorrow"
        return f"{'Visible' if p['visible'] else 'Next pass'} {day.lower()} {fmt_clock(p['rise'])} " \
               f"from {cardinal(p['rise_az'])}, max {p['max_el']:.0f}{DEG}"

    def draw_iss_on_map(self, layer, rr):
        cur = self.satellites.iss_now()
        if not cur:
            return
        x, y = layer.project(cur[0], cur[1])
        if not rr.collidepoint(x, y):
            return
        scr = self.screen
        pygame.draw.rect(scr, (255, 255, 255), (x - 3, y - 3, 7, 7))
        pygame.draw.line(scr, (120, 170, 255), (x - 13, y), (x + 13, y), 4)
        self.text(f"ISS  {cur[2] * 0.621:,.0f} mi up", "xsb", (170, 200, 255), (x + 16, y - 8))

    # ---------------------------------------------------------- night sky
    SKY_C, SKY_R = (300, 0), 218

    def sky_xy(self, alt, az, cy):
        r = self.SKY_R * (90 - alt) / 90
        a = math.radians(az)
        return self.SKY_C[0] - r * math.sin(a), cy - r * math.cos(a)     # north up, east left (looking up)

    def build_sky_layer(self, cy):
        t = time.time()
        R = self.SKY_R
        surf = pygame.Surface((2 * R + 40, 2 * R + 40), pygame.SRCALPHA)
        ox, oy = self.SKY_C[0] - R - 20, cy - R - 20
        sky = self.sky
        lat, lon = HOME_LAT, HOME_LON
        lst = gmst_deg(t) + lon
        la = math.radians(lat)

        def aa(ra, dec):
            h = math.radians((lst - ra) % 360)
            de = math.radians(dec)
            alt = math.asin(math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(h))
            az = math.atan2(-math.sin(h) * math.cos(de),
                            math.cos(la) * math.sin(de) - math.sin(la) * math.cos(de) * math.cos(h))
            return math.degrees(alt), math.degrees(az) % 360

        def xy(alt, az):
            x, y = self.sky_xy(alt, az, cy)
            return x - ox, y - oy
        for a, b in sky.lines:
            pa, pb = aa(*a), aa(*b)
            if pa[0] > -1 and pb[0] > -1:
                pygame.draw.aaline(surf, (50, 80, 130, 200), xy(*pa), xy(*pb))
        labels = []
        for ra, dec, mag, bv, sid in sky.stars:
            alt, az = aa(ra, dec)
            if alt < 0:
                continue
            x, y = xy(alt, az)
            col = (175, 195, 255) if bv < 0 else (235, 240, 255) if bv < 0.4 else (255, 245, 215) if bv < 0.9 \
                else (255, 210, 165)
            fade = max(90, min(255, int(255 - (mag - 1) * 38)))
            col = (*col, fade)
            rad = 3.2 if mag < 0 else 2.6 if mag < 1 else 2.0 if mag < 2 else 1.5 if mag < 3 else 1.0
            if rad <= 1.0:
                surf.set_at((int(x), int(y)), col)
            else:
                pygame.draw.circle(surf, col, (int(x), int(y)), int(rad + 0.5))
            if sid in BRIGHT_STAR_NAMES and alt > 5:
                labels.append((BRIGHT_STAR_NAMES[sid], x + ox, y + oy, mag))
        for name, ra, dec in sky.names:
            alt, az = aa(ra, dec)
            if alt > 12:
                x, y = xy(alt, az)
                surf.blit(self.f["xs"].render(name.upper(), True, (48, 66, 100)),
                          (x - self.f["xs"].size(name.upper())[0] / 2, y))
        self.sky_layer = (t, surf, (ox, oy), labels)

    def draw_sky(self, area, planes):
        scr = self.screen
        now = time.time()
        cy = area.y + area.h // 2
        cx, R = self.SKY_C[0], self.SKY_R
        sra, sdec, _ = sun_pos(now)
        sun_alt, sun_az = altaz(sra, sdec, now, HOME_LAT, HOME_LON)
        bg = (25, 45, 80) if sun_alt > 0 else (18, 28, 58) if sun_alt > -6 else (10, 16, 36) if sun_alt > -12 \
            else (5, 8, 22) if sun_alt > -18 else (2, 3, 10)
        scr.fill((0, 0, 0), area)
        pygame.draw.circle(scr, bg, (cx, cy), R)
        for a in (30, 60):
            pygame.draw.circle(scr, (30, 40, 60), (cx, cy), int(R * (90 - a) / 90), 1)
        if not self.sky.ready:
            self.text("Downloading star catalog" + ELL, "m", DIM, (cx, cy), "center")
        else:
            if not self.sky_layer or now - self.sky_layer[0] > 60:
                self.build_sky_layer(cy)
            _, surf, (ox, oy), labels = self.sky_layer
            scr.blit(surf, (ox, oy))
            for name, x, y, mag in labels:
                self.text(name, "xs", (150, 165, 190), (x + 6, y - 6))
        pygame.draw.circle(scr, (70, 90, 120), (cx, cy), R, 2)
        for lbl, az in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
            x, y = self.sky_xy(-5.5, az, cy)
            self.text(lbl, "sb", ACCENT, (x, y), "center")
        # sun & moon
        if sun_alt > 0:
            x, y = self.sky_xy(sun_alt, sun_az, cy)
            pygame.draw.circle(scr, (255, 220, 90), (int(x), int(y)), 12)
        mra, mdec, _ = moon_pos(now)
        m_alt, m_az = altaz(mra, mdec, now, HOME_LAT, HOME_LON)
        ph, illum, mname = moon_phase(now)
        if m_alt > 0:
            x, y = self.sky_xy(m_alt, m_az, cy)
            draw_moon(scr, (int(x), int(y)), 11, ph)
            self.text("Moon", "xs", (200, 200, 210), (x + 14, y - 6))
        # satellites (positions refreshed every 2 s)
        sat_list = []
        if HAVE_SGP4 and self.satellites.sats:
            if now - self.sky_sats[0] > 2:
                obs = observer_ecef(HOME_LAT, HOME_LON)
                pts = []
                for name, sat, norad in self.satellites.sats:
                    st = sat_state(sat, now)
                    if not st:
                        continue
                    el, az, rng = look(st[0], HOME_LAT, HOME_LON, obs)
                    if el > 0:
                        pts.append((name, norad, el, az, sunlit(st[1], now)))
                self.sky_sats = (now, pts)
            sat_list = self.sky_sats[1]
            for name, norad, el, az, lit in sat_list:
                x, y = self.sky_xy(el, az, cy)
                if norad == 25544:
                    pygame.draw.circle(scr, GOLD, (int(x), int(y)), 5)
                    self.text("ISS", "xsb", GOLD, (x + 8, y - 8))
                else:
                    pygame.draw.circle(scr, (220, 230, 255) if lit else (80, 90, 110), (int(x), int(y)), 2)
        # aircraft seen from home: elevation from altitude and distance
        n_planes = 0
        for p in planes:
            if p["ground"] or not p["alt"]:
                continue
            d_m = haversine_mi(HOME_LAT, HOME_LON, p["lat"], p["lon"]) * M_PER_MI
            el = math.degrees(math.atan2(p["alt"] * 0.3048 - d_m * d_m / (2 * 6.371e6), max(d_m, 1)))
            if el <= 0:
                continue
            n_planes += 1
            az = bearing_deg(HOME_LAT, HOME_LON, p["lat"], p["lon"])
            x, y = self.sky_xy(el, az, cy)
            pygame.draw.circle(scr, (255, 90, 90), (int(x), int(y)), 3)
            if int(now * 2) % 2:
                pygame.draw.circle(scr, (255, 255, 255), (int(x), int(y)), 1)
            self.text(label_of(p), "xs", (255, 150, 150), (x + 6, y + 2))

        # right panel
        rx, rw = 600, SCREEN_W - 600 - 24
        y = area.y + 14
        self.text("NIGHT SKY", "sb", DIM, (rx, y))
        self.text("looking straight up, north at the top", "xs", DIM, (rx + 120, y + 3))
        y += 34
        state = "Daytime" if sun_alt > 0 else "Twilight" if sun_alt > -12 else "Astronomical twilight" \
            if sun_alt > -18 else "Full dark"
        self.text(state, "lb", TEXT, (rx, y))
        self.text(f"Sun {abs(sun_alt):.0f}{DEG} {'above' if sun_alt > 0 else 'below'} the horizon", "s", DIM,
                  (rx, y + 36))
        y += 70
        draw_moon(scr, (rx + 22, y + 22), 20, ph)
        self.text(f"{mname}, {illum * 100:.0f}% lit", "sb", TEXT, (rx + 54, y + 2), maxw=rw - 54)
        self.text(f"{m_alt:.0f}{DEG} up in the {cardinal(m_az)}" if m_alt > 0 else "Below the horizon", "s", DIM,
                  (rx + 54, y + 24))
        y += 62
        self.text("ISS", "xsb", DIM, (rx, y))
        iss_up = next((x for x in sat_list if x[1] == 25544), None)
        self.text(f"Overhead now: {iss_up[2]:.0f}{DEG} up in the {cardinal(iss_up[3])}" if iss_up
                  else (self.iss_summary() or "Install python3-sgp4 for satellites"), "s",
                  GOLD if iss_up else TEXT, (rx, y + 18), maxw=rw)
        y += 52
        lit_n = sum(1 for x in sat_list if x[4])
        self.text("UP RIGHT NOW", "xsb", DIM, (rx, y))
        self.text(f"{len(sat_list)} satellite{'s' if len(sat_list) != 1 else ''} above the horizon "
                  f"({lit_n} sunlit, white)", "s", TEXT, (rx, y + 18),
                  maxw=rw)
        self.text(f"{n_planes} aircraft above the horizon (red)", "s", TEXT, (rx, y + 40), maxw=rw)
        if self.sky_layer:
            named = sorted(self.sky_layer[3], key=lambda s_: s_[3])[:5]
            if named:
                self.text("Bright stars up: " + ", ".join(n for n, *_ in named), "s", TEXT, (rx, y + 62), maxw=rw)
        self.text("Stars: d3-celestial (BSD)   Orbits: CelesTrak / AMSAT", "xs", (80, 90, 110),
                  (rx, area.bottom - 22))

    def wrap(self, text, font, width):
        f = self.f[font]
        out = []
        for para in text.replace("\r", "").split("\n"):
            words, line = para.split(), ""
            for w in words:
                t = (line + " " + w).strip()
                if f.size(t)[0] <= width:
                    line = t
                else:
                    if line:
                        out.append(line)
                    line = w
            out.append(line)
        return out

    def draw_wx_banner(self, a, width, now):
        warn = "Warning" in a["event"]
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        flash = warn and int(now * 2) % 2 == 0
        pygame.draw.rect(self.screen, (EMERG if flash else (130, 10, 10)) if warn else (230, 120, 0), r)
        until = f" until {fmt_clock(a['expires'])}" if a.get("expires") else ""
        self.text(f"!! {a['event'].upper()}{until}   tap for details", "mb", (255, 255, 255),
                  (r.x + 14, r.centery), "midleft", maxw=r.w - 28)
        self.hit(r, lambda: setattr(self, "wx_open", a["id"]))

    def draw_wx_alert(self, area):
        a = next((x for x in self.wx.alerts if x["id"] == self.wx_open), None)
        if not a:
            self.wx_open = None
            return
        scr = self.screen
        self.hit(area, lambda: None)    # swallow taps behind the panel (registered first so buttons win)
        warn = "Warning" in a["event"]
        self.text(a["event"].upper(), "lb", EMERG if warn else MIL, (24, area.y + 12))
        self.text(a["headline"], "s", TEXT, (24, area.y + 50), maxw=SCREEN_W - 48)
        lines = self.wrap(a["desc"] + ("\n\n" + a["instr"] if a["instr"] else ""), "s", SCREEN_W - 48)
        y = area.y + 82
        for ln in lines:
            if y > area.bottom - 80:
                self.text(ELL, "s", DIM, (24, y))
                break
            self.text(ln, "s", DIM if not ln.isupper() else TEXT, (24, y))
            y += 22
        by = area.bottom - 62
        for label, fn, bg in (("DISMISS BANNER", lambda: (self.wx_dismissed.add(a["id"]), setattr(self, "wx_open", None)),
                               PANEL2), ("BACK", lambda: setattr(self, "wx_open", None), (0, 90, 120))):
            r = pygame.Rect(24 if label == "BACK" else SCREEN_W - 324, by, 300, 52)
            pygame.draw.rect(scr, bg, r, border_radius=10)
            self.text(label, "mb", TEXT, r.center, "center")
            self.hit(r, fn)

    def draw_quiet(self, area):
        """Idle screen: big clock, NWS forecast, moon, sun, ISS and airport delays."""
        scr = self.screen
        self.hit(area, lambda: setattr(self, "quiet_suppress", time.time() + 300))
        now = time.time()
        x = 32
        hm = time.strftime("%I:%M", time.localtime(now)).lstrip("0")
        r = self.text(hm, "huge", TEXT, (x - 6, area.y + 4))
        self.text(time.strftime("%p"), "xl", DIM, (r.right + 10, r.bottom - 66))
        self.text(time.strftime("%A, %B %d").replace(" 0", " "), "lb", DIM, (x, r.bottom - 6))
        y = r.bottom + 40
        wx = self.wx
        if wx.now:
            c = wx.cond
            temp = f"{c['temp']:.0f}" if c and c.get("temp") is not None else wx.now["temp"]
            self.text(f"{temp}{DEG}{wx.now['unit']}", "xl", TEXT, (x, y))
            self.text(wx.now["short"], "m", TEXT, (x + 130, y + 4), maxw=440)
            self.text(f"Wind {wx.now['wind']}", "s", DIM, (x + 130, y + 30), maxw=440)
            y += 66
            cw = 140
            for i, f in enumerate(wx.forecast[:4]):
                cx_ = x + i * (cw + 8)
                card = pygame.Rect(cx_, y, cw, 112)
                pygame.draw.rect(scr, PANEL, card, border_radius=10)
                self.text(f["name"], "xsb", DIM, (cx_ + 10, y + 8), maxw=cw - 16)
                self.text(f"{f['temp']}{DEG}", "lb", (255, 210, 140) if f["day"] else (160, 190, 255),
                          (cx_ + 10, y + 26))
                for j, ln in enumerate(self.wrap(f["short"], "xs", cw - 18)[:2]):
                    self.text(ln, "xs", TEXT, (cx_ + 10, y + 62 + j * 17))
                if f["pop"]:
                    self.text(f"{f['pop']}% rain", "xs", ACCENT, (cx_ + cw - 8, y + 34), "topright")
        else:
            self.text("Loading the forecast" + ELL, "m", DIM, (x, y))

        rx, rw = 650, SCREEN_W - 650 - 24
        pygame.draw.line(scr, PANEL2, (rx - 22, area.y + 14), (rx - 22, area.bottom - 14), 2)
        self.draw_astro_panel(rx, area.y + 20, rw, area)
        self.text(f"No aircraft within {RANGE_MI} mi. Tap for the radar", "xs", (90, 100, 115),
                  (SCREEN_W // 2, area.bottom - 6), "midbottom")

    def draw_astro_panel(self, rx, y, rw, area):
        """Moon, sun, ISS, weather alerts and airport delays, stacked from y."""
        scr, wx, now = self.screen, self.wx, time.time()
        ph, illum, name = moon_phase(now)
        draw_moon(scr, (rx + 40, y + 40), 36, ph)
        self.text(name, "mb", TEXT, (rx + 92, y + 14), maxw=rw - 92)
        self.text(f"{illum * 100:.0f}% lit", "s", DIM, (rx + 92, y + 42))
        rise, sett = sun_events(HOME_LAT, HOME_LON, now)
        sun_txt = (f"Sunrise {fmt_clock(rise)}" if rise else "") + (f"   Sunset {fmt_clock(sett)}" if sett else "")
        self.text(sun_txt, "s", DIM, (rx, y + 90), maxw=rw)
        y += 124
        iss = self.iss_summary()
        if iss:
            self.text("ISS", "xsb", DIM, (rx, y))
            for i, ln in enumerate(self.wrap(iss, "s", rw)[:2]):
                self.text(ln, "s", TEXT, (rx, y + 18 + i * 21))
            y += 66
        adv = [a for a in wx.alerts][:2]
        if adv:
            self.text("WEATHER ALERTS", "xsb", DIM, (rx, y))
            y += 18
            for a in adv:
                col = EMERG if "Warning" in a["event"] else (MIL if "Watch" in a["event"] else (230, 200, 90))
                rr_ = self.text(a["event"], "sb", col, (rx, y), maxw=rw)
                self.hit(rr_.inflate(10, 8), lambda i=a["id"]: setattr(self, "wx_open", i))
                y += 24
            y += 8
        delays = [(k, v) for k, v in wx.faa.items()][:4]
        if delays:
            self.text("AIRPORT DELAYS", "xsb", DIM, (rx, y))
            y += 18
            for k, v in delays:
                if y > area.bottom - 30:
                    break
                self.text(k, "sb", (255, 190, 110), (rx, y))
                self.text(v[0], "s", (255, 190, 110), (rx + 52, y + 1), maxw=rw - 52)
                y += 22
        return y

    def draw_weather(self, area):
        """Full weather dashboard: station conditions, 24-hour chart, 7-day forecast, sky panel."""
        scr, wx, now = self.screen, self.wx, time.time()
        x, w = 24, 616
        c = wx.cond
        y = area.y + 6
        if c and c.get("temp") is not None:
            r = self.text(f"{c['temp']:.0f}{DEG}", "huge", TEXT, (x - 4, y - 6))
            tx = r.right + 18
            text = (wx.now or {}).get("short") or c.get("text") or ""
            self.text(text, "lb", TEXT, (tx, y + 16), maxw=x + w - tx)
            if c.get("feels") is not None and abs(c["feels"] - c["temp"]) >= 1:
                self.text(f"Feels like {c['feels']:.0f}{DEG}", "m", DIM, (tx, y + 54))
            age = f"{fmt_age(now - c['time'])}" if c.get("time") else ""
            self.text(f"{c['label']}  {age}", "xs", (110, 125, 145), (tx, y + 86), maxw=x + w - tx)
            if wx.cond_error:
                self.text("(fallback source)", "xs", MIL, (tx, y + 104))
        elif wx.now:
            r = self.text(f"{wx.now['temp']}{DEG}", "huge", TEXT, (x - 4, y - 6))
            self.text(wx.now["short"], "lb", TEXT, (r.right + 18, y + 16), maxw=x + w - r.right - 18)
            self.text("NWS forecast (no station reading yet)", "xs", DIM, (r.right + 18, y + 86))
        else:
            self.text("Loading weather" + ELL, "lb", DIM, (x, y + 40))
            r = pygame.Rect(x, y, 10, 130)
        # tiles
        ty = area.y + 146
        tiles = []
        if c:
            def f(v, fmt):
                return fmt.format(v) if v is not None else "-"
            wind = "Calm" if c.get("wind") is not None and c["wind"] < 1 else \
                (f"{cardinal(c['wind_dir'])} {c['wind']:.0f}" if c.get("wind") is not None and c.get("wind_dir")
                 is not None else f(c.get("wind"), "{:.0f}"))
            if c.get("gust") and c.get("wind") is not None and c["gust"] > c["wind"] + 3:
                wind += f" G{c['gust']:.0f}"
            trend = wx.pressure_trend()
            arrow = {1: f" {UP}", -1: f" {DN}", 0: "", None: ""}[trend]
            tiles = [("HUMIDITY", f(c.get("humidity"), "{:.0f}%")), ("DEW POINT", f(c.get("dewpt"), "{:.0f}" + DEG)),
                     ("WIND MPH", wind), ("PRESSURE", f(c.get("pressure"), "{:.2f}") + arrow),
                     ("RAIN TODAY", f(c.get("precip_today"), '{:.2f}"')),
                     ("UV / SOLAR", f"{f(c.get('uv'), '{:.0f}')} / {f(c.get('solar'), '{:.0f}')}")
                     if c.get("uv") is not None or c.get("solar") is not None
                     else ("RAIN RATE", f(c.get("precip_rate"), '{:.2f}"/h'))]
            if c.get("precip_today") is None and c.get("precip_rate") is None:     # e.g. NWS stations
                tiles[4:] = [("GUSTS MPH", f(c.get("gust"), "{:.0f}") if c.get("gust") else "None"),
                             ("UPDATED", fmt_age(now - c["time"]) if c.get("time") else "-")]
        tw = (w - 5 * 8) / 6
        for i, (k, v) in enumerate(tiles):
            rr_ = pygame.Rect(x + i * (tw + 8), ty, tw, 58)
            pygame.draw.rect(scr, PANEL, rr_, border_radius=8)
            self.text(k, "xs", DIM, (rr_.x + 8, rr_.y + 6), maxw=tw - 12)
            self.text(v, "sb", TEXT, (rr_.x + 8, rr_.y + 28), maxw=tw - 12)
        # 24-hour chart
        cy0, ch = ty + 72, 116
        hrs = [h for h in wx.hourly if h["t"] and h["t"] > now - 3600][:24]
        if len(hrs) > 2:
            temps = [h["temp"] for h in hrs]
            lo, hi = min(temps), max(temps)
            span = max(4, hi - lo)
            px = lambda i: x + 14 + i * (w - 28) / (len(hrs) - 1)                       # noqa: E731
            py = lambda t: cy0 + 22 + (ch - 46) * (1 - (t - lo) / span)              # noqa: E731
            pygame.draw.rect(scr, PANEL, (x, cy0, w, ch), border_radius=8)
            for i, h in enumerate(hrs):
                if h["pop"]:
                    bh = (ch - 24) * h["pop"] / 100
                    pygame.draw.rect(scr, (30, 70, 120), (px(i) - 6, cy0 + ch - 18 - bh, 12, bh))
            pts = [(px(i), py(t)) for i, t in enumerate(temps)]
            pygame.draw.lines(scr, (255, 200, 110), False, pts, 3)
            for i, h in enumerate(hrs):
                if i % 3 == 0:
                    pygame.draw.circle(scr, (255, 200, 110), (int(pts[i][0]), int(pts[i][1])), 4)
                    self.text(f"{h['temp']}{DEG}", "xsb", TEXT, (pts[i][0], pts[i][1] - 18), "center")
                    hr = time.localtime(h["t"]).tm_hour
                    self.text(f"{(hr % 12) or 12}{'a' if hr < 12 else 'p'}", "xs", DIM,
                              (pts[i][0], cy0 + ch - 9), "center")
            self.text("NEXT 24 HOURS", "xs", DIM, (x + 10, cy0 + 4))
            self.text("rain chance", "xs", (70, 120, 170), (x + w - 10, cy0 + 4), "topright")
        # 7-day forecast
        dy = cy0 + ch + 10
        days = wx.daily[:7]
        if days:
            dw = (w - 6 * 6) / 7
            for i, d in enumerate(days):
                rr_ = pygame.Rect(x + i * (dw + 6), dy, dw, area.bottom - dy - 6)
                pygame.draw.rect(scr, PANEL, rr_, border_radius=8)
                self.text(d["name"], "sb", TEXT, (rr_.centerx, rr_.y + 6), "midtop")
                if d["hi"] is not None:
                    self.text(f"{d['hi']}{DEG}", "mb", (255, 210, 140), (rr_.centerx, rr_.y + 30), "midtop")
                    if d["lo"] is not None:
                        self.text(f"{d['lo']}{DEG}", "s", (160, 190, 255), (rr_.centerx, rr_.y + 56), "midtop")
                elif d["lo"] is not None:                  # tonight only has a low
                    self.text(f"{d['lo']}{DEG}", "mb", (160, 190, 255), (rr_.centerx, rr_.y + 30), "midtop")
                    self.text("low", "xs", DIM, (rr_.centerx, rr_.y + 58), "midtop")
                if d["pop"]:
                    self.text(f"{d['pop']}%", "xs", ACCENT, (rr_.centerx, rr_.y + 78), "midtop")
                lines = self.wrap(d["short"], "xs", dw - 8)[:2]
                for j, ln in enumerate(lines):
                    self.text(ln, "xs", DIM, (rr_.centerx, rr_.bottom - 36 + j * 15), "midtop")
        # right column: clock + sky panel
        rx, rw = 664, SCREEN_W - 664 - 20
        pygame.draw.line(scr, PANEL2, (rx - 14, area.y + 14), (rx - 14, area.bottom - 14), 2)
        r = self.text(time.strftime("%I:%M").lstrip("0"), "xxl", TEXT, (rx, area.y + 2))
        self.text(time.strftime("%p"), "mb", DIM, (r.right + 8, r.bottom - 30))
        self.text(time.strftime("%A, %b %d").replace(" 0", " "), "m", DIM, (rx, r.bottom))
        self.draw_astro_panel(rx, r.bottom + 30, rw, area)

    def draw_progress(self, prog, x, y, w):
        """Progress bar origin -> destination with miles to go and ETA. Returns the next y."""
        frac, left, eta = prog
        scr = self.screen
        bar = pygame.Rect(x, y + 6, w, 8)
        pygame.draw.rect(scr, PANEL2, bar, border_radius=4)
        fill = bar.copy()
        fill.w = max(8, int(w * frac))
        pygame.draw.rect(scr, ACCENT, fill, border_radius=4)
        px, py = bar.x + int(w * frac), bar.centery
        poly = [(px + qy * -1.1, py + qx * 1.1) for qx, qy in PLANE_SHAPE]   # nose pointing right
        pygame.draw.polygon(scr, (255, 255, 255), poly)
        pygame.draw.polygon(scr, BG, poly, 1)
        line = f"{frac * 100:.0f}% flown   {left:,.0f} mi to go"
        if eta:
            line += f"   ETA {fmt_clock(eta)} ({fmt_duration(eta - time.time())})"
        self.text(line, "s", DIM, (x, y + 24), maxw=w)
        return y + 52

    def draw_track_banner(self, planes, width):
        t = self.track
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        pygame.draw.rect(self.screen, GOLD, r)
        p = next((q for q in planes if q["hex"] == t["hex"]), None)
        bits = [f"{STAR} {t['label']}"]
        if p:
            bits.append(p["callsign"] if p["callsign"] != t["label"] else "")
            prog = route_progress(p, self.route_of(p))
            if prog:
                codes = self.route_codes(p)
                bits.append(f"{codes}  {prog[0] * 100:.0f}%" + (f"  ETA {fmt_clock(prog[2])}" if prog[2] else ""))
            else:
                d = haversine_mi(HOME_LAT, HOME_LON, p["lat"], p["lon"])
                bits.append(f"{d:,.0f} mi away")
            bits += [fmt_alt(p), p["type"] or ""]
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

    # ---------------------------------------------------------- WX MAP view (weather only, no aircraft)
    @staticmethod
    def wind_color(mph):
        if mph is None or mph < 5:
            return (150, 160, 175)
        return (90, 210, 120) if mph < 15 else (240, 220, 90) if mph < 25 else (255, 150, 60) if mph < 35 \
            else (255, 80, 80)

    @staticmethod
    def temp_color(f):
        c = pygame.Color(0, 0, 0)
        c.hsva = (260 - 260 * min(max((f - 20) / 80.0, 0), 1), 55, 100, 100)
        return c

    def draw_wind(self, m, pts, L):
        scr = self.screen
        for q in pts:
            x, y = m.project(q["lat"], q["lon"])
            if L["wind"] and q["wind"] is not None and q["dir"] is not None:
                col = self.wind_color(q["wind"])
                if q["wind"] < 1:
                    pygame.draw.circle(scr, col, (int(x), int(y)), 5, 2)
                else:
                    th = math.radians(q["dir"] + 180)            # meteorological "from" -> arrow points downwind
                    ln = 12 + min(q["wind"], 40) * 0.7
                    dx, dy = math.sin(th), -math.cos(th)
                    tip = (x + dx * ln / 2, y + dy * ln / 2)
                    tail = (x - dx * ln / 2, y - dy * ln / 2)
                    pygame.draw.line(scr, (0, 0, 0), tail, tip, 5)
                    pygame.draw.line(scr, col, tail, tip, 3)
                    px, py = -dy, dx
                    head = [tip, (tip[0] - dx * 8 + px * 5, tip[1] - dy * 8 + py * 5),
                            (tip[0] - dx * 8 - px * 5, tip[1] - dy * 8 - py * 5)]
                    pygame.draw.polygon(scr, col, head)
                    pygame.draw.polygon(scr, (0, 0, 0), head, 1)
                lab = f"{q['wind']:.0f}"
                if q.get("gust") and q["gust"] >= max(20, q["wind"] + 10):
                    lab += f" g{q['gust']:.0f}"
                self.text_sh(lab, "xs", col, (x + 10, y + 4))
            if L["temps"] and q["temp"] is not None:
                self.text_sh(f"{q['temp']:.0f}{DEG}", "sb", self.temp_color(q["temp"]),
                             (x, y - 14) if L["wind"] else (x, y), "midbottom" if L["wind"] else "center")

    def text_sh(self, s, font, color, pos, anchor="topleft"):
        """Text with a dark outline, for labels over busy imagery."""
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            self.text(s, font, (0, 0, 0), (pos[0] + dx, pos[1] + dy), anchor)
        return self.text(s, font, color, pos, anchor)

    def draw_wxmap(self):
        scr = self.screen
        rr = self.wxm_rect
        m = self.wxm_map
        L = WXMAP
        scr.set_clip(rr)
        self.blit_map("wxmap", m, rr)
        lt = getattr(self, "loop_t", None)
        self.draw_wx(m, rr, L)
        self.loop_t = lt                         # the aircraft replay only follows the radar tab's loop
        if L["warn"]:
            w = self.wxdata.warnings(m)
            if w:
                scr.blit(w, rr.topleft)
        if L["wind"] or L["temps"]:
            pts = self.wxdata.points(m)
            if pts:
                self.draw_wind(m, pts, L)
            else:
                self.text("Loading wind" + ELL, "s", ACCENT, (rr.centerx, rr.y + 20), "center")
        # home marker
        hx, hy = m.project(CENTER["lat"], CENTER["lon"]) if not TRACK_SAVED else \
            m.project(TRACK_SAVED["lat"], TRACK_SAVED["lon"])
        pygame.draw.circle(scr, HOME, (int(hx), int(hy)), 5)
        pygame.draw.circle(scr, HOME, (int(hx), int(hy)), 10, 1)
        radar = "NOAA MRMS (backup)" if self.weather.radar_src == "noaa" else "NEXRAD/IEM"
        parts = ["Esri"] + [{"radar": radar, "sat": "NASA GOES"}[k] for k in ("radar", "sat") if L[k]]
        if L["warn"]:
            parts.append("NWS")
        if L["wind"] or L["temps"]:
            parts.append("Open-Meteo")
        self.text_sh("   ".join(parts), "xs", (150, 160, 175), (rr.x + 8, rr.y + 6))
        self.apply_drag(rr)
        self.draw_basemap_button(rr)
        self.draw_wxmap_buttons(rr, L)
        scr.set_clip(None)

    def draw_wxmap_buttons(self, rr, L):
        """Layer toggles floating over the bottom-right of the WX MAP."""
        scr = self.screen
        opts = [("radar", "Radar"), ("loop", "Loop"), ("sat", "Sat"), ("wind", "Wind"), ("temps", "Temps"),
                ("warn", "Warnings")]
        x = rr.right - 10
        y = rr.bottom - 52
        for key, label in reversed(opts):
            w = self.f["sb"].size(label)[0] + 26
            b = pygame.Rect(x - w, y, w, 42)
            on = L[key]
            sh = pygame.Surface(b.size, pygame.SRCALPHA)
            sh.fill((0, 90, 120, 225) if on else (15, 22, 32, 200))
            scr.blit(sh, b.topleft)
            pygame.draw.rect(scr, ACCENT if on else (90, 100, 115), b, 2, border_radius=8)
            self.text(label, "sb", (255, 255, 255) if on else DIM, b.center, "center")
            self.hit(b.inflate(4, 8), lambda key=key: self.toggle_wx(key))
            x = b.x - 8

    # ---------------------------------------------------------- ships view
    def draw_ships(self):
        scr = self.screen
        rr = self.radar_rect
        m = self.ship_map
        ships = self.shipfeed.snapshot()
        scr.set_clip(rr)
        self.blit_map("ships", m, rr)
        self.draw_wx(m, rr)
        self.hit(rr, "ship-recenter")     # empty map tap; ship taps registered below win
        sel = self.ship_sel
        for q in sorted(ships, key=lambda q: (not q["stale"], q["mmsi"] == sel)):   # live + selected on top
            if q["stale"] and not UI["ghost_ships"] and q["mmsi"] != sel:
                continue                    # a ghost you tapped in the list still shows where it was last heard
            x, y = m.project(q["lat"], q["lon"])
            if not rr.inflate(40, 40).collidepoint(x, y):
                continue
            self.draw_ship_marker(x, y, q)
            if q["mmsi"] == sel:
                pygame.draw.circle(scr, (255, 255, 255), (int(x), int(y)), 18, 2)
            if q["moving"] or q["mmsi"] == sel:
                self.text(q["name"] or q["mmsi"], "xs", TEXT if not q["stale"] else DIM, (x + 13, y - 8))
            self.hit((x - 20, y - 20, 40, 40), lambda q=q: self._pick_ship(q))
        if m.surface:
            self.text(self.credit(), "xs", (110, 120, 135), (rr.right - 6, rr.bottom - 4), "bottomright")
        src = "your receiver" if SHIP_SOURCE == "aiscatcher" else "Open Waters AIS"
        self.text(f"Ships: {src}  -  drag or tap the map to move", "xs", (110, 120, 135), (rr.x + 8, rr.y + 6))
        if not ships:
            msg = self.shipfeed.error or ("Loading ships" + ELL if not self.shipfeed.last_ok else "No ships reported")
            self.text(msg, "m", DIM, rr.center, "center")
        self.apply_drag(rr)
        self.draw_basemap_button(rr)
        scr.set_clip(None)

        sr = self.side_rect
        pygame.draw.rect(scr, PANEL, sr)
        pygame.draw.line(scr, PANEL2, sr.topleft, sr.bottomleft, 2)
        chosen = next((q for q in ships if q["mmsi"] == sel), None)
        if chosen:
            self.draw_ship_detail(chosen, sr)
        else:
            self.draw_ship_list(ships, sr)

    def draw_ship_marker(self, x, y, q, scale=1.0):
        scr = self.screen
        col = q["color"] if not q["stale"] else (85, 92, 104)
        hdg = q.get("heading")
        hdg = q.get("cog") if hdg is None or hdg >= 360 else hdg
        if hdg is None or (not q["moving"] and q.get("heading") in (None, 511)):
            r = max(3, int(5 * scale))
            pygame.draw.circle(scr, col, (int(x), int(y)), r)
            pygame.draw.circle(scr, (0, 0, 0), (int(x), int(y)), r, 1)
        else:
            th = math.radians(hdg)
            c, s_ = math.cos(th), math.sin(th)
            k = (1.4 if (q.get("length") or 0) > 120 else 1.0) * scale
            hull = [(0, -11), (5, -3), (5, 9), (-5, 9), (-5, -3)]
            poly = [(x + (px * c - py * s_) * k, y + (px * s_ + py * c) * k) for px, py in hull]
            pygame.draw.polygon(scr, col, poly)
            pygame.draw.polygon(scr, (0, 0, 0), poly, 1)

    def draw_radar_ships(self, m, rr):
        """The last few ships heard (live or ghost), under the planes on the radar map."""
        if not UI["radar_ships"]:
            return
        recent = sorted(self.shipfeed.snapshot(), key=lambda q: q["age"])
        shown, labels = 0, []
        for q in recent:
            if shown >= SHIPS_ON_RADAR:
                break
            x, y = m.project(q["lat"], q["lon"])
            if not rr.collidepoint(x, y):
                continue
            shown += 1
            self.draw_ship_marker(x, y, q, scale=0.8)
            name = str(q["name"] or q["mmsi"])
            lr = pygame.Rect((x + 10, y - 7), self.f["xs"].size(name)).inflate(4, 2)
            if lr.collidelist(labels) < 0:          # crowded docks: marker only, no overlapping names
                labels.append(lr)
                self.text(name, "xs", (150, 160, 175) if not q["stale"] else (95, 102, 114), (x + 10, y - 7))
            if not self.move_mode:
                self.hit((x - 16, y - 16, 32, 32), lambda q=q: self._open_ship(q))

    def _open_ship(self, q):
        self.ship_sel = q["mmsi"]
        self.view = "ships"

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
        pages = [("display", "DISPLAY"), ("filters", "FILTERS"), ("system", "WIFI & POWER")]
        for i, (key, label) in enumerate(pages):
            r = pygame.Rect(24 + i * 250, area.y + 8, 238, 40)
            on = self.sys_page == key
            pygame.draw.rect(scr, (0, 70, 95) if on else PANEL, r, border_radius=10)
            pygame.draw.rect(scr, ACCENT if on else GRID, r, 2 if on else 1, border_radius=10)
            self.text(label, "sb", TEXT if on else DIM, r.center, "center")
            self.hit(r, lambda k=key: setattr(self, "sys_page", k))
        body = pygame.Rect(area.x, area.y + 56, area.w, area.h - 56)
        {"display": self.draw_settings_display, "filters": self.draw_settings_filters,
         "system": self.draw_settings_system}[self.sys_page](body)

    @staticmethod
    def fmt_hour(h):
        return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"

    def draw_settings_display(self, area):
        x, y = 24, area.y + 10
        self.text("SCREEN", "sb", DIM, (x, y))
        y += 34
        for key, label in (("sweep", "Radar sweep"),
                           ("rings", "Range rings & mile labels"),
                           ("radar_ships", "Show the last few ships on the radar"),
                           ("quiet_auto", "Switch the radar to the clock & forecast when the sky is empty"),
                           ("iss", "ISS pass countdown banner"),
                           ("wx_wake", "Severe weather warnings wake it from sleep"),
                           ("ghost_ships", "Ghost ships on the Ships map (silent 1 hr+)")):
            self.checkbox(x, y, label, UI[key], lambda k=key: self.toggle(UI, k), font="m", maxw=560)
            y += 46
        rx, rw = 650, SCREEN_W - 650 - 24
        y = area.y + 10
        self.text("SLEEP", "sb", DIM, (rx, y))
        y += 32
        mins = UI["sleep_min"]
        sl = pygame.Rect(rx, y, rw // 2 - 6, 50)
        self.value_button(sl, "AUTO-SLEEP", f"after {mins} min idle" if mins else "Off", self.cycle_sleep, bool(mins))
        sn = pygame.Rect(sl.right + 12, y, rw - sl.w - 12, 50)
        pygame.draw.rect(self.screen, (30, 40, 90), sn, border_radius=8)
        self.text("SLEEP NOW", "mb", (190, 200, 255), sn.center, "center")
        self.hit(sn, lambda: self.go_to_sleep())
        y += 70
        self.checkbox(rx, y, "Sleep on a schedule", UI["sched"], lambda: self.toggle(UI, "sched"))
        y += 42
        on = UI["sched"]
        hours = list(range(24))
        a = pygame.Rect(rx, y, rw // 2 - 6, 50)
        self.value_button(a, "SLEEP AT", self.fmt_hour(UI["sched_start"]),
                          lambda: self.cycle(UI, "sched_start", hours), on)
        b = pygame.Rect(a.right + 12, y, rw - a.w - 12, 50)
        self.value_button(b, "WAKE AT", self.fmt_hour(UI["sched_end"]), lambda: self.cycle(UI, "sched_end", hours), on)
        y += 60
        for i, ln in enumerate(self.wrap("Tap a time to step it forward an hour. A touch during the schedule "
                                         "wakes it; it goes back to sleep after 2 idle minutes.", "xs", rw)):
            self.text(ln, "xs", DIM, (rx, y + i * 17))

    def draw_settings_filters(self, area):
        x, y = 24, area.y + 10
        self.text("SHOW THESE AIRCRAFT", "sb", DIM, (x, y))
        y += 34
        for key, label, _ in CAT_GROUPS:
            self.checkbox(x, y, label, FILT[key], lambda k=key: self.toggle(FILT, k), font="m")
            y += 46
        self.checkbox(x, y + 6, "Hide planes with no known route", FILT["no_route"],
                      lambda: self.toggle(FILT, "no_route"), font="m")
        rx, rw = 650, SCREEN_W - 650 - 24
        y = area.y + 10
        self.text("ALTITUDE", "sb", DIM, (rx, y))
        y += 32
        a = pygame.Rect(rx, y, rw // 2 - 6, 50)
        self.value_button(a, "LOWEST", f"{FILT['min_alt']:,} ft" if FILT["min_alt"] else "Ground",
                          lambda: self.cycle(FILT, "min_alt", MIN_ALT_STEPS))
        b = pygame.Rect(a.right + 12, y, rw - a.w - 12, 50)
        self.value_button(b, "HIGHEST", f"{FILT['max_alt']:,} ft", lambda: self.cycle(FILT, "max_alt", MAX_ALT_STEPS))
        y += 74
        for para in ("Emergencies, followed aircraft and the plane you're tracking always show, whatever the "
                     "filters.", "Categories come from each plane's own ADS-B broadcast. Some small planes don't "
                     "send one and land in Other / unknown."):
            for ln in self.wrap(para, "s", rw):
                self.text(ln, "s", DIM, (rx, y))
                y += 23
            y += 14

    def draw_settings_system(self, area):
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
        y = area.y + 46
        rows = list(sy["networks"][:5]) + [None]
        for net in rows:
            r = pygame.Rect(lx, y, lw, 48)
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
            y += 53
        self.text(sy["msg"], "s", GOOD if sy["msg"].startswith("Connected") else DIM, (lx, area.bottom - 24),
                  maxw=lw)

        rx, rw = 650, SCREEN_W - 650 - 24
        self.text("DEVICE", "sb", DIM, (rx, area.y + 12))
        info = device_info()
        yy = area.y + 42
        for i, (k, v) in enumerate(info):
            cx_ = rx + (i % 2) * (rw // 2)
            cy_ = yy + (i // 2) * 44
            self.text(k, "xs", DIM, (cx_, cy_))
            self.text(v, "sb", TEXT, (cx_, cy_ + 16), maxw=rw // 2 - 8)
        c = sy["confirm"] if sy["confirm"] and time.time() - sy["confirm"][1] < 4 else None
        btns = [("restart", "RESTART APP", PANEL2, ACCENT), ("reboot", "REBOOT", PANEL2, MIL),
                ("poweroff", "SHUT DOWN", (90, 20, 20), (255, 150, 150))]
        by = area.bottom - 3 * 60 + 4
        for action, label, bg, fg in btns:
            r = pygame.Rect(rx, by, rw, 52)
            armed = c and c[0] == action
            pygame.draw.rect(scr, EMERG if armed else bg, r, border_radius=10)
            self.text("TAP AGAIN TO CONFIRM" if armed else label, "mb", (255, 255, 255) if armed else fg,
                      r.center, "center")
            self.hit(r, lambda a=action: self.power(a))
            by += 60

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
            prog = route_progress(p, route)
            if prog:
                y = self.draw_progress(prog, x, y + 4, 570)
            for code in (d["code"], o["code"]):
                st = self.wx.faa.get(code)
                if st and y < area.bottom - 190:
                    self.text(f"{code}: {st[0]}", "s", (255, 190, 110), (x, y - 4), maxw=570)
                    y += 22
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
                    if e.unicode and e.unicode in "123456789"[:len(TABS)]:
                        self.view = TABS[int(e.unicode) - 1]
                    if e.key in (pygame.K_RIGHT, pygame.K_LEFT):
                        step = 1 if e.key == pygame.K_RIGHT else -1
                        cur = TABS.index(self.view) if self.view in TABS else 0
                        self.view = TABS[(cur + step) % len(TABS)]
                    if e.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                        self.step_range(-1)
                    if e.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                        self.step_range(1)
                elif e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION) \
                        and not getattr(e, "touch", False):
                    dw, dh = self.display.get_size()
                    pos = (int(e.pos[0] * SCREEN_W / dw), int(e.pos[1] * SCREEN_H / dh))
                    if e.type == pygame.MOUSEMOTION:
                        if e.buttons[0]:
                            self.touch_move(pos)
                    elif e.button == 1:
                        (self.touch_down if e.type == pygame.MOUSEBUTTONDOWN else self.touch_up)(pos)
                elif e.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
                    pos = (int(e.x * SCREEN_W), int(e.y * SCREEN_H))
                    {pygame.FINGERDOWN: self.touch_down, pygame.FINGERMOTION: self.touch_move,
                     pygame.FINGERUP: self.touch_up}[e.type](pos)
            while not self.taps.empty():
                kind, tx, ty = self.taps.get()
                pos = (int(tx * SCREEN_W), int(ty * SCREEN_H))
                {"down": self.touch_down, "move": self.touch_move, "up": self.touch_up}[kind](pos)

            now_ = time.time()
            in_window = UI["sched"] and self.in_sleep_window(now_)
            if not self.asleep:
                self.wx.wake_request = False          # only warnings issued while asleep wake it
            if self.asleep and UI["wx_wake"] and self.wx.wake_request:
                self.wx.wake_request = False
                self.wake()
                self.view = "wxmap"
            if self.asleep:
                if self.sched_slept and not in_window:
                    self.wake()                       # schedule over: good morning
                clock.tick(5)
                continue
            if in_window and now_ - self.last_touch > 120:
                self.go_to_sleep(scheduled=True)
                continue
            if UI["sleep_min"] and now_ - self.last_touch > UI["sleep_min"] * 60:
                self.go_to_sleep()
                continue

            fast = self.view in PLANE_VIEWS or bool(self.track)
            if fast and not POLL_FAST.is_set():
                POLL_FAST.set()
                FEED_WAKE.set()                       # back on a plane screen: fresh positions now
            elif not fast and POLL_FAST.is_set():
                POLL_FAST.clear()

            planes, trails, source, last_ok, error = self.store.snapshot()
            self.log_sample(planes, last_ok)
            while not self.logbook.events.empty():
                new = self.logbook.events.get()
                self.show_toast("New type spotted: " + ", ".join(
                    f"{r['typedesc'] or r['type']} ({r['type']})" for r in new[:2]), 8)
            planes = self.apply_filters(planes)
            self.update_tracking(planes)
            sel, _ = self.detail_target(planes)
            for i, p in enumerate(planes[:12]):
                self.lookups.want(p, 0 if p is sel else 1 + i)

            if AUTO_CYCLE_SECONDS and time.time() - self.last_touch > 60 \
                    and time.time() - self.last_cycle > AUTO_CYCLE_SECONDS:
                if self.view in TABS:
                    self.view = TABS[(TABS.index(self.view) + 1) % len(TABS)]
                self.last_cycle = time.time()

            self.draw(planes, trails, source, last_ok, error)
            self.present()
            fps = RADAR_FPS if self.view == "radar" and UI["sweep"] else 10
            clock.tick(min(fps, WIDE_FPS) if wide_view() and self.view == "radar" else fps)

            if self.args.screenshot and time.time() - start > self.args.shot_delay:
                pygame.image.save(self.screen, self.args.screenshot)
                return


def main():
    ap = argparse.ArgumentParser(description="SkyWatch aircraft tracker")
    ap.add_argument("--windowed", action="store_true", help="run in a window instead of fullscreen")
    ap.add_argument("--kms", action="store_true", help="use SDL's KMS driver instead of /dev/fb0")
    ap.add_argument("--demo", action="store_true", help="fake aircraft, for testing")
    ap.add_argument("--view", choices=VIEWS + ["places"], default="wxmap", help="starting view")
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
