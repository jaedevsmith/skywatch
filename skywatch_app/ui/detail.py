"""Aircraft detail card (tap a plane)."""

import pygame

from ..config import ACCENT, ARROW, DEG, DIM, ELL, EMERG, GRID, MIL, PANEL, PANEL2, SCREEN_W, TEXT
from ..geo import cardinal
from ..fmt import alt_text_color, fmt_alt, fmt_speed, is_heli, label_of
from ..state import GOLD, STAR, STAR_OPEN
from ..aircraft import route_plausible, route_progress
from .common import PLANE_SHAPE, heli_parts


class DetailTab:
    """Aircraft detail card (tap a plane). Mixed into App (app.py)."""

    # ---------------------------------------------------------- detail view
    def detail_target(self, planes):
        for p in planes:
            if p["hex"] == self.selected:
                return p, "SELECTED"
        return (planes[0], "CLOSEST AIRCRAFT") if planes else (None, None)

    def next_plane(self, planes, cur):
        if not planes:
            return
        idx = next((i for i, p in enumerate(planes) if p["hex"] == cur["hex"]), -1)
        self.selected = planes[(idx + 1) % len(planes)]["hex"]

    def draw_detail(self, planes, area):
        p, tag = self.detail_target(planes)
        if not p:
            self.text("No aircraft in range", "lb", DIM, area.center, "center")
            return
        scr = self.screen
        self.hit(area, lambda: self.next_plane(planes, p))
        x, y = 32, area.y + 14
        tx = self.text(tag, "sb", DIM, (x, y)).right
        if p["emerg"]:
            self.text(f"  {p['emerg']}", "sb", EMERG, (tx, y))
        elif p["mil"]:
            self.text("  MILITARY", "sb", MIL, (tx, y))
        name_col = EMERG if p["emerg"] else (MIL if p["mil"] else TEXT)
        big = "xxl" if area.h > 420 else "xl"
        if self.track and self.track["hex"] == p["hex"]:
            self.text(f"  {STAR} TRACKING", "sb", GOLD, (tx + (90 if (p['emerg'] or p['mil']) else 0), y))
        r = self.text(label_of(p), big, name_col, (x - 3, y + 20))
        fb = pygame.Rect(440, area.y + 10, 170, 44)
        fol = self.followed(p)
        pygame.draw.rect(scr, (70, 55, 10) if fol else PANEL2, fb, border_radius=10)
        pygame.draw.rect(scr, GOLD if fol else GRID, fb, 2, border_radius=10)
        self.text(f"{STAR} FOLLOWING" if fol else f"{STAR_OPEN} FOLLOW", "sb", GOLD if fol else TEXT, fb.center, "center")
        self.hit(fb.inflate(8, 8), lambda: self.toggle_follow(p))
        route = self.route_of(p)
        airline = (route or {}).get("airline") or (self.lookups.aircraft.get(p["hex"]) or {}).get("owner") or p["owner"]
        y = r.bottom + 2
        if airline:
            y = self.text(airline, "m", DIM, (x, y), maxw=560).bottom
        y += 14
        has_route = bool(route and route.get("orig") and route.get("dest"))
        if has_route and not route_plausible(p, route):
            o, d = route["orig"], route["dest"]
            self.text("Route unverified", "lb", DIM, (x, y))
            y += 40
            self.text(f"Database says {o['code']} {ARROW} {d['code']}, but that doesn't fit where it's flying",
                      "s", DIM, (x, y), maxw=590)
            y += 30
        elif has_route:
            o, d = route["orig"], route["dest"]
            self.text(f"{o['code']}  {ARROW}  {d['code']}", "xl", ACCENT, (x, y))
            y += 52
            self.text(f"{o['city']}  {ARROW}  {d['city']}", "m", TEXT, (x, y), maxw=580)
            y += 34
            prog = route_progress(p, route)
            if prog:
                y = self.draw_progress(prog, x, y + 4, 570)
            for code in (d["code"], o["code"]):
                st = self.wx.faa.get(code)
                if st and y < area.bottom - 190:
                    self.text(f"{code}: {st[0]}", "s", (255, 190, 110), (x, y - 4), maxw=570)
                    y += 22
        else:
            pending = p["callsign"] and p["callsign"] not in self.lookups.routes and not self.args.demo
            self.text("Looking up route" + ELL if pending else "Route unknown", "lb", DIM, (x, y))
            y += 46

        # stats grid
        rate = p["rate"]
        stats = [
            ("ALTITUDE", fmt_alt(p)),
            ("SPEED" + (f"  ({p['gs']:.0f} kt)" if p["gs"] else ""), fmt_speed(p)),
            ("HEADING", f"{p['track']:.0f}{DEG} {cardinal(p['track'])}" if p["track"] is not None else "?"),
            ("DISTANCE", f"{p['dist']:.1f} mi {cardinal(p['brg'])}"),
            ("CLIMB / DESCENT", f"{rate:+,} fpm" if rate is not None else "-"),
            ("SQUAWK", p["squawk"] or "-"),
        ]
        gy = max(y + 6, area.bottom - 172)
        cw = 200
        for i, (k, v) in enumerate(stats):
            cx = x + (i % 3) * cw
            cy = gy + (i // 3) * 82
            cell = pygame.Rect(cx - 10, cy, cw - 12, 74)
            pygame.draw.rect(scr, PANEL, cell, border_radius=8)
            self.text(k, "xs", DIM, (cx, cy + 8))
            vcol = EMERG if (k == "SQUAWK" and p["emerg"]) else (alt_text_color(p) if k == "ALTITUDE" else TEXT)
            self.text(v, "lc", vcol, (cx, cy + 32), maxw=cw - 30)

        # right column: photo + aircraft info
        rx, rw = 640, SCREEN_W - 640 - 24
        ry = area.y + 16
        ph = 236
        prect = pygame.Rect(rx, ry, rw, ph)
        photo = self.lookups.photos.get(p["hex"])
        if photo:
            key = (p["hex"], rw, ph)
            if key not in self.photo_cache:
                pw, phh = photo.get_size()
                sc = min(rw / pw, ph / phh)
                self.photo_cache[key] = pygame.transform.smoothscale(photo, (int(pw * sc), int(phh * sc)))
            img = self.photo_cache[key]
            scr.blit(img, img.get_rect(center=prect.center))
        else:
            pygame.draw.rect(scr, PANEL, prect, border_radius=10)
            parts = heli_parts({"track": 90}, 6)[:-1] if is_heli(p) else [PLANE_SHAPE]   # silhouette
            for part in parts:
                k = 1 if is_heli(p) else 6
                pygame.draw.polygon(scr, PANEL2, [(prect.centerx + px * k, prect.centery + py * k) for px, py in part])
            self.text("No photo", "s", DIM, (prect.centerx, prect.bottom - 14), "midbottom")
        info = self.lookups.aircraft.get(p["hex"]) or {}
        lines = [
            ("TYPE", self.type_of(p)),
            ("REGISTRATION", info.get("reg") or p["reg"] or "-"),
            ("OWNER", info.get("owner") or p["owner"] or "-"),
            ("ICAO HEX", p["hex"].upper()),
        ]
        iy = prect.bottom + 14
        for k, v in lines:
            self.text(k, "xs", DIM, (rx, iy))
            self.text(v, "sb", TEXT, (rx, iy + 17), maxw=rw)
            iy += 46
        idx = next((i for i, q in enumerate(planes) if q["hex"] == p["hex"]), 0)
        self.text(f"{idx + 1} of {len(planes)}  -  tap for next", "xs", DIM,
                  (SCREEN_W - 24, area.bottom - 6), "bottomright")
