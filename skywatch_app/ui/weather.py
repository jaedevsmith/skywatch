"""WEATHER tab and weather alerts."""
import time

import pygame

from ..config import ACCENT, DEG, DIM, DN, ELL, EMERG, MIL, PANEL, PANEL2, SCREEN_W, TEXT, UP
from ..geo import cardinal
from ..fmt import fmt_clock
from ..ships import fmt_age


class WeatherTab:
    """WEATHER tab and weather alerts. Mixed into App (app.py)."""

    def draw_wx_banner(self, a, width, now):
        warn = "Warning" in a["event"]
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        flash = warn and int(now * 2) % 2 == 0
        pygame.draw.rect(self.screen, (EMERG if flash else (130, 10, 10)) if warn else (230, 120, 0), r)
        until = f" until {fmt_clock(a['expires'])}" if a.get("expires") else ""
        self.text(f"!! {a['event'].upper()}{until}   tap for details", "mb", (255, 255, 255),
                  (r.x + 14, r.centery), "midleft", maxw=r.w - 28)
        self.hit(r, lambda: setattr(self, "wx_open", a["id"]))

    def draw_wx_alert(self, area):
        a = next((x for x in self.wx.alerts if x["id"] == self.wx_open), None)
        if not a:
            self.wx_open = None
            return
        scr = self.screen
        self.hit(area, lambda: None)    # swallow taps behind the panel (registered first so buttons win)
        warn = "Warning" in a["event"]
        self.text(a["event"].upper(), "lb", EMERG if warn else MIL, (24, area.y + 12))
        self.text(a["headline"], "s", TEXT, (24, area.y + 50), maxw=SCREEN_W - 48)
        lines = self.wrap(a["desc"] + ("\n\n" + a["instr"] if a["instr"] else ""), "s", SCREEN_W - 48)
        y = area.y + 82
        for ln in lines:
            if y > area.bottom - 80:
                self.text(ELL, "s", DIM, (24, y))
                break
            self.text(ln, "s", DIM if not ln.isupper() else TEXT, (24, y))
            y += 22
        by = area.bottom - 62
        for label, fn, bg in (("DISMISS BANNER", lambda: (self.wx_dismissed.add(a["id"]), setattr(self, "wx_open", None)),
                               PANEL2), ("BACK", lambda: setattr(self, "wx_open", None), (0, 90, 120))):
            r = pygame.Rect(24 if label == "BACK" else SCREEN_W - 324, by, 300, 52)
            pygame.draw.rect(scr, bg, r, border_radius=10)
            self.text(label, "mb", TEXT, r.center, "center")
            self.hit(r, fn)

    def draw_weather(self, area):
        """Full weather dashboard: station conditions, 24-hour chart, 7-day forecast, sky panel."""
        scr, wx, now = self.screen, self.wx, time.time()
        x, w = 24, 616
        c = wx.cond
        y = area.y + 6
        if c and c.get("temp") is not None:
            r = self.text(f"{c['temp']:.0f}{DEG}", "huge", TEXT, (x - 4, y - 6))
            tx = r.right + 18
            text = (wx.now or {}).get("short") or c.get("text") or ""
            self.text(text, "lb", TEXT, (tx, y + 16), maxw=x + w - tx)
            if c.get("feels") is not None and abs(c["feels"] - c["temp"]) >= 1:
                self.text(f"Feels like {c['feels']:.0f}{DEG}", "m", DIM, (tx, y + 54))
            age = f"{fmt_age(now - c['time'])}" if c.get("time") else ""
            self.text(f"{c['label']}  {age}", "xs", (110, 125, 145), (tx, y + 86), maxw=x + w - tx)
            if wx.cond_error:
                self.text("(fallback source)", "xs", MIL, (tx, y + 104))
        elif wx.now:
            r = self.text(f"{wx.now['temp']}{DEG}", "huge", TEXT, (x - 4, y - 6))
            self.text(wx.now["short"], "lb", TEXT, (r.right + 18, y + 16), maxw=x + w - r.right - 18)
            self.text("NWS forecast (no station reading yet)", "xs", DIM, (r.right + 18, y + 86))
        else:
            self.text("Loading weather" + ELL, "lb", DIM, (x, y + 40))
            r = pygame.Rect(x, y, 10, 130)
        # tiles
        ty = area.y + 146
        tiles = []
        if c:
            def f(v, fmt):
                return fmt.format(v) if v is not None else "-"
            wind = "Calm" if c.get("wind") is not None and c["wind"] < 1 else \
                (f"{cardinal(c['wind_dir'])} {c['wind']:.0f}" if c.get("wind") is not None and c.get("wind_dir")
                 is not None else f(c.get("wind"), "{:.0f}"))
            if c.get("gust") and c.get("wind") is not None and c["gust"] > c["wind"] + 3:
                wind += f" G{c['gust']:.0f}"
            trend = wx.pressure_trend()
            arrow = {1: f" {UP}", -1: f" {DN}", 0: "", None: ""}[trend]
            tiles = [("HUMIDITY", f(c.get("humidity"), "{:.0f}%")), ("DEW POINT", f(c.get("dewpt"), "{:.0f}" + DEG)),
                     ("WIND MPH", wind), ("PRESSURE", f(c.get("pressure"), "{:.2f}") + arrow),
                     ("RAIN TODAY", f(c.get("precip_today"), '{:.2f}"')),
                     ("UV / SOLAR", f"{f(c.get('uv'), '{:.0f}')} / {f(c.get('solar'), '{:.0f}')}")
                     if c.get("uv") is not None or c.get("solar") is not None
                     else ("RAIN RATE", f(c.get("precip_rate"), '{:.2f}"/h'))]
            if c.get("precip_today") is None and c.get("precip_rate") is None:     # e.g. NWS stations
                tiles[4:] = [("GUSTS MPH", f(c.get("gust"), "{:.0f}") if c.get("gust") else "None"),
                             ("UPDATED", fmt_age(now - c["time"]) if c.get("time") else "-")]
        tw = (w - 5 * 8) / 6
        for i, (k, v) in enumerate(tiles):
            rr_ = pygame.Rect(x + i * (tw + 8), ty, tw, 58)
            pygame.draw.rect(scr, PANEL, rr_, border_radius=8)
            self.text(k, "xs", DIM, (rr_.x + 8, rr_.y + 6), maxw=tw - 12)
            self.text(v, "sb", TEXT, (rr_.x + 8, rr_.y + 28), maxw=tw - 12)
        # 24-hour chart
        cy0, ch = ty + 72, 116
        hrs = [h for h in wx.hourly if h["t"] and h["t"] > now - 3600][:24]
        if len(hrs) > 2:
            temps = [h["temp"] for h in hrs]
            lo, hi = min(temps), max(temps)
            span = max(4, hi - lo)
            px = lambda i: x + 14 + i * (w - 28) / (len(hrs) - 1)                       # noqa: E731
            py = lambda t: cy0 + 22 + (ch - 46) * (1 - (t - lo) / span)              # noqa: E731
            pygame.draw.rect(scr, PANEL, (x, cy0, w, ch), border_radius=8)
            for i, h in enumerate(hrs):
                if h["pop"]:
                    bh = (ch - 24) * h["pop"] / 100
                    pygame.draw.rect(scr, (30, 70, 120), (px(i) - 6, cy0 + ch - 18 - bh, 12, bh))
            pts = [(px(i), py(t)) for i, t in enumerate(temps)]
            pygame.draw.lines(scr, (255, 200, 110), False, pts, 3)
            for i, h in enumerate(hrs):
                if i % 3 == 0:
                    pygame.draw.circle(scr, (255, 200, 110), (int(pts[i][0]), int(pts[i][1])), 4)
                    self.text(f"{h['temp']}{DEG}", "xsb", TEXT, (pts[i][0], pts[i][1] - 18), "center")
                    hr = time.localtime(h["t"]).tm_hour
                    self.text(f"{(hr % 12) or 12}{'a' if hr < 12 else 'p'}", "xs", DIM,
                              (pts[i][0], cy0 + ch - 9), "center")
            self.text("NEXT 24 HOURS", "xs", DIM, (x + 10, cy0 + 4))
            self.text("rain chance", "xs", (70, 120, 170), (x + w - 10, cy0 + 4), "topright")
        # 7-day forecast
        dy = cy0 + ch + 10
        days = wx.daily[:7]
        if days:
            dw = (w - 6 * 6) / 7
            for i, d in enumerate(days):
                rr_ = pygame.Rect(x + i * (dw + 6), dy, dw, area.bottom - dy - 6)
                pygame.draw.rect(scr, PANEL, rr_, border_radius=8)
                self.text(d["name"], "sb", TEXT, (rr_.centerx, rr_.y + 6), "midtop")
                if d["hi"] is not None:
                    self.text(f"{d['hi']}{DEG}", "mb", (255, 210, 140), (rr_.centerx, rr_.y + 30), "midtop")
                    if d["lo"] is not None:
                        self.text(f"{d['lo']}{DEG}", "s", (160, 190, 255), (rr_.centerx, rr_.y + 56), "midtop")
                elif d["lo"] is not None:                  # tonight only has a low
                    self.text(f"{d['lo']}{DEG}", "mb", (160, 190, 255), (rr_.centerx, rr_.y + 30), "midtop")
                    self.text("low", "xs", DIM, (rr_.centerx, rr_.y + 58), "midtop")
                if d["pop"]:
                    self.text(f"{d['pop']}%", "xs", ACCENT, (rr_.centerx, rr_.y + 78), "midtop")
                lines = self.wrap(d["short"], "xs", dw - 8)[:2]
                for j, ln in enumerate(lines):
                    self.text(ln, "xs", DIM, (rr_.centerx, rr_.bottom - 36 + j * 15), "midtop")
        # right column: clock + sky panel
        rx, rw = 664, SCREEN_W - 664 - 20
        pygame.draw.line(scr, PANEL2, (rx - 14, area.y + 14), (rx - 14, area.bottom - 14), 2)
        r = self.text(time.strftime("%I:%M").lstrip("0"), "xxl", TEXT, (rx, area.y + 2))
        self.text(time.strftime("%p"), "mb", DIM, (r.right + 8, r.bottom - 30))
        self.text(time.strftime("%A, %b %d").replace(" 0", " "), "m", DIM, (rx, r.bottom))
        self.draw_astro_panel(rx, r.bottom + 30, rw, area)
