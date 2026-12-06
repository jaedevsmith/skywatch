"""Weather map overlays (radar, satellite, labels, NWS warnings, wind/temperature grid)."""
import io
import math
import os
import queue
import threading
import time

import pygame
import requests

from .config import (
    CACHE_DIR,
    IEM_RETRY_S,
    RADAR_LOOP_MINUTES,
    SAT_LOOP_FRAMES,
    SAT_LOOP_STEP_MIN,
    TILE_LAYERS,
    WARN_REFRESH_S,
    WARN_WMS,
    WIND_GRID,
    WIND_REFRESH_S,
    WX_RADAR_BACKUP_WMS,
    WX_RADAR_URL,
    WX_SAT_URL,
)
from .geo import m_per_px, world_px
from .state import wait_awake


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
