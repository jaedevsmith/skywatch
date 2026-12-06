"""The frame around every screen: top bar, tab bar, banners."""
import math
import time

import pygame

from .. import config
from ..config import (
    ACCENT,
    BAD,
    BG,
    DEG,
    DIM,
    ELL,
    EMERG,
    GOOD,
    GRID,
    HOME_LAT,
    HOME_LON,
    HOME_NAME,
    LOCAL_RANGE_MI,
    MIL,
    MIL_BANNER_SECONDS,
    PANEL,
    PANEL2,
    RANGE_STEPS,
    SCREEN_H,
    SCREEN_W,
    SHIP_RANGE_STEPS,
    TEXT,
    WXMAP_RANGE_STEPS,
)
from ..geo import cardinal, haversine_mi
from ..fmt import fmt_alt, fmt_clock, label_of
from ..state import CENTER, GOLD, STAR, UI, set_center, set_range
from ..aircraft import poll_every, route_progress
from .common import TABS, TAB_LABELS


class Frame:
    """The frame around every screen: top bar, tab bar, banners. Mixed into App (app.py)."""

    # ---------------------------------------------------------- frame
    def draw(self, planes, trails, source, last_ok, error):
        # One frame asks "is this plane followed?" several times per plane; the list can't change mid-frame.
        self._followed_memo = {}
        try:
            self._draw(planes, trails, source, last_ok, error)
        finally:
            self._followed_memo = None

    def _draw(self, planes, trails, source, last_ok, error):
        self.hits = []
        scr = self.screen
        scr.fill(BG)
        now = time.time()

        for p in planes:
            if (p["emerg"] or p["mil"]) and p["hex"] not in self.alert_first:
                self.alert_first[p["hex"]] = now
        alerts = [p for p in planes if p["emerg"] and p["hex"] not in self.alert_dismissed] + \
                 [p for p in planes if p["mil"] and not p["emerg"] and p["hex"] not in self.alert_dismissed
                  and now - self.alert_first[p["hex"]] < MIL_BANNER_SECONDS]
        content = pygame.Rect(0, self.TOP_H, SCREEN_W, SCREEN_H - self.TOP_H - self.TAB_H)
        if self.view != "radar":
            self.move_mode = False
        if planes:
            self.last_plane_seen = now
        banner_view = self.view in ("radar", "list", "detail", "sky")
        wxa = next((a for a in self.wx.alerts if ("Warning" in a["event"] or "Watch" in a["event"])
                    and a["id"] not in self.wx_dismissed), None) if banner_view else None
        emerg = [p for p in alerts if p["emerg"]]
        banner = None
        if self.move_mode:
            banner = ("move",)
        elif wxa and "Warning" in wxa["event"]:
            banner = ("wx", wxa)
        elif emerg and banner_view:
            banner = ("planes", alerts)
        elif self.track and banner_view:
            banner = ("track",)
        elif wxa:
            banner = ("wx", wxa)
        elif banner_view and self.iss_banner_text():
            banner = ("iss",)
        elif alerts and banner_view:
            banner = ("planes", alerts)
        self.banner_on = bool(banner) and self.view in ("radar", "list", "detail", "sky")
        quiet = (self.view == "radar" and UI["quiet_auto"] and not self.track and not self.move_mode and not planes
                 and now - self.last_plane_seen > 60 and now > self.quiet_suppress and last_ok)
        if banner and self.view in ("list", "detail", "sky"):
            content.y += self.BANNER_H
            content.h -= self.BANNER_H

        if self.wx_open:
            self.draw_wx_alert(content)
        elif quiet:
            self.draw_quiet(content)
        elif self.view == "radar":
            self.draw_radar(planes, trails, error, last_ok)
        elif self.view == "list":
            self.draw_list(planes, content)
        elif self.view == "places":
            self.draw_places(content)
        elif self.view == "ships":
            self.draw_ships()
        elif self.view == "system":
            self.draw_system(content)
        elif self.view == "keyboard":
            self.draw_keyboard(content)
        elif self.view == "follow":
            self.draw_follow(content)
        elif self.view == "log":
            self.draw_log(content)
        elif self.view == "sky":
            self.draw_sky(content, self.store.snapshot()[0])
        elif self.view == "weather":
            self.draw_weather(content)
        elif self.view == "wxmap":
            self.draw_wxmap()
        else:
            self.draw_detail(planes, content)

        bw = SCREEN_W if (self.view != "radar" or quiet) else self.radar_rect.w
        if self.wx_open:
            pass
        elif not banner:
            pass
        elif banner[0] == "move":
            self.draw_move_banner()
        elif banner[0] == "wx":
            self.draw_wx_banner(banner[1], bw, now)
        elif banner[0] == "track":
            self.draw_track_banner(planes, bw)
        elif banner[0] == "iss":
            self.draw_iss_banner(bw)
        else:
            self.draw_banner(banner[1], now)
        self.draw_top(planes, source, last_ok, error, now)
        self.draw_tabs()
        self.draw_toast()
        if self.sys["power"]:
            self.screen.fill((0, 0, 0))
            self.text(self.sys["power"], "lb", TEXT, (SCREEN_W // 2, SCREEN_H // 2 - 20), "center")
            self.text("Wait for the Pi's green light to stop blinking before unplugging", "s", DIM,
                      (SCREEN_W // 2, SCREEN_H // 2 + 24), "center")

    def draw_top(self, planes, source, last_ok, error, now):
        r = pygame.Rect(0, 0, SCREEN_W, self.TOP_H)
        pygame.draw.rect(self.screen, PANEL, r)
        pygame.draw.line(self.screen, PANEL2, r.bottomleft, r.bottomright)
        scr = self.screen
        x = self.text("SKYWATCH", "mb", ACCENT, (14, 22), "midleft").right
        # location chip -> places screen
        name = CENTER["name"]
        tw = min(self.f["s"].size(name)[0], 90)
        chip = pygame.Rect(x + 10, 6, tw + 40, 32)
        active = self.view == "places"
        pygame.draw.rect(scr, (0, 70, 95) if active else PANEL2, chip, border_radius=8)
        pygame.draw.rect(scr, ACCENT if active else GRID, chip, 1, border_radius=8)
        self.text(name, "s", TEXT, (chip.x + 10, chip.centery + 1), "midleft", maxw=90)
        ax, ay = chip.right - 15, chip.centery
        pygame.draw.polygon(scr, ACCENT, [(ax - 6, ay - 3), (ax + 6, ay - 3), (ax, ay + 4)])
        self.hit(chip.inflate(0, 8), lambda: setattr(self, "view", "places"))

        # weather checkboxes
        bx = chip.right + 16
        top_boxes = () if self.view == "wxmap" else (("radar", "Radar"), ("loop", "Loop"), ("sat", "Sat"))
        for key, label in top_boxes:      # WX MAP has its own buttons on the map
            box = pygame.Rect(bx, 12, 20, 20)
            on = self.wx_layers()[key]
            pygame.draw.rect(scr, (0, 90, 120) if on else PANEL2, box, border_radius=4)
            pygame.draw.rect(scr, ACCENT if on else GRID, box, 2, border_radius=4)
            if on:
                pygame.draw.lines(scr, (255, 255, 255), False,
                                  [(box.x + 4, box.y + 10), (box.x + 8, box.y + 15), (box.x + 16, box.y + 5)], 3)
            lr = self.text(label, "s", TEXT if on else DIM, (box.right + 6, box.centery + 1), "midleft")
            self.hit(pygame.Rect(box.x - 6, 2, lr.right - box.x + 12, 40), lambda k=key: self.toggle_wx(k))
            bx = lr.right + 12

        if self.view == "ships":
            steps, cur = SHIP_RANGE_STEPS, self.ship_range
        elif self.view == "wxmap":
            steps, cur = WXMAP_RANGE_STEPS, self.wxm_range
        else:
            steps, cur = RANGE_STEPS, config.RANGE_MI

        # range - / +
        i = steps.index(cur) if cur in steps else -1
        for d, bx in ((-1, 548), (1, 688)):
            b = pygame.Rect(bx, 5, 44, 34)
            can = (i > 0) if d < 0 else (i < len(steps) - 1)
            pygame.draw.rect(scr, PANEL2, b, border_radius=8)
            pygame.draw.rect(scr, GRID, b, 1, border_radius=8)
            col = ACCENT if can else (60, 70, 85)
            pygame.draw.line(scr, col, (b.centerx - 9, b.centery), (b.centerx + 9, b.centery), 4)
            if d > 0:
                pygame.draw.line(scr, col, (b.centerx, b.centery - 9), (b.centerx, b.centery + 9), 4)
            self.hit(b.inflate(10, 10), lambda d=d: self.step_range(d))
        self.text(f"{cur} mi", "mb", TEXT, (640, 22), "center")
        g = pygame.Rect(SCREEN_W - 46, 5, 40, 34)
        gactive = self.view in ("system", "keyboard")
        pygame.draw.rect(scr, (0, 70, 95) if gactive else PANEL2, g, border_radius=8)
        gc = ACCENT
        for k in range(8):                       # gear teeth
            a = k * math.pi / 4
            pygame.draw.line(scr, gc, (g.centerx + 7 * math.cos(a), g.centery + 7 * math.sin(a)),
                             (g.centerx + 12 * math.cos(a), g.centery + 12 * math.sin(a)), 4)
        pygame.draw.circle(scr, gc, g.center, 8, 3)
        self.hit(g.inflate(10, 8), self.open_system)
        clock = time.strftime("%I:%M %p").lstrip("0")
        cr = self.text(clock, "mb", TEXT, (g.left - 10, 22), "midright")
        age = now - last_ok if last_ok else None
        ok = age is not None and age < max(30, poll_every() * 2 + 10)
        status = f"{source} {age:.0f}s" if age is not None else (error or "connecting" + ELL)
        if not ok and error:
            status = error
        sr = self.text(status, "xs", DIM, (cr.left - 16, 23), "midright", maxw=95)
        pygame.draw.circle(self.screen, GOOD if ok else BAD, (sr.left - 10, 22), 5)

    def draw_tabs(self):
        y = SCREEN_H - self.TAB_H
        pygame.draw.rect(self.screen, PANEL, (0, y, SCREEN_W, self.TAB_H))
        w = SCREEN_W // len(TABS)
        for i, v in enumerate(TABS):
            r = pygame.Rect(i * w + 6, y + 8, w - 12, self.TAB_H - 14)
            active = v == self.view
            pygame.draw.rect(self.screen, (0, 70, 95) if active else PANEL2, r, border_radius=10)
            if active:
                pygame.draw.rect(self.screen, ACCENT, r, 2, border_radius=10)
            self.text(TAB_LABELS.get(v, v.upper()), "mb" if len(TABS) <= 7 else "sb", TEXT if active else DIM,
                      r.center, "center")
            self.hit(r, lambda v=v: self.open_tab(v))

    def open_tab(self, v):
        """RADAR and LIST are for local planes: tapping either one snaps back to home at LOCAL_RANGE_MI.
        (Not while auto-tracking a followed plane; the map belongs to that plane until it lands or you STOP.)"""
        self.view = v
        if v in ("radar", "list") and not self.track:
            if (CENTER["lat"], CENTER["lon"]) != (HOME_LAT, HOME_LON):
                set_center(HOME_LAT, HOME_LON, HOME_NAME)
                self.selected = None
            if config.RANGE_MI != LOCAL_RANGE_MI:
                set_range(LOCAL_RANGE_MI)
            self.move_mode = False

    def draw_banner(self, alerts, now):
        a = alerts[int(now / 3) % len(alerts)]
        r = pygame.Rect(0, self.TOP_H, SCREEN_W if self.view != "radar" else self.radar_rect.w, self.BANNER_H)
        where = f"{a['dist']:.0f} mi {cardinal(a['brg'])}  {fmt_alt(a)}"
        if a["emerg"]:
            flash = int(now * 2) % 2 == 0
            pygame.draw.rect(self.screen, EMERG if flash else (120, 10, 10), r)
            msg = f"!! {a['emerg']}  SQUAWK {a['squawk']}   {label_of(a)}   {where}"
            self.text(msg, "mb", (255, 255, 255), (r.x + 14, r.centery), "midleft", maxw=r.w - 70)
        else:
            pygame.draw.rect(self.screen, MIL, r)
            msg = f"MILITARY   {label_of(a)}  {a['type'] or ''}   {where}"
            self.text(msg, "mb", (20, 14, 0), (r.x + 14, r.centery), "midleft", maxw=r.w - 70)
        if len(alerts) > 1:
            self.text(f"+{len(alerts) - 1}", "sb", (255, 255, 255), (r.right - 10, r.centery), "midright")
        def open_alert():
            self.alert_dismissed.add(a["hex"])
            self.select(a)
        self.hit(r, open_alert)

    def draw_quiet(self, area):
        """Idle screen: big clock, NWS forecast, moon, sun, ISS and airport delays."""
        scr = self.screen
        self.hit(area, lambda: setattr(self, "quiet_suppress", time.time() + 300))
        now = time.time()
        x = 32
        hm = time.strftime("%I:%M", time.localtime(now)).lstrip("0")
        r = self.text(hm, "huge", TEXT, (x - 6, area.y + 4))
        self.text(time.strftime("%p"), "xl", DIM, (r.right + 10, r.bottom - 66))
        self.text(time.strftime("%A, %B %d").replace(" 0", " "), "lb", DIM, (x, r.bottom - 6))
        y = r.bottom + 40
        wx = self.wx
        if wx.now:
            c = wx.cond
            temp = f"{c['temp']:.0f}" if c and c.get("temp") is not None else wx.now["temp"]
            self.text(f"{temp}{DEG}{wx.now['unit']}", "xl", TEXT, (x, y))
            self.text(wx.now["short"], "m", TEXT, (x + 130, y + 4), maxw=440)
            self.text(f"Wind {wx.now['wind']}", "s", DIM, (x + 130, y + 30), maxw=440)
            y += 66
            cw = 140
            for i, f in enumerate(wx.forecast[:4]):
                cx_ = x + i * (cw + 8)
                card = pygame.Rect(cx_, y, cw, 112)
                pygame.draw.rect(scr, PANEL, card, border_radius=10)
                self.text(f["name"], "xsb", DIM, (cx_ + 10, y + 8), maxw=cw - 16)
                self.text(f"{f['temp']}{DEG}", "lb", (255, 210, 140) if f["day"] else (160, 190, 255),
                          (cx_ + 10, y + 26))
                for j, ln in enumerate(self.wrap(f["short"], "xs", cw - 18)[:2]):
                    self.text(ln, "xs", TEXT, (cx_ + 10, y + 62 + j * 17))
                if f["pop"]:
                    self.text(f"{f['pop']}% rain", "xs", ACCENT, (cx_ + cw - 8, y + 34), "topright")
        else:
            self.text("Loading the forecast" + ELL, "m", DIM, (x, y))

        rx, rw = 650, SCREEN_W - 650 - 24
        pygame.draw.line(scr, PANEL2, (rx - 22, area.y + 14), (rx - 22, area.bottom - 14), 2)
        self.draw_astro_panel(rx, area.y + 20, rw, area)
        self.text(f"No aircraft within {config.RANGE_MI} mi. Tap for the radar", "xs", (90, 100, 115),
                  (SCREEN_W // 2, area.bottom - 6), "midbottom")

    def draw_track_banner(self, planes, width):
        t = self.track
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        pygame.draw.rect(self.screen, GOLD, r)
        p = next((q for q in planes if q["hex"] == t["hex"]), None)
        bits = [f"{STAR} {t['label']}"]
        if p:
            bits.append(p["callsign"] if p["callsign"] != t["label"] else "")
            prog = route_progress(p, self.route_of(p))
            if prog:
                codes = self.route_codes(p)
                bits.append(f"{codes}  {prog[0] * 100:.0f}%" + (f"  ETA {fmt_clock(prog[2])}" if prog[2] else ""))
            else:
                d = haversine_mi(HOME_LAT, HOME_LON, p["lat"], p["lon"])
                bits.append(f"{d:,.0f} mi away")
            bits += [fmt_alt(p), p["type"] or ""]
        else:
            bits.append("waiting for position" + ELL)
        stop = pygame.Rect(r.right - 120, r.y + 5, 110, r.h - 10)
        self.text("   ".join(b for b in bits if b), "mb", (30, 20, 0), (r.x + 14, r.centery), "midleft",
                  maxw=stop.x - r.x - 24)
        pygame.draw.rect(self.screen, (60, 40, 0), stop, border_radius=8)
        self.text("STOP", "mb", (255, 230, 160), stop.center, "center")
        self.hit(stop.inflate(10, 6), lambda: self.stop_track(manual=True))

    def draw_move_banner(self):
        r = pygame.Rect(0, self.TOP_H, self.radar_rect.w, self.BANNER_H)
        pygame.draw.rect(self.screen, ACCENT, r)
        self.text("Tap the map to center there", "mb", (0, 20, 30), (r.x + 14, r.centery), "midleft")
        done = pygame.Rect(r.right - 110, r.y + 5, 100, r.h - 10)
        pygame.draw.rect(self.screen, (0, 40, 55), done, border_radius=8)
        self.text("DONE", "mb", TEXT, done.center, "center")
        self.hit(done.inflate(10, 6), lambda: setattr(self, "move_mode", False))
