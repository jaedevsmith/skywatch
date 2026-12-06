"""Map tiles (Esri) drawn under the radar and ship maps."""
import math
import os
import threading
import time

import pygame

from . import config
from .config import BASEMAPS, BG, CACHE_DIR, M_PER_MI
from .geo import m_per_px, world_px
from .state import CENTER


# ------------------------------------------------------------------ map tiles
PROJ_CACHE_MAX = 15000        # remembered point projections per map layer (~4 MB at most)
PROJ_LAYERS = 3               # only the layers used most recently keep them
_PROJ_RECENT = {}             # those layers, oldest first (a dict used as an ordered set)


class MapLayer:
    def __init__(self, session, rect, center, radius_px, enabled=True, lat=None, lon=None, range_mi=None,
                 style="dark"):
        self.session, self.rect, self.center = session, rect, center
        self.layers, self.shade = BASEMAPS.get(style, BASEMAPS["dark"])
        self.lat = CENTER["lat"] if lat is None else lat
        self.lon = CENTER["lon"] if lon is None else lon
        self.mpp = (range_mi or config.RANGE_MI) * M_PER_MI / radius_px          # meters per screen pixel
        zf = math.log2(m_per_px(self.lat, 0) / self.mpp)
        self.z = max(3, min(16, math.ceil(zf)))
        self.s = m_per_px(self.lat, self.z) / self.mpp      # world px -> screen px
        self.wc = world_px(self.lat, self.lon, self.z)
        self.surface = None
        self._proj = {}             # (lat, lon) -> screen (x, y), see project()
        if enabled:
            threading.Thread(target=self._build, daemon=True).start()

    def project(self, lat, lon):
        # Trails re-project the same points every frame; a layer's geometry never changes, so remember them.
        xy = self._proj.get((lat, lon))
        if xy is None:
            x, y = world_px(lat, lon, self.z)
            xy = (self.center[0] + (x - self.wc[0]) * self.s,
                  self.center[1] + (y - self.wc[1]) * self.s)
            if not self._proj or len(self._proj) >= PROJ_CACHE_MAX:
                self._proj.clear()
                _PROJ_RECENT.pop(self, None)
                _PROJ_RECENT[self] = True
                while len(_PROJ_RECENT) > PROJ_LAYERS:        # an older layer gives its memory back
                    old = next(iter(_PROJ_RECENT))
                    del _PROJ_RECENT[old]
                    old._proj.clear()
            self._proj[(lat, lon)] = xy
        return xy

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
