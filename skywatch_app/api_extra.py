"""JSON endpoints for the web UI's extra screens (webui/more.js): SHIPS, FOLLOW, LOGBOOK and SKY.

register(api) adds them to api.WebApi's route tables. Handlers run on the HTTP server's threads, next to the
App's own threads, so they only read shared data (copying lists and dicts first) and change the follow list
the same way the Pi's FOLLOW screen does.
"""
import copy
import math
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from . import config
from .astro import BRIGHT_STAR_NAMES, altaz, gmst_deg, moon_phase, moon_pos, sun_pos
from .config import FOLLOW_POLL_SECONDS, LOG_DB, LOG_MAX_MI, SHIP_BBOX, SHIP_CENTER, SHIP_RANGE_MI, SHIP_SOURCE, \
    SHIP_STALE_MIN
from .geo import bearing_deg, cardinal, haversine_mi
from .satellites import HAVE_SGP4, look, observer_ecef, sat_state, subpoint, sunlit
from .ships import FLAGS, clean_destination
from .state import FOLLOW, UI, follow_key, save_settings

FOLLOW_MAX = 50               # most entries the web UI may add to the follow list
REG_RE = re.compile(r"[A-Z0-9][A-Z0-9-]{0,9}")   # tail numbers (N942DZ, G-EUPT, C-FABC) or 6-char ICAO hex
LOG_WAIT_S = 2.0              # longest an HTTP thread waits for the logbook thread's first stats
RECENT_CACHE_S = 10           # recent passes are read from the DB at most this often
ISS = 25544


def _r(x, nd=1):
    return round(x, nd) if isinstance(x, (int, float)) and math.isfinite(x) else None


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


class Extra:
    def __init__(self, api):
        self.api = api
        self.app = api.app
        self.recent_lock = threading.Lock()
        self.recent = (0.0, [], None)            # (time, rows, error)
        self.sat_lock = threading.Lock()
        self.sat_src, self.sat_copies = None, []

    # ------------------------------------------------------------------ SHIPS
    def ships(self, q):
        feed = self.app.shipfeed
        out = []
        for s in feed.snapshot():
            hdg = s.get("heading")
            hdg = s.get("cog") if hdg is None or hdg >= 360 else hdg
            if hdg is None or (not s["moving"] and s.get("heading") in (None, 511)):
                hdg = None                      # drawn as a dot, like the Pi
            eta = s.get("eta") or ""
            if eta:
                try:
                    eta = time.strftime("%b %d %H:%M", time.strptime(eta, "%m-%d %H:%M")) + " UTC"
                except (ValueError, TypeError):
                    eta = str(eta)
            flag = s.get("flag") or ""
            out.append({
                "mmsi": s["mmsi"], "name": (s.get("name") or "").strip() or None,
                "lat": s["lat"], "lon": s["lon"], "kind": s["kind"], "color": _hex(s["color"]),
                "stale": s["stale"], "moving": s["moving"], "dir": s["dir"],
                "status": self.app.ship_status(s), "sog": _num(s.get("sog")), "cog": _num(s.get("cog")),
                "hdg": _num(hdg), "dest": clean_destination(s.get("dest")) or None, "eta": eta or None,
                "length": _num(s.get("length")), "beam": _num(s.get("beam")), "draught": _num(s.get("draught")),
                "flag": FLAGS.get(flag, flag) or None, "imo": s.get("imo") or None,
                "callsign": (s.get("callsign") or "").strip() or None, "age": _r(s["age"], 0),
                "source": s.get("source"),
            })
        return 200, {
            "now": time.time(), "ships": out, "error": feed.error, "last_ok": feed.last_ok or None,
            "source": "your receiver" if SHIP_SOURCE == "aiscatcher" else "Open Waters AIS",
            "center": list(SHIP_CENTER), "range_mi": SHIP_RANGE_MI, "bbox": list(SHIP_BBOX),
            "stale_min": SHIP_STALE_MIN, "show_stale": bool(UI.get("ghost_ships")),
        }

    # ------------------------------------------------------------------ FOLLOW
    def follow_state(self):
        now = time.time()
        status = dict(self.app.follow.status)
        track = getattr(self.app, "track", None)
        tracking = track.get("key") if isinstance(track, dict) else None
        home_lat, home_lon = config.HOME_LAT, config.HOME_LON
        entries = []
        for e in list(FOLLOW["list"]):
            k = follow_key(e)
            s = status.get(k)
            row = {"key": k, "reg": e.get("reg") or None, "hex": (e.get("hex") or "").lower() or None,
                   "state": "checking", "checked": None, "last_air": None, "ac": None,
                   "dist": None, "brg": None, "dir": None, "near": False}
            if s:
                row["checked"], row["last_air"] = s.get("checked"), s.get("last_air")
                a = s.get("ac")
                row["state"] = "airborne" if s.get("airborne") and a else ("ground" if a else "not_flying")
                if a and _num(a.get("lat")) is not None and _num(a.get("lon")) is not None:
                    alt = a.get("alt_baro")
                    ground = alt == "ground"
                    if not isinstance(alt, (int, float)) or isinstance(alt, bool):
                        alt = _num(a.get("alt_geom"))
                    gs = _num(a.get("gs"))
                    row["ac"] = {"lat": a["lat"], "lon": a["lon"], "alt": None if ground or alt is None else int(alt),
                                 "ground": ground, "mph": round(gs * config.KT_TO_MPH) if gs is not None else None,
                                 "trk": _num(a.get("track")), "cs": (a.get("flight") or "").strip() or None,
                                 "type": a.get("t") or None, "hex": (a.get("hex") or row["hex"] or "").lower() or None,
                                 "reg": a.get("r") or row["reg"]}
                    d = haversine_mi(home_lat, home_lon, a["lat"], a["lon"])
                    b = bearing_deg(home_lat, home_lon, a["lat"], a["lon"])
                    row.update(dist=round(d, 1), brg=round(b), dir=cardinal(b), near=d <= config.LOCAL_RANGE_MI)
                    if not row["hex"]:
                        row["hex"] = row["ac"]["hex"]
            entries.append(row)
        return {"now": now, "auto": bool(FOLLOW["auto"]), "poll_s": FOLLOW_POLL_SECONDS, "tracking": tracking,
                "near_mi": config.LOCAL_RANGE_MI, "max": FOLLOW_MAX, "entries": entries}

    def follow(self, q):
        return 200, self.follow_state()

    @staticmethod
    def _body(b):
        return b if isinstance(b, dict) else {}

    def follow_add(self, body):
        raw = self._body(body).get("reg")
        if not isinstance(raw, str):
            return 400, {"error": "Enter a tail number or ICAO hex"}
        t = raw.strip().replace(" ", "").upper()
        if not t:
            return 400, {"error": "Enter a tail number or ICAO hex"}
        if len(t) > 10 or not REG_RE.fullmatch(t):
            return 400, {"error": "Use letters, digits and dashes only (e.g. N942DZ or G-EUPT)"}
        if re.fullmatch(r"[0-9A-F]{6}", t) and not t.startswith("N"):     # same rule as the Pi's keyboard
            e = {"reg": "", "hex": t.lower()}
        else:
            e = {"reg": t, "hex": ""}
        key = follow_key(e)
        existing = {follow_key(x) for x in list(FOLLOW["list"])}
        added = key not in existing
        if added:
            if len(existing) >= FOLLOW_MAX:
                return 400, {"error": f"The follow list is full ({FOLLOW_MAX})"}
            FOLLOW["list"].append(e)
            save_settings()
            self.app.follow.check_now(e)
        st = self.follow_state()
        st.update(key=key, added=added)
        return 200, st

    def follow_remove(self, body):
        key = self._body(body).get("key")
        if not isinstance(key, str) or not key.strip() or len(key) > 40:
            return 400, {"error": "Missing key"}
        key = key.strip().upper()
        if key not in {follow_key(x) for x in list(FOLLOW["list"])}:
            return 404, {"error": f"{key} is not on the follow list"}
        FOLLOW["list"] = [e for e in FOLLOW["list"] if follow_key(e) != key]
        track = getattr(self.app, "track", None)
        if isinstance(track, dict) and track.get("key") == key:
            try:
                self.app.stop_track(manual=True)      # same as removing it on the Pi
            except Exception:  # noqa: BLE001
                pass
        save_settings()
        st = self.follow_state()
        st.update(key=key, removed=True)
        return 200, st

    def follow_auto(self, body):
        v = self._body(body).get("auto")
        if not isinstance(v, bool):
            return 400, {"error": "auto must be true or false"}
        FOLLOW["auto"] = v
        save_settings()
        return 200, self.follow_state()

    # ------------------------------------------------------------------ LOGBOOK
    def _recent_passes(self):
        """The latest passes, read through a separate read-only connection (the logbook thread owns writing)."""
        with self.recent_lock:
            t, rows, err = self.recent
            if time.time() - t < RECENT_CACHE_S:
                return rows, err
            rows, err = [], None
            if os.path.exists(LOG_DB):
                db = None
                try:
                    db = sqlite3.connect(Path(LOG_DB).as_uri() + "?mode=ro", uri=True, timeout=1.0)
                    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
                    for r in db.execute(
                            "SELECT hex, reg, callsign, airline, type, typedesc, mil, first_seen, last_seen, min_dist, "
                            "min_alt, orig, dest FROM passes WHERE day >= ? ORDER BY last_seen DESC LIMIT 25",
                            (since,)):
                        rows.append({"hex": r[0], "reg": r[1] or None, "cs": (r[2] or "").strip() or None,
                                     "airline": r[3], "type": r[4] or None, "desc": r[5] or None, "mil": bool(r[6]),
                                     "first": r[7], "last": r[8], "dist": _r(r[9]), "alt": r[10],
                                     "orig": r[11], "dest": r[12]})
                except sqlite3.Error as e:
                    err = f"logbook: {type(e).__name__}"
                finally:
                    if db is not None:
                        db.close()
            self.recent = (time.time(), rows, err)
            return rows, err

    def logbook(self, q):
        lb = self.app.logbook
        base = {"now": time.time(), "log_max_mi": LOG_MAX_MI}
        if self.app.args.demo:
            return 200, dict(base, demo=True, ready=False)
        lb.want_stats.set()
        st = lb.stats
        if st is None and lb.is_alive():           # first look: give the logbook thread a moment
            end = time.time() + LOG_WAIT_S
            while st is None and time.time() < end:
                time.sleep(0.1)
                st = lb.stats
        if st is None:
            return 200, dict(base, demo=False, ready=False, running=lb.is_alive())

        def rec(c):
            if not c:
                return None
            return {"who": c[0], "type": c[1] or None, "dist": _r(c[2]), "alt": c[3], "t": c[4],
                    "orig": c[5], "dest": c[6], "orig_dist": _r(c[7], 0), "dest_dist": _r(c[8], 0)}
        out = {
            "today": st["today"], "today_count": st["today_count"], "today_types": st["today_types"],
            "today_mil": st["today_mil"], "busiest_hour": st["busiest_hour"],
            "days": [[d, c] for d, c in st["days"]], "total": st["total"], "since": st["since"],
            "closest": rec(st["closest"]), "far_orig": rec(st["far_orig"]), "far_dest": rec(st["far_dest"]),
            "types_total": st["types_total"],
            "newest": [{"type": a, "desc": b or None, "t": c} for a, b, c in st["newest"]],
            "top_types": [{"type": a, "desc": b or None, "n": c} for a, b, c in st["top_types"]],
            "top_airlines": [{"name": a, "n": b} for a, b in st["top_airlines"]],
        }
        recent, err = self._recent_passes()
        return 200, dict(base, demo=False, ready=True, stats=out, recent=recent, recent_error=err)

    # ------------------------------------------------------------------ SKY
    def _sats(self):
        """Private copies of the satellite orbits: pure-Python Satrec objects keep scratch state in themselves,
        so sharing them with the App's threads could garble a position now and then."""
        src = self.app.satellites.sats
        with self.sat_lock:
            if src is not self.sat_src:
                copies = []
                for name, sat, norad in list(src):
                    try:
                        c = copy.copy(sat)
                    except Exception:  # noqa: BLE001 - C version: calls hold the GIL, sharing is fine
                        c = sat
                    copies.append((name, c, norad))
                self.sat_src, self.sat_copies = src, copies
            return list(self.sat_copies)

    def sky(self, q):
        now = time.time()
        lat, lon = config.HOME_LAT, config.HOME_LON
        sra, sdec, _ = sun_pos(now)
        sun_alt, sun_az = altaz(sra, sdec, now, lat, lon)
        mra, mdec, _ = moon_pos(now)
        m_alt, m_az = altaz(mra, mdec, now, lat, lon)
        ph, illum, mname = moon_phase(now)
        out = {"now": now, "home": {"lat": lat, "lon": lon, "name": config.HOME_NAME},
               "sun": {"alt": _r(sun_alt), "az": _r(sun_az)},
               "moon": {"alt": _r(m_alt), "az": _r(m_az), "phase": round(ph, 4), "illum": round(illum, 3),
                        "name": mname},
               "have_sgp4": HAVE_SGP4, "catalog": bool(self.app.sky.ready)}
        # stars, constellation lines and names: only when asked (they move slowly; the page asks once a minute)
        if q.get("stars") == "1" and self.app.sky.ready:
            sky = self.app.sky
            lst = gmst_deg(now) + lon
            la = math.radians(lat)
            sla, cla = math.sin(la), math.cos(la)

            def aa(ra, dec):
                h = math.radians((lst - ra) % 360)
                de = math.radians(dec)
                alt = math.asin(max(-1.0, min(1.0, sla * math.sin(de) + cla * math.cos(de) * math.cos(h))))
                az = math.atan2(-math.sin(h) * math.cos(de), cla * math.sin(de) - sla * math.cos(de) * math.cos(h))
                return math.degrees(alt), math.degrees(az) % 360
            stars = []
            for ra, dec, mag, bv, sid in list(sky.stars):
                a, z = aa(ra, dec)
                if a < 0:
                    continue
                name = BRIGHT_STAR_NAMES.get(sid) if a > 5 else None
                stars.append([round(a, 2), round(z, 2), round(mag, 2), round(bv, 2), name])
            lines = []
            for p, r in list(sky.lines):
                pa, pb = aa(*p), aa(*r)
                if pa[0] > -1 and pb[0] > -1:
                    lines.append([round(pa[0], 2), round(pa[1], 2), round(pb[0], 2), round(pb[1], 2)])
            names = []
            for name, ra, dec in list(sky.names):
                a, z = aa(ra, dec)
                if a > 12:
                    names.append([name, round(a, 2), round(z, 2)])
            out.update(stars=stars, lines=lines, names=names)
        # satellites and the ISS
        sats, iss_now = [], None
        if HAVE_SGP4:
            obs = observer_ecef(lat, lon)
            for name, sat, norad in self._sats():
                try:
                    st = sat_state(sat, now)
                    if not st:
                        continue
                    el, az, rng = look(st[0], lat, lon, obs)
                    if norad == ISS:
                        sl, so, h = subpoint(st[0])
                        iss_now = {"alt": _r(el), "az": _r(az), "lat": _r(sl, 3), "lon": _r(so, 3),
                                   "height_mi": _r(h * 0.621371, 0), "range_mi": _r(rng * 0.621371, 0),
                                   "lit": bool(sunlit(st[1], now))}
                    if el > 0:
                        sats.append({"name": name, "norad": norad, "alt": _r(el), "az": _r(az),
                                     "lit": bool(sunlit(st[1], now))})
                except Exception:  # noqa: BLE001 - one bad orbit must not spoil the rest
                    continue
        passes = []
        for p in list(self.app.satellites.passes):
            if p.get("set", 0) > now:
                passes.append({k: (_r(p[k], 1) if k in ("max_el", "rise_az", "set_az", "max_az") else p.get(k))
                               for k in ("rise", "set", "max_t", "max_el", "rise_az", "set_az", "max_az", "visible")
                               if k in p})
        out.update(sats=sats, iss=iss_now, iss_loaded=self.app.satellites.iss is not None, passes=passes[:8])
        # aircraft seen from home, same elevation formula as the Pi
        planes = []
        try:
            code, body = self.api.planes({"lat": str(lat), "lon": str(lon), "r": str(config.LOCAL_RANGE_MI)})
        except Exception:  # noqa: BLE001
            code, body = 500, {}
        if code == 200:
            for p in body.get("planes") or []:
                if p.get("ground") or not p.get("alt"):
                    continue
                d_m = p["dist"] * config.M_PER_MI
                el = math.degrees(math.atan2(p["alt"] * 0.3048 - d_m * d_m / (2 * 6.371e6), max(d_m, 1)))
                if el <= 0:
                    continue
                planes.append({"hex": p["hex"], "label": p.get("cs") or p.get("reg") or p["hex"].upper(),
                               "alt_ft": p["alt"], "el": _r(el), "az": _r(p["brg"]), "dist": _r(p["dist"])})
        out["planes"] = planes
        out["planes_error"] = body.get("error") if code == 200 else "unavailable"
        return 200, out


    # ------------------------------------------------------------------ FRONTS (WX MAP)
    def fronts(self, q):
        d = self.app.fronts.get()
        if not d:
            return 503, {"error": self.app.fronts.error or "loading"}
        return 200, {"valid": d["valid"],
                     "fronts": [{"kind": f["kind"], "pts": [[la, lo] for la, lo in f["pts"]]} for f in d["fronts"]],
                     "highs": [list(h) for h in d["highs"]], "lows": [list(lw) for lw in d["lows"]]}


def register(api):
    x = Extra(api)
    api.extra = x
    api.get_routes.update({"/api/ships": x.ships, "/api/follow": x.follow, "/api/logbook": x.logbook,
                           "/api/sky": x.sky, "/api/fronts": x.fronts})
    api.post_routes.update({"/api/follow/add": x.follow_add, "/api/follow/remove": x.follow_remove,
                            "/api/follow/auto": x.follow_auto})
