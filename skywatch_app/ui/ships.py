"""SHIPS tab."""
import math
import time

import pygame

from ..config import ACCENT, ARROW, DEG, DIM, ELL, GOOD, PANEL, PANEL2, SHIPS_ON_RADAR, SHIP_SOURCE, TEXT
from ..state import UI
from ..ships import FLAGS, NAV_STATUS, clean_destination, fmt_age


class ShipsTab:
    """SHIPS tab. Mixed into App (app.py)."""

    # ---------------------------------------------------------- ships view
    def draw_ships(self):
        scr = self.screen
        rr = self.radar_rect
        m = self.ship_map
        ships = self.shipfeed.snapshot()
        scr.set_clip(rr)
        self.blit_map("ships", m, rr)
        self.draw_wx(m, rr)
        self.hit(rr, "ship-recenter")     # empty map tap; ship taps registered below win
        sel = self.ship_sel
        for q in sorted(ships, key=lambda q: (not q["stale"], q["mmsi"] == sel)):   # live + selected on top
            if q["stale"] and not UI["ghost_ships"] and q["mmsi"] != sel:
                continue                    # a ghost you tapped in the list still shows where it was last heard
            x, y = m.project(q["lat"], q["lon"])
            if not rr.inflate(40, 40).collidepoint(x, y):
                continue
            self.draw_ship_marker(x, y, q)
            if q["mmsi"] == sel:
                pygame.draw.circle(scr, (255, 255, 255), (int(x), int(y)), 18, 2)
            if q["moving"] or q["mmsi"] == sel:
                self.text(q["name"] or q["mmsi"], "xs", TEXT if not q["stale"] else DIM, (x + 13, y - 8))
            self.hit((x - 20, y - 20, 40, 40), lambda q=q: self._pick_ship(q))
        if m.surface:
            self.text(self.credit(), "xs", (110, 120, 135), (rr.right - 6, rr.bottom - 4), "bottomright")
        src = "your receiver" if SHIP_SOURCE == "aiscatcher" else "Open Waters AIS"
        self.text(f"Ships: {src}  -  drag or tap the map to move", "xs", (110, 120, 135), (rr.x + 8, rr.y + 6))
        if not ships:
            msg = self.shipfeed.error or ("Loading ships" + ELL if not self.shipfeed.last_ok else "No ships reported")
            self.text(msg, "m", DIM, rr.center, "center")
        self.apply_drag(rr)
        self.draw_basemap_button(rr)
        scr.set_clip(None)

        sr = self.side_rect
        pygame.draw.rect(scr, PANEL, sr)
        pygame.draw.line(scr, PANEL2, sr.topleft, sr.bottomleft, 2)
        chosen = next((q for q in ships if q["mmsi"] == sel), None)
        if chosen:
            self.draw_ship_detail(chosen, sr)
        else:
            self.draw_ship_list(ships, sr)

    def draw_ship_marker(self, x, y, q, scale=1.0):
        scr = self.screen
        col = q["color"] if not q["stale"] else (85, 92, 104)
        hdg = q.get("heading")
        hdg = q.get("cog") if hdg is None or hdg >= 360 else hdg
        if hdg is None or (not q["moving"] and q.get("heading") in (None, 511)):
            r = max(3, int(5 * scale))
            pygame.draw.circle(scr, col, (int(x), int(y)), r)
            pygame.draw.circle(scr, (0, 0, 0), (int(x), int(y)), r, 1)
        else:
            th = math.radians(hdg)
            c, s_ = math.cos(th), math.sin(th)
            k = (1.4 if (q.get("length") or 0) > 120 else 1.0) * scale
            hull = [(0, -11), (5, -3), (5, 9), (-5, 9), (-5, -3)]
            poly = [(x + (px * c - py * s_) * k, y + (px * s_ + py * c) * k) for px, py in hull]
            pygame.draw.polygon(scr, col, poly)
            pygame.draw.polygon(scr, (0, 0, 0), poly, 1)

    def draw_radar_ships(self, m, rr):
        """The last few ships heard (live or ghost), under the planes on the radar map."""
        if not UI["radar_ships"]:
            return
        recent = sorted(self.shipfeed.snapshot(), key=lambda q: q["age"])
        shown, labels = 0, []
        for q in recent:
            if shown >= SHIPS_ON_RADAR:
                break
            x, y = m.project(q["lat"], q["lon"])
            if not rr.collidepoint(x, y):
                continue
            shown += 1
            self.draw_ship_marker(x, y, q, scale=0.8)
            name = str(q["name"] or q["mmsi"])
            lr = pygame.Rect((x + 10, y - 7), self.f["xs"].size(name)).inflate(4, 2)
            if lr.collidelist(labels) < 0:          # crowded docks: marker only, no overlapping names
                labels.append(lr)
                self.text(name, "xs", (150, 160, 175) if not q["stale"] else (95, 102, 114), (x + 10, y - 7))
            if not self.move_mode:
                self.hit((x - 16, y - 16, 32, 32), lambda q=q: self._open_ship(q))

    def _open_ship(self, q):
        self.ship_sel = q["mmsi"]
        self.view = "ships"

    def _pick_ship(self, q):
        self.ship_sel = None if self.ship_sel == q["mmsi"] else q["mmsi"]

    def ship_status(self, q):
        if q["moving"]:
            st = f"{q['dir']} {q['sog']:.0f} kn" if q["dir"] else f"Underway {q['sog']:.0f} kn"
        else:
            st = NAV_STATUS.get(q.get("status"), "Stopped")
            if st in ("Underway", "Sailing"):
                st = "Stopped"
        return st

    def draw_ship_list(self, ships, sr):
        scr = self.screen
        live = sum(1 for q in ships if not q["stale"])
        self.text("SHIPS", "sb", DIM, (sr.x + 16, sr.y + 12))
        self.text(f"{live} live  {len(ships) - live} stale", "s", DIM, (sr.right - 14, sr.y + 12), "topright")
        row_h, top = 62, sr.y + 40
        per = (sr.h - 40 - 50) // row_h
        pages = max(1, (len(ships) + per - 1) // per)
        self.ship_page = min(self.ship_page, pages - 1)
        y = top
        for q in ships[self.ship_page * per:(self.ship_page + 1) * per]:
            r = pygame.Rect(sr.x + 8, y, sr.w - 16, row_h - 6)
            pygame.draw.rect(scr, PANEL2, r, border_radius=8)
            pygame.draw.rect(scr, q["color"] if not q["stale"] else (70, 76, 88), (r.x, r.y + 8, 5, r.h - 16),
                             border_radius=2)
            ncol = TEXT if not q["stale"] else DIM
            self.text(q["name"] or str(q["mmsi"]), "sb", ncol, (r.x + 14, r.y + 6), maxw=r.w - 100)
            self.text(fmt_age(q["age"]), "xs", GOOD if not q["stale"] else DIM, (r.right - 10, r.y + 8), "topright")
            info = f"{q['kind']}  {self.ship_status(q)}"
            dest = clean_destination(q.get("dest"))
            if dest:
                info += f"  {ARROW} {dest}"
            self.text(info, "xs", DIM, (r.x + 14, r.y + 31), maxw=r.w - 24)
            self.hit(r, lambda q=q: self._pick_ship(q))
            y += row_h
        if pages > 1:
            by = sr.bottom - 46
            for d, bx, lbl in ((-1, sr.x + 12, "PREV"), (1, sr.right - 112, "NEXT")):
                b = pygame.Rect(bx, by, 100, 38)
                ok = 0 <= self.ship_page + d < pages
                pygame.draw.rect(scr, PANEL2, b, border_radius=8)
                self.text(lbl, "sb", ACCENT if ok else (60, 70, 85), b.center, "center")
                if ok:
                    self.hit(b, lambda d=d: setattr(self, "ship_page", self.ship_page + d))
            self.text(f"{self.ship_page + 1} / {pages}", "s", DIM, (sr.centerx, by + 19), "center")

    def draw_ship_detail(self, q, sr):
        x, y, w = sr.x + 16, sr.y + 12, sr.w - 32
        self.text("SHIP" + ("  (stale)" if q["stale"] else ""), "sb", DIM, (x, y))
        back = pygame.Rect(sr.right - 92, sr.y + 6, 80, 32)
        pygame.draw.rect(self.screen, PANEL2, back, border_radius=8)
        self.text("BACK", "sb", ACCENT, back.center, "center")
        self.hit(back, lambda: setattr(self, "ship_sel", None))
        y += 34
        r = self.text(q["name"] or str(q["mmsi"]), "lb", TEXT if not q["stale"] else DIM, (x, y), maxw=w)
        y = r.bottom + 2
        flag = FLAGS.get(q.get("flag") or "", q.get("flag") or "")
        self.text(f"{q['kind']}" + (f"  -  {flag}" if flag else ""), "s", q["color"], (x, y), maxw=w)
        y += 30
        size = f"{q['length']} x {q['beam']} m" if q.get("length") and q.get("beam") else "-"
        eta = q.get("eta") or ""
        try:
            eta = time.strftime("%b %d %H:%M", time.strptime(eta, "%m-%d %H:%M")) + " UTC" if eta else "-"
        except ValueError:
            pass
        rows = [
            ("STATUS", self.ship_status(q)),
            ("DESTINATION", clean_destination(q.get("dest")) or "-"),
            ("ETA (ship-reported)", eta or "-"),
            ("SIZE / DRAUGHT", size + (f"  /  {q['draught']} m" if q.get("draught") else "")),
            ("COURSE / SPEED", (f"{q['cog']:.0f}{DEG}" if q.get("cog") is not None else "-") +
             (f"  /  {q['sog']:.1f} kn" if q.get("sog") is not None else "")),
            ("MMSI / IMO", f"{q['mmsi']}" + (f"  /  {q['imo']}" if q.get("imo") else "")),
            ("LAST HEARD", f"{fmt_age(q['age'])}  via {q.get('source')}"),
        ]
        for k, v in rows:
            self.text(k, "xs", DIM, (x, y))
            self.text(v, "sb", TEXT, (x, y + 16), maxw=w)
            y += 44
