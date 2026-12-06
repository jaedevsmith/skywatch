"""SKY tab and the ISS."""
import math
import time

import pygame

from ..config import ACCENT, DEG, DIM, ELL, EMERG, HOME_LAT, HOME_LON, MIL, M_PER_MI, SCREEN_W, TEXT
from ..geo import bearing_deg, cardinal, haversine_mi
from ..fmt import fmt_clock, label_of
from ..state import GOLD, UI
from ..astro import BRIGHT_STAR_NAMES, altaz, draw_moon, gmst_deg, moon_phase, moon_pos, sun_events, sun_pos
from ..satellites import HAVE_SGP4, look, observer_ecef, sat_state, sunlit


class SkyTab:
    """SKY tab and the ISS. Mixed into App (app.py)."""

    # ---------------------------------------------------------- ISS
    def next_pass(self, visible_only=False, min_el=10):
        now = time.time()
        for p in self.satellites.passes:
            if p.get("set", 0) > now and p["max_el"] >= min_el and (p["visible"] or not visible_only):
                return p
        return None

    def iss_banner_text(self):
        if not UI["iss"]:
            return None
        p = self.next_pass(min_el=20)
        if not p:
            return None
        now = time.time()
        vis = "  (visible!)" if p["visible"] else ""
        if p["rise"] <= now <= p["set"]:
            cur = self.satellites.iss_now()
            if cur and cur[3] > 0:
                return f"ISS OVERHEAD NOW  {cur[3]:.0f}{DEG} high in the {cardinal(cur[4])}{vis}"
        elif 0 < p["rise"] - now < 600:
            left = int(p["rise"] - now)
            return f"ISS rises in {left // 60}:{left % 60:02d} in the {cardinal(p['rise_az'])}, " \
                   f"max {p['max_el']:.0f}{DEG}{vis}"
        return None

    def draw_iss_banner(self, width):
        txt = self.iss_banner_text()
        if not txt:
            return
        r = pygame.Rect(0, self.TOP_H, width, self.BANNER_H)
        pygame.draw.rect(self.screen, (40, 60, 160), r)
        self.text(txt + "   tap for the sky", "mb", (255, 255, 255), (r.x + 14, r.centery), "midleft", maxw=r.w - 28)
        self.hit(r, lambda: setattr(self, "view", "sky"))

    def iss_summary(self):
        if not HAVE_SGP4:
            return None
        if not self.satellites.iss:
            return "Loading orbit data" + ELL
        p = self.next_pass(visible_only=True) or self.next_pass()
        if not p:
            return "No passes in the next day"
        day = "Today" if time.localtime(p["rise"]).tm_yday == time.localtime().tm_yday else "Tomorrow"
        return f"{'Visible' if p['visible'] else 'Next pass'} {day.lower()} {fmt_clock(p['rise'])} " \
               f"from {cardinal(p['rise_az'])}, max {p['max_el']:.0f}{DEG}"

    def draw_iss_on_map(self, layer, rr):
        cur = self.satellites.iss_now()
        if not cur:
            return
        x, y = layer.project(cur[0], cur[1])
        if not rr.collidepoint(x, y):
            return
        scr = self.screen
        pygame.draw.rect(scr, (255, 255, 255), (x - 3, y - 3, 7, 7))
        pygame.draw.line(scr, (120, 170, 255), (x - 13, y), (x + 13, y), 4)
        self.text(f"ISS  {cur[2] * 0.621:,.0f} mi up", "xsb", (170, 200, 255), (x + 16, y - 8))

    # ---------------------------------------------------------- night sky
    SKY_C, SKY_R = (300, 0), 218

    def sky_xy(self, alt, az, cy):
        r = self.SKY_R * (90 - alt) / 90
        a = math.radians(az)
        return self.SKY_C[0] - r * math.sin(a), cy - r * math.cos(a)     # north up, east left (looking up)

    def build_sky_layer(self, cy):
        t = time.time()
        R = self.SKY_R
        surf = pygame.Surface((2 * R + 40, 2 * R + 40), pygame.SRCALPHA)
        ox, oy = self.SKY_C[0] - R - 20, cy - R - 20
        sky = self.sky
        lat, lon = HOME_LAT, HOME_LON
        lst = gmst_deg(t) + lon
        la = math.radians(lat)

        def aa(ra, dec):
            h = math.radians((lst - ra) % 360)
            de = math.radians(dec)
            alt = math.asin(math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(h))
            az = math.atan2(-math.sin(h) * math.cos(de),
                            math.cos(la) * math.sin(de) - math.sin(la) * math.cos(de) * math.cos(h))
            return math.degrees(alt), math.degrees(az) % 360

        def xy(alt, az):
            x, y = self.sky_xy(alt, az, cy)
            return x - ox, y - oy
        for a, b in sky.lines:
            pa, pb = aa(*a), aa(*b)
            if pa[0] > -1 and pb[0] > -1:
                pygame.draw.aaline(surf, (50, 80, 130, 200), xy(*pa), xy(*pb))
        labels = []
        for ra, dec, mag, bv, sid in sky.stars:
            alt, az = aa(ra, dec)
            if alt < 0:
                continue
            x, y = xy(alt, az)
            col = (175, 195, 255) if bv < 0 else (235, 240, 255) if bv < 0.4 else (255, 245, 215) if bv < 0.9 \
                else (255, 210, 165)
            fade = max(90, min(255, int(255 - (mag - 1) * 38)))
            col = (*col, fade)
            rad = 3.2 if mag < 0 else 2.6 if mag < 1 else 2.0 if mag < 2 else 1.5 if mag < 3 else 1.0
            if rad <= 1.0:
                surf.set_at((int(x), int(y)), col)
            else:
                pygame.draw.circle(surf, col, (int(x), int(y)), int(rad + 0.5))
            if sid in BRIGHT_STAR_NAMES and alt > 5:
                labels.append((BRIGHT_STAR_NAMES[sid], x + ox, y + oy, mag))
        for name, ra, dec in sky.names:
            alt, az = aa(ra, dec)
            if alt > 12:
                x, y = xy(alt, az)
                surf.blit(self.f["xs"].render(name.upper(), True, (48, 66, 100)),
                          (x - self.f["xs"].size(name.upper())[0] / 2, y))
        self.sky_layer = (t, surf, (ox, oy), labels)

    def draw_sky(self, area, planes):
        scr = self.screen
        now = time.time()
        cy = area.y + area.h // 2
        cx, R = self.SKY_C[0], self.SKY_R
        sra, sdec, _ = sun_pos(now)
        sun_alt, sun_az = altaz(sra, sdec, now, HOME_LAT, HOME_LON)
        bg = (25, 45, 80) if sun_alt > 0 else (18, 28, 58) if sun_alt > -6 else (10, 16, 36) if sun_alt > -12 \
            else (5, 8, 22) if sun_alt > -18 else (2, 3, 10)
        scr.fill((0, 0, 0), area)
        pygame.draw.circle(scr, bg, (cx, cy), R)
        for a in (30, 60):
            pygame.draw.circle(scr, (30, 40, 60), (cx, cy), int(R * (90 - a) / 90), 1)
        if not self.sky.ready:
            self.text("Downloading star catalog" + ELL, "m", DIM, (cx, cy), "center")
        else:
            if not self.sky_layer or now - self.sky_layer[0] > 60:
                self.build_sky_layer(cy)
            _, surf, (ox, oy), labels = self.sky_layer
            scr.blit(surf, (ox, oy))
            for name, x, y, mag in labels:
                self.text(name, "xs", (150, 165, 190), (x + 6, y - 6))
        pygame.draw.circle(scr, (70, 90, 120), (cx, cy), R, 2)
        for lbl, az in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
            x, y = self.sky_xy(-5.5, az, cy)
            self.text(lbl, "sb", ACCENT, (x, y), "center")
        # sun & moon
        if sun_alt > 0:
            x, y = self.sky_xy(sun_alt, sun_az, cy)
            pygame.draw.circle(scr, (255, 220, 90), (int(x), int(y)), 12)
        mra, mdec, _ = moon_pos(now)
        m_alt, m_az = altaz(mra, mdec, now, HOME_LAT, HOME_LON)
        ph, illum, mname = moon_phase(now)
        if m_alt > 0:
            x, y = self.sky_xy(m_alt, m_az, cy)
            draw_moon(scr, (int(x), int(y)), 11, ph)
            self.text("Moon", "xs", (200, 200, 210), (x + 14, y - 6))
        # satellites (positions refreshed every 2 s)
        sat_list = []
        if HAVE_SGP4 and self.satellites.sats:
            if now - self.sky_sats[0] > 2:
                obs = observer_ecef(HOME_LAT, HOME_LON)
                pts = []
                for name, sat, norad in self.satellites.sats:
                    st = sat_state(sat, now)
                    if not st:
                        continue
                    el, az, rng = look(st[0], HOME_LAT, HOME_LON, obs)
                    if el > 0:
                        pts.append((name, norad, el, az, sunlit(st[1], now)))
                self.sky_sats = (now, pts)
            sat_list = self.sky_sats[1]
            for name, norad, el, az, lit in sat_list:
                x, y = self.sky_xy(el, az, cy)
                if norad == 25544:
                    pygame.draw.circle(scr, GOLD, (int(x), int(y)), 5)
                    self.text("ISS", "xsb", GOLD, (x + 8, y - 8))
                else:
                    pygame.draw.circle(scr, (220, 230, 255) if lit else (80, 90, 110), (int(x), int(y)), 2)
        # aircraft seen from home: elevation from altitude and distance
        n_planes = 0
        for p in planes:
            if p["ground"] or not p["alt"]:
                continue
            d_m = haversine_mi(HOME_LAT, HOME_LON, p["lat"], p["lon"]) * M_PER_MI
            el = math.degrees(math.atan2(p["alt"] * 0.3048 - d_m * d_m / (2 * 6.371e6), max(d_m, 1)))
            if el <= 0:
                continue
            n_planes += 1
            az = bearing_deg(HOME_LAT, HOME_LON, p["lat"], p["lon"])
            x, y = self.sky_xy(el, az, cy)
            pygame.draw.circle(scr, (255, 90, 90), (int(x), int(y)), 3)
            if int(now * 2) % 2:
                pygame.draw.circle(scr, (255, 255, 255), (int(x), int(y)), 1)
            self.text(label_of(p), "xs", (255, 150, 150), (x + 6, y + 2))

        # right panel
        rx, rw = 600, SCREEN_W - 600 - 24
        y = area.y + 14
        self.text("NIGHT SKY", "sb", DIM, (rx, y))
        self.text("looking straight up, north at the top", "xs", DIM, (rx + 120, y + 3))
        y += 34
        state = "Daytime" if sun_alt > 0 else "Twilight" if sun_alt > -12 else "Astronomical twilight" \
            if sun_alt > -18 else "Full dark"
        self.text(state, "lb", TEXT, (rx, y))
        self.text(f"Sun {abs(sun_alt):.0f}{DEG} {'above' if sun_alt > 0 else 'below'} the horizon", "s", DIM,
                  (rx, y + 36))
        y += 70
        draw_moon(scr, (rx + 22, y + 22), 20, ph)
        self.text(f"{mname}, {illum * 100:.0f}% lit", "sb", TEXT, (rx + 54, y + 2), maxw=rw - 54)
        self.text(f"{m_alt:.0f}{DEG} up in the {cardinal(m_az)}" if m_alt > 0 else "Below the horizon", "s", DIM,
                  (rx + 54, y + 24))
        y += 62
        self.text("ISS", "xsb", DIM, (rx, y))
        iss_up = next((x for x in sat_list if x[1] == 25544), None)
        self.text(f"Overhead now: {iss_up[2]:.0f}{DEG} up in the {cardinal(iss_up[3])}" if iss_up
                  else (self.iss_summary() or "Install python3-sgp4 for satellites"), "s",
                  GOLD if iss_up else TEXT, (rx, y + 18), maxw=rw)
        y += 52
        lit_n = sum(1 for x in sat_list if x[4])
        self.text("UP RIGHT NOW", "xsb", DIM, (rx, y))
        self.text(f"{len(sat_list)} satellite{'s' if len(sat_list) != 1 else ''} above the horizon "
                  f"({lit_n} sunlit, white)", "s", TEXT, (rx, y + 18),
                  maxw=rw)
        self.text(f"{n_planes} aircraft above the horizon (red)", "s", TEXT, (rx, y + 40), maxw=rw)
        if self.sky_layer:
            named = sorted(self.sky_layer[3], key=lambda s_: s_[3])[:5]
            if named:
                self.text("Bright stars up: " + ", ".join(n for n, *_ in named), "s", TEXT, (rx, y + 62), maxw=rw)
        self.text("Stars: d3-celestial (BSD)   Orbits: CelesTrak / AMSAT", "xs", (80, 90, 110),
                  (rx, area.bottom - 22))

    def draw_astro_panel(self, rx, y, rw, area):
        """Moon, sun, ISS, weather alerts and airport delays, stacked from y."""
        scr, wx, now = self.screen, self.wx, time.time()
        ph, illum, name = moon_phase(now)
        draw_moon(scr, (rx + 40, y + 40), 36, ph)
        self.text(name, "mb", TEXT, (rx + 92, y + 14), maxw=rw - 92)
        self.text(f"{illum * 100:.0f}% lit", "s", DIM, (rx + 92, y + 42))
        rise, sett = sun_events(HOME_LAT, HOME_LON, now)
        sun_txt = (f"Sunrise {fmt_clock(rise)}" if rise else "") + (f"   Sunset {fmt_clock(sett)}" if sett else "")
        self.text(sun_txt, "s", DIM, (rx, y + 90), maxw=rw)
        y += 124
        iss = self.iss_summary()
        if iss:
            self.text("ISS", "xsb", DIM, (rx, y))
            for i, ln in enumerate(self.wrap(iss, "s", rw)[:2]):
                self.text(ln, "s", TEXT, (rx, y + 18 + i * 21))
            y += 66
        adv = [a for a in wx.alerts][:2]
        if adv:
            self.text("WEATHER ALERTS", "xsb", DIM, (rx, y))
            y += 18
            for a in adv:
                col = EMERG if "Warning" in a["event"] else (MIL if "Watch" in a["event"] else (230, 200, 90))
                rr_ = self.text(a["event"], "sb", col, (rx, y), maxw=rw)
                self.hit(rr_.inflate(10, 8), lambda i=a["id"]: setattr(self, "wx_open", i))
                y += 24
            y += 8
        delays = [(k, v) for k, v in wx.faa.items()][:4]
        if delays:
            self.text("AIRPORT DELAYS", "xsb", DIM, (rx, y))
            y += 18
            for k, v in delays:
                if y > area.bottom - 30:
                    break
                self.text(k, "sb", (255, 190, 110), (rx, y))
                self.text(v[0], "s", (255, 190, 110), (rx + 52, y + 1), maxw=rw - 52)
                y += 22
        return y
