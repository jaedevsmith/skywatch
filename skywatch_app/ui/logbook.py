"""LOGBOOK tab."""
import time

import pygame

from ..config import ACCENT, DIM, ELL, HOME_LAT, HOME_LON, LOG_EVERY, LOG_MAX_MI, PANEL2, SCREEN_W, TEXT
from ..geo import haversine_mi
from ..state import CENTER, GOLD
from ..aircraft import poll_every, route_plausible


class LogbookTab:
    """LOGBOOK tab. Mixed into App (app.py)."""

    def log_sample(self, raw_planes, last_ok):
        """Queue a logbook sample: only for home, with fresh data, and not while tracking or moved."""
        now = time.time()
        if now - self.last_log < LOG_EVERY or self.args.demo:
            return
        self.last_log = now
        if self.track or now - last_ok > max(30, poll_every() * 2) or haversine_mi(CENTER["lat"], CENTER["lon"], HOME_LAT, HOME_LON) > 0.1:
            return
        rows = []
        for p in raw_planes:
            if p["ground"] or p["dist"] > LOG_MAX_MI:
                continue
            route = self.route_of(p)
            ok = route and route.get("orig") and route.get("dest") and route_plausible(p, route)
            o, d = (route["orig"], route["dest"]) if ok else (None, None)

            def far(a):
                return haversine_mi(HOME_LAT, HOME_LON, a["lat"], a["lon"]) if a and a.get("lat") is not None else None
            info = self.lookups.aircraft.get(p["hex"]) or {}
            rows.append({"hex": p["hex"], "reg": p["reg"] or info.get("reg") or "", "callsign": p["callsign"],
                         "airline": (route or {}).get("airline") if ok else None,
                         "type": p["type"] or "", "typedesc": info.get("type") or p["desc"] or "",
                         "category": p["category"], "mil": p["mil"], "dist": p["dist"], "alt": p["alt"],
                         "orig": o["code"] if o else None, "dest": d["code"] if d else None,
                         "orig_dist": far(o), "dest_dist": far(d)})
        if rows:
            self.logbook.q.put((now, rows))

    def draw_log(self, area):
        scr = self.screen
        self.logbook.want_stats.set()
        st = self.logbook.stats
        if self.args.demo:
            self.text("The logbook is off in demo mode", "lb", DIM, area.center, "center")
            return
        if not st:
            self.text("Opening the logbook" + ELL, "lb", DIM, area.center, "center")
            return
        x, y = 24, area.y + 12
        self.text("TODAY", "sb", DIM, (x, y))
        r = self.text(f"{st['today_count']:,}", "xxl", TEXT, (x - 2, y + 18))
        self.text("aircraft overhead", "m", DIM, (r.right + 12, r.bottom - 34))
        bits = [f"{st['today_types']} types", f"{st['today_mil']} military"]
        if st["busiest_hour"] is not None:
            bits.append(f"busiest hour {self.fmt_hour(st['busiest_hour'])}")
        self.text("   ".join(bits), "s", DIM, (x, r.bottom + 2))
        # 14-day bar chart
        cy, ch, cw = r.bottom + 34, 96, 576
        self.text("LAST 14 DAYS", "xs", DIM, (x, cy - 4))
        days = st["days"]
        mx = max([c for _, c in days] + [1])
        bw = cw / len(days)
        for i, (d, c) in enumerate(days):
            h = int((ch - 20) * c / mx)
            bx = x + int(i * bw)
            today = d == st["today"]
            pygame.draw.rect(scr, ACCENT if today else (40, 80, 110), (bx + 3, cy + 14 + (ch - 20 - h), int(bw) - 6, h),
                             border_radius=3)
            wd = time.strftime("%a", time.strptime(d, "%Y-%m-%d"))[0]
            self.text(wd, "xs", TEXT if today else DIM, (bx + bw / 2, cy + ch), "center")
            if c and (today or c == mx):
                self.text(str(c), "xs", TEXT, (bx + bw / 2, cy + 14 + (ch - 20 - h) - 9), "center")
        # records
        ry = cy + ch + 18
        self.text("RECORDS", "sb", DIM, (x, ry))
        ry += 28

        def when(t):
            return "today" if time.strftime("%Y-%m-%d", time.localtime(t)) == st["today"] else \
                time.strftime("%b %d", time.localtime(t)).replace(" 0", " ")
        recs = []
        c = st["closest"]
        if c:
            recs.append(("Closest pass", f"{c[0]}  {c[1] or ''}  {c[2]:.1f} mi out, {c[3]:,} ft  ({when(c[4])})"))
        c = st["far_orig"]
        if c:
            recs.append(("Farthest origin", f"{c[0]} from {c[5]}  {c[7]:,.0f} mi away  ({when(c[4])})"))
        c = st["far_dest"]
        if c:
            recs.append(("Farthest destination", f"{c[0]} to {c[6]}  {c[8]:,.0f} mi away  ({when(c[4])})"))
        if not recs:
            recs.append(("", "Records appear as planes pass over."))
        for k, v in recs:
            self.text(k, "xs", DIM, (x, ry))
            self.text(v, "sb", TEXT, (x, ry + 15), maxw=590)
            ry += 42
        # right column: collection
        rx, rw = 650, SCREEN_W - 650 - 24
        pygame.draw.line(scr, PANEL2, (rx - 22, area.y + 10), (rx - 22, area.bottom - 10), 2)
        y = area.y + 12
        self.text("TYPES COLLECTED", "sb", DIM, (rx, y))
        r = self.text(f"{st['types_total']}", "xl", GOLD, (rx, y + 20))
        since = time.strftime("%b %d, %Y", time.localtime(st["since"])) if st["since"] else "-"
        self.text(f"{st['total']:,} passes logged since {since}", "xs", DIM, (r.right + 12, r.centery - 8),
                  maxw=rw - r.w - 12)
        y = r.bottom + 10
        self.text("NEWEST", "xs", DIM, (rx, y))
        y += 18
        for typ, desc, t in st["newest"]:
            self.text(typ, "sb", GOLD, (rx, y))
            self.text(f"{desc or ''}", "s", TEXT, (rx + 64, y + 1), maxw=rw - 150)
            self.text(when(t), "xs", DIM, (rx + rw, y + 3), "topright")
            y += 25
        y += 8
        self.text("MOST SEEN", "xs", DIM, (rx, y))
        y += 18
        for typ, desc, n in st["top_types"]:
            self.text(typ, "sb", TEXT, (rx, y))
            self.text(f"{desc or ''}", "s", DIM, (rx + 64, y + 1), maxw=rw - 130)
            self.text(f"{n:,}", "sb", TEXT, (rx + rw, y), "topright")
            y += 25
