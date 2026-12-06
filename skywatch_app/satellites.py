"""Satellite orbits (ISS + bright satellites) and ISS pass predictions."""
import math
import os
import threading
import time

from .config import CACHE_DIR, HOME_LAT, HOME_LON
from .state import wait_awake
from .astro import altaz, gmst_deg, julian, sun_pos


try:
    from sgp4.api import Satrec       # satellite orbits (apt: python3-sgp4)
    HAVE_SGP4 = True
except ImportError:
    HAVE_SGP4 = False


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
