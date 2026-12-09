"""Shared runtime state: view center, range, display options, filters, follow list, settings file."""
import json
import os
import threading
import time

import requests

from . import config
from .config import (
    HAVE_DEJAVU,
    HOME_LAT,
    HOME_LON,
    HOME_NAME,
    MAX_ALT_FT,
    MIN_ALT_FT,
    RANGE_STEPS,
    SETTINGS_FILE,
    SHIP_MAP_SHOW_STALE,
    USER_AGENT,
)


# ------------------------------------------------------------------ current view center + range
CENTER = {"lat": HOME_LAT, "lon": HOME_LON, "name": HOME_NAME}
WX = {"radar": False, "sat": False, "loop": False}
WXMAP = {"radar": True, "sat": False, "loop": True, "wind": True, "temps": False, "fronts": True, "warn": True}   # WX MAP tab layers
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
    try:
        with open(SETTINGS_FILE) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    if d.get("range") in RANGE_STEPS:
        config.RANGE_MI = d["range"]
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
            json.dump({"range": config.RANGE_MI, **(TRACK_SAVED or CENTER), **{"wx_" + k: v for k, v in WX.items()},
                       "sweep": UI["sweep"], "sleep_min": UI["sleep_min"], "ui": UI, "filters": FILT,
                       "follow": FOLLOW["list"], "follow_auto": FOLLOW["auto"], "wxmap": WXMAP}, f)
    except OSError as e:
        print("couldn't save settings:", e)


def set_range(r):
    config.RANGE_MI = r
    save_settings()
    FEED_WAKE.set()


def set_center(lat, lon, name):
    CENTER.update(lat=lat, lon=lon, name=name)
    save_settings()
    FEED_WAKE.set()


def make_session():
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s
