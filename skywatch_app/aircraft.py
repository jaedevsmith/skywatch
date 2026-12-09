"""Aircraft data: the position store, feed polling, route/photo lookups, demo feed, follow watcher."""
import bisect
import io
import itertools
import math
import queue
import random
import threading
import time
from collections import deque

import pygame

from . import config
from .config import (
    AIRCRAFT_URL,
    EMERGENCY_SQUAWKS,
    FOLLOW_POLL_SECONDS,
    KT_TO_MPH,
    NM_PER_MI,
    POLL_IDLE_SECONDS,
    POLL_SECONDS,
    REPLAY_KEEP_MIN,
    REPLAY_KEYS,
    REPLAY_STEP_S,
    ROUTE_URL,
    SHOW_GROUND,
    SOURCES,
)
from .geo import bearing_deg, haversine_mi
from .fmt import is_big, wide_view
from .state import CENTER, FEED_WAKE, FOLLOW, follow_key, is_followed_raw, wait_awake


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
    if dist > config.RANGE_MI:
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


GEO_CACHE_MAX = 10000         # remembered distance/bearing pairs for snapshot() (~2 MB at most)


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
        self._geo = {}                # (center lat, lon, plane lat, lon) -> [distance, bearing]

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
        clat, clon, rng = CENTER["lat"], CENTER["lon"], config.RANGE_MI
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
        clat, clon, rng = CENTER["lat"], CENTER["lon"], config.RANGE_MI
        with self.lock:
            raw = list(self.planes.values())
            trails = {h: list(self.trails.get(h, ())) for h in self.planes}
            meta = (self.source, self.last_ok, self.error)
        planes = []
        geo = self._geo
        if len(geo) >= GEO_CACHE_MAX:
            geo.clear()
        for p in raw:          # center or range may have changed since the last fetch
            key = (clat, clon, p["lat"], p["lon"])
            g = geo.get(key)
            if g is None:      # positions only change every few seconds: compute each once
                g = geo[key] = [haversine_mi(clat, clon, p["lat"], p["lon"]), None]
            d = g[0]
            if d <= rng:
                if g[1] is None:
                    g[1] = bearing_deg(clat, clon, p["lat"], p["lon"])
                q = dict(p)
                q["dist"], q["brg"] = d, g[1]
                planes.append(q)
        planes.sort(key=lambda p: p["dist"])
        return (planes, trails) + meta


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
            nm = min(250, math.ceil(config.RANGE_MI * NM_PER_MI) + 2)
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
LOOKUP_CACHE_MAX = 3000       # routes and aircraft details kept in memory (oldest dropped; looked up again if seen)
PHOTO_CACHE_MAX = 150         # plane photos kept in memory (~100 KB each); a dropped photo is fetched again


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
                        self.aircraft[key]["photo"] = url      # for the web UI
                        if url:
                            img = self.session.get(url, timeout=10)
                            img.raise_for_status()
                            self.photos[key] = pygame.image.load(io.BytesIO(img.content), "photo.jpg")
            except Exception:  # noqa: BLE001
                self.failed[(kind, key)] = time.time()
            finally:
                self.pending.discard((kind, key))
            self._trim()
            time.sleep(0.5)

    def _trim(self):
        """Keep the caches from growing for as long as the Pi runs (it only has 1 GB)."""
        while len(self.photos) > PHOTO_CACHE_MAX:
            k = next(iter(self.photos))
            self.photos.pop(k, None)
            self.aircraft.pop(k, None)        # so the photo is fetched again if that plane comes back
        for cache in (self.routes, self.aircraft):
            while len(cache) > LOOKUP_CACHE_MAX:
                k = next(iter(cache))
                cache.pop(k, None)
                if cache is self.aircraft:
                    self.photos.pop(k, None)
        if len(self.failed) > 500:
            now = time.time()
            for k in [k for k, t in self.failed.items() if now - t >= 300]:
                self.failed.pop(k, None)      # past the 5-minute retry wait: no longer needed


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
    ("C6519", "AS65", "6519", "Airbus MH-65D Dolphin", "US Coast Guard", None, None),
    ("DAL2217", "B712", "N938AT", "Boeing 717-200", "Delta Air Lines", ("ATL", "Atlanta"), ("HOU", "Houston")),
]


class DemoFeed(threading.Thread):
    def __init__(self, store, lookups):
        super().__init__(daemon=True)
        self.store, self.ac = store, []
        rnd = random.Random(7)
        for i, (cs, t, reg, typ, airline, o, d) in enumerate(DEMO_FLEET):
            hx = f"a{rnd.randrange(16**5):05x}"
            small = t in ("C172", "PA28", "AS65")
            r, b = rnd.uniform(2, config.RANGE_MI * 0.9), rnd.uniform(0, 360)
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
                if haversine_mi(CENTER["lat"], CENTER["lon"], a["lat"], a["lon"]) > config.RANGE_MI * 0.98:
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
