"""WX MAP tab."""
import math

import pygame

from ..config import ACCENT, DEG, DIM, ELL, HOME
from ..state import CENTER, TRACK_SAVED, WXMAP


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
        self.text_sh("   ".join(parts), "xs", (150, 160, 175), (rr.x + 8, rr.y + 6))
        self.apply_drag(rr)
        self.draw_basemap_button(rr)
        self.draw_wxmap_buttons(rr, L)
        scr.set_clip(None)

    def draw_wxmap_buttons(self, rr, L):
        """Layer toggles floating over the bottom-right of the WX MAP."""
        scr = self.screen
        opts = [("radar", "Radar"), ("loop", "Loop"), ("sat", "Sat"), ("wind", "Wind"), ("temps", "Temps"),
                ("warn", "Warnings")]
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
