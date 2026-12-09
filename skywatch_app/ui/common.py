"""Shared drawing helpers (text, buttons, toasts) and plane filtering."""
import math
import time

import pygame

from ..config import ACCENT, ARROW, BG, DIM, ELL, GRID, PANEL2, SCREEN_H, SCREEN_W, TEXT
from ..fmt import fmt_clock, fmt_duration, is_big, is_heli, wide_view
from ..state import CAT_GROUPS, FILT, GOLD, save_settings
from ..aircraft import route_plausible


# ------------------------------------------------------------------ the app
PLANE_SHAPE = [(0, -10), (1.5, -7), (2, -2), (10, 2), (10, 4), (2, 2.5), (1.5, 7), (5, 9.5), (5, 11),
               (0, 10), (-5, 11), (-5, 9.5), (-1.5, 7), (-2, 2.5), (-10, 4), (-10, 2), (-2, -2), (-1.5, -7)]


def _blade(x0, y0, x1, y1, w=0.9):
    """A rotor blade: a thin quad from (x0, y0) to (x1, y1), w wide each side of the line."""
    dx, dy = x1 - x0, y1 - y0
    n = math.hypot(dx, dy)
    nx, ny = -dy / n * w, dx / n * w
    return [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]


def _ellipse(cx, cy, rx, ry, n=18, a0=0.0, a1=2 * math.pi):
    return [(cx + rx * math.cos(a0 + (a1 - a0) * i / n), cy + ry * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + (0 if a1 - a0 >= 2 * math.pi else 1))]


def _shift(parts, dx, dy):
    return [[(x + dx, y + dy) for x, y in p] for p in parts]


# Side-view helicopter, nose to the right, about +-10 like PLANE_SHAPE. It isn't rotated by heading (a side
# view can't point north); it faces right when heading east-ish and is mirrored when heading west-ish.
# Parts are drawn in order; HELI_WINDOW goes on last in a dark color.
HELI_SHAPE = _shift([
    [(-10.6, -5.4), (-8.9, -5.4), (-8.4, -1.2), (-10.6, -0.4)],                  # tail fin
    [(-1.5, -3.4), (-9.6, -2.3), (-9.6, -0.5), (-1.5, 0.9)],                     # tail boom
    _ellipse(-9.4, -4.6, 2.1, 2.1, 12),                                         # tail rotor disc
    [(-0.6, 1.4), (0.5, 1.4), (-0.4, 4.2), (-1.5, 4.2)],                          # skid struts
    [(4.3, 1.4), (5.4, 1.4), (6.1, 4.2), (5.0, 4.2)],
    [(-3.4, 3.9), (6.6, 3.9), (7.6, 2.9), (8.2, 3.4), (7.0, 5.1), (-3.4, 5.1)],   # skid, upturned toe
    [(1.1, -7.4), (2.5, -7.4), (2.5, -4.3), (1.1, -4.3)],                         # mast
    [(-9.2, -8.7), (12.2, -8.7), (12.2, -7.2), (-9.2, -7.2)],                     # main rotor
    _ellipse(2.4, -1.4, 5.6, 3.9, 20),                                          # cabin bubble
], -0.8, 1.8)
HELI_WINDOW = _shift([_ellipse(3.4, -2.0, 3.2, 2.4, 10, -math.pi / 2, math.pi / 2.6) + [(3.4, -0.4)]],
                     -0.8, 1.8)[0]
def heli_parts(p, k=1.0):
    """The helicopter's parts (window last) scaled by k, mirrored to face its direction of travel."""
    flip = -1 if 180 < (p.get("track") or 0) % 360 < 360 else 1
    return [[(x * k * flip, y * k) for x, y in part] for part in HELI_SHAPE + [HELI_WINDOW]]


def draw_parts(scr, parts, fill, edge=(0, 0, 0), window=False):
    """Draw icon parts filled; with window=True the last part is the helicopter's dark window."""
    for i, poly in enumerate(parts):
        win = window and i == len(parts) - 1
        pygame.draw.polygon(scr, (20, 30, 45) if win else fill, poly)
        pygame.draw.polygon(scr, edge, poly, 1)


TABS = ["wxmap", "weather", "radar", "list", "ships", "follow", "log", "sky"]   # bottom bar, left to right
VIEWS = TABS + ["detail"]
PLANE_VIEWS = {"radar", "list", "follow", "sky", "detail", "places"}   # screens that show live planes     # DETAIL opens by tapping a plane on the radar or list; no tab of its own
TAB_LABELS = {"log": "LOGBOOK", "wxmap": "WX MAP"}


class Common:
    """Shared drawing helpers (text, buttons, toasts) and plane filtering. Mixed into App (app.py)."""

    def plane_group(self, p):
        if is_heli(p):
            return "heli"
        for key, _, codes in CAT_GROUPS:
            if codes and p.get("category") in codes:
                return key
        return "other"

    def important(self, p):
        return (p["emerg"] or p["mil"] or self.followed(p) or p["hex"] == self.selected
                or (self.track and p["hex"] == self.track["hex"]))

    def apply_filters(self, planes):
        self._followed_memo = {}
        try:
            return self._apply_filters(planes)
        finally:
            self._followed_memo = None

    def _apply_filters(self, planes):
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

    def show_toast(self, text, secs=5):
        self.toast = (text, time.time() + secs)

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

    def draw_toast(self):
        if not self.toast or time.time() > self.toast[1]:
            self.toast = None
            return
        surf = self.f["sb"].render(self.toast[0], True, (255, 255, 255))
        r = surf.get_rect(midbottom=(SCREEN_W // 2, SCREEN_H - self.TAB_H - 14)).inflate(30, 16)
        pygame.draw.rect(self.screen, (20, 30, 45), r, border_radius=10)
        pygame.draw.rect(self.screen, GOLD, r, 2, border_radius=10)
        self.screen.blit(surf, surf.get_rect(center=r.center))

    def text_sh(self, s, font, color, pos, anchor="topleft"):
        """Text with a dark outline, for labels over busy imagery."""
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            self.text(s, font, (0, 0, 0), (pos[0] + dx, pos[1] + dy), anchor)
        return self.text(s, font, color, pos, anchor)
