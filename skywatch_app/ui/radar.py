"""RADAR tab."""
import math
import time

import pygame

from .. import config
from ..config import ACCENT, DIM, ELL, EMERG, GRID, HOME, MIL, PANEL, PANEL2, SWEEP_DEG_PER_SEC, TEXT
from ..geo import cardinal
from ..fmt import alt_color, alt_text_color, fmt_alt, is_heli, label_of, wide_view
from ..state import GOLD, STAR, UI
from ..satellites import HAVE_SGP4
from .common import PLANE_SHAPE, draw_parts, heli_parts


class RadarTab:
    """RADAR tab. Mixed into App (app.py)."""

    # ---------------------------------------------------------- radar view
    def draw_radar(self, planes, trails, error, last_ok):
        scr = self.screen
        rr = self.radar_rect
        cx, cy = self.center
        scr.set_clip(rr)
        m = self.map                       # a property: look it up once per frame
        self.blit_map("radar", m, rr)
        self.draw_wx(m, rr)
        step = next((st for st in (1, 2, 5, 10, 15, 20, 25, 50, 100) if config.RANGE_MI / st <= 5), 100)
        rings = list(range(step, int(config.RANGE_MI) + 1, step))
        if not rings or rings[-1] < config.RANGE_MI:
            rings.append(config.RANGE_MI)
        if UI["rings"]:
            for v in rings:
                rad = self.radius * v / config.RANGE_MI
                pygame.draw.circle(scr, GRID, (cx, cy), int(rad), 1)
                self.text(f"{v:g} mi", "xs", GRID, (cx + 4, cy - rad + 2))
            pygame.draw.line(scr, (30, 48, 64), (cx - self.radius, cy), (cx + self.radius, cy))
            pygame.draw.line(scr, (30, 48, 64), (cx, cy - self.radius), (cx, cy + self.radius))
            self.text("N", "sb", GRID, (cx, cy - self.radius - 2), "midbottom")
        if UI["sweep"]:
            self.draw_sweep(cx, cy)
        self.draw_radar_ships(m, rr)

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
                x, y = m.project(p["lat"], p["lon"])
                th = math.radians(p["track"] or 0)
                c, s = math.cos(th), math.sin(th)
                pygame.draw.polygon(scr, col, [(x + 6 * s, y - 6 * c), (x - 4 * c - 4 * s, y - 4 * s + 4 * c),
                                               (x + 4 * c - 4 * s, y + 4 * s + 4 * c)])
                if not self.move_mode:
                    self.hit((x - 14, y - 14, 28, 28), lambda p=p: self.select(p))
                continue
            tr = trails_shown.get(p["hex"], [])
            if len(tr) > 1:
                pts = [m.project(la, lo) for la, lo in tr]
                dark = (col.r // 2, col.g // 2, col.b // 2)
                pygame.draw.lines(scr, dark, False, pts, 2)
            x, y = m.project(p["lat"], p["lon"])
            k = 1.5 if p["alt"] and p["alt"] > 12000 else 1.25
            heli = is_heli(p)
            if heli:                                                # side view, faces its direction of travel
                offs = heli_parts(p, k * 1.25)
            else:
                ck = (p["track"] or 0, k)
                offs = self._shape_cache.get(ck)                    # rotated icon outline for this heading
                if offs is None:
                    th = math.radians(p["track"] or 0)
                    c, s = math.cos(th), math.sin(th)
                    offs = [[((px * c - py * s) * k, (px * s + py * c) * k) for px, py in PLANE_SHAPE]]
                    if len(self._shape_cache) >= 5000:
                        self._shape_cache.clear()
                    self._shape_cache[ck] = offs
            fill = EMERG if p["emerg"] else (MIL if p["mil"] else col)
            draw_parts(scr, [[(x + ox, y + oy) for ox, oy in part] for part in offs], fill, window=heli)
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
            self.draw_iss_on_map(m, rr)

        pygame.draw.circle(scr, HOME, (cx, cy), 5)
        pygame.draw.circle(scr, HOME, (cx, cy), 10, 1)
        if not planes:
            msg = "Clear skies" if last_ok else ("No data - " + error if error else "Connecting" + ELL)
            self.text(msg, "m", DIM, (cx, cy + 40), "center")
        if m.surface:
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
