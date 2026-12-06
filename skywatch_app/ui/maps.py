"""Map plumbing shared by the radar, ships and WX MAP tabs: weather layers, loops, range, dragging and touch."""
import calendar
import math
import time

import pygame

from .. import config
from ..config import (
    ACCENT,
    BG,
    ELL,
    MAP_CREDIT,
    MAP_TILES,
    RADAR_LOOP_FRAME_S,
    RADAR_LOOP_HOLD_S,
    RADAR_LOOP_MINUTES,
    RANGE_STEPS,
    SAT_LOOP_STEP_MIN,
    SAT_MAP_CREDIT,
    SHIP_RANGE_STEPS,
    TEXT,
    WXMAP_RANGE_STEPS,
    WX_CREDIT,
    WX_RADAR_BACKUP_CREDIT,
)
from ..state import CENTER, UI, WX, WXMAP, save_settings, set_center, set_range
from ..maps import MapLayer


class MapControls:
    """Map plumbing shared by the radar, ships and WX MAP tabs: weather layers, loops, range, dragging and touch. Mixed into App (app.py)."""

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
            self.maps[(round(CENTER["lat"], 4), round(CENTER["lon"], 4), config.RANGE_MI, st)] = MapLayer(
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
        i = RANGE_STEPS.index(config.RANGE_MI) if config.RANGE_MI in RANGE_STEPS else \
            min(range(len(RANGE_STEPS)), key=lambda k: abs(RANGE_STEPS[k] - config.RANGE_MI))
        j = max(0, min(len(RANGE_STEPS) - 1, i + d))
        if RANGE_STEPS[j] != config.RANGE_MI:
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

    def start_move(self):
        self.view = "radar"
        self.move_mode = True
