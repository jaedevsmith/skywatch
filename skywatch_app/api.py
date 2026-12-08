"""JSON API for the mobile web UI (webui/). Runs in web mode next to the classic screen stream.

The web UI draws its own maps and lists in the browser, so every viewer gets their own view.
Weather, routes/photos, ships, the logbook and the sky come from the services the App already runs;
planes come from AreaFeed below, which polls the same feeds for whatever area a browser is looking at.
"""
import math
import os
import posixpath
import threading
import time
from collections import deque

from . import config
from .aircraft import backed_off, note_ok, note_rate_limit
from .astro import moon_phase, sun_events
from .config import (
    EMERGENCY_SQUAWKS, KT_TO_MPH, NM_PER_MI, PLACES, RADAR_LOOP_MINUTES, SAT_MAP_CREDIT, SAT_TILE_LAYERS,
    SHOW_GROUND, SOURCES, TILE_LAYERS, MAP_CREDIT, WARN_WMS, WX_CREDIT, WX_RADAR_BACKUP_CREDIT,
    WX_RADAR_BACKUP_WMS, WX_RADAR_URL, WX_SAT_URL, WIDE_MI,
)
from .fmt import is_big, is_heli
from .geo import bearing_deg, haversine_mi
from .state import is_followed_raw

WEBUI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webui")
AREA_CACHE_S = 4              # a browser polls every 5 s; viewers of the same area share one fetch
TRAIL_POINTS = 40             # positions kept per plane for trails (one per poll that saw it move)
TRAIL_FORGET_S = 600          # drop a plane's trail after 10 minutes unseen
LOOKUPS_PER_POLL = 15         # nearest planes per request that get route/photo lookups

CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
          ".json": "application/json", ".webmanifest": "application/manifest+json"}


def wms_parts(url):
    """'https://host/path?...&LAYERS=x&...' -> (base url, layer name) for Leaflet's WMS layer."""
    base, _, q = url.partition("?")
    layers = next((kv.split("=", 1)[1] for kv in q.split("&") if kv.upper().startswith("LAYERS=")), "")
    return base, layers


def plane_fields(a):
    """One feed record -> the fields the web UI uses (same meaning as aircraft.normalize, no range filter)."""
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
    sq = str(a.get("squawk") or "")
    emerg = EMERGENCY_SQUAWKS.get(sq)
    em_field = a.get("emergency")
    if not emerg and em_field and em_field != "none":
        emerg = str(em_field).upper()
    track = a.get("track")
    if track is None:
        track = a.get("true_heading", a.get("mag_heading"))
    hx = str(a.get("hex", "")).lower()
    return {"hex": hx, "cs": (a.get("flight") or "").strip(), "reg": a.get("r"), "type": a.get("t"),
            "desc": a.get("desc"), "owner": a.get("ownOp"), "lat": lat, "lon": lon,
            "alt": int(alt) if alt is not None else None, "ground": ground, "gs": a.get("gs"),
            "trk": track, "rate": a.get("baro_rate", a.get("geom_rate")), "sq": sq, "emerg": emerg,
            "mil": bool((a.get("dbFlags") or 0) & 1), "cat": a.get("category") or ""}


class AreaFeed:
    """Plane positions for any area a browser asks about, from the same feeds (and 429 backoff) as the Pi."""

    def __init__(self, session):
        self.session = session
        self.cache = {}           # (lat, lon, nm) rounded -> (time, planes, source, error)
        self.trails = {}          # hex -> deque[(lat, lon)]
        self.seen = {}            # hex -> last time seen
        self.lock = threading.Lock()

    def get(self, lat, lon, nm):
        key = (round(lat, 2), round(lon, 2), nm)
        with self.lock:           # one fetch at a time; others wait and then use the cache
            hit = self.cache.get(key)
            if hit and time.time() - hit[0] < AREA_CACHE_S:
                return hit
            planes, source, error = None, None, None
            live = [s for s in SOURCES if not backed_off(s[0])] or SOURCES[-1:]
            for name, url in live:
                try:
                    r = self.session.get(url.format(lat=key[0], lon=key[1], nm=nm), timeout=10)
                    if r.status_code == 429:
                        note_rate_limit(name, r)
                    r.raise_for_status()
                    data = r.json()
                    planes = [p for p in map(plane_fields, data.get("ac") or data.get("aircraft") or []) if p]
                    source = name
                    note_ok(name)
                    break
                except Exception as e:  # noqa: BLE001
                    error = f"{name}: {type(e).__name__}"
            now = time.time()
            if planes is None:
                hit = (now, hit[1] if hit else [], hit[2] if hit else None, error)
            else:
                self._remember(planes, now)
                hit = (now, planes, source, None)
            self.cache[key] = hit
            for k in [k for k, v in self.cache.items() if now - v[0] > 60]:
                del self.cache[k]
            return hit

    def _remember(self, planes, now):
        for p in planes:
            tr = self.trails.get(p["hex"])
            if tr is None:
                tr = self.trails[p["hex"]] = deque(maxlen=TRAIL_POINTS)
            pt = (round(p["lat"], 5), round(p["lon"], 5))
            if not tr or tr[-1] != pt:
                tr.append(pt)
            self.seen[p["hex"]] = now
        for hx in [h for h, t in self.seen.items() if now - t > TRAIL_FORGET_S]:
            self.seen.pop(hx, None)
            self.trails.pop(hx, None)


class WebApi:
    def __init__(self, app):
        self.app = app
        self.area = AreaFeed(app.session)
        self.get_routes, self.post_routes = {}, {}     # path -> fn(query or body) -> (code, body)
        from .api_extra import register                # SHIPS / FOLLOW / LOGBOOK / SKY endpoints
        register(self)

    # ------------------------------------------------------------------ helpers
    def route_of(self, cs):
        r = self.app.lookups.routes.get(cs) if cs else None
        if not r:
            return None
        return {"airline": r.get("airline"), "orig": r.get("orig"), "dest": r.get("dest")}

    # ------------------------------------------------------------------ endpoints
    def config(self):
        wx = self.app.weather
        radar_wms, radar_layer = wms_parts(WX_RADAR_BACKUP_WMS)
        warn_wms, warn_layer = wms_parts(WARN_WMS)
        return {
            "home": {"lat": config.HOME_LAT, "lon": config.HOME_LON, "name": config.HOME_NAME},
            "places": [{"name": n, "lat": la, "lon": lo} for n, la, lo in PLACES],
            "wide_mi": WIDE_MI,
            "layers": {
                "basemaps": {"dark": [u for _, _, u in TILE_LAYERS], "sat": [u for _, _, u in SAT_TILE_LAYERS]},
                "radar": WX_RADAR_URL, "radar_loop_minutes": RADAR_LOOP_MINUTES,
                "radar_backup": {"url": radar_wms, "layers": radar_layer},
                "sat": WX_SAT_URL, "sat_times": wx.sat_times(),
                "warnings": {"url": warn_wms, "layers": warn_layer},
            },
            "credits": {"map": MAP_CREDIT, "sat_map": SAT_MAP_CREDIT, "radar": WX_CREDIT["radar"],
                        "radar_backup": WX_RADAR_BACKUP_CREDIT, "sat": WX_CREDIT["sat"]},
            "demo": bool(self.app.args.demo),
        }

    def planes(self, q):
        try:
            lat, lon = float(q["lat"]), float(q["lon"])
            r_mi = min(max(float(q.get("r", 25)), 1.0), 290.0)
        except (KeyError, ValueError):
            return 400, {"error": "need lat, lon, r"}
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return 400, {"error": "bad lat/lon"}
        nm = min(250, max(5, math.ceil(r_mi * NM_PER_MI / 5) * 5))
        want_trails = q.get("trails", "1") != "0"
        if self.app.args.demo:                # demo: the App's fake fleet around home
            planes, trails = self._demo()
            source, t, error = "demo", time.time(), None
        else:
            t, planes, source, error = self.area.get(lat, lon, nm)
            trails = self.area.trails
        out = []
        for p in planes:
            d = haversine_mi(lat, lon, p["lat"], p["lon"])
            if d > r_mi:
                continue
            q2 = dict(p)
            q2["dist"] = round(d, 2)
            q2["brg"] = round(bearing_deg(lat, lon, p["lat"], p["lon"]), 1)
            q2["fol"] = is_followed_raw(p["reg"], p["hex"])
            q2["big"] = is_big({"category": p["cat"], "type": p["type"]})
            q2["heli"] = is_heli({"category": p["cat"], "type": p["type"]})
            q2["mph"] = round(p["gs"] * KT_TO_MPH) if isinstance(p["gs"], (int, float)) else None
            q2["route"] = self.route_of(p["cs"])
            info = self.app.lookups.aircraft.get(p["hex"]) or {}
            q2["photo"] = info.get("photo")
            q2["trail"] = list(trails.get(p["hex"], ())) if want_trails else []
            out.append(q2)
        out.sort(key=lambda p: p["dist"])
        for p in out[:LOOKUPS_PER_POLL]:          # routes/photos for the nearest planes
            self.app.lookups.want({"callsign": p["cs"], "hex": p["hex"]}, prio=0)
        return 200, {"t": t, "now": time.time(), "source": source, "error": error, "r": r_mi, "planes": out}

    def _demo(self):
        planes, trails, _, _, _ = self.app.store.snapshot()
        out = []
        for p in planes:
            out.append({"hex": p["hex"], "cs": p["callsign"], "reg": p["reg"], "type": p["type"],
                        "desc": p.get("desc"), "owner": p.get("owner"), "lat": p["lat"], "lon": p["lon"],
                        "alt": p["alt"], "ground": p["ground"], "gs": p["gs"], "trk": p["track"], "rate": p["rate"],
                        "sq": p["squawk"], "emerg": p["emerg"], "mil": p["mil"], "cat": p["category"]})
        return out, {h: [(round(a, 5), round(b, 5)) for a, b in tr] for h, tr in trails.items()}

    def plane(self, hx):
        hx = hx.lower()[:12]
        info = self.app.lookups.aircraft.get(hx)
        return 200, {"hex": hx, "info": info, "photo": (info or {}).get("photo")}

    def weather(self):
        wx = self.app.wx
        home_lat, home_lon = config.HOME_LAT, config.HOME_LON
        rise, sett = sun_events(home_lat, home_lon)
        ph, illum, name = moon_phase(time.time())
        hist = list(wx.pressure_hist)
        trend = None
        if len(hist) >= 2:
            t_last, p_last = hist[-1]
            older = [p for t, p in hist if t_last - t >= 3 * 3600 - 600]
            if older:
                trend = round(p_last - older[-1], 3)
        return 200, {
            "now": time.time(), "cond": wx.cond, "cond_error": wx.cond_error, "nws": wx.now,
            "forecast": list(wx.forecast), "daily": list(wx.daily), "hourly": list(wx.hourly),
            "alerts": list(wx.alerts), "faa": dict(wx.faa), "pressure_trend_3h": trend,
            "sun": {"rise": rise, "set": sett}, "moon": {"phase": ph, "illum": illum, "name": name},
            "home": {"lat": home_lat, "lon": home_lon, "name": config.HOME_NAME},
        }

    # ------------------------------------------------------------------ static files
    @staticmethod
    def static(path):
        rel = posixpath.normpath("/" + path).lstrip("/") or "index.html"
        full = os.path.realpath(os.path.join(WEBUI_DIR, rel))
        if not full.startswith(os.path.realpath(WEBUI_DIR) + os.sep) or not os.path.isfile(full):
            return None
        with open(full, "rb") as f:
            body = f.read()
        return body, CTYPES.get(os.path.splitext(full)[1], "application/octet-stream")
