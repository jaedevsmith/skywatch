"""WX MAP tab."""
import math

import pygame

from ..config import ACCENT, DEG, DIM, ELL, HOME
from ..state import CENTER, TRACK_SAVED, WXMAP


FRONT_COLORS = {"COLD": (40, 110, 255), "WARM": (235, 45, 45), "OCFNT": (175, 70, 215), "TROF": (225, 150, 50)}
FRONT_SPACING, FRONT_SIZE = 52, 9         # px between symbols, symbol half-width


def _walk(pts):
    """Screen polyline -> cumulative lengths."""
    cum = [0.0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
    return cum


def _at(pts, cum, d):
    """Point and unit direction at distance d along the polyline."""
    i = max(1, min(len(pts) - 1, next((k for k in range(1, len(cum)) if cum[k] >= d), len(cum) - 1)))
    (x0, y0), (x1, y1) = pts[i - 1], pts[i]
    seg = cum[i] - cum[i - 1] or 1.0
    t = (d - cum[i - 1]) / seg
    return (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t), ((x1 - x0) / seg, (y1 - y0) / seg)


def _piece(pts, cum, d0, d1):
    """The stretch of the polyline from distance d0 to d1."""
    a, _ = _at(pts, cum, d0)
    b, _ = _at(pts, cum, d1)
    return [a] + [p for p, c in zip(pts, cum) if d0 < c < d1] + [b]


def front_symbols(pts, kind):
    """[(points, color)] for the pips along a front in screen space. Pips go on the left of the point order
    (screen y points down, so left of direction (ux, uy) is (uy, -ux)), which is the way the front moves."""
    cum = _walk(pts)
    out = []
    if cum[-1] < FRONT_SPACING * 0.6:
        return out
    n = int(cum[-1] // FRONT_SPACING) or 1
    s = FRONT_SIZE
    for k in range(n):
        d = (k + 0.5) * cum[-1] / n
        (cx, cy), (ux, uy) = _at(pts, cum, d)
        nx, ny = uy, -ux
        if kind == "COLD" or (kind in ("OCFNT", "STNRY") and k % 2 == 0):
            shape = "tri"
        else:
            shape = "semi"
        if kind == "STNRY" and shape == "semi":
            nx, ny = -nx, -ny                 # stationary: warm half-circles on the other side
        if shape == "tri":
            poly = [(cx - ux * s, cy - uy * s), (cx + ux * s, cy + uy * s), (cx + nx * s * 1.6, cy + ny * s * 1.6)]
        else:
            poly = [(cx + ux * s * math.cos(t) + nx * s * math.sin(t), cy + uy * s * math.cos(t) + ny * s * math.sin(t))
                    for t in (i * math.pi / 10 for i in range(11))]
        col = FRONT_COLORS.get(kind)
        if kind == "STNRY":
            col = FRONT_COLORS["COLD"] if shape == "tri" else FRONT_COLORS["WARM"]
        out.append((poly, col))
    return out


class WxMapTab:
    """WX MAP tab. Mixed into App (app.py)."""

    # ---------------------------------------------------------- WX MAP view (weather only, no aircraft)
    @staticmethod
    def wind_color(mph):
        if mph is None or mph < 5:
            return (150, 160, 175)
        return (90, 210, 120) if mph < 15 else (240, 220, 90) if mph < 25 else (255, 150, 60) if mph < 35 \
            else (255, 80, 80)

    @staticmethod
    def temp_color(f):
        c = pygame.Color(0, 0, 0)
        c.hsva = (260 - 260 * min(max((f - 20) / 80.0, 0), 1), 55, 100, 100)
        return c

    def draw_wind(self, m, pts, L):
        scr = self.screen
        for q in pts:
            x, y = m.project(q["lat"], q["lon"])
            if L["wind"] and q["wind"] is not None and q["dir"] is not None:
                col = self.wind_color(q["wind"])
                if q["wind"] < 1:
                    pygame.draw.circle(scr, col, (int(x), int(y)), 5, 2)
                else:
                    th = math.radians(q["dir"] + 180)            # meteorological "from" -> arrow points downwind
                    ln = 12 + min(q["wind"], 40) * 0.7
                    dx, dy = math.sin(th), -math.cos(th)
                    tip = (x + dx * ln / 2, y + dy * ln / 2)
                    tail = (x - dx * ln / 2, y - dy * ln / 2)
                    pygame.draw.line(scr, (0, 0, 0), tail, tip, 5)
                    pygame.draw.line(scr, col, tail, tip, 3)
                    px, py = -dy, dx
                    head = [tip, (tip[0] - dx * 8 + px * 5, tip[1] - dy * 8 + py * 5),
                            (tip[0] - dx * 8 - px * 5, tip[1] - dy * 8 - py * 5)]
                    pygame.draw.polygon(scr, col, head)
                    pygame.draw.polygon(scr, (0, 0, 0), head, 1)
                lab = f"{q['wind']:.0f}"
                if q.get("gust") and q["gust"] >= max(20, q["wind"] + 10):
                    lab += f" g{q['gust']:.0f}"
                self.text_sh(lab, "xs", col, (x + 10, y + 4))
            if L["temps"] and q["temp"] is not None:
                self.text_sh(f"{q['temp']:.0f}{DEG}", "sb", self.temp_color(q["temp"]),
                             (x, y - 14) if L["wind"] else (x, y), "midbottom" if L["wind"] else "center")

    def draw_fronts(self, m, rr, fr):
        """Fronts (with their triangles / half-circles), troughs and H/L centers, drawn once per view."""
        key = (round(m.lat, 4), round(m.lon, 4), round(m.mpp, 2), rr.size, fr["valid"], len(fr["fronts"]))
        if getattr(self, "_fronts_key", None) != key:
            surf = pygame.Surface(rr.size, pygame.SRCALPHA)
            view = pygame.Rect(0, 0, rr.w, rr.h).inflate(80, 80)
            for f in fr["fronts"]:
                pts = []
                for la, lo in f["pts"]:
                    x, y = m.project(la, lo)
                    pts.append((x - rr.x, y - rr.y))
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                if max(xs) < view.left or min(xs) > view.right or max(ys) < view.top or min(ys) > view.bottom:
                    continue
                if max(map(abs, xs + ys)) > 1e6:
                    continue
                kind = f["kind"]
                if kind == "TROF":                       # trough: dashed orange, no pips
                    cum = _walk(pts)
                    d = 0.0
                    while d < cum[-1]:
                        seg = _piece(pts, cum, d, min(d + 10, cum[-1]))
                        if len(seg) > 1:
                            pygame.draw.lines(surf, FRONT_COLORS["TROF"], False, seg, 3)
                        d += 17
                    continue
                pygame.draw.lines(surf, (0, 0, 0), False, pts, 6)
                if kind == "STNRY":                      # alternating blue / red stretches
                    cum = _walk(pts)
                    n = max(1, int(cum[-1] // FRONT_SPACING))
                    step = cum[-1] / n
                    for k in range(n):
                        seg = _piece(pts, cum, k * step, (k + 1) * step)
                        pygame.draw.lines(surf, FRONT_COLORS["COLD"] if k % 2 == 0 else FRONT_COLORS["WARM"],
                                          False, seg, 3)
                else:
                    pygame.draw.lines(surf, FRONT_COLORS[kind], False, pts, 3)
                for poly, col in front_symbols(pts, kind):
                    if view.collidepoint(poly[0]):
                        pygame.draw.polygon(surf, col, poly)
                        pygame.draw.polygon(surf, (0, 0, 0), poly, 1)
            for kind, col in (("highs", (60, 130, 255)), ("lows", (240, 50, 50))):
                for mb, la, lo in fr[kind]:
                    x, y = m.project(la, lo)
                    x, y = x - rr.x, y - rr.y
                    if not view.collidepoint(x, y):
                        continue
                    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                        lb = self.f["lb"].render("H" if kind == "highs" else "L", True, (0, 0, 0))
                        surf.blit(lb, lb.get_rect(center=(x + dx, y + dy)))
                    lb = self.f["lb"].render("H" if kind == "highs" else "L", True, col)
                    r = lb.get_rect(center=(x, y))
                    surf.blit(lb, r)
                    sm = self.f["xs"].render(str(mb), True, (235, 235, 235))
                    sh = self.f["xs"].render(str(mb), True, (0, 0, 0))
                    surf.blit(sh, sh.get_rect(midtop=(x + 1, r.bottom + 1)))
                    surf.blit(sm, sm.get_rect(midtop=(x, r.bottom)))
            self._fronts_key, self._fronts_surf = key, surf
        self.screen.blit(self._fronts_surf, rr.topleft)

    def draw_wxmap(self):
        scr = self.screen
        rr = self.wxm_rect
        m = self.wxm_map
        L = WXMAP
        scr.set_clip(rr)
        self.blit_map("wxmap", m, rr)
        lt = getattr(self, "loop_t", None)
        self.draw_wx(m, rr, L)
        self.loop_t = lt                         # the aircraft replay only follows the radar tab's loop
        if L["warn"]:
            w = self.wxdata.warnings(m)
            if w:
                scr.blit(w, rr.topleft)
        if L["fronts"]:
            fr = self.fronts.get()
            if fr:
                self.draw_fronts(m, rr, fr)
        if L["wind"] or L["temps"]:
            pts = self.wxdata.points(m)
            if pts:
                self.draw_wind(m, pts, L)
            else:
                self.text("Loading wind" + ELL, "s", ACCENT, (rr.centerx, rr.y + 20), "center")
        # home marker
        hx, hy = m.project(CENTER["lat"], CENTER["lon"]) if not TRACK_SAVED else \
            m.project(TRACK_SAVED["lat"], TRACK_SAVED["lon"])
        pygame.draw.circle(scr, HOME, (int(hx), int(hy)), 5)
        pygame.draw.circle(scr, HOME, (int(hx), int(hy)), 10, 1)
        radar = "NOAA MRMS (backup)" if self.weather.radar_src == "noaa" else "NEXRAD/IEM"
        parts = ["Esri"] + [{"radar": radar, "sat": "NASA GOES"}[k] for k in ("radar", "sat") if L[k]]
        if L["warn"]:
            parts.append("NWS")
        if L["wind"] or L["temps"]:
            parts.append("Open-Meteo")
        if L["fronts"] and self.fronts.data and self.fronts.data["valid"]:
            v = self.fronts.data["valid"]
            parts.append(f"WPC fronts {v[4:6]}Z")
        self.text_sh("   ".join(parts), "xs", (150, 160, 175), (rr.x + 8, rr.y + 6))
        self.apply_drag(rr)
        self.draw_basemap_button(rr)
        self.draw_wxmap_buttons(rr, L)
        scr.set_clip(None)

    def draw_wxmap_buttons(self, rr, L):
        """Layer toggles floating over the bottom-right of the WX MAP."""
        scr = self.screen
        opts = [("radar", "Radar"), ("loop", "Loop"), ("sat", "Sat"), ("wind", "Wind"), ("temps", "Temps"),
                ("fronts", "Fronts"), ("warn", "Warnings")]
        x = rr.right - 10
        y = rr.bottom - 52
        for key, label in reversed(opts):
            w = self.f["sb"].size(label)[0] + 26
            b = pygame.Rect(x - w, y, w, 42)
            on = L[key]
            sh = pygame.Surface(b.size, pygame.SRCALPHA)
            sh.fill((0, 90, 120, 225) if on else (15, 22, 32, 200))
            scr.blit(sh, b.topleft)
            pygame.draw.rect(scr, ACCENT if on else (90, 100, 115), b, 2, border_radius=8)
            self.text(label, "sb", (255, 255, 255) if on else DIM, b.center, "center")
            self.hit(b.inflate(4, 8), lambda key=key: self.toggle_wx(key))
            x = b.x - 8
